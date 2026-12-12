import json

import pytest

from scripts.collect_ewp import SWAGGER_URL, collect, coordinates
from scripts.postgres_ingest import execute
from scripts.postgres_store import connect_postgres


def test_coordinate_axis_reversal_and_invalid_values():
    assert coordinates({"위도": "126.5103", "경도": "37.05075"}) == (
        37.05075, 126.5103, "swapped_provider_axis_labels")
    assert coordinates({"위도": "37.05075", "경도": "126.5103"})[2] == "provider_coordinates"
    assert coordinates({"위도": "nan", "경도": "126"})[:2] == (None, None)
    assert coordinates({"위도": "0", "경도": "0"})[:2] == (None, None)


class Response:
    def __init__(self, data):
        self.data = data
        self.content = json.dumps(data, ensure_ascii=False).encode()

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class Session:
    def __init__(self, incomplete=False):
        self.incomplete = incomplete

    def get(self, url, **kwargs):
        if url == SWAGGER_URL:
            return Response({"paths": {"/15099650/v1/test": {"get": {}}}})
        row = {"날짜": "2022-04-01", "발전기명": "당진자재창고태양광",
               "위도": "126.5103", "경도": "37.05075", "설비용량(MW)": "0.7",
               "01시": 0, "12시": 503760}
        rows = [] if self.incomplete else [row]
        return Response({"totalCount": 1, "currentCount": len(rows), "data": rows})


def test_snapshot_is_stored_with_locations_raw_values_and_no_duplicates(tmp_path):
    with connect_postgres() as conn:
        from scripts.postgres_ingest import ensure_service_tables
        ensure_service_tables(conn)
        execute(conn, """CREATE TABLE public.api_plants(id TEXT PRIMARY KEY,name TEXT,capacity_kw NUMERIC,
            latitude DOUBLE PRECISION,longitude DOUBLE PRECISION,smp_zone TEXT,generation_source TEXT,is_demo BOOLEAN)""")
    first = collect(tmp_path, Session())
    second = collect(tmp_path, Session())
    assert first["stored_hourly_rows"] == second["stored_hourly_rows"] == 24
    assert first["stored_daily_rows"] == second["stored_daily_rows"] == 1
    with connect_postgres() as conn:
        plant = execute(conn, "SELECT latitude,longitude,capacity_kw FROM public.api_plants").fetchone()
        assert plant[0:2] == (37.05075, 126.5103)
        assert float(plant[2]) == 700
        values = execute(conn, """SELECT "values" FROM public.api_observations
            WHERE ("values"->>'provider_hour')::int=12""").fetchone()[0]
        assert values["generation_raw"] == 503760
        assert "generation_kwh" not in values
        assert values["provider_documented_unit"] == "Wh"
        receipt_count = execute(conn, "SELECT count(distinct collected_at) FROM public.api_observations").fetchone()[0]
        assert receipt_count == 1


def test_incomplete_page_does_not_publish_observations(tmp_path):
    with pytest.raises(ValueError, match="Incomplete"):
        collect(tmp_path, Session(incomplete=True))
