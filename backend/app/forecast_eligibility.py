"""Shared live-forecast eligibility for inference and web display."""
from datetime import timedelta

from sqlalchemy import case, func, select, text

from .collection import has_table
from .dashboard import aware
from .generation_quality import generation_quality, SOURCES
from .models import Observation

RECENT_DAYS = 7


def exclusion_reason(source, scope_id, last_actual, last_positive, now, operational_status=None):
    if generation_quality(source,scope_id)["status"] in {"anomaly","hold"}:
        return "학습 제외·보류 발전소 · 자동 예측 제외"
    if operational_status in {"stopped","inactive","closed","retired","운영중지","운영 중지","폐지"}:
        return "운영 중지 발전소 · 자동 예측 제외"
    if last_actual is None or aware(last_actual) < now-timedelta(days=RECENT_DAYS):
        return "최근 7일 발전 실측 없음 · 자동 예측 제외"
    if last_positive is None or aware(last_positive) < now-timedelta(days=RECENT_DAYS):
        return "최근 7일 양수 발전 실측 없음 · 운영 확인 전 예측 제외"
    return None


def eligibility(session, now):
    rows = session.execute(select(Observation.source,Observation.scope_id,
        func.max(Observation.observed_at),
        func.max(case((Observation.values["generation_raw"].as_float() > 0,Observation.observed_at))))
        .where(Observation.kind == "generation",~Observation.is_demo,
               Observation.observed_at >= now-timedelta(days=RECENT_DAYS),
               Observation.observed_at <= now,Observation.available_at <= now)
        .group_by(Observation.source,Observation.scope_id)).all()
    recent = {(source,scope):(last,positive) for source,scope,last,positive in rows}
    states = {}
    if has_table(session,"collector_resource_registry"):
        for source,scope,metadata in session.execute(text("SELECT source,scope_id,metadata FROM collector_resource_registry")):
            state = metadata.get("operational_status") or metadata.get("operation_status")
            states[(SOURCES.get(source,source),scope)] = state
    return {key:exclusion_reason(*key,*recent.get(key,(None,None)),now,states.get(key))
            for key in set(recent)|set(states)}
