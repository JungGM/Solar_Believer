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


def test_mae_rmse_are_per_plant_and_normalized_before_equal_plant_mean():
    r = macro_wape(["a","a","b","b","zero","zero"],
        [0,2,0,20,0,0],[1,1,0,0,3,4])
    plants = {p["scope_id"]:p for p in r["per_plant"]}
    assert plants["a"]["mae_raw"]==pytest.approx(1)
    assert plants["a"]["rmse_raw"]==pytest.approx(1)
    assert plants["b"]["mae_raw"]==pytest.approx(10)
    assert plants["b"]["rmse_raw"]==pytest.approx(np.sqrt(200))
    assert plants["zero"]["mae_raw"]==pytest.approx(3.5)
    assert plants["zero"]["rmse_raw"]==pytest.approx(np.sqrt(12.5))
    assert plants["zero"]["nrmse_mean_actual_pct"] is None
    assert r["macro_nmae_mean_actual_pct"]==pytest.approx(r["macro_plant_wape_pct"])
    assert r["macro_nrmse_mean_actual_pct"]==pytest.approx((100+100*np.sqrt(2))/2)
    assert "macro_mae_raw" not in r


def test_seasonal_rmse_keeps_large_errors_and_empty_denominators_explicit():
    r = macro_wape(["a"]*4,[2]*4,[2,2,2,6],
        pd.to_datetime(["2026-01-01","2026-01-02","2026-07-01","2026-07-02"],utc=True))
    assert r["per_plant"][0]["mae_raw"]==pytest.approx(1)
    assert r["per_plant"][0]["rmse_raw"]==pytest.approx(2)
    assert r["seasons"]["winter"]["macro_nrmse_mean_actual_pct"]==0
    assert r["seasons"]["summer"]["macro_nrmse_mean_actual_pct"]==pytest.approx(100*np.sqrt(2))


def test_additional_metrics_preserve_published_wape_and_reject_different_predictions():
    from scripts.backfill_solar_error_metrics import enrich
    old = dict(macro_plant_wape_pct=20.,plant_count=1,
        per_plant=[dict(scope_id="a",wape_pct=20.)])
    new = dict(macro_plant_wape_pct=20.+4e-8,plant_count=1,macro_nrmse_mean_actual_pct=30.,
        per_plant=[dict(scope_id="a",wape_pct=20.+4e-8,mae_raw=2.,rmse_raw=3.)])
    result = enrich(old,new)
    assert result["macro_plant_wape_pct"]==20.
    assert result["per_plant"][0]["wape_pct"]==20.
    assert result["per_plant"][0]["rmse_raw"]==3.
    with pytest.raises(ValueError,match="recorded WAPE"):
        enrich(old,{**new,"macro_plant_wape_pct":21.})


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


def test_cv_dispatch_skips_an_expert_already_owned_by_another_worker(tmp_path):
    from types import SimpleNamespace
    from scripts.train_solar_full_history import FullRun, checkpoint_lock
    run = FullRun(SimpleNamespace(output=str(tmp_path)))
    calls = []
    run._cv_expert = lambda *args: calls.append(args) or np.array([42.])
    with checkpoint_lock(tmp_path / "cv/expert2.owner.lock"):
        with pytest.raises(BlockingIOError):
            run.cv_expert(2, {}, {}, wait=False)
    assert not calls
    assert run.cv_expert(2, {}, {}, wait=False)[0] == 42.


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


