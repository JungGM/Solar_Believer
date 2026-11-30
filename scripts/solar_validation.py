"""Plant-equal error metrics and source-quality rules for full-history retraining."""
from __future__ import annotations

import numpy as np
import pandas as pd

SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
PASS_WAPE = 6.0


def quality_inventory(frame):
    """Source-time eligibility: concentrated 23h readings or excessive solar-night energy.

    Uses source readings, never a model's errors. Original DB is never modified.
    """
    local = pd.to_datetime(frame.target_start, utc=True).dt.tz_convert("Asia/Seoul")
    source = frame[["scope_id", "source", "name", "generation_raw"]].copy()
    source["at23"] = np.where(local.dt.hour == 23, np.maximum(frame.generation_raw, 0), 0)
    source["positive"] = (frame.generation_raw > 0).astype(int)
    source["night_energy"] = 0.0
    if {"latitude", "longitude", "location_id"}.issubset(frame.columns):
        import pvlib
        midpoint = pd.to_datetime(frame.target_start, utc=True) + pd.Timedelta(minutes=30)
        for _, indices in frame.groupby("location_id", sort=False).groups.items():
            first = frame.loc[indices[0]]
            position = pvlib.solarposition.get_solarposition(pd.DatetimeIndex(midpoint.loc[indices]),
                                                            first.latitude, first.longitude)
            source.loc[indices, "night_energy"] = np.where(position.elevation.to_numpy() < -6,
                                                           frame.generation_raw.loc[indices], 0)
    result = source.groupby(["scope_id", "source", "name"], dropna=False).agg(
        rows=("generation_raw", "size"), total_energy=("generation_raw", "sum"),
        energy_at_23=("at23", "sum"), night_energy=("night_energy", "sum"),
        positive_hours=("positive", "sum")).reset_index()
    result["energy_fraction_at_23"] = result.energy_at_23.div(result.total_energy.where(result.total_energy > 0)).fillna(0)
    result["excluded"] = (result.energy_fraction_at_23 >= .90) & (result.positive_hours >= 3)
    result["reason"] = np.where(result.excluded, "23h_energy_concentration_90pct", "included")
    result["night_energy_fraction"] = result.night_energy.div(result.total_energy.where(result.total_energy > 0)).fillna(0)
    excessive_night = (result.night_energy_fraction > .10) & (result.positive_hours >= 30)
    result.loc[excessive_night & ~result.excluded, "reason"] = "solar_night_energy_over_10pct_time_contract_unresolved"
    result["excluded"] |= excessive_night
    return result


