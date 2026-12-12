"""Read-only coverage audit for the high-error solar resources, in KST."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.solar_dataset import START, END, WEATHER, save_json


ROOT = Path("artifacts/jma_macro_v2")
DEST = Path("docs/reports/jma_macro_v2/high_error_coverage.json")
SCOPES = [
    "kospo:a75a29390ed665d5398d119b", "kospo:3f2d93f3b670b5af9dce6fd6",
    "kospo:2fb7919cf451886015df771c", "kospo:584e53272c5eda4909cd0268",
    "kospo:c4bb81fc034344ead79af4e3", "kospo:871b4136be597b0654d3b578",
    "kospo:7ef5e4bc8eed1fac604b9e37", "komipo:91a9eb0ef03500e07c8e3ab1",
    "komipo:59aaf30eec3d6679cc95df3e", "kospo:723402e1743290264857414b",
    "komipo:7fc927c6818983469a96126f",
]


def spans(frame):
    times = pd.DatetimeIndex(frame.target_start.drop_duplicates()).sort_values().tz_convert("Asia/Seoul")
    if not len(times):
        return dict(rows=0)
    breaks = np.r_[0, np.flatnonzero(np.diff(times.asi8) != pd.Timedelta(hours=1).value)+1, len(times)]
    blocks = [dict(first=str(times[a]), last=str(times[b-1]), hours=int(b-a))
              for a, b in zip(breaks[:-1], breaks[1:])]
    expected = int((times[-1]-times[0])/pd.Timedelta(hours=1))+1
    return dict(rows=len(frame), unique_hours=len(times), first=str(times[0]), last=str(times[-1]),
                observed_days=len(set(times.date)), missing_hours_between_first_last=expected-len(times),
                continuous_block_count=len(blocks), continuous_blocks=blocks,
                monthly_rows=pd.Series(times.strftime("%Y-%m")).value_counts().sort_index().to_dict())


def main():
    manifest = json.loads((ROOT/"snapshot/snapshot.json").read_text(encoding="utf-8"))
    mapping = {r["scope_id"]: r for r in manifest["mapping"] if r["scope_id"] in SCOPES}
    raw = pd.concat([c[c.scope_id.isin(SCOPES)] for c in
                     pd.read_csv(ROOT/"snapshot/generation.csv", chunksize=200000)], ignore_index=True)
    raw.target_start = pd.to_datetime(raw.target_start, utc=True)
    raw = raw[np.isfinite(raw.generation_raw) & (raw.generation_raw >= 0)].copy()
    raw["target_end"] = raw.target_start+pd.Timedelta(hours=1)
    raw["location_id"] = raw.scope_id.map({s:r["location_id"] for s,r in mapping.items()})
    locations = set(raw.location_id)
    result = dict(range_start=START, range_end_exclusive=END, timezone="Asia/Seoul",
                  frozen_snapshot_created_at=manifest["created_at"],
                  time_contract=manifest["time_contract"],
                  note="Coverage audit only; does not change labels, model selection or database.", plants=[])
    for scope in SCOPES:
        sub = raw[raw.scope_id == scope]
        result["plants"].append(dict(**mapping[scope], frozen_generation=spans(sub),
                                    frozen_2026_generation=spans(sub[sub.target_start >= pd.Timestamp("2026-01-01", tz="Asia/Seoul")]),
                                    frozen_weather={}))
    for lead in (1,2):
        chunks = [c[c.location_id.isin(locations)] for c in
                  pd.read_csv(ROOT/f"snapshot/weather_lead{lead}.csv", chunksize=200000)]
        weather = pd.concat(chunks, ignore_index=True)
        weather.target_end = pd.to_datetime(weather.target_end, utc=True)
        weather.reference_at = pd.to_datetime(weather.reference_at, utc=True)
        joined = raw.merge(weather, on=["location_id", "target_end"], how="left", validate="many_to_one", indicator=True)
        for record in result["plants"]:
            sub = joined[joined.scope_id == record["scope_id"]]
            local = weather[(weather.location_id == record["location_id"]) &
                (weather.target_end > sub.target_start.min()) &
                (weather.target_end <= sub.target_start.max()+pd.Timedelta(hours=1))]
            expected = int((sub.target_start.max()-sub.target_start.min())/pd.Timedelta(hours=1))+1
            fields = {v: int(sub[f"jma{lead}_{v}"].notna().sum()) for v in WEATHER}
            matched = sub._merge == "both"
            valid = (sub.target_end-sub.reference_at) == pd.Timedelta(days=lead)
            record["frozen_weather"][str(lead)] = dict(generation_rows=len(sub), matched_rows=int(matched.sum()),
                missing_forecast_rows=int((~matched).sum()), invalid_fixed_lead_rows=int((matched & ~valid).sum()),
                non_null_by_field=fields, calendar_hours_between_first_last_generation=expected,
                forecast_hours_in_calendar_span=int(local.target_end.nunique()))
    save_json(DEST, result)
    print("Frozen audit saved", flush=True)
    # Query current DB separately: repaired observations may differ from the frozen training input.
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='180s'")
        result["current_db_checked_at"] = str(conn.execute("SELECT now()").fetchone()[0])
        coverage = conn.execute("""SELECT location_id, lead_days, count(DISTINCT target_at), min(target_at), max(target_at)
            FROM api_weather.api_weather_hourly WHERE model='jma_gsm' AND mode='historical_fixed_lead'
            AND lead_days IN (1,2) AND target_at > %s AND target_at <= %s AND location_id=ANY(%s)
            GROUP BY location_id,lead_days""", (START,END,list(locations))).fetchall()
        result["current_db_jma_calendar_coverage"] = [dict(location_id=loc, lead_days=lead,
            distinct_forecast_hours=int(count), first=str(first), last=str(last)) for loc,lead,count,first,last in coverage]
        rows = conn.execute("""SELECT scope_id, observed_at, (values->>'generation_raw')::double precision
            FROM api_data.api_observations WHERE kind='generation' AND NOT is_demo
            AND observed_at >= %s AND observed_at < %s AND scope_id=ANY(%s)
            AND values->>'generation_raw' IS NOT NULL""", (START,END,SCOPES)).fetchall()
        current = pd.DataFrame(rows, columns=["scope_id","target_start","generation_raw"])
        current.target_start = pd.to_datetime(current.target_start, utc=True)
        current = current[np.isfinite(current.generation_raw) & (current.generation_raw >= 0)]
        for record in result["plants"]:
            sub = current[current.scope_id == record["scope_id"]]
            record["current_db_generation"] = spans(sub)
            old = raw[raw.scope_id == record["scope_id"]]
            comparison = old[["target_start","generation_raw"]].merge(sub[["target_start","generation_raw"]],
                on="target_start", how="outer", suffixes=("_frozen","_current"), indicator=True, validate="one_to_one")
            record["snapshot_vs_current"] = dict(added_hours=int((comparison._merge == "right_only").sum()),
                removed_hours=int((comparison._merge == "left_only").sum()),
                changed_values=int(((comparison._merge == "both") &
                    (comparison.generation_raw_frozen != comparison.generation_raw_current)).sum()))
        save_json(DEST, result)
    for r in result["plants"]:
        print(json.dumps({k:r[k] for k in ["scope_id","name","frozen_generation","frozen_2026_generation",
            "snapshot_vs_current","frozen_weather"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
