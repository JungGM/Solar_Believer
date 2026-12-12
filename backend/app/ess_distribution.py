"""Nonnegative forecast-centred scenarios with strictly prior error calibration."""
from datetime import datetime, time, timedelta, timezone

import numpy as np
from sqlalchemy import select

from .auto_forecast import AutoForecastInput, AutoForecastOutput, AutoForecastRun, forecast_display
from .collection import generation_display
from .models import Observation
from .generation_quality import generation_quality

KST = timezone(timedelta(hours=9))
NODES, WEIGHTS = np.polynomial.hermite.hermgauss(5)
NODES = NODES * np.sqrt(2)
WEIGHTS = WEIGHTS / np.sqrt(np.pi)
LABELS = ("매우 낮음", "낮음", "중앙", "높음", "매우 높음")
NORMAL_P90 = 1.2815515655446004


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def centred_distribution(forecasts, relative_sigma, metadata=None):
    """Five-point Gaussian quadrature; negative energy is censored to zero.

    The point forecast is the centre before censoring. At zero forecasts the
    distribution is degenerate. These are approximation weights, not a claim
    that the continuous variable takes only five physical values.
    """
    hours = []
    for h, prediction in enumerate(forecasts):
        sigma = prediction * relative_sigma
        scenarios = ([{"label": label, "generation_kwh": max(0.0, float(prediction + node * sigma)),
                       "probability": float(weight)} for label, node, weight in zip(LABELS, NODES, WEIGHTS)]
                     if sigma > 0 else [{"label": "중앙", "generation_kwh": float(prediction), "probability": 1.0}])
        hours.append({"hour_index": h, "hour": f"{h:02d}:00", "forecast_kwh": float(prediction),
            "sigma_kwh": float(sigma), "p10_kwh": max(0.0, float(prediction - NORMAL_P90 * sigma)),
            "p50_kwh": float(prediction), "p90_kwh": float(prediction + NORMAL_P90 * sigma),
            "expected_kwh": sum(s["generation_kwh"] * s["probability"] for s in scenarios),
            "scenarios": scenarios})
    return {"version": "forecast_centred_normal_5point_v1", "relative_sigma": float(relative_sigma),
        "method": "0하한 정규분포 · 5점 이산근사", "interval_label": "명목 80% 예측구간",
        "temporal_assumption": "시간별 오차 독립 가정 · 시간 상관은 아직 추정하지 않음",
        "calibration": metadata or {"kind": "assumed", "sample_count": 0,
            "label": "기본 상대 표준편차 가정 · 실측 오차로 보정되지 않음"}, "hours": hours}


