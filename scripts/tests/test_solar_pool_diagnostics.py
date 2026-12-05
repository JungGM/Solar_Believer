import numpy as np

from scripts.solar_pool_diagnostics import raw_convex_pool_diagnostics
from scripts.solar_validation import macro_wape


def test_convex_hindsight_bound_does_not_claim_a_predictable_model_score():
    P=np.array([[0.,2.],[1.,2.],[4.,7.]])
    y=np.array([1.,3.,2.])
    plants=np.array(["a","a","b"])
    result=raw_convex_pool_diagnostics(P,y,plants,["low","high"])
    # Plant a: 1/4=25%; plant b: 2/2=100%; equal-plant mean 62.5%.
    assert result["raw_convex_hull_wape_lower_bound_pct"]==62.5
    assert result["target_labels_used"] and not result["deployable_score"]
    rng=np.random.default_rng(12)
    for _ in range(20):
        w=rng.random(P.shape)
        w/=w.sum(axis=1,keepdims=True)
        score=macro_wape(plants,y,(P*w).sum(axis=1))["macro_plant_wape_pct"]
        assert score>=62.5
