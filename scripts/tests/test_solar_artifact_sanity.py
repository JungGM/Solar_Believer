import hashlib

import numpy as np
import pandas as pd
import pytest

from scripts.solar_artifact_sanity import convergence_sanity,spread_training_sample


def test_numerically_tiny_positive_outputs_are_rejected_as_full_fit_collapse():
    X=pd.DataFrame(dict(solar_elevation=np.full(200,30.)))
    labels=pd.DataFrame(dict(scope_id=['P']*200,generation_raw=np.ones(200)))
    for prediction in (np.zeros(200),np.full(200,1e-30)):
        result=convergence_sanity(X,labels,prediction,{'P':1.})
        assert not result['admitted_for_final']
        assert result['training_sample_macro_plant_wape_pct']==100.
    assert convergence_sanity(X,labels,np.ones(200),{'P':1.})['admitted_for_final']
    labels['generation_raw']=0.
    assert convergence_sanity(X,labels,np.zeros(200),{'P':1.})['admitted_for_final']


def test_spread_sample_uses_aligned_positions_without_selecting_by_labels(tmp_path):
    (tmp_path/'snapshot').mkdir()
    pd.DataFrame(dict(solar_elevation=np.arange(13))).to_parquet(tmp_path/'features.parquet',row_group_size=4)
    pd.DataFrame(dict(patch_power_lag96=np.arange(13)+30)).to_parquet(tmp_path/'power_context.parquet',row_group_size=5)
    labels=pd.DataFrame(dict(scope_id=['P']*13,generation_raw=np.arange(13)*100))
    labels.to_parquet(tmp_path/'snapshot/dataset.parquet',row_group_size=3)
    X,y=spread_training_sample(tmp_path,True,sample_rows=5)
    np.testing.assert_array_equal(X.solar_elevation,[0,3,6,9,12])
    np.testing.assert_array_equal(X.patch_power_lag96,[30,33,36,39,42])
    np.testing.assert_array_equal(y.generation_raw,[0,300,600,900,1200])
    assert 'generation_raw' not in X


def test_grossly_failed_full_fit_is_rejected_even_when_outputs_are_finite_and_nonzero():
    X=pd.DataFrame(dict(solar_elevation=np.full(200,30.)))
    labels=pd.DataFrame(dict(scope_id=np.repeat([f'P{i}' for i in range(10)],20),generation_raw=np.ones(200)))
    scales={p:1. for p in labels.scope_id.unique()}
    for values in (np.full(200,.001),np.full(200,100.)):
        result=convergence_sanity(X,labels,values,scales)
        assert not result['admitted_for_final']
        assert result['rejection_reason']=='full_fit_training_sample_median_wape_at_least_95pct'


def test_final_bundle_excludes_failed_model_by_binary_sha_without_changing_saved_oof(tmp_path,monkeypatch):
    import scripts.finalize_solar_feedback as engine
    folder=tmp_path/'architectures';folder.mkdir()
    records=[]
    for i,admit in enumerate((True,False)):
        raw=f'model{i}'.encode();(folder/f'full_expert{i}.joblib').write_bytes(raw)
        records.append(dict(sha256=hashlib.sha256(raw).hexdigest(),admitted_for_final=admit,
            rejection_reason=None if admit else 'full_fit_effectively_zero_on_positive_daylight'))
    monkeypatch.setattr(engine,'read',lambda path:dict(models=records))
    keep,rejected=engine.admitted_columns(folder,[dict(spec=dict(name='healthy')),dict(spec=dict(name='failed'))])
    assert keep==[0] and rejected[0]['name']=='failed'
    records[0].pop('admitted_for_final')
    with pytest.raises(ValueError,match='admission is missing'):
        engine.admitted_columns(folder,[dict(spec=dict(name='healthy'))])
