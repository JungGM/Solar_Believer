from datetime import datetime, timezone, date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from scripts.run_auto_forecast import fingerprint, frame_for, target_dates, select_frame, validate_output


def test_horizon_crosses_korean_midnight():
    now=datetime(2026,12,11,16,tzinfo=timezone.utc)
    actual=datetime(2026,12,10,14,tzinfo=timezone.utc)
    assert target_dates(actual,now)==[date(2026,12,13),date(2026,12,12),date(2026,12,11),date(2026,12,10)]


def test_hour_end_join_keeps_missing_weather_and_selects_only_supported_plants():
    payload={"date":"2026-12-11","locations":[{"location_id":"loc","latitude":37.,"longitude":127.,
        "members":[{"scope_id":"plant"},{"scope_id":"unknown"}]}],"history":[],"weather":[]}
    for h in range(24):
        payload["weather"].append({"location_id":"loc","model":"jma_gsm","lead":1,
          "target_end":(pd.Timestamp("2026-12-11",tz="Asia/Seoul")+pd.Timedelta(hours=h+1)).isoformat(),
          "variables":{"temperature_2m":float(h),"cloud_cover":20.}})
    frame,history,_=frame_for(payload)
    assert frame.iloc[0].jma1_temperature_2m==0
    assert frame.iloc[23].jma1_temperature_2m==23
    assert frame.gfs1_cloud_cover.isna().all()
    model=SimpleNamespace(scales={"plant":1},experts={})
    selected,reasons=select_frame(model,"Ver2_1",frame,history)
    assert len(selected)==24 and "unknown" in reasons
    blocked,reasons=select_frame(model,"Ver2_1",frame,history,{"plant":"학습 제외","unknown":"운영 중지"})
    assert blocked.empty and reasons["plant"]=="학습 제외" and reasons["unknown"]=="운영 중지"
    selected,reasons=select_frame(model,"Ver3_1",frame,history)
    assert selected.empty and "GFS" in reasons["plant"]
    frame.loc[0,"jma1_cloud_cover"]=np.nan
    frame.loc[0,"jma1_temperature_2m"]=np.nan
    assert select_frame(model,"Ver2_1",frame,history)[0].empty


def test_output_cannot_be_partial_shifted_or_nonfinite():
    frame=pd.DataFrame({"scope_id":["p"]*24,"target_start":pd.date_range("2026-12-11",periods=24,freq="h",tz="UTC")})
    valid=frame.assign(prediction_raw=0.)
    validate_output(valid,frame)
    for bad in (valid.iloc[:-1],valid.assign(prediction_raw=np.nan),valid.assign(target_start=valid.target_start+pd.Timedelta(hours=1))):
        with pytest.raises(ValueError):
            validate_output(bad,frame)
    assert fingerprint({"a":1,"b":2})==fingerprint({"b":2,"a":1})
    assert fingerprint({"request_id":"new"})!=fingerprint({"request_id":"old"})


def test_worker_retries_database_startup_and_respects_existing_owner(monkeypatch):
    from contextlib import contextmanager
    from scripts import run_auto_forecast as worker

    attempts, sleeps = [], []

    @contextmanager
    def connect():
        attempts.append(True)
        if len(attempts) == 1:
            raise ConnectionError("Database still starting")
        yield SimpleNamespace(execute=lambda _: SimpleNamespace(fetchone=lambda: (False,)))

    monkeypatch.setattr(worker, "connect_postgres", connect)
    monkeypatch.setattr(worker.time, "sleep", sleeps.append)
    worker.serve(poll=15)
    assert len(attempts) == 2 and sleeps == [15]


def test_one_shot_database_failure_is_reported(monkeypatch):
    from scripts import run_auto_forecast as worker

    def unavailable():
        raise ConnectionError("Database unavailable")

    monkeypatch.setattr(worker, "connect_postgres", unavailable)
    with pytest.raises(ConnectionError):
        worker.serve(once=True)
