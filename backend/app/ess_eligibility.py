"""ESS candidates require continuous, recent, source-qualified measured generation."""
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select

from .collection import generation_display
from .generation_quality import generation_quality
from .models import Observation

KST = timezone(timedelta(hours=9))
REQUIRED_DAYS = 7
MAX_AGE_HOURS = 48
POLICY = {
    "version": "ess_continuous_actual_7d_v1",
    "required_days": REQUIRED_DAYS,
    "required_hours_per_day": 24,
    "max_actual_age_hours": MAX_AGE_HOURS,
    "label": "최근 7개 완료일 매일 24시간 유효 실측·양수 발전 확인, 마지막 실측 48시간 이내",
}


def continuous_actuals(session, candidates, now):
    """Keep latest revisions, distinct clock hours and each source separate.

    Providers can publish yesterday's data with a delay. The seven-day window
    may end yesterday or the day before; it must still pass the 48-hour check.
    Today's partial day never substitutes for a completed day. No imputation.
    """
    candidates = set(candidates)
    if not candidates:
        return {}
    today = now.astimezone(KST).date()
    first = datetime.combine(today - timedelta(days=REQUIRED_DAYS + 1), time.min, KST)
    rows = session.execute(select(Observation.source, Observation.scope_id, Observation.observed_at,
        Observation.values).where(Observation.kind == "generation", ~Observation.is_demo,
            Observation.scope_id.in_({scope for _, scope in candidates}),
            Observation.source.in_({source for source, _ in candidates}),
            Observation.observed_at >= first, Observation.observed_at <= now,
            Observation.available_at <= now).order_by(Observation.available_at, Observation.id))
    hours = {key: {} for key in candidates}
    for source, scope, at, values in rows:
        key = (source, scope)
        if key not in hours:
            continue
        at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at
        if at.minute or at.second or at.microsecond:
            continue
        display = generation_display(source, values) if isinstance(values, dict) else {}
        value = display.get("display_generation")
        # An invalid latest revision invalidates that hour, even if an older
        # revision was valid. Zeros are measurements; nulls/negative values are not.
        hours[key][at] = value if value is not None and value >= 0 and display["display_interval_hours"] == 1 else None
    results = {}
    for key, samples in hours.items():
        valid = {at: value for at, value in samples.items() if value is not None}
        last = max(valid, default=None)
        result = {"eligible": False, "reason": "최근 7개 완료일의 연속 실측 부족", "complete_days": 0,
                  "last_actual_at": last.isoformat() if last else None}
        results[key] = result
        if generation_quality(*key)["status"] in {"anomaly", "hold"}:
            result["reason"] = "발전 실측 품질 이상·보류"
            continue
        if last is None or last < now - timedelta(hours=MAX_AGE_HOURS):
            result["reason"] = "최근 48시간 유효 발전 실측 없음"
            continue
        days = {}
        for at, value in valid.items():
            days.setdefault(at.astimezone(KST).date(), []).append(value)
        for offset in (1, 2):
            end = today - timedelta(days=offset)
            window = [end - timedelta(days=i) for i in range(REQUIRED_DAYS)]
            complete = sum(len(days.get(day, [])) == 24 and any(v > 0 for v in days[day]) for day in window)
            result["complete_days"] = max(result["complete_days"], complete)
            if complete == REQUIRED_DAYS:
                result.update(eligible=True, reason=None, complete_hours=REQUIRED_DAYS * 24,
                              coverage_start=min(window).isoformat(), coverage_end=end.isoformat())
                break
    return results
