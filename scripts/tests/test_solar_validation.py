import numpy as np
import pandas as pd
import pytest

from scripts.solar_macro_models import MacroExpert
from scripts.solar_validation import macro_wape, quality_inventory, quarter_windows


@pytest.fixture(autouse=True)
def isolated_collector_database():
    yield


def test_each_plant_has_equal_weight_regardless_of_generation():
    result = macro_wape(["large", "small"], [1000, 1], [1100, 1.3])
    assert result["macro_plant_wape_pct"] == pytest.approx(20)


def test_zero_actual_hours_still_contribute_prediction_error():
    result = macro_wape(["a", "a"], [10, 0], [10, 2])
    assert result["macro_plant_wape_pct"] == pytest.approx(20)
    undefined = macro_wape(["a"], [0], [5])
    assert undefined["macro_plant_wape_pct"] is None
    assert undefined["zero_total_absolute_prediction"] == 5
    assert not undefined["passes_macro_6pct"]


def test_source_quality_excludes_23h_concentration_without_using_model_errors():
    frame = pd.DataFrame({"scope_id": ["a"]*4+["b"]*4, "source": "provider", "name": "solar",
        "target_start": pd.to_datetime(["2024-01-01T14:00Z", "2024-01-02T14:00Z", "2024-01-03T14:00Z",
                                       "2024-01-04T14:00Z", "2024-01-01T03:00Z", "2024-01-02T03:00Z",
                                       "2024-01-03T03:00Z", "2024-01-04T03:00Z"]),
        "generation_raw": [100]*8})
    inventory = quality_inventory(frame).set_index("scope_id")
    assert inventory.loc["a", "excluded"]
    assert not inventory.loc["b", "excluded"]
    assert frame.generation_raw.sum() == 800


def test_calendar_cv_covers_every_quarter_and_exact_user_cutoff():
    windows = quarter_windows()
    assert len(windows) == 16
    assert windows[0][0] == pd.Timestamp("2023-01-01", tz="Asia/Seoul")
    assert windows[-1][1] == pd.Timestamp("2026-11-01", tz="Asia/Seoul")
    for year in (2023, 2024, 2025, 2026):
        assert {a.month for a, _ in windows if a.year == year} == {1, 4, 7, 10}


def test_final_expert_fit_uses_all_rows_supplied_and_preserves_raw_targets():
    n = 400
    X = pd.DataFrame({"clear_ghi": np.linspace(0, 1000, n), "solar_elevation": 45.,
                      "hour_sin": np.linspace(-1, 1, n), "plant_a": 1., "year": 2024})
    y = np.linspace(0, 100, n)
    original = y.copy()
    times = pd.date_range("2022-01-01", "2026-10-31", periods=n, tz="UTC")
    model = MacroExpert({"family": "ridge", "topic": "physics"}, {"alpha": 1, "half_life": 365})
    model.fit(X, y, ["a"]*n, times)
    assert model.training_rows == n
    assert model.training_start == times[0]
    assert model.training_end == times[-1]
    assert np.array_equal(y, original)
    assert np.isfinite(model.predict(X, ["a"]*n)).all()


def test_zero_only_plants_do_not_dominate_macro_wape_training_loss():
    n = 400
    X = pd.DataFrame({"clear_ghi": 500., "solar_elevation": 45., "hour_sin": np.zeros(n),
                      "plant_a": [1.]*40+[0.]*360, "plant_b": [0.]*40+[1.]*360})
    y = np.r_[np.full(40, 100.), np.zeros(360)]
    plants = np.array(["a"]*40+["b"]*360)
    model = MacroExpert({"family": "ridge", "topic": "physics"}, {"alpha": .01, "half_life": 10000})
    model.fit(X, y, plants, pd.date_range("2022-01-01", periods=n, freq="h", tz="UTC"))
    pred = model.predict(X, plants)
    assert np.allclose(pred[:40], 100, atol=.1)
    assert np.all(pred[40:] == 0)


def test_non_23h_night_energy_is_flagged_by_physical_time_not_prediction_error():
    frame = pd.DataFrame({"scope_id": "a", "source": "provider", "name": "solar", "location_id": "site",
        "latitude": 35., "longitude": 127., "generation_raw": 100.,
        "target_start": pd.date_range("2024-01-01T02:00:00+09:00", periods=31, freq="D")})
    row = quality_inventory(frame).iloc[0]
    assert row.excluded
    assert row.energy_fraction_at_23 == 0
    assert row.night_energy_fraction == pytest.approx(1)
    assert row.reason == "solar_night_energy_over_10pct_time_contract_unresolved"


def test_checkpoint_ownership_prevents_duplicate_workers(tmp_path):
    from scripts.train_solar_full_history import checkpoint_lock
    path = tmp_path / "expert.lock"
    with checkpoint_lock(path):
        with pytest.raises(BlockingIOError):
            with checkpoint_lock(path, wait=False):
                pass
    with checkpoint_lock(path, wait=False):
        pass


def test_local_expert_preserves_independent_plant_scales():
    from scripts.solar_macro_models import LocalMacroExpert
    n = 80
    X = pd.DataFrame({"clear_ghi": np.tile(np.linspace(0, 1000, n), 2), "solar_elevation": 45.,
                      "year": 2024., "plant_a": [1.]*n+[0.]*n, "plant_b": [0.]*n+[1.]*n})
    plants = np.array(["a"]*n+["b"]*n)
    y = np.r_[np.full(n, 10.), np.full(n, 1000.)]
    params = dict(iterations=20, depth=3, leaves=8, min_leaf=5, learning_rate=.1,
                  l2=1, feature_fraction=1., half_life=365)
    model = LocalMacroExpert({"family": "local_lightgbm", "topic": "revision", "loss": "regression_l1"}, params, 2)
    model.fit(X, y, plants, pd.date_range("2022-01-01", periods=2*n, freq="h", tz="UTC"))
    pred = model.predict(X, plants)
    assert np.allclose(pred[:n], 10, atol=.01)
    assert np.allclose(pred[n:], 1000, atol=.01)
    assert model.training_rows == 2*n