def macro_wape(plant_ids, actual, predicted, timestamps=None):
    """Mean of per-plant WAPEs, NOT ratio of pooled energy or per-hour MAPE."""
    rows = pd.DataFrame({"scope_id": np.asarray(plant_ids), "actual": np.asarray(actual, dtype=float),
                         "predicted": np.asarray(predicted, dtype=float)})
    if not np.isfinite(rows[["actual", "predicted"]].to_numpy()).all():
        raise ValueError("Non-finite actual or prediction")
    rows["abs_error"] = (rows.predicted - rows.actual).abs()
    rows["abs_actual"] = rows.actual.abs()
    rows["signed_error"] = rows.predicted - rows.actual
    rows["squared_error"] = rows.signed_error**2
    if not np.isfinite(rows.squared_error).all():
        raise ValueError("Non-finite squared prediction error")
    grouped = rows.groupby("scope_id").agg(rows=("actual", "size"), denominator=("abs_actual", "sum"),
        absolute_error=("abs_error", "sum"), signed_error=("signed_error", "sum"),
        squared_error=("squared_error", "sum"))
    grouped["wape_pct"] = 100 * grouped.absolute_error / grouped.denominator.where(grouped.denominator > 0)
    grouped["bias_pct"] = 100 * grouped.signed_error / grouped.denominator.where(grouped.denominator > 0)
    grouped["mean_absolute_actual_raw"] = grouped.denominator/grouped.rows
    grouped["mae_raw"] = grouped.absolute_error/grouped.rows
    grouped["rmse_raw"] = np.sqrt(grouped.squared_error/grouped.rows)
    normalizer = grouped.mean_absolute_actual_raw.where(grouped.mean_absolute_actual_raw>0)
    grouped["nmae_mean_actual_pct"] = 100*grouped.mae_raw/normalizer
    grouped["nrmse_mean_actual_pct"] = 100*grouped.rmse_raw/normalizer
    finite = grouped.wape_pct.dropna()
    result = {"macro_plant_wape_pct": float(finite.mean()) if len(finite) else None,
        "plant_count": len(grouped), "defined_wape_plants": len(finite),
        "zero_total_plants": int((grouped.denominator == 0).sum()),
        "zero_total_absolute_prediction": float(grouped.loc[grouped.denominator == 0, "absolute_error"].sum()),
        "median_plant_wape_pct": float(finite.median()) if len(finite) else None,
        "p90_plant_wape_pct": float(finite.quantile(.9)) if len(finite) else None,
        "plants_under_6pct": int((finite < PASS_WAPE).sum()),
        "fraction_defined_plants_under_6pct": float((finite < PASS_WAPE).mean()) if len(finite) else None,
        "per_plant": grouped.reset_index().replace({np.nan: None}).to_dict(orient="records")}
    result["passes_macro_6pct"] = bool(len(finite) and finite.mean() < PASS_WAPE)
    result["macro_nmae_mean_actual_pct"] = float(finite.mean()) if len(finite) else None
    normalized_rmse = grouped.nrmse_mean_actual_pct.dropna()
    result["macro_nrmse_mean_actual_pct"] = float(normalized_rmse.mean()) if len(normalized_rmse) else None
    result["mae_rmse_unit_policy"] = "Per-plant provider raw units; no pooled raw score across unverified units. Normalized scores divide by each plant's mean absolute actual in the same evaluation period, not capacity."
    if timestamps is not None:
        months = pd.to_datetime(pd.Series(timestamps), utc=True).dt.tz_convert("Asia/Seoul").dt.month
        seasons = months.map(SEASONS).to_numpy()
        result["seasons"] = {}
        for name in ["spring", "summer", "autumn", "winter"]:
            mask = seasons == name
            if mask.any():
                s = macro_wape(rows.scope_id[mask], rows.actual[mask], rows.predicted[mask])
                result["seasons"][name] = {k: v for k, v in s.items() if k != "per_plant"}
    return result


def quarter_windows(start="2023-01-01", end="2026-11-01"):
    """Every available quarter; final partial quarter ends at the user's exact cutoff."""
    first, last = pd.Timestamp(start, tz="Asia/Seoul"), pd.Timestamp(end, tz="Asia/Seoul")
    windows = []
    while first < last:
        following = min(first + pd.DateOffset(months=3), last)
        windows.append((first, following))
        first = following
    return windows


def past_unit_scales(frame, indices, fitted_scales):
    """Own-plant unit scales as of each quarter's 48h embargo, never future labels.

    Fitted meta scales remain fixed. Missing scales use only preceding generation
    observations. NaN means no positive calibration history; score its zero
    forecast as a failure instead of borrowing a different plant's raw units.
    """
    indices = np.asarray(indices, dtype=np.int64)
    plants = frame.scope_id.iloc[indices].to_numpy()
    out = np.array([fitted_scales.get(p, np.nan) for p in plants], dtype=float)
    missing = ~np.isfinite(out)
    if not missing.any():
        return out
    times = frame.target_start.iloc[indices]
    for first, last in quarter_windows("2024-01-01"):
        use = ((times >= first) & (times < last)).to_numpy() & missing
        if not use.any():
            continue
        history = frame.loc[frame.target_start < first-pd.Timedelta(hours=48)]
        means = history.groupby("scope_id").generation_raw.mean()
        out[use] = [means.get(p, np.nan) for p in plants[use]]
    out[out <= 0] = np.nan
    return out
