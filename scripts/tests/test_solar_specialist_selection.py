import numpy as np
import pandas as pd

from scripts.solar_specialist_selection import conditional_specialists


def case():
    n=40*20*4
    plants=np.tile(['A','B','C','D'],40*20)
    times=np.repeat(pd.date_range('2025-01-01',periods=40,freq='D',tz='Asia/Seoul'),80)
    cloudy=np.tile(np.repeat([True]+[False]*19,4),40)
    y=np.full(n,10.)
    baseline=y+2.
    specialist=np.where(cloudy,y-2.,y+2.5)
    predictions=np.column_stack([baseline,specialist,y+100.])
    return predictions,y,plants,times,cloudy


def test_overall_weaker_expert_is_kept_for_supported_opposite_bias_complement():
    P,y,plants,times,cloudy=case()
    keep,audit=conditional_specialists(P,y,plants,times,np.ones(len(y),bool),{'cloudy':cloudy},
        ['general','under_cloudy','hopeless'],existing=[0])
    assert keep==[1]
    assert audit['overall_wape_pct']['under_cloudy']>audit['overall_wape_pct']['general']
    assert audit['regimes']['cloudy']['opposite_signed_bias']
    assert audit['regimes']['cloudy']['half_mixture_condition_wape_pct']==0.
    assert audit['regimes']['cloudy']['candidate_condition_wape_pct']==20.
    from scripts.finalize_solar_feedback import greedy_members
    global_keep,_=greedy_members(P,y,plants,np.arange(len(y)),['general','under_cloudy','hopeless'])
    np.testing.assert_array_equal(global_keep,[0])


def test_short_or_ineligible_support_cannot_create_a_specialist():
    P,y,plants,times,cloudy=case()
    eligible=np.ones(len(y),bool);eligible[16:]=False
    keep,audit=conditional_specialists(P,y,plants,times,eligible,{'cloudy':cloudy},
        ['general','under_cloudy','hopeless'],existing=[0])
    assert keep==[]
    assert audit['regimes']['cloudy']['reason']=='insufficient_past_support'
