import json

import numpy as np
import pandas as pd
import pytest

import scripts.train_solar_v11 as trainer
from scripts.tests.test_solar_spatial_residual import sample


@pytest.mark.parametrize("refine",[False,True])
def test_new_specialists_complete_temporal_folds_and_resume_without_refitting(tmp_path, monkeypatch,refine):
    times = list(pd.date_range("2024-10-01", periods=48, freq="h", tz="UTC"))
    for year in (2025, 2026):
        for month in (1, 4, 7, 10):
            times += list(pd.date_range(f"{year}-{month:02d}-01", periods=24, freq="h", tz="UTC"))
    frame, X, _, signal = sample(len(times))
    frame["target_start"] = np.repeat(pd.DatetimeIndex(times), 2)
    X["solar_azimuth_sin"], X["solar_azimuth_cos"] = signal, np.sqrt(1-signal**2)
    for lead in (1, 2):
        X[f"gfs{lead}_direct_normal_irradiance"] = 500.
        for source in ("jma", "gfs"):
            for layer in ("low", "mid", "high"):
                X[f"{source}{lead}_cloud_cover_{layer}"] = 30.
    X["gfs1_relative_humidity_2m"], X["gfs1_precipitation"] = 50., 0.
    X["history_raw_p99"] = 30.
    for plant in ("a", "b"):
        X[f"plant_{plant}"] = (frame.scope_id == plant).astype("float32")
    root, report, source = tmp_path/"run", tmp_path/"report", tmp_path/"source"
    report.mkdir()
    (source/"snapshot").mkdir(parents=True)
    (source/"snapshot/snapshot.json").write_text('{"sha256":"unit-fixture"}', encoding="utf8")
    monkeypatch.setattr(trainer, "ROOT", root)
    monkeypatch.setattr(trainer, "REPORT", report)
    monkeypatch.setattr(trainer, "SOURCE", source)
    (report/"weather_context_manifest.json").write_text('{"artifact_sha256":"fixture"}',encoding="utf8")
    monkeypatch.setattr(trainer, "SOURCE_REPORT", report)
    monkeypatch.setattr(trainer, "load", lambda: (frame, X, (frame.target_start.dt.year == 2026).to_numpy(), None))
    monkeypatch.setattr(trainer, "evaluation_cohort", lambda f: (np.ones(len(f), dtype=bool), {}))
    originals = trainer.configurations()
    specs = [next(s for s in originals if s["engineering_theme"] == theme) for theme in ("orientation", "cooling", "cloud_layers", "all")]
    specs += [s for s in originals if "quantile" in s]
    specs = [dict(s, iterations=3, leaves=3, min_leaf=3) for s in specs]
    monkeypatch.setattr(trainer, "configurations", lambda: specs)
    monkeypatch.setattr(trainer, "REFINEMENT_AXES", (("learning_rate",(.02,)),) if refine else ())
    trainer.train()
    completion = json.loads((root/"physics/experts_complete.json").read_text(encoding="utf8"))
    assert completion["full_training_rows"] == len(frame)
    for path in (root/"physics").glob("*_202?Q?.json"):
        receipt = json.loads(path.read_text(encoding="utf8"))
        year, quarter = path.stem.rsplit("_", 1)[1].split("Q")
        start = pd.Timestamp(year=int(year), month=int(quarter)*3-2, day=1, tz="Asia/Seoul")
        assert pd.Timestamp(receipt["training_end"]) < start-pd.Timedelta(hours=96)
    receipts = list((root/"physics").glob("full_expert*.json"))
    assert len(receipts) == len(completion["selected"]) > 0
    assert all(json.loads(p.read_text(encoding="utf8"))["fitted_rows"] == len(frame) for p in receipts)
    def forbidden_refit(*args, **kwargs):
        raise AssertionError("Valid completed checkpoints must be reused")
    monkeypatch.setattr(trainer.Ver11PhysicsExpert, "fit", forbidden_refit)
    trainer.train()
