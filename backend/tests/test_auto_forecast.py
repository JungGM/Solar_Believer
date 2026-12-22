from datetime import date, datetime, timedelta, timezone

from backend.app.auto_forecast import (AutoForecastInput, AutoForecastRun, AutoForecastOutput,
                                      latest_outputs, records, forecast_display)
from backend.app.models import Observation


def test_worker_ready_requires_recent_successful_heartbeat():
    from types import SimpleNamespace
    from backend.app.auto_forecast import worker_ready

    now = datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert worker_ready(SimpleNamespace(heartbeat_at=now, state={"state": "idle"}), now)
    assert not worker_ready(SimpleNamespace(heartbeat_at=now, state={"state": "error"}), now)
    assert not worker_ready(SimpleNamespace(heartbeat_at=now-timedelta(minutes=4), state={"state": "running"}), now)
    assert not worker_ready(None, now)


def test_latest_success_survives_failed_refresh_and_keeps_models_separate(factory,monkeypatch):
    monkeypatch.setattr("backend.app.auto_forecast.utcnow",lambda:datetime(2026,12,11,tzinfo=timezone.utc))
    target = date(2026,12,10)
    first = datetime(2026,12,9,15,tzinfo=timezone.utc)
    with factory.begin() as s:
        for i,(model,state) in enumerate([("Ver2_1","completed"),("Ver10_1","completed"),("Ver10_1","failed")]):
            sha = str(i)*64
            s.add(AutoForecastInput(sha256=sha,target_date=target,cutoff_at=first+timedelta(hours=i),payload={}))
            s.flush()
            s.add(AutoForecastRun(id=str(i),input_sha256=sha,model_sha256="a"*64,model_id=model,
                                  target_date=target,status=state,coverage={}))
            s.flush()
            if state=="completed":
                s.add(AutoForecastOutput(run_id=str(i),scope_id="p",source="ewp_solar",
                    predictions=[{"target_start":(first+timedelta(hours=h)).isoformat(),"prediction_raw":1000.} for h in range(24)]))
        s.add(Observation(source="ewp_solar",scope_id="p",kind="generation",record_key="actual",
                          observed_at=first,available_at=first,values={"generation_raw":0,"source_dataset":"15099650"},is_demo=False))
        s.add(Observation(source="ewp_solar",scope_id="p",kind="generation",record_key="positive",
                          observed_at=first+timedelta(hours=23),available_at=first,
                          values={"generation_raw":1000,"source_dataset":"15099650"},is_demo=False))
    with factory() as s:
        assert len(latest_outputs(s,target,"p"))==2
        result=records("p",s,target,None)
        assert result["model_id"]=="Ver10_1"
        assert result["run_id"]=="1"
        assert result["predicted_hours"]==24
        assert result["series"][0]["prediction"]==1
        assert result["series"][0]["actual"]==0
        assert result["series"][1]["actual"] is None
        assert records("p",s,target,"Ver2_1")["model_id"]=="Ver2_1"
        from backend.app.auto_forecast import compare
        compared=compare("p",s,target,"Ver2_1,Ver10_1")
        assert len(compared["models"])==2
        assert set(compared["series"][0]["predictions"])=={"Ver2_1","Ver10_1"}
        assert compared["paired_hours"]==2
        assert all(m["predicted_hours"]==24 for m in compared["models"])
        assert records("p",s,date(2026,12,11),None)["predicted_hours"]==0
        monkeypatch.setattr("backend.app.auto_forecast.utcnow",lambda:datetime(2026,12,25,tzinfo=timezone.utc))
        expired=records("p",s,target,None)
        assert expired["predicted_hours"]==0 and "최근 7일" in expired["exclusion_reason"]


def test_prediction_conversion_matches_measured_source_units():
    assert forecast_display("ewp_solar",2000)==2
    assert forecast_display("koen_solar",2000)==2000


def test_recent_eligibility_excludes_quality_holds_stopped_and_stale_plants():
    from backend.app.forecast_eligibility import exclusion_reason
    now = datetime(2026,12,11,tzinfo=timezone.utc)
    old = now-timedelta(days=8)
    assert exclusion_reason("other","p",now,now,now) is None
    assert "학습 제외" in exclusion_reason("koen_solar","KOEN_84S1",now,now,now)
    assert "운영 중지" in exclusion_reason("other","p",now,now,now,"stopped")
    assert "최근 7일 발전 실측 없음" in exclusion_reason("other","p",old,old,now)
    assert "양수" in exclusion_reason("other","p",now,None,now)
