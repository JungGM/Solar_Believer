import numpy as np

from scripts.solar_context_ensemble import ContextErrorTables, condition_keys
from scripts.tests.test_solar_spatial_residual import sample


def test_conditional_weights_learn_opposite_errors_without_future_labels():
    frame, X, _, _ = sample(100)
    y = frame.generation_raw.to_numpy()
    X["state_history_zero_fraction7"] = .1
    P = np.column_stack([y*.7, y*1.3])
    model = ContextErrorTables().fit(P, y, frame.scope_id, X, np.arange(100))
    w = model.weights(frame.scope_id, X, "plant_cloud", 100.)
    assert (w >= 0).all()
    np.testing.assert_allclose(w.sum(axis=1), 1.)
    prediction = (P*w).sum(axis=1)
    assert np.mean(np.abs(prediction-y)) < .01
    idx = np.array([1, 4, 180])
    np.testing.assert_allclose(w[idx], model.weights(frame.scope_id.iloc[idx], X.iloc[idx], "plant_cloud", 100.))
    unknown = model.weights(np.array(["new"]), X.iloc[[0]], "plant_cloud", 100.)
    np.testing.assert_allclose(unknown[0], model.global_weights)


def test_condition_keys_depend_on_forecasts_not_generation():
    frame, X, _, _ = sample(2)
    X["state_history_zero_fraction7"] = np.nan
    keys = condition_keys(frame.scope_id, X, "plant_cloud_history")
    assert all(key.endswith("|2") for key in keys)
    frame["generation_raw"] = 99999
    np.testing.assert_array_equal(keys, condition_keys(frame.scope_id, X, "plant_cloud_history"))


def test_partial_plant_batch_preserves_one_hot_and_weather_missingness():
    import pandas as pd
    from scripts.solar_context_ensemble import align_model_features
    batch = pd.DataFrame(dict(plant_a=[1.], temperature=[np.nan]))
    aligned = align_model_features(batch, ["plant_a", "plant_b", "temperature", "radiation"])
    assert aligned.plant_b.iloc[0] == 0.
    assert np.isnan(aligned.temperature.iloc[0]) and np.isnan(aligned.radiation.iloc[0])
