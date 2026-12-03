from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app.db import get_session
from backend.app.main import app
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.models import Observation
from backend.app.prediction_lab import ForecastExperiment, ForecastExperimentModel, KST, comparison


@pytest.fixture
def lab_client(factory, monkeypatch):
    from backend.app import prediction_lab

    with factory.begin() as session:
        for model in ("Ver2_1", "Ver3_1"):
            session.add(ModelAnalysisVariant(id=model, family=model.split("_")[0],
                definition={"id": model, "weights": {"a": 1.0}}, revision=3))
    choices = [{"id": m, "scope_ids": ["plant"]} for m in ("Ver2_1", "Ver3_1")]
    monkeypatch.setattr(prediction_lab, "available_configuration", lambda _: (choices, [{"id": "plant", "name": "발전소"}]))

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_common_hour_comparison_keeps_zeros_and_excludes_missing_values():
    common, metrics = comparison({"a": {"00": 10., "01": 90., "02": 30.}, "b": {"00": 0., "01": 100.}},
                                 {"00": 0., "01": 100., "02": 50., "03": None})
    assert common == ["00", "01"]
    assert metrics["a"]["mae"] == 10 and metrics["a"]["wape"] == 20
    assert metrics["b"]["wape"] == 0
    assert comparison({"a": {"00": 5.}}, {"00": 0.})[1]["a"]["wape"] is None
    assert comparison({"a": {"00": 5.}}, {})[1]["a"]["mae"] is None


def test_registered_legacy_artifact_remains_available(factory, monkeypatch):
    from backend.app.model_analysis import ModelAnalysisCatalog
    from backend.app.model_artifacts import ModelArtifactBlob
    from backend.app.models import ModelVersion
    from backend.app.prediction_lab import available_configuration
    from backend.app import model_auto_import

    monkeypatch.setattr(model_auto_import, "sync_verified_models", lambda _: None)
    with factory.begin() as session:
        session.add(ModelAnalysisCatalog(id="main", definition={"plants": [{"id": "legacy-plant", "name": "기존 발전소"}]}, next_variants={}))
        session.add(ModelAnalysisVariant(id="Ver1_1", family="Ver1", revision=1,
            definition={"source_artifact": {"version": "Ver1_1", "sha256": "a" * 64}}))
        session.add(ModelVersion(version="Ver1_1", artifact_path="legacy.joblib", sha256="a" * 64, feature_schema={}))
        session.add(ModelArtifactBlob(sha256="a" * 64, content=b"x", size_bytes=1,
            artifact_format="joblib", manifest={"legacy_version": "Ver1", "artifact": {}}))
    with factory() as session:
        models, plants = available_configuration(session)
        assert models[0]["scope_ids"] == ["legacy-plant"]
        assert plants[0]["name"] == "기존 발전소"


def test_queue_pins_model_configuration_and_retains_it_after_model_deletion(lab_client):
    client, factory = lab_client
    target = (datetime.now(KST) + timedelta(days=1)).date().isoformat()
    response = client.post("/api/v1/prediction-lab/experiments", json={"scope_id": "plant", "target_date": target,
        "model_ids": ["Ver2_1", "Ver3_1"], "input_mode": "live"})
    assert response.status_code == 202
    identifier = response.json()["id"]
    with factory.begin() as session:
        model = session.get(ModelAnalysisVariant, "Ver2_1")
        session.delete(model)
        rows = session.scalars(select(ForecastExperimentModel).where(ForecastExperimentModel.experiment_id == identifier)).all()
        assert rows[0].definition["revision"] == 3
        assert rows[0].definition["weights"] == {"a": 1.0}
    detail = client.get(f"/api/v1/prediction-lab/experiments/{identifier}").json()
    assert detail["status"] == "queued"
    assert detail["models"][0]["revision"] == 3
    assert detail["actual_hours"] == 0 and detail["paired_hours"] == 0


def test_saved_predictions_compare_on_common_hours_and_reject_future_actuals(lab_client):
    client, factory = lab_client
    target = (datetime.now(KST) - timedelta(days=2)).date()
    response = client.post("/api/v1/prediction-lab/experiments", json={"scope_id": "plant", "target_date": str(target),
        "model_ids": ["Ver2_1", "Ver3_1"], "input_mode": "archive"})
    identifier = response.json()["id"]
    with factory.begin() as session:
        run = session.get(ForecastExperiment, identifier)
        run.status = "completed"
        run.input_sha256 = "f" * 64
        run.input_snapshot = {"generation_labels_used": False, "rows": [{"jma1_temperature_2m": 20.}]}
        for index, model in enumerate(session.scalars(select(ForecastExperimentModel).where(ForecastExperimentModel.experiment_id == identifier))):
            model.status = "completed"
            model.predictions = [{"hour": "00:00", "prediction_raw": float(index * 10)}, {"hour": "01:00", "prediction_raw": 80.}]
        for hour, value in [(0, 0.), (1, 100.), (2, 1000.)]:
            at = datetime.combine(target, datetime.min.time(), KST) + timedelta(hours=hour)
            session.add(Observation(source="provider", record_key=str(hour), kind="generation", scope_id="plant",
                observed_at=at.astimezone(timezone.utc), available_at=datetime.now(timezone.utc) + timedelta(days=1) if hour == 2 else at.astimezone(timezone.utc),
                values={"generation_raw": value}, is_demo=False))
    result = client.get(f"/api/v1/prediction-lab/experiments/{identifier}").json()
    assert result["paired_hours"] == 2 and result["actual_hours"] == 2
    assert result["models"][0]["metrics"]["wape"] == 20
    assert result["models"][1]["metrics"]["wape"] == 30
    assert result["series"][2]["actual"] is None
    assert result["input_snapshot"]["generation_labels_used"] is False


def test_invalid_experiments_do_not_enter_queue(lab_client):
    client, factory = lab_client
    base = {"scope_id": "plant", "target_date": str((datetime.now(KST) + timedelta(days=1)).date()),
            "model_ids": ["Ver2_1"], "input_mode": "live"}
    for change in ({"model_ids": ["missing"]}, {"model_ids": ["Ver2_1", "Ver2_1"]},
                   {"scope_id": "unknown"}, {"input_mode": "archive"}):
        assert client.post("/api/v1/prediction-lab/experiments", json={**base, **change}).status_code == 422
    with factory() as session:
        assert session.scalars(select(ForecastExperiment)).all() == []
