"""Prepare Ver6, await verified Ver5 experts, verify and store the LAD model variants."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from scripts.solar_dataset import save_json
from scripts.train_solar_full_history import checkpoint_lock


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish-db",action="store_true")
    parser.add_argument("--save-git",action="store_true")
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    os.chdir(root)
    out=root/"artifacts/jma_gfs_wape_v6"
    reports=root/"docs/reports/jma_gfs_wape_v6"
    out.mkdir(parents=True,exist_ok=True)
    if (out/"pipeline.json").exists() and json.loads((out/"pipeline.json").read_text(encoding="utf-8")).get("status")=="completed":
        print("Ver6 pipeline already completed")
        return
    state=dict(pid=os.getpid(),status="running",started_at=datetime.now(timezone.utc).isoformat(),
        versions=["Ver6_1","Ver6_2","Ver6_3"],automatic_web_activation=False,steps=[])
    def record():
        state["updated_at"]=datetime.now(timezone.utc).isoformat()
        save_json(out/"pipeline.json",state)
    def run(name,arguments):
        state["stage"]=name
        record()
        log=out/f"pipeline_{name}.log"
        env=dict(os.environ,PYTHONUTF8="1",PYTHONHASHSEED="2026",OPENBLAS_NUM_THREADS="2",MKL_NUM_THREADS="2")
        with log.open("a",encoding="utf-8") as stream:
            result=subprocess.run(arguments,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"{name} failed ({result.returncode}); see {log}")
        state["steps"].append(dict(name=name,finished_at=datetime.now(timezone.utc).isoformat(),log=str(log)))
        record()
    with checkpoint_lock(out/"pipeline.lock",wait=False):
        try:
            run("prepare",[sys.executable,"-u","-m","scripts.train_solar_wape_final","--prepare-only"])
            state["stage"]="waiting_for_verified_Ver5"
            record()
            while True:
                prior=json.loads(Path("artifacts/jma_gfs_history_v5/pipeline.json").read_text(encoding="utf-8"))
                if prior["status"]=="failed":
                    raise RuntimeError("Finish the failed Ver5 pipeline before assembling its Ver6 expert reuse")
                if prior["status"]=="completed":
                    break
                time.sleep(15)
            run("assembly",[sys.executable,"-u","-m","scripts.train_solar_wape_final","--assemble-only"])
            run("verification",[sys.executable,"-u","-m","scripts.export_solar_full_history","--family","Ver6"])
            run("error_metrics",[sys.executable,"-u","-c",
                "from scripts.backfill_solar_error_metrics import process; process('Ver6','jma_gfs_wape_v6')"])
            run("comparison",[sys.executable,"-u","-m","scripts.compare_solar_families",
                "--research","artifacts/jma_gfs_research_v4","--history","artifacts/jma_gfs_history_v5",
                "--wape",str(out),"--destination",str(reports)])
            if args.publish_db:
                run("database",[sys.executable,"-u","-m","scripts.store_solar_final_models","publish","--family","Ver6"])
                receipt=json.loads((reports/"db_registration.json").read_text(encoding="utf-8"))
                if not receipt["committed_round_trip_sha256_verified"] or not receipt["existing_analysis_variants_unchanged"]:
                    raise RuntimeError("DB committed byte round-trip or legacy preservation verification missing")
            if args.save_git:
                branch=subprocess.check_output(["git","branch","--show-current"],text=True).strip()
                if branch!="codex/postgres-web-assets" or subprocess.check_output(["git","diff","--cached","--name-only"],text=True).strip():
                    raise RuntimeError("Git branch changed or another task has staged work")
                run("git_stage",["git","add","--","docs/reports/jma_gfs_wape_v6"])
                paths=subprocess.check_output(["git","diff","--cached","--name-only"],text=True).splitlines()
                if any(not p.startswith("docs/reports/jma_gfs_wape_v6/") for p in paths):
                    raise RuntimeError("Unexpected staged path")
                if paths:
                    run("git_commit",["git","-c","user.name=JungGM","-c","user.email=jgm20021211@gmail.com",
                        "commit","-m","Record verified Ver6 LAD structures, comparisons and DB receipts"])
                run("git_push",["git","push","origin","codex/postgres-web-assets"])
            state.update(status="completed",stage="completed")
            record()
            print(json.dumps(state,ensure_ascii=False))
        except BaseException as error:
            state.update(status="failed",error=str(error))
            record()
            raise


if __name__=="__main__":
    main()
