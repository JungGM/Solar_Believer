"""Database-backed model variants and read-only fixed-weight experiments."""
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
import os
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base, get_session
from .model_metrics import evaluate


class ModelAnalysisCatalog(Base):
    __tablename__ = "model_analysis_catalog"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    definition: Mapped[dict] = mapped_column(JSON)
    next_variants: Mapped[dict] = mapped_column(JSON)


class ModelAnalysisVariant(Base):
    __tablename__ = "model_analysis_variants"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    family: Mapped[str] = mapped_column(String(100), index=True)
    definition: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)


router = APIRouter(prefix="/api/v1/model-analysis", tags=["Model analysis"])
DB = Annotated[Session, Depends(get_session)]


def data_directory():
    return Path(os.getenv("SOLAR_ASSET_DATA_DIR", "data")) / "model_analysis"


@lru_cache(maxsize=4)
def load_experiment(path, stamp):
    # Only server-owned paths are used; request data never selects a file path.
    directory = Path(path)
    manifest = json.loads((directory / "catalog.json").read_text(encoding="utf-8"))
    with np.load(directory / "test_predictions.npz", allow_pickle=False) as archive:
        arrays = {name: archive[name] for name in archive.files}
    return manifest, arrays


def experiment():
    path = data_directory()
    try:
        stamp = ((path / "catalog.json").stat().st_mtime_ns,
                 (path / "test_predictions.npz").stat().st_mtime_ns)
        return load_experiment(str(path.resolve()), stamp)
    except (FileNotFoundError, ValueError, KeyError) as exc:
        raise HTTPException(503, "모델 시험 자료가 준비되지 않았습니다.") from exc


def normalized_weights(definition, values):
    ids = [expert["id"] for expert in definition["experts"]]
    if len(values) != len(ids) or set(values) != set(ids):
        raise HTTPException(422, "모든 개별 모델의 비중을 정확히 지정해야 합니다.")
    if any(not math.isfinite(v) or v < 0 or v > 100 for v in values.values()):
        raise HTTPException(422, "비중은 0~100 사이의 유한한 숫자여야 합니다.")
    total = sum(values.values())
    if total <= 0:
        raise HTTPException(422, "비중의 합이 0보다 커야 합니다.")
    return {name: values[name] / total for name in ids}


def fixed_metrics(definition, values):
    weights = normalized_weights(definition, values)
    if definition.get("evaluation_protocol") == "chronological_cv_v1":
        from .model_cv_evaluation import fixed_preview
        return weights, fixed_preview(definition, weights, data_directory())
    if definition.get("supports_weight_preview") is False:
        return weights, {scope: {"rows": 0, "normalized_mae": None, "normalized_rmse": None,
                                "wape": None, "wape_plants": 0, "per_plant": {}}
                         for scope in definition["metrics"]}
    manifest, arrays = experiment()
    template = next((m for m in manifest["models"] if m["evaluation_key"] == definition["evaluation_key"]), None)
    if template is None or [e["id"] for e in template["experts"]] != list(weights):
        raise HTTPException(422, "이 모델과 일치하는 개별 시험 예측이 없습니다.")
    columns = {str(name): i for i, name in enumerate(arrays["columns"])}
    prediction = sum(arrays["predictions"][:, columns[name]] * value for name, value in weights.items())
    result = {}
    for scope in ("all", "day"):
        mask = arrays["daylight"] if scope == "day" else np.ones(len(prediction), dtype=bool)
        result[scope] = evaluate(arrays["actual"][mask], prediction[mask], arrays["scale"][mask], arrays["plants"][mask])
    return weights, result


def model_payload(row):
    return {**row.definition, "id": row.id, "family": row.family, "revision": row.revision}


def get_model(session, identifier):
    row = session.get(ModelAnalysisVariant, identifier)
    if row is None:
        raise HTTPException(404, "해당 모델이 삭제되었거나 존재하지 않습니다.")
    return row


def lock_catalog(session):
    catalog = session.scalar(select(ModelAnalysisCatalog).where(ModelAnalysisCatalog.id == "main").with_for_update())
    if catalog is None:
        raise HTTPException(503, "모델 목록이 준비되지 않았습니다.")
    return catalog


class PreviewRequest(BaseModel):
    model_id: str = Field(min_length=1, max_length=100)
    weights: dict[str, float] = Field(min_length=1, max_length=128)
    scope: str = Field(default="day", min_length=1, max_length=40)


