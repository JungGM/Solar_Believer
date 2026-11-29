from copy import deepcopy
import json

from fastapi.testclient import TestClient
import numpy as np
import pytest
from sqlalchemy import select

from backend.app.db import get_session
from backend.app.main import app
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.seed_model_analysis import seed


@pytest.fixture
def analysis_client(factory, tmp_path, monkeypatch):
    directory = tmp_path / "model_analysis"
    directory.mkdir()
    model = {"id": "Ver1_1", "label": "Ver1_1", "family": "Ver1", "evaluation_key": "original",
             "weighting_mode": "dynamic", "experts": [{"id": "a"}, {"id": "b"}], "metrics": {}}
    second = {**deepcopy(model), "id": "Ver1_2", "label": "Ver1_2"}
    payload = {"default_model": "Ver1_2", "models": [model, second], "plants": []}
    (directory / "catalog.json").write_text(json.dumps(payload), encoding="utf-8")
    np.savez_compressed(directory / "test_predictions.npz", actual=np.array([0., 100., 0., 0.]),
                        scale=np.full(4, 100.), plants=np.array(["A", "A", "B", "B"]),
                        predictions=np.array([[0., 20.], [80., 120.], [10., 0.], [0., 0.]]),
                        columns=np.array(["a", "b"]), daylight=np.array([False, True, True, True]))
    monkeypatch.setenv("SOLAR_ASSET_DATA_DIR", str(tmp_path))
    seed(payload, factory)

    def override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            yield client, payload, factory
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_preview_uses_actual_predictions_without_saving_and_excludes_zero_denominator(analysis_client):
    client, _, _ = analysis_client
    before = client.get("/api/v1/model-analysis/models").json()
    result = client.post("/api/v1/model-analysis/preview", json={"model_id": "Ver1_1", "weights": {"a": 100, "b": 0}, "scope": "all"})
    assert result.status_code == 200
    metrics = result.json()["metrics"]
    assert metrics["normalized_mae"] == pytest.approx(.075)
    assert metrics["per_plant"]["A"]["mae"] == 10
    assert metrics["wape"] == 20
    assert metrics["wape_plants"] == 1
    assert metrics["per_plant"]["B"]["wape"] is None
    equal = client.post("/api/v1/model-analysis/preview", json={"model_id": "Ver1_1", "weights": {"a": 1, "b": 1}, "scope": "day"}).json()
    assert equal["weights"] == {"a": .5, "b": .5}
    assert equal["metrics"]["rows"] == 3
    assert equal["metrics"]["wape"] == 0
    assert client.get("/api/v1/model-analysis/models").json() == before


def test_variants_persist_update_conflicts_delete_and_never_reseed(analysis_client):
    client, payload, factory = analysis_client
    created = client.post("/api/v1/model-analysis/models", json={"base_model_id": "Ver1_2", "weights": {"a": 1, "b": 1}})
    assert created.status_code == 201
    row = created.json()
    assert row["id"] == "Ver1_3" and row["weighting_mode"] == "fixed"
    assert row["experts"][0]["weight"] == {"day": .5, "all": .5}
    with factory() as session:
        assert session.get(ModelAnalysisVariant, "Ver1_3").definition["metrics"]["all"]["wape"] == 10
    updated = client.put("/api/v1/model-analysis/models/Ver1_3", json={"revision": 1, "weights": {"a": 1, "b": 0}})
    assert updated.status_code == 200 and updated.json()["revision"] == 2
    assert client.put("/api/v1/model-analysis/models/Ver1_3", json={"revision": 1, "weights": {"a": 0, "b": 1}}).status_code == 409
    assert client.delete("/api/v1/model-analysis/models/Ver1_3?revision=1").status_code == 409
    assert client.delete("/api/v1/model-analysis/models/Ver1_3?revision=2").status_code == 204
    with factory() as session:
        assert session.get(ModelAnalysisVariant, "Ver1_3") is None
        assert len(session.scalars(select(ModelAnalysisVariant)).all()) == 2
    for identifier in ("Ver1_1", "Ver1_2"):
        assert client.delete(f"/api/v1/model-analysis/models/{identifier}?revision=1").status_code == 204
    assert seed(payload, factory) == {"initialized": False}
    assert client.get("/api/v1/model-analysis/models").json()["models"] == []
    restored = client.post("/api/v1/model-analysis/models", json={"template_id": "Ver1_1"})
    assert restored.status_code == 201 and restored.json()["id"] == "Ver1_4"


@pytest.mark.parametrize("weights", [{"a": 0, "b": 0}, {"a": -1, "b": 2}, {"a": 101, "b": 0}, {"a": 1}, {"a": 1, "c": 1}])
def test_invalid_weights_never_write_a_variant(analysis_client, weights):
    client, _, _ = analysis_client
    assert client.post("/api/v1/model-analysis/models", json={"base_model_id": "Ver1_1", "weights": weights}).status_code == 422
    assert len(client.get("/api/v1/model-analysis/models").json()["models"]) == 2
