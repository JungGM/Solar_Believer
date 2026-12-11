# Imported fixtures are intentionally used as function parameters.
# ruff: noqa: F811
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import select

from backend.app.generation_quality import CATALOG, ENTRIES, generation_quality
from backend.app.models import Observation, Plant
from backend.app.prediction_lab import experiment_header
from backend.tests.test_collection import client  # noqa: F401
from scripts.export_generation_quality_catalog import build_catalog


def test_catalog_matches_review_and_keeps_zero_only_holds_separate():
    assert CATALOG == build_catalog()
    assert Counter(p["status"] for p in ENTRIES.values()) == {"anomaly": 36, "hold": 2, "not_flagged": 76}
    assert generation_quality("koen_solar", "KOEN_85M1")["status"] == "anomaly"
    assert generation_quality("koen", "KOEN_85M1")["status"] == "anomaly"
    assert generation_quality("kospo_solar", "KOEN_85M1")["status"] == "unreviewed"
    assert generation_quality(None, "KOEN_85M1")["status"] == "anomaly"
    assert generation_quality(None, "unknown")["status"] == "unreviewed"
    assert generation_quality("komipo_solar", "komipo:0304284afafcd30a506afb88")["status"] == "hold"
    assert generation_quality("koen_solar", "KOEN_9973")["status"] == "not_flagged"
    assert generation_quality("koen_solar", "unknown")["review"] is None
    # API callers cannot mutate the shared classifications.
    quality = generation_quality("koen_solar", "KOEN_85M1")
    quality["reason_codes"].clear()
    assert generation_quality("koen_solar", "KOEN_85M1")["reason_codes"]
    assert (Path(__file__).parents[1] / "app/generation_quality_catalog.json").is_file()


def test_quality_propagates_to_history_records_and_map_without_changing_values(factory, client):
    at = datetime(2026, 1, 1, 3, tzinfo=timezone.utc)
    raw = {"generation_raw": 0, "unit_status": "unverified"}
    with factory.begin() as session:
        session.add(Plant(id="KOEN_85M1", name="품질 점검 발전기", capacity_kw=100,
                          generation_source="koen_solar", smp_zone="land"))
        session.add_all([
            Observation(source=source, record_key=source, scope_id="KOEN_85M1", kind="generation",
                        observed_at=at, available_at=at, collected_at=at, values=raw)
            for source in ("koen_solar", "kospo_solar")
        ])
    plant = client.get("/api/v1/workspace/plants").json()["plants"][0]
    assert plant["status"] == "anomaly"
    assert plant["collection_status"] == "stale"
    assert plant["data_quality"]["label"] == "이상데이터"
    assert plant["data_quality"]["reasons"]
    assert plant["stored_rows"] == 1
    for path in ("records?kind=generation&date=2026-01-01",
                 "generation-map?date=2026-01-01&hour=12"):
        response = client.get("/api/v1/collection/" + path)
        assert response.status_code == 200
        records = {r["source"]: r for r in response.json()["records"]}
        assert records["koen_solar"]["data_quality"] == plant["data_quality"]
        assert records["kospo_solar"]["data_quality"]["status"] == "unreviewed"
        assert records["koen_solar"]["values"]["display_generation"] == 0
    with factory() as session:
        rows = session.scalars(select(Observation)).all()
        assert len(rows) == 2
        assert all(r.values == raw for r in rows)
    # Round-trip JSON so no non-serializable catalog data leaks to future consumers.
    assert json.loads(json.dumps(plant["data_quality"])) == plant["data_quality"]


def test_existing_experiment_exposes_current_quality_without_rewriting_frozen_plant():
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    frozen = {"name": "발전기", "source": "koen", "id": "KOEN_85M1"}
    run = SimpleNamespace(id="old-run", scope_id="KOEN_85M1", plant=frozen,
                          target_date=at.date(), input_mode="archive", status="completed",
                          cutoff_at=at, created_at=at, started_at=at, finished_at=at,
                          input_sha256="sha", error=None, configuration={"model_ids": ["Ver1_1"]})
    result = experiment_header(run)
    assert result["plant"]["data_quality"]["status"] == "anomaly"
    assert "data_quality" not in frozen
    del frozen["source"]
    assert experiment_header(run)["plant"]["data_quality"]["status"] == "anomaly"