def prior_relative_errors(session, saved):
    """Only genuinely issued-before-target forecasts can calibrate future runs.

    Backfilled predictions created after their target hour are excluded. Actual
    revisions received after the selected input cutoff cannot enter calibration.
    Same model artifact and provider are required; local plant errors are preferred.
    """
    target = datetime.fromisoformat(saved["target_date"]).date()
    start = datetime.combine(target, time.min, KST)
    asof = min(datetime.fromisoformat(saved["cutoff_at"]), start)
    earliest = target - timedelta(days=90)
    runs = session.execute(select(AutoForecastOutput.scope_id, AutoForecastOutput.predictions,
        AutoForecastRun.target_date, AutoForecastRun.created_at, AutoForecastInput.cutoff_at)
        .join(AutoForecastRun, AutoForecastRun.id == AutoForecastOutput.run_id)
        .join(AutoForecastInput, AutoForecastInput.sha256 == AutoForecastRun.input_sha256)
        .where(AutoForecastRun.status == "completed", AutoForecastRun.model_id == saved["model_id"],
            AutoForecastRun.model_sha256 == saved["model_sha256"], AutoForecastOutput.source == saved["source"],
            AutoForecastRun.target_date >= earliest, AutoForecastRun.target_date < target,
            AutoForecastRun.created_at <= asof, AutoForecastInput.cutoff_at <= asof)
        .order_by(AutoForecastInput.cutoff_at.desc(), AutoForecastRun.created_at.desc(), AutoForecastOutput.id.desc())).all()
    runs = [row for row in runs if generation_quality(saved["source"], row.scope_id)["status"] not in {"anomaly", "hold"}]
    if not runs:
        return [], [], asof
    scopes = {r.scope_id for r in runs}
    actual = {}
    records = session.execute(select(Observation.scope_id, Observation.observed_at, Observation.values)
        .where(Observation.source == saved["source"], Observation.kind == "generation", ~Observation.is_demo,
            Observation.scope_id.in_(scopes), Observation.observed_at >= datetime.combine(earliest, time.min, KST),
            Observation.observed_at < start, Observation.available_at <= asof)
        .order_by(Observation.available_at, Observation.id))
    for scope, stamp, values in records:
        value = generation_display(saved["source"], values)["display_generation"]
        actual[(scope, aware(stamp))] = value if value is not None and value >= 0 else None
    local, pooled, seen = [], [], set()
    for scope, points, day, created, cutoff in runs:
        peak = max((forecast_display(saved["source"], p["prediction_raw"]) for p in points), default=0)
        for point in points:
            stamp = datetime.fromisoformat(point["target_start"])
            if stamp.tzinfo is None or stamp.astimezone(KST).date() != day:
                continue
            key = (scope, stamp)
            if key in seen or aware(created) > stamp or aware(cutoff) > stamp:
                continue
            seen.add(key)
            prediction = forecast_display(saved["source"], point["prediction_raw"])
            value = actual.get(key)
            if value is None or prediction <= max(1e-8, peak * 0.05):
                continue
            error = (value - prediction) / prediction
            if np.isfinite(error):
                pooled.append(error)
                if scope == saved["scope_id"]:
                    local.append(error)
    return local, pooled, asof


def saved_distribution(session, saved, fallback_sigma=0.3):
    local, pooled, asof = prior_relative_errors(session, saved)
    errors, kind = (local, "plant_prior_errors") if len(local) >= 48 else (pooled, "provider_prior_errors")
    if len(errors) >= (48 if kind == "plant_prior_errors" else 96):
        # 68.27% absolute-error radius is a robust centred-normal sigma estimate;
        # it includes systematic bias while leaving the user's point forecast intact.
        sigma = float(np.quantile(np.abs(errors), 0.682689492))
        metadata = {"kind": kind, "sample_count": len(errors), "as_of": asof.isoformat(),
                    "label": ("동일 발전소·모델의 과거 사전 예측 오차로 폭 추정" if kind == "plant_prior_errors"
                              else "동일 모델·원천의 발전소 묶음 과거 사전 예측 오차로 폭 추정"), "empirical_width": True}
    else:
        sigma = fallback_sigma
        metadata = {"kind": "assumed", "sample_count": len(errors), "as_of": asof.isoformat(),
                    "label": "사전 예측 오차 표본 부족 · 기본 상대 표준편차 가정", "empirical_width": False}
    return centred_distribution([r["forecast_kwh"] for r in saved["series"]], sigma, metadata)


def compare_actuals(series, distribution):
    rows, errors, daylight_hits = [], [], []
    for point, band in zip(series, distribution["hours"]):
        actual = point["actual_kwh"]
        error = actual - band["forecast_kwh"] if actual is not None else None
        inside = band["p10_kwh"] <= actual <= band["p90_kwh"] if actual is not None else None
        if error is not None:
            errors.append(error)
            if band["forecast_kwh"] > 0:
                daylight_hits.append(inside)
        rows.append({"hour": point["hour"], "forecast_kwh": band["forecast_kwh"],
            "p10_kwh": band["p10_kwh"], "p90_kwh": band["p90_kwh"], "actual_kwh": actual,
            "error_kwh": error, "inside_interval": inside})
    return {"hours": len(errors), "mae_kwh": float(np.mean(np.abs(errors))) if errors else None,
        "bias_kwh": float(np.mean(errors)) if errors else None,
        "rmse_kwh": float(np.sqrt(np.mean(np.square(errors)))) if errors else None,
        "interval_hours": len(daylight_hits),
        "interval_coverage_pct": 100 * sum(daylight_hits) / len(daylight_hits) if daylight_hits else None,
        "rows": rows}
