"""Link reviewed source/resource identities to locations without guessing coordinates.

Direct provider coordinates and site representative points remain distinguishable.
Unmatched installations remain in the registry and visible with unknown locations.
"""
import csv
import gzip
import hashlib
import json
import re
from pathlib import Path

from psycopg.types.json import Jsonb

from scripts.collect_public_history import ROOT, dump, now
from scripts.postgres_store import connect_postgres

SOURCES = ("koen", "kospo", "komipo", "iwest", "ewp")
LOCATION_DDL = """CREATE TABLE IF NOT EXISTS public.collector_resource_locations(
    source TEXT NOT NULL,resource TEXT NOT NULL,scope_id TEXT NOT NULL,
    latitude DOUBLE PRECISION NOT NULL CHECK(latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK(longitude BETWEEN -180 AND 180),
    status TEXT NOT NULL,provenance JSONB NOT NULL,updated_at TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY(source,resource))"""


def weather_join_eligible(status, provenance):
    """Reviewed site proxies may join grid weather; unresolved identities cannot."""
    return bool(provenance.get("coordinate_source") and provenance.get("weather_join_eligible", True)
                and status in {"provider_coordinates", "provider_coordinates_corrected", "site_representative"})


def normalized_name(name):
    name = re.sub(r"^한국남부발전\(주\)_", "", name)
    name = name.replace("태양광발전실적", "태양광")
    return re.sub(r"\s+", "", name)


def matches_for_registry(registry, directory):
    directory = Path(directory)
    kospo = {}
    path = directory / "location_sources/kospo_15147894.csv"
    if path.exists():
        for encoding in ("utf-8-sig", "cp949"):
            try:
                text = path.read_text(encoding=encoding)
                break
            except UnicodeDecodeError:
                continue
        for row in csv.DictReader(text.splitlines()):
            kospo.setdefault((normalized_name(row["발전소명"]), str(int(row["호기"]))), []).append(row)
    reviewed_path = directory / "reviewed_site_locations.json"
    reviewed = json.loads(reviewed_path.read_text(encoding="utf-8")) if reviewed_path.exists() else []
    reviewed = {(m["source"], m["resource"]): m for m in reviewed}
    # Versioned reviews override legacy coordinates even when persistent data
    # contains an older catalog. Bundled files also survive collector rebuilds.
    bundled = Path(__file__).resolve().parent / "location_sources"
    overrides = {}
    for path in sorted(bundled.glob("reviewed_location_overrides_*.json")):
        for point in json.loads(path.read_text(encoding="utf-8")):
            overrides[(point["source"], point["resource"])] = point
    result = []
    for source, resource, scope, name, metadata in registry:
        location = None
        if source == "ewp":
            known = metadata.get("location_metadata") or {}
            if known.get("latitude") and known.get("longitude"):
                location = dict(latitude=known["latitude"], longitude=known["longitude"],
                                status="provider_coordinates_corrected",
                                provenance={**known, "coordinate_source": known.get("source_url"),
                                            "accuracy": "provider_point; axis_labels_corrected"})
        elif source == "koen":
            known = metadata.get("provider_metadata") or {}
            if known.get("latitude") and known.get("longitude"):
                location = dict(latitude=float(known["latitude"]), longitude=float(known["longitude"]),
                                status="legacy_unverified", provenance={
                                    "coordinate_source": "koen_plants_meta.csv / KOEN_PLANT_MASTER",
                                    "accuracy": "legacy_coordinates_require_source_verification",
                                    "reviewed_at": "2026-11-23",
                                    "review_result": "unresolved_no_confirmed_coordinate_for_exact_resource",
                                    "review_note": "Official hourly dataset 15167614 has no coordinates. "
                                    "Inventory 15043277 supplies addresses only; exact resource coordinate remains unverified."})
        elif source == "kospo":
            core = normalized_name(name)
            # Explicit alias in the generation feed; no fuzzy name matching.
            core = core.replace("이천D(백사면B)", "백사면B")
            unit = str(int(resource.split(":")[-1]))
            candidates = kospo.get((core, unit), [])
            points = {(float(r["위도"]), float(r["경도"])) for r in candidates}
            if len(points) == 1:
                lat, lon = points.pop()
                location = dict(latitude=lat, longitude=lon, status="provider_coordinates",
                    provenance={"coordinate_source": "https://www.data.go.kr/data/15147894/fileData.do",
                                "match": "normalized_exact_name_and_unit",
                                "provider_name": candidates[0]["발전소명"], "provider_unit": unit,
                                "source_snapshot": "20260908"})
        if location is None:
            location = reviewed.get((source, resource))
        if (source, resource) in overrides:
            previous = location
            location = dict(overrides[(source, resource)])
            location["provenance"] = dict(location["provenance"])
            if previous:
                location["provenance"]["previous_location"] = previous
        if location:
            lat, lon = float(location["latitude"]), float(location["longitude"])
            if not (33 <= lat <= 39.5 and 124 <= lon <= 132):
                raise ValueError("Location outside expected Korean bounds")
            result.append(dict(source=source, resource=resource, scope_id=scope,
                               latitude=lat, longitude=lon, status=location["status"],
                               provenance=location["provenance"]))
    return result


