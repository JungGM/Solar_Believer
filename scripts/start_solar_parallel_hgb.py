"""Start one queued CPU training stage alongside active GPU trees."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main(stage='histogram'):
    if stage not in ('histogram','stable_cpu'):
        raise ValueError('Unsupported parallel training stage')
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
    prefix='histogram_parallel' if stage=='histogram' else 'stable_cpu_parallel'
    stdout=logs/f'{prefix}.out.log'; stderr=logs/f'{prefix}.err.log'
    if stage=='histogram':
        command=[sys.executable,'-X','utf8','-u','-m','scripts.train_solar_hgb_refined']
        lock='hgb_refined/training.lock'
    else:
        if not (root/'artifacts/jma_gfs_latest_v10/hgb_refined/experts_complete.json').exists():
            raise ValueError('Finish the CPU histogram stage before starting CPU neural training')
        python=root/'artifacts/amd_dml/env/Scripts/python.exe'
        command=[str(python),'-X','utf8','-u','-m','scripts.train_solar_stable_architectures','--backend','cpu']
        lock='architectures_stable/training.lock'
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
    receipt=dict(pid=process.pid,stage=stage,parallel_with=state['phase'],
        stdout=str(stdout),stderr=str(stderr),job_breakaway=breakaway,
        duplicate_fits_prevented_by='OS-owned '+lock)
    (root/f'artifacts/jma_gfs_latest_v10/{prefix}_launch.json').write_text(
        json.dumps(receipt,indent=2),encoding='utf8')
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    main()
