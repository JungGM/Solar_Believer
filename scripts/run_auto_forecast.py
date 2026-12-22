"""Continuously infer registered solar models from newly received NWP snapshots.

One DB lock owns execution. A restart retries interrupted batches; immutable
input/model hashes deduplicate completed work. No model is trained here.
"""
import argparse
from datetime import datetime, timedelta
import gc
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import time
from uuid import uuid4

import numpy as np
import pandas as pd
from sqlalchemy import select
from threadpoolctl import threadpool_limits

from backend.app.auto_forecast import AutoForecastInput, AutoForecastRun, AutoForecastOutput, AutoForecastWorker, model_rank
from backend.app.db import session_factory
from backend.app.model_artifacts import ModelArtifactBlob
from backend.app.models import ModelVersion, utcnow
from backend.app.prediction_lab import KST
from backend.app.dashboard import aware
from scripts.postgres_store import connect_postgres
from scripts.run_prediction_lab import checked_model
from scripts.solar_dataset import WEATHER

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger(__name__)
SOURCES = {"koen": "koen_solar", "kospo": "kospo_solar", "komipo": "komipo_solar",
           "iwest": "iwest_generation", "ewp": "ewp_solar"}
CONTRACT = "live_fleet_v2_recent_eligible"


def heartbeat(worker_id="default", **state):
    with session_factory()() as session, session.begin():
        row = session.get(AutoForecastWorker, worker_id)
        if row is None:
            row = AutoForecastWorker(id=worker_id, heartbeat_at=utcnow(), state={})
            session.add(row)
        row.heartbeat_at, row.state = utcnow(), {
            **state, "pid": os.getpid(), "host": socket.gethostname(), "runtime": "local" if os.name == "nt" else "container"
        }


def fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def target_dates(latest_actual, now):
    today = now.astimezone(KST).date()
    actual_day = latest_actual.astimezone(KST).date() if latest_actual else today
    # Current operational horizon plus the latest actual's day and following day.
    return sorted({today, today + timedelta(days=1), actual_day, actual_day + timedelta(days=1)}, reverse=True)


