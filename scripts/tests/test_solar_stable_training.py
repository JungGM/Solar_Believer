import importlib
import json
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import scripts.train_solar_stable_architectures as stable


class FixtureExpert:
    def __init__(self,spec,X,y,plants,times):
        self.spec=dict(spec);self.fitted_rows=len(y);self.training_rows=len(y)
        self.training_end=str(times.max());self.scales={p:1. for p in set(plants)}
    def predict(self,X,plants):
        return X.signal.to_numpy()+2.


@pytest.mark.parametrize('backend',['directml','cpu'])
def test_stabilized_search_uses_past_folds_and_full_rows_then_resumes_without_refitting(tmp_path,monkeypatch,backend):
    monkeypatch.setitem(sys.modules,'torch_directml',SimpleNamespace(device_count=lambda:1,
        device_name=lambda i:'AMD RX 5500',device=lambda i:'cpu'))
    trainer=importlib.import_module('scripts.train_solar_patch_final')
    monkeypatch.setattr(trainer,'OUT',trainer.OUT)
    monkeypatch.setattr(trainer,'PatchSolarExpert',trainer.PatchSolarExpert)
    times=list(pd.date_range('2024-10-01',periods=48,freq='h',tz='UTC'))
    for year in (2025,2026):
        for month in (1,4,7,10):
            times+=list(pd.date_range(f'{year}-{month:02d}-01',periods=24,freq='h',tz='UTC'))
    signal=np.sin(np.arange(len(times)*2)/10)
    frame=pd.DataFrame(dict(scope_id=np.tile(['A','B'],len(times)),target_start=np.repeat(times,2),
        generation_raw=2+signal))
    X=pd.DataFrame(dict(signal=signal))
    root=tmp_path/'run';report=tmp_path/'report';report.mkdir();(root/'snapshot').mkdir(parents=True)
    (root/'snapshot/snapshot.json').write_text('{"sha256":"fixture"}',encoding='utf8')
    monkeypatch.setattr(stable,'ROOT',root);monkeypatch.setattr(stable,'REPORT',report)
    monkeypatch.setattr(stable,'load',lambda:(frame,X,(frame.target_start.dt.year==2026).to_numpy(),None))
    monkeypatch.setattr(stable,'build_bank',lambda:None)
    monkeypatch.setattr(stable,'evaluation_cohort',lambda f:(np.ones(len(f),dtype=bool),{}))
    specs=stable.configurations()
    chosen=[next(s for s in specs if s['architecture']==a) for a in ('resnet','mlp')]
    monkeypatch.setattr(stable,'configurations',lambda:chosen)
    monkeypatch.setattr(trainer,'fit',lambda spec,X,y,plants,times,bank,device,full=False:FixtureExpert(spec,X,y,plants,times))
    stable.main(backend)
    result=json.loads((root/'architectures_stable/experts_complete.json').read_text(encoding='utf8'))
    assert result['full_training_rows']==len(frame)
    assert result['training_backend']==backend
    receipts=list((root/'architectures_stable').glob('full_expert*.json'))
    assert len(receipts)==2
    assert all(json.loads(p.read_text(encoding='utf8'))['fitted_rows']==len(frame) for p in receipts)
    assert all(json.loads(p.read_text(encoding='utf8'))['training_device'].startswith('CPU' if backend=='cpu' else 'AMD')
               for p in receipts)
    for path in (root/'architectures_stable').glob('*_202?Q?.json'):
        r=json.loads(path.read_text(encoding='utf8'));year,q=path.stem.rsplit('_',1)[1].split('Q')
        start=pd.Timestamp(year=int(year),month=int(q)*3-2,day=1,tz='Asia/Seoul')
        assert pd.Timestamp(r['training_end'])<start-pd.Timedelta(hours=96)
    def forbid(*args,**kwargs):
        raise AssertionError('Completed matching checkpoints must not be refitted')
    monkeypatch.setattr(trainer,'fit',forbid)
    stable.main(backend)


def test_completed_cpu_search_is_reused_by_default_launcher_without_backend_relabel(tmp_path,monkeypatch):
    monkeypatch.setattr(stable,'ROOT',tmp_path)
    monkeypatch.setattr(stable,'source_signature',lambda backend:'source-'+backend)
    (tmp_path/'architectures_stable').mkdir()
    (tmp_path/'data_ready.json').write_text(json.dumps(dict(rows=123)),encoding='utf8')
    marker=tmp_path/'architectures_stable/experts_complete.json'
    marker.write_text(json.dumps(dict(source_signature='source-cpu',full_training_rows=123,
        training_backend='cpu')),encoding='utf8')
    monkeypatch.setattr(stable,'main',lambda backend:pytest.fail('duplicate neural fitting'))
    stable.run_locked('directml')
    assert json.loads(marker.read_text(encoding='utf8'))['training_backend']=='cpu'
