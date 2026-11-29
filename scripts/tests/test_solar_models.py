"""Protect forecast-only features, specialist views and final prediction contracts."""
import joblib
import json
import numpy as np
import pandas as pd
import pytest

from scripts.solar_dataset import WEATHER, features
from scripts.solar_experts import DynamicStack, Expert, FinalSolarModel, feature_columns


@pytest.fixture(autouse=True)
def isolated_collector_database():
    """These pure model tests create no stores; the DB inference test uses a fake connection."""
    yield


def weather_frame():
    frame = pd.DataFrame({"scope_id": ["solar:a"] * 48,
                          "location_id": ["loc"] * 48,
                          "target_start": pd.date_range("2025-06-01", periods=48, freq="h", tz="UTC"),
                          "latitude": 35.0, "longitude": 127.0, "generation_raw": 123.0})
    for d in (1, 2):
        for v in WEATHER:
            frame[f"jma{d}_{v}"] = np.nan
        frame[f"jma{d}_temperature_2m"] = 25.0
        frame[f"jma{d}_cloud_cover"] = 40.0
    return frame


def test_features_never_depend_on_labels_and_preserve_missing_radiation():
    frame = weather_frame()
    before = features(frame)
    frame.generation_raw = np.arange(len(frame)) * 1e6
    after = features(frame)
    pd.testing.assert_frame_equal(before, after)
    assert before.jma1_shortwave_radiation.isna().all()
    assert np.isfinite(before.clear_ghi).all()
    assert before.jma1_cloud_clear_proxy.max() > 0


def test_specialists_receive_distinct_topic_views():
    x = features(weather_frame())
    radiation = feature_columns(x, "radiation")
    wind = feature_columns(x, "weather")
    assert "jma1_wind_u" in wind and "jma1_wind_u" not in radiation
    assert "jma1_direct_normal_irradiance" in radiation
    assert "jma1_direct_normal_irradiance" not in wind


class ConstantGate:
    def __init__(self, error):
        self.error = error

    def predict(self, x):
        return np.full(len(x), self.error)


class ConstantExpert:
    def __init__(self, value):
        self.value = value

    def predict(self, x):
        return np.full(len(x), self.value)


def test_final_serialized_predictor_scales_and_reports_convex_weights(tmp_path):
    x = features(weather_frame())
    stack = DynamicStack(["a", "b"], temperature=.1)
    stack.gates = [ConstantGate(.1), ConstantGate(.5)]
    final = FinalSolarModel("Ver1", {"a": ConstantExpert(.5), "b": ConstantExpert(1)},
                            stack, {"solar:a": 100}, list(x), "2026-10-31")
    path = tmp_path / "model.joblib"
    joblib.dump(final, path)
    loaded = joblib.load(path)
    prediction, weights = loaded.predict_features(x, ["solar:a"] * len(x))
    assert np.allclose(weights.sum(axis=1), 1)
    assert (weights[:, 0] > weights[:, 1]).all()
    day = x.solar_elevation > 0
    assert ((prediction[day] >= 50) & (prediction[day] <= 100)).all()
    assert (prediction[x.solar_elevation < -6] == 0).all()
    with pytest.raises(ValueError, match="Untrained plants"):
        loaded.predict_features(x, ["unknown"] * len(x))


def test_db_inference_joins_hour_end_without_requesting_generation_labels(tmp_path, monkeypatch):
    from scripts import predict_solar_jma

    (tmp_path / "snapshot").mkdir()
    (tmp_path / "split.json").write_text(json.dumps({"scales": {"solar:a": 100}}))
    (tmp_path / "snapshot/snapshot.json").write_text(json.dumps({"mapping": [
        {"scope_id": "solar:a", "location_id": "loc", "latitude": 35, "longitude": 127}]}))
    endpoint = pd.Timestamp("2026-11-01T01:00:00+09:00")
    queries = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query, params=None):
            queries.append(query)
            if params:
                self.lead = params[0]
            return self

        def fetchall(self):
            return [("loc", endpoint, endpoint - pd.Timedelta(days=self.lead), *([10.] * len(WEATHER)))]

    monkeypatch.setattr(predict_solar_jma, "connect_postgres", Connection)
    result = predict_solar_jma.forecast_frame(endpoint.normalize(), endpoint.normalize() + pd.Timedelta(days=1), tmp_path)
    assert result.target_start.iloc[0] == endpoint - pd.Timedelta(hours=1)
    assert result.jma1_temperature_2m.iloc[0] == 10
    assert "generation_raw" not in result
    assert not any("observations" in query for query in queries)


def test_extreme_training_response_cannot_dominate_without_modifying_source_labels():
    x = pd.DataFrame({"clear_ghi": np.full(10001, 500.), "solar_elevation": np.full(10001, 45.),
                      "hour_sin": np.linspace(-1, 1, 10001), "plant_solar_a": np.ones(10001)})
    y = np.ones(10001)
    y[-1] = 1e6
    model = Expert("태양주기_Ridge", {"alpha": 1}).fit(x, y)
    assert y[-1] == 1e6
    assert model.response_upper_bound < 2
    assert np.max(model.predict(x)) < 2
