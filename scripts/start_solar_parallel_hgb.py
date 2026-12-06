"""Start the queued CPU histogram comparison alongside active GPU trees."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    if os.name!='nt':
        raise RuntimeError('Windows detached training launcher')
    root=Path(__file__).resolve().parents[1]
    state=json.loads((root/'artifacts/jma_gfs_latest_v10/durable_state.json').read_text(encoding='utf8'))
    if state['status']!='running' or state['phase'] not in ('gpu_trees','strong_controls'):
        raise ValueError('Parallel CPU stage requires the active GPU tree phase')
    memory=subprocess.check_output(['powershell.exe','-NoProfile','-Command',
        '(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory'],text=True,
        creationflags=subprocess.CREATE_NO_WINDOW)
    if int(memory.strip())<12*1024*1024:
        raise ValueError('Less than 12 GiB free RAM; keep the serial training order')
    logs=Path(state['logs']); logs.mkdir(parents=True,exist_ok=True)
    stdout=logs/'histogram_parallel.out.log'; stderr=logs/'histogram_parallel.err.log'
    command=[sys.executable,'-X','utf8','-u','-m','scripts.train_solar_hgb_refined']
    env=dict(os.environ,POSTGRES_PORT='5433',PYTHONUTF8='1',OPENBLAS_NUM_THREADS='2',OMP_NUM_THREADS='4')
    flags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP
    with stdout.open('ab') as out,stderr.open('ab') as err:
        try:
            process=subprocess.Popen(command,cwd=root,env=env,stdin=subprocess.DEVNULL,
                stdout=out,stderr=err,creationflags=flags|subprocess.CREATE_BREAKAWAY_FROM_JOB)
            breakaway=True
        except OSError as error:
            if error.winerror!=5:
                raise
            process=subprocess.Popen(command,cwd=root,env=env,stdin=subprocess.DEVNULL,
                stdout=out,stderr=err,creationflags=flags)
            breakaway=False
    receipt=dict(pid=process.pid,stage='histogram_refinement',parallel_with=state['phase'],
        stdout=str(stdout),stderr=str(stderr),job_breakaway=breakaway,
        duplicate_fits_prevented_by='OS-owned hgb_refined/training.lock')
    (root/'artifacts/jma_gfs_latest_v10/histogram_parallel_launch.json').write_text(
        json.dumps(receipt,indent=2),encoding='utf8')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    main()