def freeze(target, cutoff, end_date=None, retrospective=False):
    from backend.app.forecast_eligibility import eligibility
    with session_factory()() as session:
        allowed = eligibility(session,cutoff)
    first = datetime.combine(target, datetime.min.time(), KST)
    end = datetime.combine(end_date or target,datetime.min.time(),KST)+timedelta(days=1)
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='90s'")
        locations = conn.execute("SELECT location_id,latitude,longitude,members FROM api_weather_locations ORDER BY location_id").fetchall()
        # Each channel chooses a delivered forecast, never actual weather. Old
        # current forecasts expire; previous-day snapshots retain their age.
        if retrospective:
            weather = conn.execute("""SELECT DISTINCT ON (location_id,model,lead_days,target_at)
                location_id,model,lead_days,target_at,variables,request_id,received_at,reference_at,mode
                FROM api_weather_hourly WHERE mode='historical_fixed_lead' AND lead_days IN (1,2)
                AND location_id=ANY(%s) AND model IN ('jma_gsm','gfs_global')
                AND target_at>%s AND target_at<=%s AND received_at<=%s
                ORDER BY location_id,model,lead_days,target_at,received_at,request_id""",
                ([loc[0] for loc in locations if loc[3]],first-timedelta(hours=24),end+timedelta(hours=24),cutoff)).fetchall()
        else:
            weather = conn.execute("""SELECT DISTINCT ON (location_id,model,channel,target_at)
            location_id,model,channel,target_at,variables,request_id,received_at,reference_at,mode
            FROM (
              SELECT *,1 AS channel FROM api_weather_hourly
              WHERE ((mode='live_forecast' AND received_at >= %s)
                 OR (mode='historical_fixed_lead' AND lead_days=1 AND target_at<=%s))
              UNION ALL
              SELECT *,2 AS channel FROM api_weather_hourly
              WHERE ((mode='live_forecast' AND received_at<=%s)
                 OR (mode='historical_fixed_lead' AND lead_days=2))
            ) w WHERE target_at>%s AND target_at<=%s AND received_at<=%s
              AND model IN ('jma_gsm','gfs_global') AND location_id=ANY(%s)
            ORDER BY location_id,model,channel,target_at,
                     (mode='live_forecast') DESC,received_at DESC,request_id DESC""",
            (cutoff-timedelta(hours=36), cutoff, cutoff-timedelta(hours=24),
             first-timedelta(hours=24), end+timedelta(hours=24), cutoff,
             [loc[0] for loc in locations if loc[3]])).fetchall()
        scopes = sorted({m["scope_id"] for *_, members in locations for m in members if m.get("scope_id")})
        history = conn.execute("""SELECT DISTINCT ON (scope_id,observed_at)
            scope_id,observed_at,(values->>'generation_raw')::double precision,collected_at
            FROM api_observations WHERE kind='generation' AND NOT is_demo AND scope_id=ANY(%s)
            AND observed_at>=%s AND observed_at<=%s AND collected_at<=%s AND available_at<=%s
            AND values->>'generation_raw' IS NOT NULL
            ORDER BY scope_id,observed_at,collected_at DESC,id DESC""",
            (scopes, first-timedelta(days=40), end-timedelta(hours=96),
             cutoff if retrospective else min(cutoff,first-timedelta(hours=48)), cutoff)).fetchall()
    payload = {"contract": "archive_fleet_v1_recent_eligible" if retrospective else CONTRACT, "date": str(target),
        "eligibility": {scope:(allowed.get((SOURCES.get(m.get('source'),m.get('source')),scope),
                           "최근 7일 발전 실측 없음 · 자동 예측 제외"))
                        for *_, members in locations for m in members if (scope := m.get("scope_id"))},
        "locations": [{"location_id": i, "latitude": lat, "longitude": lon, "members": members}
                      for i,lat,lon,members in locations],
        "weather": [{"location_id": loc, "model": model, "lead": lead, "target_end": at.isoformat(),
                     "variables": vals, "request_id": req, "received_at": received.isoformat(),
                     "reference_at": ref.isoformat() if ref else None, "mode": mode}
                    for loc,model,lead,at,vals,req,received,ref,mode in weather],
        "history": [{"scope_id": scope, "target_start": at.isoformat(), "generation_raw": val,
                     ("recorded_available_at" if retrospective else "available_at"): available.isoformat()}
                    for scope,at,val,available in history
                    if val is not None and np.isfinite(val) and val >= 0],
        "input_policy": "latest delivered live forecasts; previous-day delivered snapshots or archived fixed48; "
                        "past valid hours may use archived fixed24; history at least 96h old, known at target day -48h"}
    if retrospective:
        payload.update(end_date=str(end_date or target),historical_availability_verified=False,
            input_policy="과거 fixed24/fixed48 예보 재계산 · 발전 이력은 대상보다 최소 96시간 이전 · 당시 입수 시각 미인증")
    return fingerprint(payload), payload


def frame_for(payload, weather_lookup=None):
    first = pd.Timestamp(payload["date"], tz="Asia/Seoul")
    weather = weather_lookup if weather_lookup is not None else {
        (w["location_id"],w["model"],w["lead"],pd.Timestamp(w["target_end"])):w["variables"] for w in payload["weather"]}
    records, metadata, ambiguous = [], {}, set()
    for location in payload["locations"]:
        for m in location["members"]:
            if not m.get("scope_id"):
                continue
            scope = m["scope_id"]
            if scope in metadata:
                ambiguous.add(scope)
            metadata[scope] = {**m, **{k:location[k] for k in ("location_id","latitude","longitude")}}
    for scope in ambiguous:
        metadata.pop(scope)
    for scope, m in metadata.items():
        for h in range(24):
            at = first + pd.Timedelta(hours=h)
            row = {"scope_id": scope, "target_start": at, "target_end": at+pd.Timedelta(hours=1),
                   **{k:m[k] for k in ("location_id","latitude","longitude")}}
            for model,prefix in (("jma_gsm","jma"),("gfs_global","gfs")):
                for lead in (1,2):
                    values = weather.get((m["location_id"],model,lead,row["target_end"]), {})
                    row.update({f"{prefix}{lead}_{k}": values.get(k, np.nan) for k in WEATHER})
                    for lag in (1,3):
                        past = weather.get((m["location_id"],model,lead,row["target_end"]-pd.Timedelta(hours=lag)), {})
                        row.update({f"{prefix}{lead}_past{lag}h_{k}": past.get(k,np.nan)
                                    for k in ("temperature_2m","cloud_cover","shortwave_radiation")})
            records.append(row)
    frame = pd.DataFrame(records)
    if not frame.empty:
        for k in ("target_start","target_end"):
            frame[k] = pd.to_datetime(frame[k], utc=True)
    columns = ["scope_id","target_start","generation_raw"]
    if not payload.get("contract","").startswith("archive_"):
        columns.append("available_at")
    history = pd.DataFrame(payload["history"], columns=columns)
    for k in ("target_start","available_at"):
        if k in history:
            history[k] = pd.to_datetime(history[k], utc=True)
    return frame, history, metadata


