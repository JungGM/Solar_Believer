"""Batch retrospective daily forecasts without claiming historical delivery."""
import argparse
from datetime import date,timedelta
import gc
import logging
import warnings
from uuid import uuid4

import pandas as pd
from sqlalchemy import select
from threadpoolctl import threadpool_limits

from backend.app.auto_forecast import AutoForecastInput,AutoForecastRun,AutoForecastOutput,model_rank
from backend.app.db import session_factory
from backend.app.models import ModelVersion,utcnow
from backend.app.model_artifacts import ModelArtifactBlob
from scripts.postgres_store import connect_postgres
from scripts.run_auto_forecast import (freeze,frame_for,select_frame,attach_weather_context,
    checked_model,heartbeat,validate_output,fingerprint,SOURCES)


def run(start,end,versions=None):
    cutoff=utcnow()
    heartbeat(worker_id="backfill",state="freezing",start=str(start),end=str(end))
    sha,payload=freeze(start,cutoff,end_date=end,retrospective=True)
    with session_factory()() as session,session.begin():
        if session.get(AutoForecastInput,sha) is None:
            session.add(AutoForecastInput(sha256=sha,target_date=start,cutoff_at=cutoff,payload=payload))
    days=[start+timedelta(days=i) for i in range((end-start).days+1)]
    day_shas={}
    with session_factory()() as session,session.begin():
        for day in days:
            reference={"contract":"archive_fleet_day_reference_v1","base_sha256":sha,
                       "date":str(day),"input_policy":payload["input_policy"]}
            day_sha=fingerprint(reference)
            day_shas[day]=day_sha
            if session.get(AutoForecastInput,day_sha) is None:
                session.add(AutoForecastInput(sha256=day_sha,target_date=day,cutoff_at=cutoff,payload=reference))
    weather={(w["location_id"],w["model"],w["lead"],pd.Timestamp(w["target_end"])):w["variables"] for w in payload["weather"]}
    first,history,metadata=frame_for(payload,weather)
    eligible={p for p,reason in payload["eligibility"].items() if reason is None}
    frames={start:first[first.scope_id.isin(eligible)].reset_index(drop=True)}
    for day in days[1:]:
        frame,_,_=frame_for({**payload,"date":str(day),"history":[]},weather)
        frames[day]=frame[frame.scope_id.isin(eligible)].reset_index(drop=True)
    with session_factory()() as session:
        models=session.execute(select(ModelVersion.version,ModelVersion.sha256,ModelArtifactBlob.manifest)
            .join(ModelArtifactBlob,ModelVersion.sha256==ModelArtifactBlob.sha256)).all()
    models=sorted(models,key=lambda m:(m[0]!="Ver2_1",tuple(-v for v in model_rank(m[0]))))
    for version,digest,manifest in models:
        if versions and version not in versions:
            continue
        if not (version.startswith("Ver1_") or manifest.get("verification",{}).get("final_artifact_inference_verified")):
            continue
        pending={}
        with session_factory()() as session,session.begin():
            # A range shares one immutable input; each date still has its own run.
            for day in days:
                existing=session.scalar(select(AutoForecastRun).where(AutoForecastRun.model_id==version,
                    AutoForecastRun.input_sha256==day_shas[day],AutoForecastRun.target_date==day))
                if existing and existing.status in ("completed","waiting"):
                    continue
                if existing is None:
                    existing=AutoForecastRun(id=str(uuid4()),input_sha256=day_shas[day],model_sha256=digest,
                        model_id=version,target_date=day,status="running",coverage={})
                    session.add(existing)
                existing.status,existing.error="running",None
                pending[day]=existing.id
        if not pending:
            continue
        heartbeat(worker_id="backfill",state="running",model_id=version,start=str(start),end=str(end))
        model=None
        try:
            model,_=checked_model({"source_artifact":{"version":version,"sha256":digest}})
            usable,reasons={},{}
            for day in pending:
                if day<=pd.Timestamp(model.training_end).date():
                    raise ValueError("학습 종료일 이후만 재계산할 수 있습니다.")
                usable[day],reasons[day]=select_frame(model,version,frames[day],history,payload["eligibility"])
            combined=pd.concat([f for f in usable.values() if not f.empty],ignore_index=True) if any(not f.empty for f in usable.values()) else pd.DataFrame()
            if not combined.empty:
                attach_weather_context(model,payload)
                with threadpool_limits(limits=2):
                    values,_=model.predict(combined,history=history) if getattr(model,"uses_generation_history",False) else model.predict(combined)
                dates=values.target_start.dt.tz_convert("Asia/Seoul").dt.date
            for day,identifier in pending.items():
                frame=usable[day]
                own=values.loc[dates==day].reset_index(drop=True) if not frame.empty else pd.DataFrame()
                if not frame.empty:
                    validate_output(own,frame)
                with session_factory()() as session,session.begin():
                    for scope,points in own.groupby("scope_id") if not own.empty else []:
                        source=metadata[scope].get("source","")
                        session.add(AutoForecastOutput(run_id=identifier,scope_id=scope,source=SOURCES.get(source,source),
                            predictions=[{"target_start":p.target_start.isoformat(),"prediction_raw":float(p.prediction_raw)}
                                         for _,p in points.sort_values("target_start").iterrows()]))
                    row=session.get(AutoForecastRun,identifier)
                    row.status="completed" if not own.empty else "waiting"
                    row.coverage={"completed_plants":int(own.scope_id.nunique()) if not own.empty else 0,
                                  "unavailable":reasons[day],"retrospective":True}
                    row.finished_at=utcnow()
            logging.info("Backfilled %s: %s dates, %s hourly values",version,len(pending),len(combined))
        except Exception as error:
            logging.exception("Backfill failed: %s",version)
            with session_factory()() as session,session.begin():
                for identifier in pending.values():
                    row=session.get(AutoForecastRun,identifier)
                    if row.status=="running":
                        row.status,row.error,row.finished_at="failed",f"과거 재계산 오류: {type(error).__name__}: {str(error)[:500]}",utcnow()
        finally:
            del model
            gc.collect()
    heartbeat(worker_id="backfill",state="idle",start=str(start),end=str(end))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start",type=date.fromisoformat,required=True)
    parser.add_argument("--end",type=date.fromisoformat,required=True)
    parser.add_argument("--models",nargs="+")
    args=parser.parse_args()
    if args.end<args.start:
        parser.error("end before start")
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    warnings.filterwarnings("ignore",category=pd.errors.PerformanceWarning)
    with connect_postgres() as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(731209423)").fetchone()[0]:
            raise RuntimeError("Backfill already running")
        lock.commit()
        run(args.start,args.end,args.models)
