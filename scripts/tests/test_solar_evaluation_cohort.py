import pandas as pd
import pytest

from scripts.solar_evaluation_cohort import eligible_plants, evaluation_cohort


@pytest.fixture(autouse=True)
def isolated_collector_database():
    yield


def test_history_gate_counts_observed_days_and_respects_48h_embargo():
    dates = pd.date_range("2023-12-31",periods=90*24,freq="h",tz="Asia/Seoul")
    parts = []
    for plant, selected in [("enough",dates),("short",dates[24:]),
                            ("18h",dates[dates.hour<18]),("17h",dates[dates.hour<17])]:
        parts.append(pd.DataFrame(dict(scope_id=plant,target_start=selected)))
    # Extra observations after the cutoff may not promote the short-history site.
    parts.append(pd.DataFrame(dict(scope_id="short",target_start=pd.date_range("2024-03-30",periods=48,freq="h",tz="Asia/Seoul"))))
    f = pd.concat(parts,ignore_index=True)
    allowed, days = eligible_plants(f,pd.Timestamp("2024-04-01",tz="Asia/Seoul"))
    assert allowed == {"enough","18h"}
    assert days["short"] == 89
    f = pd.concat([f,pd.DataFrame(dict(scope_id=["enough","short"],
        target_start=[pd.Timestamp("2024-04-01",tz="Asia/Seoul")]*2))],ignore_index=True)
    mask, report = evaluation_cohort(f)
    assert mask[-2:].tolist() == [True,False]
    assert report["policy"]["short_history_used_for_training"]
