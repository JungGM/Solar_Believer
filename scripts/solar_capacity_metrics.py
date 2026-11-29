"""Capacity-normalized diagnostics with explicit unit/provenance requirements.

These conventions do not certify KPX settlement compliance: the experiment uses
retrospective fixed leads, not two certified submission-time forecasts.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres


def macro_capacity_nmae(plant_ids, actual, predicted, contracts):
    """Plant-equal NMAE; evaluate hours with actual >= 10% of interval capacity.

    contracts[plant] must specify verified=True, capacity_energy_raw (capacity
    times interval, in the raw label's unit), capacity_source and unit_source.
    Never infer capacity from held-out maxima or substitute a fitted percentile.
    Missing contracts make the whole-cohort primary score unavailable; separately
    labelled per-plant diagnostics remain visible.
    """
    data = pd.DataFrame(dict(plant=np.asarray(plant_ids), actual=np.asarray(actual, dtype=float),
                             predicted=np.asarray(predicted, dtype=float)))
    if not np.isfinite(data[["actual", "predicted"]].to_numpy()).all() or (data.actual < 0).any():
        raise ValueError("Finite predictions and finite nonnegative generation are required")
    records = []
    missing = []
    for plant, rows in data.groupby("plant", sort=True):
        c = contracts.get(plant, {})
        capacity = c.get("capacity_energy_raw")
        valid = c.get("verified") is True and c.get("capacity_source") and c.get("unit_source")
        valid = bool(valid and isinstance(capacity, (int, float)) and np.isfinite(capacity) and capacity > 0)
        record = dict(scope_id=plant, rows=len(rows), capacity_verified=valid)
        if not valid:
            missing.append(plant)
            records.append(record)
            continue
        error = np.abs(rows.predicted-rows.actual).to_numpy()/capacity*100
        eligible = rows.actual.to_numpy() >= .1*capacity
        record.update(capacity_energy_raw=capacity, eligible_hours=int(eligible.sum()),
            capacity_nmae_all_hours_pct=float(error.mean()),
            capacity_nmae_10pct_pct=float(error[eligible].mean()) if eligible.any() else None)
        records.append(record)
    scores = [r["capacity_nmae_10pct_pct"] for r in records if r.get("capacity_nmae_10pct_pct") is not None]
    available = bool(not missing and scores)
    score = float(np.mean(scores)) if available else None
    return dict(metric="equal-plant capacity NMAE on actual utilization >=10%",
        macro_capacity_nmae_10pct_pct=score, available=available, target_less_than_pct=6.,
        passes_6pct=(score < 6.) if available else None, missing_verified_contracts=missing,
        plant_count=len(records), scored_plants=len(scores), per_plant=records,
        official_settlement_compliance_certified=False)


def capacity_contract_audit(scopes, contract_path=None):
    """Read registry status; only explicitly verified local contracts permit scoring."""
    scopes = sorted(set(scopes))
    contracts = json.loads(Path(contract_path).read_text(encoding="utf-8")) if (
        contract_path and Path(contract_path).exists()) else {}
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        stamp = str(conn.execute("SELECT now()").fetchone()[0])
        registry = conn.execute("SELECT r.source,r.scope_id,r.name,r.metadata,p.capacity_kw "
            "FROM collector_resource_registry r LEFT JOIN public.plants p ON p.id=r.scope_id AND NOT p.is_demo "
            "WHERE r.scope_id=ANY(%s)", (scopes,)).fetchall()
    records = [dict(source=s, scope_id=p, name=n, capacity_raw=m.get("capacity_raw"),
                    registered_capacity_kw=float(cap) if cap is not None else None,
                    unit_status=m.get("unit_status")) for s,p,n,m,cap in registry]
    return contracts, dict(checked_at=stamp, retained_plants=len(scopes),
        registry_capacity_raw_present=sum(r["capacity_raw"] is not None for r in records),
        registry_capacity_raw_missing=sum(r["capacity_raw"] is None for r in records),
        any_capacity_value_present=sum(r["capacity_raw"] is not None or r["registered_capacity_kw"] is not None for r in records),
        any_capacity_value_missing=sum(r["capacity_raw"] is None and r["registered_capacity_kw"] is None for r in records),
        verified_contract_count=sum(c.get("verified") is True for p,c in contracts.items() if p in scopes),
        note="Raw capacity availability alone does not verify its units or the generation units.", plants=records)
