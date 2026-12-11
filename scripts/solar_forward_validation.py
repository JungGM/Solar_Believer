"""Evaluate saved October-cutoff models on November records without refitting."""
from pathlib import Path
import hashlib
import json

import joblib
import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.predict_solar_jma import forecast_frame
from scripts.solar_validation import macro_wape
from scripts.solar_dataset import save_json
from scripts.solar_evaluation_cohort import eligible_plants, POLICY


def evaluate_forward(directory, destination, start="2026-11-03", end_exclusive="2026-11-29",
                     versions=("Ver2_1", "Ver2_2"), forecast_builder=forecast_frame,
                     frozen_labels=None, frozen_forecast_base=None):
    directory, destination = Path(directory), Path(destination)
    first, last = pd.Timestamp(start, tz="Asia/Seoul"), pd.Timestamp(end_exclusive, tz="Asia/Seoul")
    if frozen_forecast_base is not None:
        from scripts.solar_multinwp_data import augment_gfs_forecast
        frame = augment_gfs_forecast(pd.read_parquet(frozen_forecast_base), first.to_pydatetime(), last.to_pydatetime())
    else:
        frame = forecast_builder(first.to_pydatetime(), last.to_pydatetime(), directory)
    if frame.empty:
        raise ValueError("No forward JMA forecast input")
    if frozen_labels is not None:
        actual = pd.read_parquet(frozen_labels)
        baseline = json.loads((Path(frozen_labels).parent.parent / "evaluation.json").read_text(encoding="utf-8"))["forward_evaluation"]
        stamp = baseline["db_snapshot_at"], baseline["db_transaction_snapshot"]
    else:
        actual, stamp = read_labels(frame, first, last)
    return score_forward(directory, destination, frame, actual, stamp, first, last, versions, frozen_labels)


def read_labels(frame, first, last):
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='5min'")
        stamp = conn.execute("SELECT now(),txid_current_snapshot()::text").fetchone()
        rows = conn.execute("""SELECT scope_id,observed_at,
            (values->>'generation_raw')::double precision FROM api_observations
            WHERE kind='generation' AND NOT is_demo AND scope_id=ANY(%s)
            AND observed_at >= %s AND observed_at < %s AND values->>'generation_raw' IS NOT NULL""",
            (frame.scope_id.unique().tolist(), first.to_pydatetime(), last.to_pydatetime())).fetchall()
    return pd.DataFrame(rows, columns=["scope_id", "target_start", "generation_raw"]), stamp


def forward_history_context(directory, frame, actual, first):
    """Freeze the gap after training as input history, never as extra score rows."""
    directory = Path(directory)
    cutoff = pd.Timestamp(json.loads((directory/"snapshot/snapshot.json").read_text(encoding="utf-8"))["end_exclusive"])
    frozen = directory/"forward_validation"
    frozen.mkdir(parents=True,exist_ok=True)
    path,receipt = frozen/"history_warmup.parquet",frozen/"history_warmup.json"
    if path.exists():
        provenance = json.loads(receipt.read_text(encoding="utf-8"))
        if hashlib.sha256(path.read_bytes()).hexdigest()!=provenance["sha256"]:
            raise ValueError("Frozen generation history changed")
        if provenance["start"]!=str(cutoff) or provenance["end_exclusive"]!=str(first):
            raise ValueError("Frozen generation history window changed")
        warmup = pd.read_parquet(path)
    else:
        if cutoff<first:
            warmup,stamp = read_labels(frame,cutoff,first)
        else:
            warmup,stamp = actual.iloc[:0].copy(),(None,None)
        warmup.target_start = pd.to_datetime(warmup.target_start,utc=True)
        valid = np.isfinite(warmup.generation_raw)&(warmup.generation_raw>=0)
        invalid = int((~valid).sum())
        warmup = warmup.loc[valid].reset_index(drop=True)
        if warmup.duplicated(["scope_id","target_start"]).any():
            raise ValueError("Ambiguous warmup generation history")
        if not ((warmup.target_start>=cutoff)&(warmup.target_start<first)).all():
            raise ValueError("Generation history escaped the warmup window")
        warmup.to_parquet(path,index=False)
        provenance = dict(start=str(cutoff),end_exclusive=str(first),rows=len(warmup),
            plants=warmup.scope_id.nunique(),invalid_rows=invalid,
            db_snapshot_at=stamp[0],db_transaction_snapshot=stamp[1],
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            usage="past-generation features only; no added evaluation rows or parameter refitting",
            historical_availability_verified=False,release_assumption_hours_after_interval_end=24)
        save_json(receipt,provenance)
    context = pd.concat([warmup,actual],ignore_index=True)
    if context.duplicated(["scope_id","target_start"]).any():
        raise ValueError("Warmup overlaps frozen evaluation observations")
    return context,provenance