def test_meta_error_learning_does_not_divide_zero_energy_plant_by_tiny_epsilon():
    from scripts.solar_macro_models import MacroStack
    n = 300
    X = pd.DataFrame({"solar_elevation": 45., "clear_ghi": np.ones(n)*500,
                      "plant_a": [1.]*150+[0.]*150, "plant_b": [0.]*150+[1.]*150})
    y = np.r_[np.ones(150), np.zeros(150)]
    P = np.column_stack([np.r_[np.ones(150), np.full(150, 1e6)],
                         np.r_[np.full(150, 1.2), np.full(150, 2e6)]])
    plants = np.array(["a"]*150+["b"]*150)
    stack = MacroStack(["a", "b"], correction=True, threads=2).fit(P, X, y, plants)
    pred = stack.predict(P, X, plants)
    assert np.isfinite(pred).all()
    assert np.all(pred[150:] == 0)
    assert np.allclose(stack.weights(P, X, plants).sum(axis=1), 1)
    stack.cancellation_strength = 1.
    stack.correction_strength = .5
    weights, correction = stack.contributions(P, X, plants)
    reconstructed = np.maximum((weights*P).sum(axis=1)+correction, 0)
    assert np.allclose(stack.predict(P, X, plants)[:150], reconstructed[:150])
    assert np.allclose(weights.sum(axis=1), 1)
    signals = stack.signals(P, X, plants)
    cached_weights = stack.weights(P, X, plants, signals)
    assert np.allclose(stack.predict(P, X, plants), stack.predict(P, X, plants, signals, cached_weights))


def test_signed_error_cancellation_preserves_convex_weights_and_reduces_bias():
    from scripts.solar_macro_models import cancellation_weights
    base = np.array([[.8, .2], [.8, .2], [.5, .5]])
    signed = np.array([[1., -1.], [1., 1.], [0., 0.]])
    weights = cancellation_weights(base, signed, 1.)
    assert np.all(weights >= 0)
    assert np.allclose(weights.sum(axis=1), 1)
    assert abs(weights[0] @ signed[0]) < abs(base[0] @ signed[0])
    assert np.allclose(weights[1:], base[1:])
    assert np.array_equal(cancellation_weights(base, signed, 0), base)


def test_diversity_uses_plant_equal_errors_and_measures_real_cancellation():
    from scripts.solar_error_diversity import error_diversity
    result = error_diversity(["small", "large", "large", "zero"], [1., 100., 100., 0.],
                            np.array([[1.2, .8], [120., 80.], [120., 80.], [999., 999.]]), ["over", "under"])
    assert result["models"]["over"]["signed_bias_pct"] == pytest.approx(20)
    assert result["models"]["under"]["signed_bias_pct"] == pytest.approx(-20)
    assert result["pairs"][0]["equal_blend_macro_wape_pct"] == pytest.approx(0)
    assert result["pairs"][0]["cancellation_gain_percentage_points"] == pytest.approx(20)
    assert result["zero_energy_plants_excluded"] == 1


def test_saved_final_model_predicts_without_labels_and_preserves_subset_order(tmp_path):
    import joblib
    from scripts.solar_dataset import WEATHER, features
    from scripts.solar_macro_models import FullHistoryModel, MacroStack
    dates = pd.date_range("2024-06-01", periods=240, freq="h", tz="Asia/Seoul")
    frame = pd.DataFrame({"target_start": dates.repeat(2), "scope_id": ["a", "b"]*240,
        "location_id": ["site_a", "site_b"]*240, "latitude": [35., 36.]*240,
        "longitude": [127., 128.]*240})
    for lead in (1, 2):
        for variable in WEATHER:
            value = {"temperature_2m": 25., "relative_humidity_2m": 60., "cloud_cover": 40.}.get(variable, 0.)
            if "radiation" in variable or "irradiance" in variable:
                value = np.nan
            frame[f"jma{lead}_{variable}"] = value
    X = features(frame)
    plants = frame.scope_id.to_numpy()
    y = X.clear_ghi.to_numpy()/1000*np.where(plants == "a", 100., 1000.)
    experts = {topic: MacroExpert({"family": "ridge", "topic": topic}, {"alpha": 1., "half_life": 365})
        .fit(X, y, plants, frame.target_start) for topic in ["physics", "thermal"]}
    P = np.column_stack([e.predict(X, plants) for e in experts.values()])
    stack = MacroStack(list(experts), correction=True, threads=2).fit(P, X, y, plants)
    stack.cancellation_strength, stack.correction_strength = 1., .5
    model = FullHistoryModel("integration_test_only", experts, stack, list(X.columns), [])
    path = tmp_path / "integration_test_only.joblib"
    joblib.dump(model, path)
    restored = joblib.load(path)
    expected, _ = restored.predict(frame)
    indices = np.arange(1, 100, 3)
    subset = frame.iloc[indices].copy()
    subset["generation_raw"] = 1e12  # Never an inference input, even if supplied by a caller.
    result, weights = restored.predict(subset)
    assert result.index.equals(weights.index)
    assert np.allclose(result.prediction_raw, expected.prediction_raw.iloc[indices])
    assert np.allclose(weights.sum(axis=1), 1)
    assert result.scope_id.tolist() == subset.scope_id.tolist()
    subset.loc[subset.index[0], "scope_id"] = "never_fitted"
    with pytest.raises(ValueError, match="not fitted"):
        restored.predict(subset)