def supported_scopes(model):
    experts = getattr(model,"experts",{})
    if isinstance(experts,dict):
        experts = list(experts.values())
    scales = getattr(model,"scales",None) or getattr(getattr(model,"stack",None),"scales",None)
    if scales is None:
        scales = set.intersection(*(set(e.scales) for e in experts)) if experts else set()
    return set(scales) - set(getattr(model,"excluded",[]))


def select_frame(model, version, frame, history, eligibility_map=None):
    known = supported_scopes(model)
    unavailable, keep = {}, []
    gfs = model_rank(version)[0] >= 3
    needs_history = getattr(model,"uses_generation_history",False)
    for scope, own in frame.groupby("scope_id"):
        reason = (eligibility_map or {}).get(scope)
        if scope not in known:
            reason = reason or "모델 학습 대상이 아니거나 품질 기준으로 제외된 발전소"
        for prefix in (["jma","gfs"] if gfs else ["jma"]):
            if own[[f"{prefix}1_temperature_2m",f"{prefix}1_cloud_cover"]].isna().all(axis=1).any():
                reason = reason or f"{prefix.upper()} 최신 예보 24시간 미충족 · 다음 수신 후 자동 재시도"
        if needs_history and scope not in set(history.scope_id):
            reason = reason or "모델에 필요한 과거 발전 이력 미수신"
        if reason:
            unavailable[scope] = reason
        else:
            keep.append(scope)
    return frame[frame.scope_id.isin(keep)].reset_index(drop=True), unavailable


def attach_weather_context(model, payload):
    """Replace runtime weather lookup banks, preserving the fitted parameters.

    This prevents newer neural/regional experts from querying an unrelated
    historical bank during live inference. The entire bank is in the snapshot.
    """
    if not hasattr(model,"bank"):
        return
    from scripts.solar_patch_transformer import ForecastBank, CONTEXT_COLUMNS, PatchSolarExpert
    from scripts.solar_regional_forecasts import FrozenRegionalForecasts
    from scripts.solar_weather_quality import clean_forecast_cube
    points = {}
    for w in payload["weather"]:
        row = points.setdefault((w["location_id"],w["target_end"]),
            {"location_id":w["location_id"],"target_end":pd.Timestamp(w["target_end"]),
             **dict.fromkeys(CONTEXT_COLUMNS,np.nan)})
        prefix = "jma" if w["model"] == "jma_gsm" else "gfs"
        for k,v in w["variables"].items():
            name = f"{prefix}{w['lead']}_{k}"
            if name in CONTEXT_COLUMNS:
                row[name] = v if v is not None else np.nan
    # Include every registered location and the full context axis, even when
    # some channels are missing. Never silently substitute a training bank.
    first = pd.Timestamp(payload["date"],tz="Asia/Seoul")-pd.Timedelta(hours=23)
    last = pd.Timestamp(payload.get("end_date",payload["date"]),tz="Asia/Seoul")+pd.Timedelta(hours=48)
    for location in payload["locations"]:
        for at in (first,last):
            points.setdefault((location["location_id"],at.isoformat()),
                {"location_id":location["location_id"],"target_end":at,
                 **dict.fromkeys(CONTEXT_COLUMNS,np.nan)})
    grid = pd.DataFrame(points.values()).drop_duplicates(["location_id","target_end"], keep="first")
    bank = ForecastBank(grid)
    model.bank = bank
    coordinates = {p["location_id"]:(p["latitude"],p["longitude"]) for p in payload["locations"]}
    for expert in model.experts:
        if isinstance(expert,PatchSolarExpert):
            expert.bank = bank
        if hasattr(expert,"regional_context"):
            original = expert.regional_context
            replacement = FrozenRegionalForecasts(bank,coordinates)
            if getattr(original,"weather_quality_policy",None):
                replacement.values = clean_forecast_cube(replacement.values,replacement.channels)
                replacement.weather_quality_policy = original.weather_quality_policy
            expert.regional_context = replacement


