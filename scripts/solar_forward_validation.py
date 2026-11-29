"""Evaluate saved October-cutoff models on November records without refitting."""
from pathlib import Path
import hashlib

import joblib
import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.predict_solar_jma import forecast_frame
from scripts.solar_validation import macro_wape
from scripts.solar_dataset import save_json


def evaluate_forward(directory, destination, start="2026-11-03", end_exclusive="2026-11-29"):
    directory, destination = Path(directory), Path(destination)
    first, last = pd.Timestamp(start, tz="Asia/Seoul"), pd.Timestamp(end_exclusive, tz="Asia/Seoul")
    frame = forecast_frame(first.to_pydatetime(), last.to_pydatetime(), directory)
    if frame.empty:
        raise ValueError("No forward JMA forecast input")
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='5min'")
        stamp = conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        rows = conn.execute("""SELECT scope_id,observed_at,
            (values->>'generation_raw')::double precision FROM observations
            WHERE kind='generation' AND NOT is_demo AND scope_id=ANY(%s)
            AND observed_at >= %s AND observed_at < %s AND values->>'generation_raw' IS NOT NULL""",
            (frame.scope_id.unique().tolist(), first.to_pydatetime(), last.to_pydatetime())).fetchall()
    actual = pd.DataFrame(rows, columns=["scope_id", "target_start", "generation_raw"])
    if actual.empty:
        raise ValueError("No forward generation labels")
    actual.target_start = pd.to_datetime(actual.target_start, utc=True)
    invalid = ~np.isfinite(actual.generation_raw) | (actual.generation_raw < 0)
    invalid_rows = int(invalid.sum())
    actual = actual.loc[~invalid].reset_index(drop=True)
    if actual.duplicated(["scope_id", "target_start"]).any():
        raise ValueError("Ambiguous forward generation labels")
    frozen = directory / "forward_validation"
    frozen.mkdir(exist_ok=True)
    frame.to_parquet(frozen / "forecasts.parquet", index=False)
    actual.to_parquet(frozen / "actual.parquet", index=False)
    evidence = dict(start=str(first), end_exclusive=str(last), db_snapshot_at=stamp[0],
        db_transaction_snapshot=stamp[1], training_end="2026-10-31", model_refitted=False,
        used_for_model_selection=False, forecast_input_has_generation_labels="generation_raw" in frame,
        forecast_rows=len(frame), forecast_plants=frame.scope_id.nunique(),
        actual_rows=len(actual), actual_plants=actual.scope_id.nunique(), invalid_actual_rows=invalid_rows,
        models={}, primary_metric="equal arithmetic mean of per-plant WAPE percentages")
    assert not evidence["forecast_input_has_generation_labels"]
    predictions = frame[["scope_id", "target_start"]].copy()
    for version in ("Ver2_1", "Ver2_2"):
        model = joblib.load(directory / f"{version}.joblib")
        assert pd.Timestamp(model.training_end, tz="Asia/Seoul")+pd.Timedelta(days=1) <= first-pd.Timedelta(days=2)
        values, _ = model.predict(frame)
        assert np.isfinite(values.prediction_raw).all()
        predictions[version] = values.prediction_raw.to_numpy()
        del model
    matched = actual.merge(predictions, on=["scope_id", "target_start"], validate="one_to_one")
    if matched.empty:
        raise ValueError("No matched forecast/generation rows in forward evaluation")
    evidence.update(matched_rows=len(matched), matched_plants=matched.scope_id.nunique(),
                    actual_rows_without_forecast=len(actual)-len(matched))
    for version in ("Ver2_1", "Ver2_2"):
        evidence["models"][version] = macro_wape(matched.scope_id, matched.generation_raw,
                                                 matched[version], matched.target_start)
    matched.to_parquet(frozen / "matched_predictions.parquet", index=False)
    evidence["source_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in frozen.glob("*.parquet")}
    save_json(destination / "forward_evaluation_202611.json", evidence)
    return evidence
