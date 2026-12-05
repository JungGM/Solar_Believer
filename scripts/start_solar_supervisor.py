"""Launch the authorized training pipeline independently of terminal lifetime."""
import json
import argparse
import os
from pathlib import Path
import subprocess
import shutil
import sys


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell")
    parser.add_argument("--adopt-dl-pid",type=int,default=0)
    parser.add_argument("--skip-parallel-locals",action="store_true")
    parser.add_argument("--monthly-qc-rebuild",action="store_true")
    args=parser.parse_args()
    if os.name!="nt":
        raise RuntimeError("Windows training supervisor launcher")
    root=Path(__file__).resolve().parents[1]
    state_path=root/"artifacts/jma_gfs_latest_v10/durable_state.json"
    launch_path=state_path.parent/"durable_launch.json"
    previous=json.loads(launch_path.read_text(encoding="utf8")) if launch_path.exists() else {}
    hint=previous.get("shell")
    shell=args.shell or (hint if hint and Path(hint).exists() else None) or shutil.which("pwsh.exe") or "powershell.exe"
    if state_path.exists():
        state=json.loads(state_path.read_text(encoding="utf8"))
        pid=state.get("supervisor_pid")
        # Verify the owned process command, not just a possibly reused PID.
        check=subprocess.run(["powershell.exe","-NoProfile","-Command",
            f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId = {int(pid or 0)}'; "
            "if ($p.CommandLine -like '*continue_solar_training.ps1*') { exit 0 } else { exit 1 }"],
            capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if check.returncode==0:
            print(json.dumps(dict(already_running=True,supervisor_pid=pid)))
            return
        children=[int(v["pid"]) for v in state.get("children",{}).values() if v.get("pid") and int(v["pid"])!=args.adopt_dl_pid]
        if children:
            ids=",".join(map(str,children))
            orphan=subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",
                f"$ids=@({ids}); $p=Get-CimInstance Win32_Process | Where-Object {{ "
                "($_.ProcessId -in $ids -or $_.ParentProcessId -in $ids) -and "
                "$_.CommandLine -match 'scripts.(train_solar|run_amd_gpu|finalize_solar|publish_solar)' }; "
                "if ($p) { $p.ProcessId; exit 2 } else { exit 0 }"],
                capture_output=True,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
            if orphan.returncode==2:
                raise RuntimeError("Previous owned training workers are still alive; inspect durable_state before resuming: "+orphan.stdout.strip())
    command=[shell,"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-WindowStyle","Hidden",
             "-File",str(root/"scripts/continue_solar_training.ps1")]
    if args.monthly_qc_rebuild:
        command=[sys.executable,"-u","-m","scripts.rebuild_solar_monthly_qc"]
        launch_path=state_path.parent/"monthly_qc_rebuild_launch.json"
    if args.adopt_dl_pid:
        command += ["-AdoptDlPid",str(args.adopt_dl_pid)]
    if args.skip_parallel_locals:
        command += ["-SkipParallelLocals"]
    startup=subprocess.STARTUPINFO()
    startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow=0
    base=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP
    log_prefix="monthly_qc_rebuild" if args.monthly_qc_rebuild else "supervisor_bootstrap"
    stdout=(state_path.parent/f"{log_prefix}.out.log").open("ab")
    stderr=(state_path.parent/f"{log_prefix}.err.log").open("ab")
    try:
        process=subprocess.Popen(command,cwd=root,stdin=subprocess.DEVNULL,stdout=stdout,
            stderr=stderr,startupinfo=startup,creationflags=base|subprocess.CREATE_BREAKAWAY_FROM_JOB)
        breakaway=True
    except OSError as error:
        if error.winerror!=5:
            raise
        process=subprocess.Popen(command,cwd=root,stdin=subprocess.DEVNULL,stdout=stdout,
            stderr=stderr,startupinfo=startup,creationflags=base)
        breakaway=False
    receipt=dict(supervisor_pid=process.pid,detached=True,job_breakaway=breakaway,launcher=sys.executable,
                 shell=shell,state_file=str(state_path))
    launch_path.write_text(json.dumps(receipt,indent=2),encoding="utf8")
    print(json.dumps(receipt))
    import time
    time.sleep(4)
    if process.poll() is not None:
        raise RuntimeError(f"Supervisor exited during startup: {process.returncode}; inspect bootstrap logs")


if __name__=="__main__":
    main()
