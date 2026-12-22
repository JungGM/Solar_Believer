"""Read-only end-to-end check against the configured DB and the served web API."""

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

import requests

from backend.app.prediction_lab import KST
from scripts.postgres_store import connect_postgres


def check(base_url="http://localhost:3000"):
    now = datetime.now(KST)
    with connect_postgres() as conn:
        identity = conn.execute("SELECT current_database(),current_schema(),"
                                "(SELECT system_identifier::text FROM pg_control_system())").fetchone()
        owners = conn.execute("""SELECT a.pid,a.application_name,a.backend_start
            FROM pg_locks l JOIN pg_stat_activity a USING(pid)
            WHERE l.locktype='advisory' AND l.classid=0 AND l.objid=731209422 AND l.granted""").fetchall()
        weather = conn.execute("""SELECT model,max(received_at),count(DISTINCT location_id)
            FROM api.api_weather_requests WHERE mode='live_forecast'
              AND received_at>now()-interval '36 hours' GROUP BY model""").fetchall()
        models = conn.execute("""SELECT m.version,b.sha256 FROM model.model_versions m
            LEFT JOIN model.model_artifact_blobs b ON b.sha256=m.sha256""").fetchall()
    days = []
    for day in (now.date(), now.date()+timedelta(days=1)):
        response = requests.get(base_url+"/api/v1/auto-forecast/status", params={"date":str(day)}, timeout=60)
        response.raise_for_status()
        data = response.json()
        eligible = [p for p in data["plants"] if p["forecast_state"] != "excluded"]
        latest_model = data["model_ids"][0] if data["model_ids"] else None
        complete = sum(any(f["model_id"] == latest_model and f["hours"] == 24
                           for f in p["forecasts"]) for p in eligible)
        days.append({"date":str(day),"eligible":len(eligible),"latest_model":latest_model,
                     "latest_model_complete":complete,
                     "latest_input_cutoffs":sorted({p["forecast_cutoff"] for p in eligible if p["forecast_cutoff"]}),
                     "models":[{"id":r["model_id"],"status":r["status"],"error":r["error"]}
                               for r in data["runs"]],
                     "worker_ready":data["worker_ready"],"worker":data["worker"]})
    page = requests.get(base_url, timeout=30)
    checks = {"single_worker_owns_db_lock":len(owners)==1,
              "worker_connected":all(d["worker_ready"] for d in days),
              "both_weather_models_fresh":{w[0] for w in weather} == {"jma_gsm","gfs_global"},
              "model_artifacts_registered":bool(models) and all(digest for _,digest in models),
              "all_registered_models_seen":all({m["id"] for m in d["models"]}=={v for v,_ in models} for d in days),
              "today_and_tomorrow_complete":all(d["eligible"]>0 and d["latest_model_complete"]==d["eligible"] for d in days),
              "no_latest_model_failures":all(r["status"] not in ("failed","interrupted") for d in days for r in d["models"]),
              "web_page_served":page.status_code==200 and 'id="root"' in page.text}
    return {"checked_at":now.isoformat(),"ok":all(checks.values()),"checks":checks,
            "database":{"name":identity[0],"schema":identity[1],"system_identifier":identity[2]},
            "lock_owners":[{"pid":p,"application":a,"started_at":s.isoformat()} for p,a,s in owners],
            "weather":[{"model":m,"received_at":at.isoformat(),"locations":n} for m,at,n in weather],
            "registered_models":len(models),"days":days}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3000")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = check(args.url.rstrip("/"))
    document = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(document+"\n", encoding="utf-8")
    print(document)
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