def score_forward(directory, destination, frame, actual, stamp, first, last, versions, frozen_labels):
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
        labels_reused_from_jma=bool(frozen_labels),
        used_for_model_selection=False, forecast_input_has_generation_labels="generation_raw" in frame,
        forecast_rows=len(frame), forecast_plants=frame.scope_id.nunique(),
        actual_rows=len(actual), actual_plants=actual.scope_id.nunique(), invalid_actual_rows=invalid_rows,
        models={}, primary_metric="equal arithmetic mean of per-plant WAPE percentages")
    assert not evidence["forecast_input_has_generation_labels"]
    predictions = frame[["scope_id", "target_start"]].copy()
    history_context = None
    for version in versions:
        model = joblib.load(directory / f"{version}.joblib")
        assert pd.Timestamp(model.training_end, tz="Asia/Seoul")+pd.Timedelta(days=1) <= first-pd.Timedelta(days=2)
        if getattr(model,"uses_generation_history",False):
            from scripts.solar_history_models import predict_with_frozen_training_history
            if history_context is None:
                history_context,provenance = forward_history_context(directory,frame,actual,first)
                evidence["generation_history_warmup"] = provenance
            values,_ = predict_with_frozen_training_history(model,frame,directory,extra_history=history_context)
            evidence.update(past_generation_used=True,minimum_generation_lag_hours=96,
                past_generation_release_assumed_hours_after_interval_end=24,
                availability_verified_for_historical_archives=False,sequential_fixed_lead_validation=True)
        else:
            values, _ = model.predict(frame)
        assert np.isfinite(values.prediction_raw).all()
        predictions[version] = values.prediction_raw.to_numpy()
        del model
    matched = actual.merge(predictions, on=["scope_id", "target_start"], validate="one_to_one")
    if matched.empty:
        raise ValueError("No matched forecast/generation rows in forward evaluation")
    evidence.update(matched_rows=len(matched), matched_plants=matched.scope_id.nunique(),
                    actual_rows_without_forecast=len(actual)-len(matched))
    history = pd.read_parquet(directory / "snapshot/dataset.parquet", columns=["scope_id","target_start"])
    eligible, observed_days = eligible_plants(history, first)
    matched["evaluation_eligible"] = matched.scope_id.isin(eligible)
    scored = matched[matched.evaluation_eligible]
    evidence.update(evaluation_cohort_policy=POLICY, scored_rows=len(scored), scored_plants=scored.scope_id.nunique(),
        excluded_short_history_plants=[dict(scope_id=p,observed_training_days=int(observed_days.get(p,0)))
            for p in sorted(set(matched.scope_id)-eligible)])
    for version in versions:
        evidence["models"][version] = macro_wape(scored.scope_id, scored.generation_raw,
                                                 scored[version], scored.target_start)
    matched.to_parquet(frozen / "matched_predictions.parquet", index=False)
    evidence["source_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in frozen.glob("*.parquet")}
    save_json(destination / "forward_evaluation_202611.json", evidence)
    return evidence