def main():
    directory = ROOT / "data/source_catalogs"
    # Reviewed, credential-free source fixtures travel with the collector image.
    bundled = Path(__file__).resolve().parent / "location_sources"
    if not (directory / "reviewed_site_locations.json").exists():
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "reviewed_site_locations.json").write_bytes((bundled / "reviewed_site_locations.json").read_bytes())
    kospo = directory / "location_sources/kospo_15147894.csv"
    if not kospo.exists():
        kospo.parent.mkdir(parents=True, exist_ok=True)
        kospo.write_bytes((bundled / "kospo_15147894.csv").read_bytes())
    with connect_postgres() as conn:
        conn.execute(LOCATION_DDL)
        conn.execute("""CREATE TABLE IF NOT EXISTS public.collector_resource_location_audits(
            source TEXT NOT NULL,resource TEXT NOT NULL,document JSONB NOT NULL,
            updated_at TIMESTAMPTZ DEFAULT now(),PRIMARY KEY(source,resource))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS public.collector_location_sources(
            sha256 TEXT PRIMARY KEY,name TEXT NOT NULL,body_gzip BYTEA NOT NULL,
            received_at TIMESTAMPTZ DEFAULT now())""")
        for path in [directory / "reviewed_site_locations.json", *sorted((directory / "location_sources").glob("*")),
                     *sorted(bundled.glob("reviewed_location_overrides_*.json"))]:
            if not path.is_file():
                continue
            body = path.read_bytes()
            conn.execute("INSERT INTO public.collector_location_sources(sha256,name,body_gzip) VALUES(%s,%s,%s) "
                         "ON CONFLICT(sha256) DO NOTHING",
                         (hashlib.sha256(body).hexdigest(), path.name, gzip.compress(body, mtime=0)))
        registry = conn.execute("""SELECT source,resource,scope_id,name,metadata
            FROM public.collector_resource_registry WHERE source=ANY(%s)
            ORDER BY source,resource""", (list(SOURCES),)).fetchall()
        matches = matches_for_registry(registry, directory)
        registry_metadata = {(s, r): metadata for s, r, _, _, metadata in registry}
        for m in matches:
            if m["source"] == "koen":
                audit = dict(reviewed_at="2026-11-23",
                    previous_registered=registry_metadata[(m["source"], m["resource"])].get("provider_metadata"),
                    reviewed_location=m,
                    outcome="unresolved" if m["status"] in {"legacy_unverified", "site_candidate"}
                    else "replaced_with_sourced_point")
                conn.execute("""INSERT INTO public.collector_resource_location_audits(source,resource,document)
                    VALUES(%s,%s,%s) ON CONFLICT(source,resource) DO UPDATE
                    SET document=excluded.document,updated_at=now()""", (m["source"], m["resource"], Jsonb(audit)))
            conn.execute("""INSERT INTO public.collector_resource_locations
                (source,resource,scope_id,latitude,longitude,status,provenance)
                VALUES(%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(source,resource) DO UPDATE SET scope_id=excluded.scope_id,
                latitude=excluded.latitude,longitude=excluded.longitude,status=excluded.status,
                provenance=excluded.provenance,updated_at=now()""",
                tuple(m[k] for k in ("source", "resource", "scope_id", "latitude", "longitude", "status"))
                + (Jsonb(m["provenance"]),))
        locations = {(m["source"], m["resource"]): m for m in matches}
        conn.execute("""CREATE OR REPLACE VIEW public.collector_training_locations AS
            SELECT r.source,r.resource,r.scope_id,r.name,
                   l.latitude,l.longitude,coalesce(l.status,'missing') AS coordinate_status,
                   coalesce(l.provenance,'{}'::jsonb) AS coordinate_provenance,
                   coalesce(l.provenance->>'coordinate_source' IS NOT NULL
                   AND coalesce((l.provenance->>'weather_join_eligible')::boolean,true)
                   AND l.status IN ('provider_coordinates','provider_coordinates_corrected','site_representative'),false)
                   AS weather_join_eligible
            FROM public.collector_resource_registry r
            LEFT JOIN public.collector_resource_locations l USING(source,resource)
            WHERE r.source IN ('koen','kospo','komipo','iwest','ewp')
            AND (r.source!='iwest' OR r.metadata->>'is_solar_by_name'='true')""")
        report = dict(updated_at_utc=now(), sources={})
        for source in SOURCES:
            entries = [r for r in registry if r[0] == source
                       and (source != "iwest" or r[4].get("is_solar_by_name") is True)]
            linked = [locations[(s, r)] for s, r, *_ in entries if (s, r) in locations]
            report["sources"][source] = dict(total=len(entries), mapped=len(linked),
                statuses={status: sum(m["status"] == status for m in linked)
                          for status in sorted({m["status"] for m in linked})},
                unmapped=[dict(resource=r, name=n) for s, r, _, n, _ in entries if (s, r) not in locations])
        report["additional_non_solar_locations"] = [m for m in matches
            if m["source"] == "iwest"
            and not registry_metadata[(m["source"], m["resource"])].get("is_solar_by_name")]
    dump(ROOT / "data/source_catalogs/location_mapping_status.json", report)
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
