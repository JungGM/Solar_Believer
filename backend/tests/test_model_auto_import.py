from copy import deepcopy
import hashlib

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app.db import get_session
from backend.app.main import app
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.model_artifacts import ModelArtifactBlob, publish_models
from backend.app.models import ModelVersion, utcnow
from backend.app.seed_model_analysis import seed


def manifest(version="Ver2_1", count=3):
    names = [f"expert-{n}" for n in range(count)]
    metric = {"macro_plant_wape_pct": 25., "defined_wape_plants": 1,
              "per_plant": [{"scope_id": "plant", "rows": 100, "absolute_error": 250.,
                             "signed_error": -50., "wape_pct": 25.}]}
    return {"version": version, "sha256": hashlib.sha256(version.encode()).hexdigest(),
            "verification": {"final_artifact_inference_verified": True},
            "architecture": {"experts": [{"name": name, "spec": {"family": "lightgbm", "topic": "cloud"},
                                          "params": {}, "input_features": ["jma1_cloud_cover"], "training_rows": 500}
                                         for name in names]},
            "final_weight_profile": {"forecast_date": "2026-11-03", "plants": 1,
                                     "daylight_mean_weights": {name: 1 / count for name in names}},
            "metrics": {"cv": metric, "november": deepcopy(metric)},
            "input_snapshot_manifest": {"start": "2022-01-01", "end_exclusive": "2026-11-01",
                                        "mapping": [{"scope_id": "plant", "name": "발전소"}]}}


def publish(session, data):
    version = data["version"]
    publish_models(session, [{"version": version, "sha256": data["sha256"], "content": version.encode(),
                             "manifest": data, "artifact_path": f"{version}.joblib", "feature_schema": {}, "metrics": {}}],
                   {"status": "completed", "cutoff_at": utcnow(), "data_snapshot": "test", "metrics": {}, "note": "test"})


def test_recorded_mae_rmse_are_projected_with_mean_actual_normalization():
    from backend.app.model_auto_import import display_definition
    data = manifest()
    metric = data["metrics"]["cv"]
    metric.update(macro_nmae_mean_actual_pct=25.,macro_nrmse_mean_actual_pct=30.)
    metric["per_plant"][0].update(mae_raw=2.5,rmse_raw=3.,nmae_mean_actual_pct=25.,nrmse_mean_actual_pct=30.)
    definition = display_definition(data)
    cv = definition["metrics"]["cv"]
    assert cv["normalized_mae"]==.25 and cv["normalized_rmse"]==.3
    assert cv["per_plant"]["plant"]["rmse"]==3.
    assert definition["evaluation_metadata"]["normalization_scheme"]=="equal_plant_mean_actual"


def test_history_model_catalog_discloses_input_and_availability_contract():
    from backend.app.model_auto_import import display_definition
    data = manifest("Ver5_1")
    data["feature_schema"] = dict(past_generation_required=True,minimum_generation_lag_hours=96)
    metadata = display_definition(data)["evaluation_metadata"]
    assert metadata["past_generation_required"]
    assert metadata["minimum_generation_lag_hours"]==96
    assert metadata["historical_availability_verified"] is False
    assert "96시간" in metadata["validation_note"] and "미인증" in metadata["validation_note"]


@pytest.mark.parametrize("days",[None,90])
def test_lad_catalog_does_not_claim_error_prediction_gates(days):
    from backend.app.model_auto_import import display_definition
    data = manifest("Ver6_2" if days else "Ver6_1")
    data["feature_schema"] = dict(past_generation_required=True,meta_weight_method="constrained_lad")
    data["architecture"]["weight_tables"] = dict(window_days=days)
    definition = display_definition(data)
    assert definition["gate"]["kind"]=="constrained_lad_tables"
    assert "가중치표" in definition["combination_description"]
    assert "오차·부호 게이트" not in definition["combination_description"]
    assert ("월 시작 96시간" in definition["evaluation_metadata"]["validation_note"])==bool(days)