def test_final_unit_scales_cover_assets_without_oof_rows_without_changing_fitted_scales():
    from types import SimpleNamespace
    from scripts.solar_macro_models import FullHistoryModel
    stack = SimpleNamespace(scales={"known": 7.}, fallback_scale=3., zero_only_plants=set())
    model = FullHistoryModel("test_only", {}, stack, [], [])
    added = model.complete_meta_scales([999., 10., 30., 0.], ["known", "old", "old", "zero"])
    assert set(added) == {"old", "zero"}
    assert stack.scales == {"known": 7., "old": 20., "zero": 3.}
    assert "zero" in stack.zero_only_plants
    assert model.complete_meta_scales([100.], ["old"]) == []
    assert stack.scales["old"] == 20.


def test_missing_meta_units_use_only_own_past_before_the_embargo():
    from scripts.solar_validation import past_unit_scales
    frame = pd.DataFrame({"scope_id": ["old", "old", "old", "old", "new", "known"],
        "target_start": pd.to_datetime(["2022-01-01T00:00:00+09:00", "2023-01-01T00:00:00+09:00",
            "2024-12-30T01:00:00+09:00", "2025-01-01T00:00:00+09:00",
            "2025-01-01T00:00:00+09:00", "2025-01-01T00:00:00+09:00"], utc=True),
        "generation_raw": [10., 30., 999999., 1e12, 500., 1e12]})
    scales = past_unit_scales(frame, [3, 4, 5], {"known": 7.})
    assert scales[0] == 20.
    assert np.isnan(scales[1])
    assert scales[2] == 7.


def test_meta_anchor_coefficients_and_unit_equivariance_without_calibration_borrowing():
    from scripts.solar_macro_models import MacroStack
    n = 300
    X = pd.DataFrame({"solar_elevation": np.full(n, 45.), "clear_ghi": np.full(n, 500.)})
    P = np.tile([1.2, .8], (n, 1))
    stack = MacroStack(["first", "second"], correction=True, threads=2).fit(P, X, np.ones(n), np.array(["a"]*n))
    stack.anchor_strength, stack.anchor_index, stack.correction_strength = .5, 0, .5
    value = stack.predict(P[:1], X.iloc[:1], np.array(["a"]))
    weights, correction = stack.contributions(P[:1], X.iloc[:1], np.array(["a"]))
    assert np.allclose(value, (weights*P[:1]).sum(axis=1)+correction)
    assert np.allclose(weights.sum(axis=1), 1)
    assert stack.predict(P[:1]*10, X.iloc[:1], np.array(["new"]))[0] == 0
    calibrated = stack.predict(P[:1]*10, X.iloc[:1], np.array(["new"]), unit_scales=np.array([10.]))
    assert np.allclose(calibrated, value*10)
