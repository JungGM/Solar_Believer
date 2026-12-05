"""Training-only credibility weights. Never changes evaluation denominators."""
import numpy as np
import pandas as pd


def plant_loss_reliability(plants,y,times,minimum_active_days=90):
    """Temper noisy inverse-energy loss weights before a plant has 90 active days.

    Counts only positive-generation days in supplied TRAINING rows. Every
    positive-energy plant retains positive weight; no training labels dropped.
    Zero-only plants already have zero WAPE weight and an explicit zero rule.
    """
    dates=pd.DatetimeIndex(pd.to_datetime(times,utc=True)).tz_convert("Asia/Seoul").normalize()
    table=pd.DataFrame(dict(plant=np.asarray(plants),day=dates,positive=np.asarray(y)>0))
    active=table.loc[table.positive].groupby("plant").day.nunique().to_dict()
    return {p:min(1.,active.get(p,0)/minimum_active_days) for p in set(plants)}
