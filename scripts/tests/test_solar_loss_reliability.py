import numpy as np
import pandas as pd

from scripts.solar_loss_reliability import plant_loss_reliability


def test_credibility_counts_active_training_days_not_zero_records():
    dates=pd.date_range("2024-01-01",periods=100,freq="D",tz="Asia/Seoul")
    plants=np.repeat(["established","sparse","zero"],100)
    times=pd.DatetimeIndex(np.tile(dates,3))
    y=np.r_[np.ones(100),[1.],np.zeros(99),np.zeros(100)]
    weights=plant_loss_reliability(plants,y,times)
    assert weights=={"established":1.,"sparse":1/90,"zero":0.}
    assert len(y)==300  # Reliability changes weights; no rows are removed.


def test_reliability_uses_only_supplied_training_period():
    dates=pd.date_range("2024-01-01",periods=120,freq="D",tz="UTC")
    before=plant_loss_reliability(np.repeat("P",30),np.ones(30),dates[:30])
    assert before["P"]==1/3
    later=plant_loss_reliability(np.repeat("P",120),np.ones(120),dates)
    assert later["P"]==1.
    assert before["P"]==1/3