def test_publisher_can_import_only_its_requested_versions(factory):
    from backend.app.model_auto_import import sync_verified_models
    seed({"default_model":"Ver1_1","models":[{"id":"Ver1_1","family":"Ver1","user_edit":True}]},factory)
    with factory.begin() as session:
        publish(session,manifest("Ver2_1"))
        publish(session,manifest("Ver3_1"))
        assert sync_verified_models(session,versions=["Ver3_1"])==["Ver3_1"]
        assert session.get(ModelAnalysisVariant,"Ver2_1") is None
        assert session.get(ModelAnalysisVariant,"Ver1_1").definition["user_edit"]


def test_direct_conditional_model_catalog_describes_actual_weight_method():
    from backend.app.model_auto_import import display_definition
    data = manifest("Ver8_1")
    data["feature_schema"] = dict(past_generation_required=True, meta_weight_method="conditional_error_lad")
    data["architecture"].update(mode="plant_cloud_sun", shrink=500.)
    definition = display_definition(data)
    assert definition["gate"]["kind"] == "conditional_error_lad_tables"
    assert definition["gate"]["mode"] == "plant_cloud_sun"
    assert "직접 예측" in definition["combination_description"]
    assert "오차·부호 게이트" not in definition["combination_description"]
    assert "분기 시작" in definition["evaluation_metadata"]["validation_note"]


@pytest.fixture
def client_and_factory(factory):
    seed({"default_model": "Ver1_1", "models": [{"id": "Ver1_1", "family": "Ver1", "user_edit": True}]}, factory)

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_new_verified_models_appear_and_edits_and_deletions_survive_refresh(client_and_factory):
    client, factory = client_and_factory
    with factory.begin() as session:
        publish(session, manifest())
    response = client.get("/api/v1/model-analysis/models")
    assert response.status_code == 200
    data = response.json()
    added = next(m for m in data["models"] if m["id"] == "Ver2_1")
    assert len(added["experts"]) == 3
    assert added["metrics"]["cv"]["wape"] == 25
    assert added["metrics"]["cv"]["per_plant"]["plant"]["mae"] == 2.5
    assert added["metrics"]["cv"]["normalized_mae"] is None
    assert added["weight_note"].startswith("2026-11-03")
    assert client.get("/api/v1/model-analysis/models").json() == data
    updated = client.put("/api/v1/model-analysis/models/Ver2_1", json={"revision": 1, "weights": {f"expert-{n}": n for n in range(3)}})
    assert updated.status_code == 200 and updated.json()["revision"] == 2
    assert updated.json()["metrics"]["cv"]["wape"] is None
    refreshed = client.get("/api/v1/model-analysis/models").json()
    assert next(m for m in refreshed["models"] if m["id"] == "Ver2_1")["revision"] == 2
    assert client.delete("/api/v1/model-analysis/models/Ver2_1?revision=2").status_code == 204
    assert [m["id"] for m in client.get("/api/v1/model-analysis/models").json()["models"]] == ["Ver1_1"]
    with factory.begin() as session:
        assert session.get(ModelAnalysisVariant, "Ver1_1").definition["user_edit"]
        assert not session.scalar(select(ModelVersion)).active
        publish(session, manifest("Ver3_1", count=11))
    assert len(client.get("/api/v1/model-analysis/models").json()["models"][-1]["experts"]) == 11


def test_unverified_artifact_is_not_imported(client_and_factory):
    client, factory = client_and_factory
    data = manifest()
    data["verification"]["final_artifact_inference_verified"] = False
    with factory.begin() as session:
        publish(session, data)
    assert len(client.get("/api/v1/model-analysis/models").json()["models"]) == 1
    with factory.begin() as session:
        row = session.get(ModelArtifactBlob, data["sha256"])
        row.manifest = manifest()
    assert len(client.get("/api/v1/model-analysis/models").json()["models"]) == 2


def test_user_identifier_collision_allocates_new_variant(client_and_factory):
    client, factory = client_and_factory
    with factory.begin() as session:
        session.add(ModelAnalysisVariant(id="Ver2_1", family="Ver2", definition={"user_edit": True}, revision=7))
        publish(session, manifest())
    models = client.get("/api/v1/model-analysis/models").json()["models"]
    assert next(m for m in models if m["id"] == "Ver2_1")["revision"] == 7
    assert next(m for m in models if m["id"] == "Ver2_2")["source_artifact"]["version"] == "Ver2_1"
