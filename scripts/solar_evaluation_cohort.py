"""Eligibility based on source history before each validation origin, not errors."""
import numpy as np
import pandas as pd

from scripts.solar_validation import quarter_windows


POLICY = dict(minimum_observed_days=90, minimum_hours_per_observed_day=18, embargo_hours=48,
              short_history_used_for_training=True, short_history_in_primary_score=False)


def eligible_plants(frame, start):
    cutoff = pd.Timestamp(start)-pd.Timedelta(hours=POLICY["embargo_hours"])
    history = frame.loc[frame.target_start < cutoff, ["scope_id","target_start"]].copy()
    history["day"] = history.target_start.dt.tz_convert("Asia/Seoul").dt.date
    hours = history.groupby(["scope_id","day"]).target_start.nunique()
    days = hours[hours >= POLICY["minimum_hours_per_observed_day"]].groupby(level=0).size()
    return set(days[days >= POLICY["minimum_observed_days"]].index), days.to_dict()


def evaluation_cohort(frame):
    mask = np.zeros(len(frame),dtype=bool)
    folds = []
    for a,b in quarter_windows("2023-01-01"):
        eligible, days = eligible_plants(frame,a)
        target = ((frame.target_start >= a)&(frame.target_start < b)).to_numpy()
        accepted = target & frame.scope_id.isin(eligible).to_numpy()
        mask |= accepted
        scopes = sorted(set(frame.scope_id[target]))
        folds.append(dict(start=a,end_exclusive=b,scored_rows=int(accepted.sum()),
            excluded_rows=int((target & ~accepted).sum()),
            scored_plants=sorted(set(frame.scope_id[accepted])),
            excluded_plants=[dict(scope_id=p,observed_training_days=int(days.get(p,0)),
                reason="fewer_than_90_observed_days_before_48h_embargo") for p in scopes if p not in eligible]))
    return mask, dict(policy=POLICY,folds=folds)
