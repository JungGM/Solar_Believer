"""Output final-model generation and expert weights from DB JMA fixed-lead forecasts.

This is retrospective fixed-lead inference, not a shared-issuance day-ahead service.
No generation labels are queried or required for inference.
"""
import argparse
from pathlib import Path
import json

import joblib
import pandas as pd

from scripts.postgres_store import connect_postgres
from scripts.solar_dataset import WEATHER, features, save_json


def forecast_frame(start, end_exclusive, model_directory):
    model_directory = Path(model_directory)
    split = json.loads((model_directory / "split.json").read_text(encoding="utf-8"))
    manifest = json.loads((model_directory / "snapshot/snapshot.json").read_text(encoding="utf-8"))
    mapping = pd.DataFrame(manifest["mapping"])
    mapping = mapping[mapping.scope_id.isin(split["scales"])].drop_duplicates("scope_id")
    frames = []
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for lead in (1, 2):
            columns = ",".join(f"(variables->>'{v}')::real AS jma{lead}_{v}" for v in WEATHER)
            query = """SELECT DISTINCT ON (location_id,target_at) location_id,target_at AS target_end,
                reference_at,""" + columns + """ FROM api_weather_hourly
                WHERE model='jma_gsm' AND mode='historical_fixed_lead' AND lead_days=%s
                AND target_at>%s AND target_at<=%s AND location_id=ANY(%s)
                ORDER BY location_id,target_at,received_at,request_id"""
            rows = conn.execute(query, (lead, start, end_exclusive, mapping.location_id.unique().tolist())).fetchall()
            frame = pd.DataFrame(rows, columns=["location_id", "target_end", "reference_at"] +
                                 [f"jma{lead}_{v}" for v in WEATHER])
            if frame.empty:
                raise ValueError(f"No JMA lead {lead} forecasts for requested period")
            frame.target_end = pd.to_datetime(frame.target_end, utc=True)
            references = pd.to_datetime(frame.reference_at, utc=True)
            if not ((frame.target_end - references) == pd.Timedelta(days=lead)).all():
                raise ValueError("Invalid fixed-lead reference timestamp")
            frames.append(frame.drop(columns="reference_at"))
    weather = frames[0].merge(frames[1], on=["location_id", "target_end"], how="left", validate="one_to_one")
    result = mapping.merge(weather, on="location_id", validate="many_to_many")
    result["target_start"] = result.target_end - pd.Timedelta(hours=1)
    result = result.loc[~result[["jma1_temperature_2m", "jma1_cloud_cover"]].isna().all(axis=1)]
    return result.sort_values(["target_start", "scope_id"]).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default="artifacts/jma_20261031")
    parser.add_argument("--date", required=True, help="KST generation interval date, e.g. 2026-11-03")
    parser.add_argument("--version", choices=["Ver1", "Ver2", "Ver2_1", "Ver2_2", "Ver3_1", "Ver3_2", "Ver4_1", "Ver4_2", "Ver5_1", "Ver5_2", "Ver6_1", "Ver6_2", "Ver6_3"])
    args = parser.parse_args()
    directory = Path(args.models)
    version = args.version
    if version is None:
        if (directory / "evaluation.json").exists():
            version = json.loads((directory / "evaluation.json").read_text(encoding="utf-8")).get("selected_from_2025_cv")
        if version is None:
            version = json.loads((directory / "stack_selection.json").read_text(encoding="utf-8"))["selected_before_test"]
    start = pd.Timestamp(args.date, tz="Asia/Seoul")
    end = start + pd.Timedelta(days=1)
    builder = forecast_frame
    if version.startswith(("Ver3_","Ver4_","Ver5_","Ver6_")):
        from scripts.solar_multinwp_data import forecast_frame as multi_forecast_frame
        builder = multi_forecast_frame
    frame = builder(start.to_pydatetime(), end.to_pydatetime(), directory)
    if frame.empty:
        raise ValueError("No usable DB forecast rows")
    model = joblib.load(directory / f"{version}.joblib")
    predictions, weights = model.predict(frame)
    predictions["target_start_kst"] = predictions.target_start.dt.tz_convert("Asia/Seoul")
    predictions = pd.concat([predictions, weights.add_prefix("weight_")], axis=1)
    output = directory / "predictions" / f"{args.date}_{version}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    predictions.to_csv(output, index=False, encoding="utf-8-sig")
    daylight = features(frame).solar_elevation.to_numpy() > 0
    metadata = dict(file=str(output.resolve()), rows=len(predictions), plants=predictions.scope_id.nunique(),
                    model_version=version, training_end=model.training_end, target_date_kst=args.date,
                    output_unit="provider raw per plant; not certified kWh", generation_labels_used=False,
                    mean_weights=weights.mean().to_dict(),
                    mean_daylight_weights=weights.loc[daylight].mean().to_dict(),
                    earliest_48h_reference_after_training=bool(
                        start + pd.Timedelta(hours=1) - pd.Timedelta(days=2) >=
                        pd.Timestamp(model.training_end, tz="Asia/Seoul") + pd.Timedelta(days=1)),
                    forecast_contract="archived fixed 24h/48h lead; not verified historical operational availability")
    save_json(output.with_suffix(".json"), metadata)
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
