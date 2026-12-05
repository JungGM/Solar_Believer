import numpy as np
import pytest
import torch

from scripts.solar_architecture_models import SolarArchitectureNetwork
from scripts.solar_diverse_experts import DiverseSolarExpert
from scripts.tests.test_solar_spatial_residual import sample


@pytest.mark.parametrize("family,parameter,value",[("xgboost","depth",4),("catboost","depth",5),
    ("extra_trees","depth",12),("random_forest","depth",10),("hist_gradient_boosting","leaves",31)])
def test_diverse_models_preserve_missingness_scale_and_batch_invariance(family,parameter,value):
    frame,X,_,_=sample(100)
    for key in ["jma1_cloud_cover_low","jma1_cloud_cover_high","gfs1_relative_humidity_2m","gfs1_precipitation"]:
        X[key]=.1
    X["history_raw_p99"]=np.linspace(5.,40.,len(X))
    expert=DiverseSolarExpert(dict(name="test",family=family,features="compact",**{parameter:value}),threads=1).fit(
        X,frame.generation_raw,frame.scope_id.to_numpy(),frame.target_start)
    prediction=expert.predict(X,frame.scope_id)
    X["context_location"]="L"
    X["context_hour"]=0
    X["patch_power_lag96"]=10.
    np.testing.assert_allclose(prediction,expert.predict(X,frame.scope_id),rtol=1e-5,atol=1e-5)
    assert np.isfinite(prediction).all() and (prediction>=0).all()
    indices=np.arange(0,len(X),13)
    np.testing.assert_allclose(prediction[indices],expert.predict(X.iloc[indices],frame.scope_id.iloc[indices]),rtol=1e-5,atol=1e-5)
    assert expert.fitted_rows==len(X)


@pytest.mark.parametrize("architecture",["gru","tcn","mlp","resnet"])
def test_additional_neural_architectures_backpropagate_and_are_batch_independent(architecture):
    torch.set_num_threads(1)
    torch.manual_seed(20261205)
    model=SolarArchitectureNetwork(20,3,dict(architecture=architecture,width=16,dropout=.1))
    seq=torch.randn(12,24,26)
    static=torch.randn(12,20)
    plants=torch.zeros(12,dtype=torch.int64)
    model(seq,static,plants).sum().backward()
    assert sum(float(p.grad.abs().sum()) for p in model.parameters() if p.grad is not None)>0
    model.eval()
    with torch.no_grad():
        full=model(seq,static,plants)
        small=model(seq[[2,5,8]],static[[2,5,8]],plants[[2,5,8]])
    torch.testing.assert_close(full[[2,5,8]],small,rtol=1e-5,atol=1e-6)
