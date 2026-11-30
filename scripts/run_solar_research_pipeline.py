"""Resumable Ver4 training, verification, paired reporting and shared DB storage.

No web activation. An OS lock prevents duplicate whole-pipeline writers.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts.solar_dataset import save_json
from scripts.train_solar_full_history import checkpoint_lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials",type=int,default=12)
    parser.add_argument("--threads",type=int,default=6)
    parser.add_argument("--publish-db",action="store_true")
    parser.add_argument("--save-git",action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    out = root/"artifacts/jma_gfs_research_v4"
    reports = root/"docs/reports/jma_gfs_research_v4"
    out.mkdir(parents=True,exist_ok=True)
    if (out/"pipeline.json").exists():
        previous = json.loads((out/"pipeline.json").read_text(encoding="utf-8"))
        if previous.get("status")=="completed":
            print(json.dumps(previous,ensure_ascii=False))
            return
    state = dict(pid=os.getpid(),status="running",started_at=datetime.now(timezone.utc).isoformat(),
                 output=str(out),reports=str(reports),versions=["Ver4_1","Ver4_2"],
                 automatic_web_activation=False,steps=[])
    def record():
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_json(out/"pipeline.json",state)
    def run(name,arguments):
        state.update(stage=name)
        record()
        env = dict(os.environ,PYTHONUTF8="1",PYTHONHASHSEED="2026")
        log = out/f"pipeline_{name}.log"
        with log.open("a",encoding="utf-8") as stream:
            completed = subprocess.run(arguments,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
        if completed.returncode:
            raise RuntimeError(f"{name} failed ({completed.returncode}); see {log}")
        state["steps"].append(dict(name=name,finished_at=datetime.now(timezone.utc).isoformat(),log=str(log)))
        record()
    with checkpoint_lock(out/"pipeline.lock",wait=False):
        try:
            record()
            run("training",[sys.executable,"-u","-m","scripts.train_solar_research",
                "--trials",str(args.trials),"--threads",str(args.threads)])
            run("verification",[sys.executable,"-u","-m","scripts.export_solar_full_history","--family","Ver4"])
            run("comparison",[sys.executable,"-u","-m","scripts.compare_solar_families",
                "--research",str(out),"--destination",str(reports)])
            if args.publish_db:
                run("database",[sys.executable,"-u","-m","scripts.store_solar_final_models","publish","--family","Ver4"])
                receipt = json.loads((reports/"db_registration.json").read_text(encoding="utf-8"))
                if not receipt["committed_round_trip_sha256_verified"] or not receipt["existing_analysis_variants_unchanged"]:
                    raise RuntimeError("Committed DB round-trip or legacy-preservation evidence missing")
            if args.save_git:
                branch = subprocess.check_output(["git","branch","--show-current"],text=True).strip()
                if branch!="codex/postgres-web-assets":
                    raise RuntimeError("Git branch changed during training; refusing an automatic commit")
                staged = subprocess.check_output(["git","diff","--cached","--name-only"],text=True).strip()
                if staged:
                    raise RuntimeError("Existing staged changes: refusing to combine another task's Git work")
                run("git_stage",["git","add","--","docs/reports/jma_gfs_research_v4"])
                changes = subprocess.check_output(["git","diff","--cached","--name-only"],text=True).splitlines()
                if any(not p.startswith("docs/reports/jma_gfs_research_v4/") for p in changes):
                    raise RuntimeError("Unexpected staged path")
                if changes:
                    run("git_commit",["git","-c","user.name=JungGM","-c","user.email=jgm20021211@gmail.com",
                        "commit","-m","Record verified Ver4 model structures, comparisons and database receipts"])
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