def validate_output(values, frame):
    keys = ["scope_id","target_start"]
    if values.duplicated(keys).any() or len(values) != len(frame):
        raise ValueError("예측 출력의 발전소·시간 축이 입력과 일치하지 않습니다.")
    if set(map(tuple,values[keys].to_numpy())) != set(map(tuple,frame[keys].to_numpy())):
        raise ValueError("예측 대상 시각이 입력과 일치하지 않습니다.")
    if not np.isfinite(values.prediction_raw).all() or (values.prediction_raw < 0).any():
        raise ValueError("유효하지 않은 모델 출력")
    if not values.groupby("scope_id").size().eq(24).all():
        raise ValueError("발전소별 24시간 예측이 필요합니다.")


def execute_run(run_id, model, payload, version):
    frame, history, metadata = frame_for(payload)
    if frame.empty:
        raise ValueError("검증된 발전소 예보 좌표가 없습니다.")
    frame, unavailable = select_frame(model,version,frame,history,payload.get("eligibility"))
    coverage = {"unavailable":unavailable, "completed_plants":0}
    if not frame.empty:
        if pd.Timestamp(payload["date"]).date() <= pd.Timestamp(model.training_end).date():
            raise ValueError("학습 종료일 이후만 자동 예측할 수 있습니다.")
        attach_weather_context(model,payload)
        with threadpool_limits(limits=2):
            values,_ = model.predict(frame,history=history) if getattr(model,"uses_generation_history",False) else model.predict(frame)
        validate_output(values,frame)
        with session_factory()() as session, session.begin():
            for scope, own in values.groupby("scope_id"):
                points = [{"target_start":p.target_start.isoformat(),"prediction_raw":float(p.prediction_raw)}
                          for _,p in own.sort_values("target_start").iterrows()]
                source = metadata[scope].get("source","")
                session.add(AutoForecastOutput(run_id=run_id,scope_id=scope,source=SOURCES.get(source,source),predictions=points))
            coverage["completed_plants"] = values.scope_id.nunique()
            row = session.get(AutoForecastRun,run_id)
            row.coverage, row.status, row.finished_at = coverage, "completed", utcnow()
    else:
        with session_factory()() as session, session.begin():
            row = session.get(AutoForecastRun,run_id)
            row.coverage, row.status, row.finished_at = coverage, "waiting", utcnow()


