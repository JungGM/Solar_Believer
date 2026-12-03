import joblib
import numpy as np
import torch

from scripts.solar_neural_models import PortableAdamW, WeatherNeuralExpert
from scripts.tests.test_solar_spatial_residual import sample


def test_portable_optimizer_matches_reference_adamw():
    left = torch.nn.Parameter(torch.tensor([.2, -.3]))
    right = torch.nn.Parameter(left.detach().clone())
    actual = PortableAdamW([left], lr=.001, weight_decay=.01)
    reference = torch.optim.AdamW([right], lr=.001, weight_decay=.01, foreach=False)
    for _ in range(10):
        actual.zero_grad()
        reference.zero_grad(set_to_none=True)
        ((left-torch.tensor([.6, -.8]))**2).sum().backward()
        ((right-torch.tensor([.6, -.8]))**2).sum().backward()
        actual.step()
        reference.step()
    torch.testing.assert_close(left, right, rtol=1e-6, atol=1e-7)


def test_neural_weights_reload_without_directml_and_sequences_are_row_causal(tmp_path):
    frame, X, _, _ = sample(50)
    for key in ["jma1_cloud_cover_low", "jma1_cloud_cover_high", "gfs1_relative_humidity_2m", "gfs1_precipitation"]:
        X[key] = .1
    X["history_raw_p99"] = 25.
    for lag in (96, 120, 168, 240):
        X[f"state_history_lag{lag}_shape"] = .5
    for lag in (1, 3):
        for lead in (1, 2):
            for variable in ("temperature_2m", "cloud_cover", "shortwave_radiation"):
                X[f"gfs{lead}_past{lag}h_{variable}"] = X[f"gfs{lead}_{variable}"]
    expert = WeatherNeuralExpert(dict(name="test", architecture="gru", width=16)).prepare(
        X, frame.generation_raw, frame.scope_id, frame.target_start, np.arange(len(frame)))
    seq, _, _, _ = expert.arrays(X, frame.scope_id)
    np.testing.assert_allclose(seq[0, :4, 14], [-1., -.7, -.5, -.4])
    assert (seq[:, 4:, 13] == 0).all()  # No power measurement for the forecast contexts.
    expert.store_network(expert.network())
    original = expert.predict(X, frame.scope_id)
    idx = np.arange(0, len(frame), 7)
    np.testing.assert_allclose(original[idx], expert.predict(X.iloc[idx], frame.scope_id.iloc[idx]), rtol=1e-5)
    path = tmp_path/"neural.joblib"
    joblib.dump(expert, path)
    restored = joblib.load(path)
    assert restored._cpu_model is None
    np.testing.assert_allclose(original, restored.predict(X, frame.scope_id))
