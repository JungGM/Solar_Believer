"""Shared, source-qualified plant-history QC; never rewrites raw measurements."""
import json
from copy import deepcopy
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("generation_quality_catalog.json").read_text(encoding="utf-8"))
ENTRIES = {(p["source"], p["scope_id"]): p for p in CATALOG["plants"]}
# Explicit classification requests are separate from the historical QC audit.
OVERRIDES = {
    ("iwest_generation", scope): {
        "status": "anomaly", "reason_codes": ["non_solar_fuel_cell_resource"],
        "affected_months": [],
        "review": {"classification_basis": "user_requested", "note": "연료전지 자원을 태양광 데이터 이상 항목으로 분류"},
    }
    for scope in ("iwest:c0a6909004df752181b81cc0", "iwest:54e37c628643043ad4abf1eb")
}
REASONS = {
    "non_solar_fuel_cell_resource": "연료전지 자원 · 태양광 발전량 데이터로 사용하지 않음",
    "prior_hourly_contract_failure_preserved": "기존 시간별 발전량 해석 문제 미해결",
    "solar_night_generation_time_contract_unresolved": "야간 발전량 비중 이상 · 시간 기준 확인 필요",
    "monthly_generation_time_contract_unresolved": "일부 월의 발전량 시간 분포 이상",
    "one_clock_hour_energy_concentration": "특정 시각에 발전량 집중",
    "daily_one_hour_reporting_pattern": "하루 발전량이 한 시간에 집중되는 기록 패턴",
    "zero_only_no_operational_response_hold": "양수 실측 없이 0만 기록 · 학습 보류",
}
LABELS = {"anomaly": "이상데이터", "hold": "학습 보류", "not_flagged": "점검 시 이상 분류 없음",
          "unreviewed": "품질 미점검"}
SOURCES = {"koen": "koen_solar", "kospo": "kospo_solar", "komipo": "komipo_solar",
           "iwest": "iwest_generation", "ewp": "ewp_solar"}


def generation_quality(source, scope_id):
    entry = OVERRIDES.get((SOURCES.get(source, source), scope_id)) or ENTRIES.get((SOURCES.get(source, source), scope_id))
    # Legacy model/experiment metadata omitted source. Resolve only an exact,
    # unique reviewed scope ID; an explicit different source must never match.
    if source is None:
        matches = [p for (_, scope), p in {**ENTRIES, **OVERRIDES}.items() if scope == scope_id]
        entry = matches[0] if len(matches) == 1 else None
    status = entry["status"] if entry else "unreviewed"
    return {
        "status": status, "label": LABELS[status], "classification_scope": "plant_history",
        "reason_codes": list(entry["reason_codes"]) if entry else [],
        "reasons": [REASONS[code] for code in entry["reason_codes"]] if entry else [],
        "affected_months": list(entry["affected_months"]) if entry else [],
        "review": deepcopy(entry["review"]) if entry and "review" in entry else
            {k: deepcopy(v) for k, v in CATALOG.items() if k != "plants"} if entry else None,
    }


def annotate_generation_quality(item):
    """Keep collection freshness separately; anomaly takes display priority."""
    quality = generation_quality(item["source"], item["id"])
    item["data_quality"] = quality
    item["collection_status"] = item["status"]
    if quality["status"] == "anomaly":
        item["status"] = "anomaly"
