import json
from pathlib import Path

from scripts.link_plant_locations import matches_for_registry


def test_weather_join_distinguishes_site_proxy_from_unresolved_identity():
    from scripts.link_plant_locations import weather_join_eligible

    evidence = {"coordinate_source": "https://official.example/location"}
    assert weather_join_eligible("site_representative", evidence)
    assert not weather_join_eligible("site_representative", {**evidence, "weather_join_eligible": False})
    assert not weather_join_eligible("site_candidate", evidence)
    assert not weather_join_eligible("legacy_unverified", evidence)
    assert not weather_join_eligible("provider_coordinates", {})


def test_superseded_weather_members_are_detached_without_deleting_history():
    from types import SimpleNamespace
    from scripts.collect_open_meteo import reconcile_reviewed_locations

    writes = []
    members = [{"source": "koen", "resource_id": r} for r in ("moved", "unknown")]
    def query(sql, params=None):
        if "to_regclass" in sql:
            return SimpleNamespace(fetchone=lambda: (True,))
        if sql.startswith("UPDATE"):
            writes.append((sql, params))
            return None
        rows = ([("koen", "moved", 35, 127, "provider_coordinates", {"coordinate_source": "official"})]
                if "FROM public.collector_resource_locations" in sql else [("old", 34, 126, members)])
        return SimpleNamespace(fetchall=lambda: rows)
    reconcile_reviewed_locations(SimpleNamespace(query=query))
    assert len(writes) == 1
    assert writes[0][1][0].obj == [{"source": "koen", "resource_id": "unknown"}]
    assert "open_meteo_locations" in writes[0][0]


def test_supplement_candidates_never_become_training_coordinates(tmp_path):
    rows = [("koen", "C003:1", "topsun1", "탑선태양광", {}),
            ("iwest", "경기도선부태양광|qcap=0.08", "sunbu", "경기도선부태양광", {})]
    points = {(p["source"], p["resource"]): p for p in matches_for_registry(rows, tmp_path)}
    assert points[("koen", "C003:1")]["status"] == "site_candidate"
    assert points[("koen", "C003:1")]["provenance"]["weather_join_eligible"] is False
    assert points[("iwest", "경기도선부태양광|qcap=0.08")]["status"] == "provider_coordinates"
    assert points[("iwest", "경기도선부태양광|qcap=0.08")]["latitude"] == 37.341719810


def test_reviewed_override_replaces_koen_legacy_and_preserves_original(tmp_path):
    metadata = {"provider_metadata": {"latitude": 35.2054, "longitude": 128.6412}}
    result = matches_for_registry([("koen", "85M1:1", "mg", "두산엔진MG", metadata)], tmp_path)
    point = result[0]
    assert point["status"] == "provider_coordinates"
    assert point["latitude"] == 35.21166807
    assert point["provenance"]["previous_location"]["longitude"] == 128.6412
    assert metadata["provider_metadata"]["latitude"] == 35.2054
    assert matches_for_registry([("koen", "85M1:2", "other", "두산엔진MG", {})], tmp_path) == []


def test_reviewed_catalog_has_unique_exact_identities_and_source_links():
    root = Path(__file__).resolve().parents[1] / "location_sources"
    points = json.loads((root / "reviewed_location_overrides_20261123.json").read_text(encoding="utf-8"))
    assert len({(p["source"], p["resource"]) for p in points}) == len(points)
    for point in points:
        assert 33 <= point["latitude"] <= 39.5
        assert 124 <= point["longitude"] <= 132
        assert point["provenance"]["coordinate_source"].startswith("https://")
        assert point["provenance"]["identity_source"].startswith("https://")


def test_weather_does_not_reuse_previous_coordinate_after_review(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import collect_open_meteo

    monkeypatch.setattr(collect_open_meteo, "ROOT", tmp_path)
    old = [{"source": "koen", "resource_id": r, "latitude": 34, "longitude": 126}
           for r in ("corrected", "site", "unverified")]
    reviews = [("koen", r, r, 35, 127, status, {"coordinate_source": "official"})
               for r, status in (("corrected", "provider_coordinates"),
                                 ("site", "site_candidate"), ("unverified", "legacy_unverified"))]

    def query(sql):
        if "to_regclass" in sql:
            return SimpleNamespace(fetchone=lambda: (True,))
        rows = ([(old,)] if "SELECT members" in sql else
                reviews if "FROM public.collector_resource_locations" in sql else [])
        return SimpleNamespace(fetchall=lambda: rows)

    result = collect_open_meteo.known_locations(SimpleNamespace(query=query))
    assert len(result) == 1
    assert (result[0]["latitude"], result[0]["longitude"]) == (35, 127)
    assert [m["resource_id"] for m in result[0]["members"]] == ["corrected"]


def test_provider_name_and_unit_must_both_match(tmp_path):
    folder = tmp_path / "location_sources"
    folder.mkdir()
    (folder / "kospo_15147894.csv").write_text(
        "발전소명,호기,위도,경도\n부산 신항 태양광,1,35.08466,128.8265\n", encoding="utf-8")
    records = [("kospo", "997G:1", "kospo:a", "한국남부발전(주)_부산신항 태양광발전실적", {}),
               ("kospo", "997G:2", "kospo:b", "한국남부발전(주)_부산신항 태양광발전실적", {}),
               ("kospo", "997Z:1", "kospo:c", "한국남부발전(주)_부산신항추가 태양광발전실적", {})]
    result = matches_for_registry(records, tmp_path)
    assert len(result) == 1
    assert result[0]["scope_id"] == "kospo:a"
    assert result[0]["status"] == "provider_coordinates"


def test_ambiguous_coordinates_are_not_automatically_linked(tmp_path):
    folder = tmp_path / "location_sources"
    folder.mkdir()
    (folder / "kospo_15147894.csv").write_text(
        "발전소명,호기,위도,경도\n부산 신항 태양광,1,35.08,128.82\n"
        "부산 신항 태양광,1,35.09,128.83\n", encoding="utf-8")
    assert matches_for_registry([("kospo", "a:1", "a", "부산신항태양광", {})], tmp_path) == []


def test_representative_points_remain_distinct_from_provider_coordinates(tmp_path):
    point = dict(source="iwest", resource="name|qcap=1", latitude=37, longitude=127,
                 status="site_representative", provenance={"coordinate_source": "https://example.org/source"})
    (tmp_path / "reviewed_site_locations.json").write_text(json.dumps([point]), encoding="utf-8")
    result = matches_for_registry([("iwest", "name|qcap=1", "a", "name", {})], tmp_path)
    assert result[0]["status"] == "site_representative"
    assert result[0]["provenance"] == point["provenance"]
    assert matches_for_registry([("iwest", "name|qcap=2", "b", "name", {})], tmp_path) == []
