"""Project verified artifact manifests into the editable web catalog, once per source."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import math
import re

from sqlalchemy import inspect, select

from .model_artifacts import ModelArtifactBlob
from .models import ModelVersion


def metric_summary(record):
    from .model_cv_evaluation import metric_summary as common_summary
    return common_summary(record)


def display_definition(manifest):
    version = manifest["version"]
    if not re.fullmatch(r"Ver[1-9]\d*_[1-9]\d*", version):
        raise ValueError("Unsupported model naming contract")
    verification = manifest.get("verification", {})
    if not verification.get("final_artifact_inference_verified"):
        raise ValueError("Final artifact inference has not been verified")
    architecture = manifest["architecture"]
    profiles = manifest["final_weight_profile"]
    weights = profiles["daylight_mean_weights"]
    experts = []
    for item in architecture["experts"]:
        spec = item["spec"]
        features = item.get("input_features") or sorted(set().union(
            *(set(values) for values in item.get("input_features_by_plant", {}).values())))
        weight = weights[item["name"]]
        if not math.isfinite(weight) or weight < 0:
            raise ValueError("Invalid expert weights")
        experts.append(dict(id=item["name"], name=item["name"], family=spec["family"],
            topic=spec["topic"], feature_columns=features, input_feature_count=len(features),
            params=item["params"], input_count_note="기록된 입력 합집합", preprocessing={"description": "학습 산출물에 기록된 입력과 설정을 사용합니다."},
            description=f"{item['name']} · {item.get('per_plant_model_count', 1)}개 학습기 · {item['training_rows']:,}행 학습",
            weight={scope: weight for scope in ("cv", "november")}))
    if not experts or abs(sum(weights[e["id"]] for e in experts) - 1) > 1e-5:
        raise ValueError("Expert weights must sum to one")
    metrics = {"cv": metric_summary(manifest["metrics"]["cv"]),
               "november": metric_summary(manifest["metrics"]["november"])}
    snapshot = manifest["input_snapshot_manifest"]
    names = {p["scope_id"]: p.get("name", p["scope_id"]) for p in snapshot.get("mapping", [])}
    plants = sorted(set().union(*(set(v["per_plant"]) for v in metrics.values())))
    training_end = (datetime.fromisoformat(snapshot["end_exclusive"]) - timedelta(days=1)).date().isoformat()
    definition = dict(id=version, label=version, family=version.split("_")[0],
        evaluation_key=version, weighting_mode="dynamic", experts=experts,
        gate=dict(estimator_params=architecture.get("error_gate_template", {}),
                  features=architecture.get("stack_input_features", []),
                  temperature=architecture.get("temperature")),
        metrics=metrics, default_scope="cv", scopes=[{"id": "cv", "label": "과거순 교차검증"},
                                                    {"id": "november", "label": "11월 전방 평가"}],
        supports_weight_preview=False,
        weight_note=f"{profiles['forecast_date']} 예보의 주간 평균 비중 · 평가 구간의 평균 비중과 구분",
        combination_equation=architecture.get("output_equation"),
        combination_description="동적 오차·부호 게이트, 앵커 결합 및 설정된 잔차 보정을 적용합니다.",
        source_artifact=dict(version=version, sha256=manifest["sha256"]),
        evaluation_metadata=dict(plants=[{"id": p, "name": names.get(p, p)} for p in plants],
            training_start=snapshot["start"][:10], training_end=training_end,
            training_rows=architecture["experts"][0]["training_rows"], training_plants=profiles["plants"],
            test_start="평가 보고서", test_end="기준", imported=True,
            validation_note="과거순 교차검증과 11월 전방 평가를 구분합니다. MAE는 발전소 선택 시 원천 단위로 표시하며, 기록에 없는 정규화 MAE·RMSE는 계산하지 않습니다."))
    definition["evaluation_metadata"].update(normalization_scheme="equal_plant_mean_actual",
        validation_note="과거순 교차검증과 11월 전방 평가를 구분합니다. MAE·RMSE는 발전소별 원천 단위이고, 전체 정규화 값은 "
        "같은 평가 기간의 발전소별 실제값 절댓값 평균으로 나눈 배수를 동일 비중 평균합니다. 기록에 없는 값은 미정의이며 설비용량 정규화가 아닙니다.")
    if manifest.get("feature_schema",{}).get("past_generation_required"):
        definition["evaluation_metadata"].update(past_generation_required=True,
            minimum_generation_lag_hours=96,historical_availability_verified=False)
        definition["evaluation_metadata"]["validation_note"] += (
            " 이 모델은 JMA/GFS와 최소 96시간 전 발전 이력을 사용한 순차 모의 검증입니다. "
            "과거 실적은 시간 구간 종료 후 24시간 내 입수를 가정했으며 당시 입수 시각은 미인증입니다. "
            "예보 전용 모델과 입력 조건이 다르고, 이미 개발에서 확인한 기간의 재평가입니다.")
    if manifest.get("feature_schema",{}).get("meta_weight_method")=="constrained_lad":
        definition["gate"]["kind"] = "constrained_lad_tables"
        definition["combination_description"] = "발전소·예보 구름 조건별 WAPE 최소화 가중치표를 관측량에 따라 전역 비중과 축소 결합합니다. 비중은 비음수·합 1이며 가산 보정은 없습니다."
        if architecture.get("weight_tables",{}).get("window_days"):
            definition["evaluation_metadata"]["validation_note"] += (
                " 월별 교차검증은 월 시작 96시간 이전의 OOF·실측만으로 비중을 갱신합니다. "
                "배포 파일은 학습 종료 시점에 동결된 표이며 이후 월에도 같은 검증 조건을 유지하려면 표를 재학습해야 합니다.")
        else:
            definition["evaluation_metadata"]["validation_note"] += " 장기 OOF 오차로 학습한 가중치표를 사용하는 고정 메타 모델입니다."
    if manifest.get("feature_schema", {}).get("meta_weight_method") == "conditional_error_lad":
        definition["gate"]["kind"] = "conditional_error_lad_tables"
        definition["gate"]["mode"] = architecture.get("mode")
        definition["gate"]["shrink"] = architecture.get("shrink")
        definition["combination_description"] = (
            "기상·태양·발전 이력에서 직접 예측하는 전문가를 과거 OOF 오차로 결합합니다. "
            "발전소·기상 조건별 비중은 표본이 부족하면 발전소 공통·전체 공통 비중으로 축소됩니다. "
            "비중은 비음수·합 1이며 가산 보정은 없습니다.")
        definition["evaluation_metadata"]["validation_note"] += (
            " 전문가와 결합 설정은 2025년 검증으로 선택했습니다. 2026년 교차검증은 분기 시작 "
            "96시간 이전의 OOF·실측으로 결합 표를 갱신합니다. 최종 파일은 11월용 동결 표이며 "
            "이후 분기에도 같은 검증 조건을 유지하려면 표를 다시 적합해야 합니다.")
    json.dumps(definition, allow_nan=False)
    return definition


def sync_verified_models(session, versions=None):
    from .model_analysis import ModelAnalysisCatalog, ModelAnalysisVariant

    if not inspect(session.connection()).has_table("model_artifact_blobs"):
        return []
    catalog = session.scalar(select(ModelAnalysisCatalog).where(ModelAnalysisCatalog.id == "main").with_for_update())
    if catalog is None:
        return []
    metadata = deepcopy(catalog.definition)
    imports = metadata.setdefault("auto_imports", {})
    counters = dict(catalog.next_variants)
    query = (select(ModelVersion.version, ModelVersion.sha256, ModelArtifactBlob.manifest)
                           .join(ModelArtifactBlob, ModelArtifactBlob.sha256 == ModelVersion.sha256)
                           .where(ModelVersion.version.not_in(list(imports)))
                           .order_by(ModelVersion.version))
    if versions is not None:
        query = query.where(ModelVersion.version.in_(versions))
    rows = session.execute(query).all()
    added = []
    for version, sha256, manifest in rows:
        # This receipt survives deletion, preventing an automatic resurrection.
        if version in imports:
            continue
        if manifest.get("sha256") != sha256 or manifest.get("version") != version:
            continue
        try:
            definition = display_definition(manifest)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue  # Incomplete publications remain eligible for a later verified manifest.
        family = definition["family"]
        identifier = version
        if session.get(ModelAnalysisVariant, identifier) is not None:
            next_index = counters.get(family, 1)
            while session.get(ModelAnalysisVariant, f"{family}_{next_index}") is not None:
                next_index += 1
            identifier = f"{family}_{next_index}"
        counters[family] = max(counters.get(family, 1), int(identifier.rsplit("_", 1)[1]) + 1)
        definition.update(id=identifier, label=identifier)
        session.add(ModelAnalysisVariant(id=identifier, family=family, definition=definition, revision=1))
        imports[version] = {"sha256": sha256, "model_id": identifier}
        session.flush()
        added.append(identifier)
    if added:
        catalog.definition = metadata
        catalog.next_variants = counters
    return added
