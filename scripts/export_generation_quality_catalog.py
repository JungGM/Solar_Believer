"""Package reviewed generation classifications for the web API (no DB writes)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/reports/generation_quality_v10"
TARGET = ROOT / "backend/app/generation_quality_catalog.json"
SOURCES = {"koen": "koen_solar", "kospo": "kospo_solar", "komipo": "komipo_solar",
           "iwest": "iwest_generation", "ewp": "ewp_solar"}


def build_catalog():
    summary = json.loads((REPORT / "summary.json").read_text(encoding="utf-8"))
    inventory = json.loads((REPORT / "plant_inventory.json").read_text(encoding="utf-8"))
    snapshot = summary["source_snapshot"]
    return {
        "version": "generation_quality_v10",
        "evidence": "docs/reports/generation_quality_v10/RESULTS.md",
        "snapshot_at": snapshot["db_snapshot_at"],
        "reviewed_start": snapshot["start"],
        "reviewed_end_exclusive": snapshot["end_exclusive"],
        "plants": [{"scope_id": p["scope_id"], "source": SOURCES[p["source"]],
                    "status": "hold" if p["zero_only"] else "anomaly" if p["excluded"] else "not_flagged",
                    "reason_codes": p["reasons"],
                    "affected_months": [m["month"] for m in p["monthly_time_contract_failures"]]}
                   for p in inventory],
    }


if __name__ == "__main__":
    TARGET.write_text(json.dumps(build_catalog(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(TARGET)
