"""Collect the complete EWP ODCloud snapshot into PostgreSQL; retain raw responses.

File-backed data is refreshed daily, not presented as real-time telemetry.
Names are source identities until the provider publishes stable installation IDs.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from psycopg.types.json import Jsonb

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector_credentials import get_api_key
from scripts.collect_public_history import Download, ROOT, dump, now, record_identity
from scripts.postgres_ingest import execute, identity, numeric

SWAGGER_URL = "https://infuser.odcloud.kr/oas/docs?namespace=15099650/v1"
API_ORIGIN = "https://api.odcloud.kr/api"
SOURCE_URL = "https://www.data.go.kr/data/15099650/fileData.do"


def coordinates(row):
    """Correct only an unambiguous axis reversal; otherwise keep location unknown."""
    lat, lon = numeric(row.get("위도")), numeric(row.get("경도"))
    if lat is None or lon is None:
        return None, None, "missing_or_invalid"
    if 33 <= lat <= 39.5 and 124 <= lon <= 132:
        return lat, lon, "provider_coordinates"
    if 124 <= lat <= 132 and 33 <= lon <= 39.5:
        return lon, lat, "swapped_provider_axis_labels"
    return None, None, "outside_expected_korea_bounds"


def plant_metadata(rows):
    groups = {}
    for row in rows:
        name = str(row["발전기명"]).strip()
        if not name:
            raise ValueError("Empty provider installation name")
        groups.setdefault(name, []).append(row)
    result = []
    for resource, history in sorted(groups.items()):
        latest_day = max(r["날짜"] for r in history)
        latest = [r for r in history if r["날짜"] == latest_day]
        signatures = {(r.get("위도"), r.get("경도"), r.get("설비용량(MW)")) for r in latest}
        if len(signatures) != 1:
            raise ValueError("Ambiguous installation metadata for latest date")
        row = latest[0]
        lat, lon, status = coordinates(row)
        capacity = numeric(row.get("설비용량(MW)"))
        if capacity is None or capacity <= 0:
            raise ValueError("Invalid provider capacity")
        # This source publishes no market-zone identifier. Restrict registration
        # to clearly mainland coordinates; unknown/Jeju assets need explicit mapping.
        zone = "land" if lat is not None and lat >= 34 else None
        scope, _, _ = identity("ewp", resource, row)
        result.append(dict(resource=resource, scope_id=scope, name=resource,
                           capacity_kw=capacity * 1000, latitude=lat, longitude=lon,
                           smp_zone=zone, metadata_date=latest_day,
                           coordinate_status=status, latitude_raw=row.get("위도"),
                           longitude_raw=row.get("경도"), source_url=SOURCE_URL,
                           identity_status="provider_name_without_stable_id"))
    return result


def register_plants(conn, metadata):
    for item in metadata:
        execute(conn, """UPDATE api_location.api_resources
            SET metadata=metadata || %s WHERE source='ewp' AND resource=%s""",
            (Jsonb({"location_metadata": item}), item["resource"]))
        if item["smp_zone"] is None:
            continue
        execute(conn, """INSERT INTO api_location.api_plants
            (id,name,capacity_kw,latitude,longitude,smp_zone,generation_source,is_demo)
            VALUES(%s,%s,%s,%s,%s,%s,'ewp_solar',false)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,capacity_kw=excluded.capacity_kw,
            latitude=excluded.latitude,longitude=excluded.longitude
            WHERE api_plants.generation_source='ewp_solar'""",
            tuple(item[k] for k in ("scope_id", "name", "capacity_kw", "latitude", "longitude", "smp_zone")))


def collect(output=ROOT / "data/continuous_collection", session=None):
    output = Path(output)
    key = get_api_key("DATA_GO_KR_API_KEY", ROOT / ".env")
    client = session or requests.Session()
    received = now()
    job = Download(output / "live", "ewp", key, 0)
    raw_dir = job.directory / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    def archive(body, metadata, label):
        digest = hashlib.sha256(body).hexdigest()
        relative = f"raw/{label}_{digest}.json.gz"
        compressed = gzip.compress(body, mtime=0)
        (job.directory / relative).write_bytes(compressed)
        job.db.store_raw(relative, compressed, metadata)
        return digest

    try:
        # Serialize EWP collectors across processes and hosts using the shared DB.
        job.db.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('ewp:15099650',0))")
        response = client.get(SWAGGER_URL, timeout=(10, 45))
        response.raise_for_status()
        spec = response.json()
        archive(response.content, {"url": SWAGGER_URL, "fetched_at_utc": received}, "swagger")
        paths = sorted(p for p, methods in spec["paths"].items()
                       if p.startswith("/15099650/v1/") and "get" in methods)
        if not paths:
            raise ValueError("No EWP dataset endpoints in Swagger")
        all_rows, advertised, calls = {}, 0, 0
        for path in paths:
            total, fetched, page = None, 0, 1
            while total is None or fetched < total:
                params = {"page": page, "perPage": 1000, "returnType": "JSON"}
                response = client.get(API_ORIGIN + path, params=params,
                                      headers={"Authorization": "Infuser " + key}, timeout=(10, 60))
                calls += 1
                response.raise_for_status()
                body = response.json()
                archive(response.content, {"url": API_ORIGIN + path, "params": params,
                        "fetched_at_utc": received}, f"page{page}")
                rows = body["data"]
                current_total = int(body["totalCount"])
                if total is not None and total != current_total:
                    raise ValueError("Dataset changed during pagination; retry snapshot")
                total = current_total
                if int(body["currentCount"]) != len(rows) or (not rows and fetched < total):
                    raise ValueError("Incomplete EWP page")
                for row in rows:
                    day, resource, _ = record_identity("ewp", row)
                    if not resource or day > datetime.now(timezone(timedelta(hours=9))).date():
                        raise ValueError("Invalid or future EWP record")
                    record_key = (day.isoformat(), resource)
                    if record_key in all_rows and all_rows[record_key] != row:
                        raise ValueError("Conflicting duplicate EWP name/date; explicit mapping required")
                    all_rows[record_key] = row
                fetched += len(rows)
                page += 1
            if fetched != total:
                raise ValueError("EWP page count differs from advertised total")
            advertised += total
        rows = list(all_rows.values())
        if not rows:
            raise ValueError("Empty EWP snapshot")
        metadata = plant_metadata(rows)
        # Validate every page and location before publishing observations.
        digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        job.save_records(rows, digest, {"fetched_at_utc": received}, date.min, date.max)
        register_plants(job.db.connection, metadata)
        job.db.commit()
        count = execute(job.db.connection,
            "SELECT count(*) FROM api_data.api_observations WHERE source='ewp_solar'").fetchone()[0]
        report = dict(source="ewp", state="complete", database="PostgreSQL",
                      advertised_rows=advertised, snapshot_daily_rows=len(rows),
                      stored_daily_rows=job.count(), stored_hourly_rows=count,
                      plants=len(metadata), coordinate_statuses={
                          status: sum(m["coordinate_status"] == status for m in metadata)
                          for status in sorted({m["coordinate_status"] for m in metadata})},
                      first_date=min(r["날짜"] for r in rows), latest_date=max(r["날짜"] for r in rows),
                      finished_at_utc=now(), api_calls=calls,
                      next_poll_at_utc=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                      data_kind="file_backed_snapshot", source_url=SOURCE_URL,
                      unit_policy="raw preserved; portal describes Wh; no unverified kWh conversion",
                      plants_metadata=metadata)
        dump(output / "ewp_status.json", report)
        return report
    except Exception:
        job.db.rollback()
        raise
    finally:
        job.close()
        if session is None:
            client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval-hours", type=float, default=24)
    parser.add_argument("--output", type=Path, default=ROOT / "data/continuous_collection")
    args = parser.parse_args()
    if not math.isfinite(args.interval_hours) or args.interval_hours < 1:
        parser.error("interval-hours must be at least 1")
    while True:
        try:
            report = collect(args.output)
            from scripts.link_plant_locations import main as link_locations

            link_locations()
            print(json.dumps({k: v for k, v in report.items() if k != "plants_metadata"}, ensure_ascii=False), flush=True)
        except Exception as exc:
            # Never serialize request exceptions: URLs/headers can contain credentials.
            dump(args.output / "ewp_error_status.json", dict(state="error", error=type(exc).__name__, at_utc=now()))
            print(json.dumps({"source": "ewp", "state": "error", "error": type(exc).__name__}), flush=True)
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(args.interval_hours * 3600)


if __name__ == "__main__":
    raise SystemExit(main())