def run_cycle(versions=None, ownership_check=None):
    cutoff = utcnow()
    with connect_postgres() as conn:
        actual = conn.execute("SELECT max(observed_at) FROM api_observations WHERE kind='generation' AND NOT is_demo "
                              "AND observed_at<=%s AND available_at<=%s",(cutoff,cutoff)).fetchone()[0]
        received = conn.execute("SELECT max(received_at) FROM api_weather_requests WHERE mode='live_forecast'").fetchone()[0]
    # Coalesce the short fleet delivery burst instead of freezing half a fleet.
    if received and cutoff-received < timedelta(seconds=8):
        heartbeat(state="receiving_weather")
        return 0
    with session_factory()() as session:
        models = session.execute(select(ModelVersion.version,ModelVersion.sha256,ModelArtifactBlob.manifest)
                    .join(ModelArtifactBlob,ModelVersion.sha256 == ModelArtifactBlob.sha256)).all()
    models = sorted(models,key=lambda m:model_rank(m[0]),reverse=True)
    # Fill the broad, weather-only baseline first, then retain every newer model.
    models = [m for m in models if m[0] == "Ver2_1"] + [m for m in models if m[0] != "Ver2_1"]
    if versions:
        models = [m for m in models if m[0] in versions]
    snapshots = []
    for day in target_dates(actual,cutoff):
        if ownership_check:
            ownership_check()
        heartbeat(state="freezing",target_date=str(day))
        sha,payload = freeze(day,cutoff)
        with session_factory()() as session, session.begin():
            if session.get(AutoForecastInput,sha) is None:
                session.add(AutoForecastInput(sha256=sha,target_date=day,cutoff_at=cutoff,payload=payload))
        snapshots.append((day,sha,payload))
    count = 0
    for version,digest,manifest in models:
        model = None
        # Legacy versions have an inference receipt under their legacy manifest.
        if not (version.startswith("Ver1_") or manifest.get("verification",{}).get("final_artifact_inference_verified")):
            continue
        for day,sha,payload in snapshots:
            if ownership_check:
                ownership_check()
            with session_factory()() as session, session.begin():
                run = session.scalar(select(AutoForecastRun).where(AutoForecastRun.input_sha256 == sha,
                    AutoForecastRun.model_sha256 == digest,AutoForecastRun.model_id == version))
                if run and (run.status in ("completed","waiting") or
                            (run.finished_at and cutoff-aware(run.finished_at)
                             < timedelta(minutes=5))):
                    continue
                if run is None:
                    run = AutoForecastRun(id=str(uuid4()),input_sha256=sha,model_sha256=digest,model_id=version,
                                          target_date=day,status="running",coverage={})
                    session.add(run)
                run.status,run.error,run.finished_at = "running",None,None
                run_id = run.id
            heartbeat(state="running",model_id=version,target_date=str(day),run_id=run_id)
            try:
                if model is None:
                    model,_ = checked_model({"source_artifact":{"version":version,"sha256":digest}})
                execute_run(run_id,model,payload,version)
                count += 1
                LOG.info("Finished %s %s",version,day)
            except Exception as exc:
                LOG.exception("Forecast failed: %s %s",version,day)
                with session_factory()() as session, session.begin():
                    row = session.get(AutoForecastRun,run_id)
                    row.status,row.finished_at = "failed",utcnow()
                    row.error = str(exc)[:1000] if isinstance(exc,ValueError) else f"모델 실행 오류: {type(exc).__name__}"
        del model
        gc.collect()
    heartbeat(state="idle",processed_batches=count,required_through=str(max(d for d,_,_ in snapshots)))
    return count


def serve(versions=None, once=False, poll=15):
    """Reconnect after startup/database outages, retaining single-worker ownership."""
    while True:
        try:
            with connect_postgres() as lock:
                if not lock.execute("SELECT pg_try_advisory_lock(731209422)").fetchone()[0]:
                    LOG.info("Automatic forecast worker already running")
                    return
                lock.commit()
                lock.execute("SELECT set_config('application_name','solar-auto-forecast',false)")
                lock.commit()
                heartbeat(state="starting")
                def check_ownership():
                    lock.execute("SELECT 1")
                    lock.commit()

                with session_factory()() as session, session.begin():
                    live_inputs = select(AutoForecastInput.sha256).where(
                        AutoForecastInput.payload["contract"].as_string() == CONTRACT)
                    for row in session.scalars(select(AutoForecastRun).where(
                            AutoForecastRun.status == "running", AutoForecastRun.input_sha256.in_(live_inputs))):
                        row.status, row.finished_at = "interrupted", None
                while True:
                    # A lost lock connection must be reacquired before another cycle.
                    check_ownership()
                    try:
                        run_cycle(versions, ownership_check=check_ownership)
                    except Exception as exc:
                        LOG.exception("Automatic forecast cycle failed")
                        if once:
                            raise
                        try:
                            heartbeat(state="error", error=f"자동 예측 처리 오류: {type(exc).__name__}")
                        except Exception:
                            pass
                    if once:
                        return
                    time.sleep(max(5, poll))
        except Exception:
            LOG.exception("Automatic forecast connection failed; retrying")
            if once:
                raise
            time.sleep(max(5, poll))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--models",nargs="+")
    parser.add_argument("--poll",type=float,default=15)
    args = parser.parse_args()
    os.chdir(ROOT)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    log_dir = ROOT / "data/auto_forecast"
    log_dir.mkdir(parents=True,exist_ok=True)
    file_log = RotatingFileHandler(log_dir / "service.log",maxBytes=5_000_000,backupCount=3,encoding="utf-8")
    file_log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(file_log)
    serve(args.models, args.once, args.poll)


if __name__ == "__main__":
    main()