class CreateRequest(BaseModel):
    base_model_id: str | None = Field(default=None, max_length=100)
    template_id: str | None = Field(default=None, max_length=100)
    weights: dict[str, float] | None = Field(default=None, min_length=1, max_length=128)


class UpdateRequest(BaseModel):
    revision: int = Field(ge=1)
    weights: dict[str, float] = Field(min_length=1, max_length=128)


def with_fixed_weights(definition, values):
    weights, metrics = fixed_metrics(definition, values)
    definition = deepcopy(definition)
    definition.update(weighting_mode="fixed", metrics=metrics)
    for expert in definition["experts"]:
        expert["weight"] = {scope: weights[expert["id"]] for scope in definition["metrics"]}
    definition["updated_at"] = datetime.now(timezone.utc).isoformat()
    return definition


@router.get("/models")
def list_models(session: DB):
    from .model_auto_import import sync_verified_models

    sync_verified_models(session)
    session.commit()
    catalog = session.get(ModelAnalysisCatalog, "main")
    if catalog is None:
        raise HTTPException(503, "모델 목록이 준비되지 않았습니다.")
    rows = session.scalars(select(ModelAnalysisVariant)).all()
    rows.sort(key=lambda row: (int(row.family.removeprefix("Ver")), int(row.id.rsplit("_", 1)[1])))
    from .model_artifacts import ModelArtifactBlob
    manifests = {m["sha256"]: m for m in session.scalars(select(ModelArtifactBlob.manifest)) if "sha256" in m}
    payloads = []
    for row in rows:
        payload = model_payload(row)
        manifest = manifests.get(row.definition.get("source_artifact", {}).get("sha256"), {})
        architecture = manifest.get("architecture", {})
        payload["structure_metadata"] = {
            "experts": [{k: item[k] for k in ("name", "spec", "training_rows", "training_start", "training_end") if k in item}
                        for item in architecture.get("experts", [])],
            "stacking": {k: architecture[k] for k in ("temperature", "correction", "correction_strength",
                "cancellation_strength", "anchor_strength", "anchor_expert", "error_gate_template",
                "signed_error_gate_template", "residual_model_params", "weight_tables") if k in architecture},
        }
        payloads.append(payload)
    return {**catalog.definition, "models": payloads}


@router.post("/preview")
def preview(request: PreviewRequest, session: DB):
    row = get_model(session, request.model_id)
    weights, metrics = fixed_metrics(row.definition, request.weights)
    if request.scope not in metrics:
        raise HTTPException(422, "지원하지 않는 평가 범위입니다.")
    return {"weights": weights, "metrics": metrics[request.scope], "mode": "fixed"}


@router.post("/models", status_code=201)
def create_model(request: CreateRequest, session: DB):
    catalog = lock_catalog(session)
    if request.base_model_id:
        source = get_model(session, request.base_model_id).definition
    elif request.template_id:
        manifest, _ = experiment()
        source = next((m for m in manifest["models"] if m["id"] == request.template_id), None)
        if source is None:
            raise HTTPException(404, "기준 모델을 찾을 수 없습니다.")
    else:
        raise HTTPException(422, "추가할 모델의 기준을 선택하세요.")
    definition = deepcopy(source)
    if request.weights is not None:
        definition = with_fixed_weights(definition, request.weights)
    family = definition["family"]
    counters = dict(catalog.next_variants)
    next_index = counters.get(family, 1)
    identifier = f"{family}_{next_index}"
    counters[family] = next_index + 1
    catalog.next_variants = counters
    definition.update(id=identifier, label=identifier, created_at=datetime.now(timezone.utc).isoformat())
    row = ModelAnalysisVariant(id=identifier, family=family, definition=definition, revision=1)
    session.add(row)
    session.commit()
    return model_payload(row)


@router.put("/models/{identifier}")
def update_model(identifier: str, request: UpdateRequest, session: DB):
    lock_catalog(session)
    row = get_model(session, identifier)
    if row.revision != request.revision:
        raise HTTPException(409, "다른 곳에서 수정되었습니다. 새로고침 후 다시 저장하세요.")
    row.definition = with_fixed_weights(row.definition, request.weights)
    row.revision += 1
    session.commit()
    return model_payload(row)


@router.delete("/models/{identifier}", status_code=204)
def delete_model(identifier: str, session: DB, revision: int = Query(ge=1)):
    lock_catalog(session)
    row = get_model(session, identifier)
    if row.revision != revision:
        raise HTTPException(409, "다른 곳에서 수정되었습니다. 새로고침 후 다시 삭제하세요.")
    session.delete(row)
    session.commit()
    return Response(status_code=204)
