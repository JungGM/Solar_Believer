import subprocess
import sys

import pytest

from scripts.solar_worker_lock import worker_lock


def test_os_lock_prevents_other_training_process_and_releases_on_exit(tmp_path):
    path=tmp_path/'training.lock'
    child=[sys.executable,'-c',
        'import sys; from scripts.solar_worker_lock import worker_lock; '
        'guard=worker_lock(sys.argv[1]); guard.__enter__(); print("acquired",flush=True); '
        'import os; os._exit(0)',str(path)]
    with worker_lock(path):
        with pytest.raises(subprocess.TimeoutExpired):
            subprocess.run(child,capture_output=True,text=True,timeout=2,check=True)
    result=subprocess.run(child,capture_output=True,text=True,timeout=15,check=True)
    assert result.stdout.strip()=='acquired'
    # os._exit skips Python finalizers: OS process exit must release it.
    with worker_lock(path):
        pass


def test_completed_histogram_stage_does_not_fit_twice(tmp_path,monkeypatch):
    import json
    import scripts.train_solar_hgb_refined as stage
    monkeypatch.setattr(stage,'ROOT',tmp_path)
    monkeypatch.setattr(stage,'source_signature',lambda:'current-source')
    (tmp_path/'hgb_refined').mkdir()
    (tmp_path/'data_ready.json').write_text(json.dumps(dict(rows=123)),encoding='utf8')
    (tmp_path/'hgb_refined/experts_complete.json').write_text(json.dumps(dict(
        source_signature='current-source',full_training_rows=123)),encoding='utf8')
    monkeypatch.setattr(stage,'main',lambda:pytest.fail('duplicate full fit'))
    stage.run_locked()
