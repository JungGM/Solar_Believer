import gzip
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import requests

from scripts.collect_open_meteo import Collector, QuotaWait, call_cost, chunks, parser
from scripts.open_meteo_store import Store, parse_hourly

UTC = timezone.utc


@pytest.mark.parametrize("namespace", [None, "tcol_example_service"])
def test_snapshot_bulk_insert_uses_production_or_isolated_schema(monkeypatch, namespace):
    from unittest.mock import MagicMock

    if namespace is None:
        monkeypatch.delenv("COLLECTOR_SERVICE_SCHEMA", raising=False)
    else:
        monkeypatch.setenv("COLLECTOR_SERVICE_SCHEMA", namespace)
    store = object.__new__(Store)
    store.conn = MagicMock()
    store.query = MagicMock()
    at = datetime(2026, 11, 22, tzinfo=UTC)
    task = {"mode": "historical_fixed_lead", "model": "jma_gsm", "location_id": "test",
            "lead_days": 1, "start_date": date(2022, 1, 1), "end_date": date(2022, 1, 1)}
    store.save(task, {}, json.dumps(response_document()).encode(), ["temperature_2m"], at, at)
    statement, rows = store.conn.cursor.return_value.__enter__.return_value.executemany.call_args.args
    assert f'"{namespace or "api"}".api_weather_hourly' in statement.as_string()
    assert len(rows) == 24


def response_document(lead=1):
    origin = datetime(2022, 1, 1, tzinfo=UTC) - timedelta(hours=9)
    suffix = f'_previous_day{lead}' if lead else ''
    return {'hourly': {'time': [int((origin + timedelta(hours=i)).timestamp()) for i in range(24)],
                       'temperature_2m' + suffix: [0] + [None] * 23},
            'hourly_units': {'temperature_2m' + suffix: '°C'}}


def test_hourly_kst_boundary_null_and_zero_are_preserved():
    rows, units, coverage = parse_hourly(response_document(), ['temperature_2m'], 1, date(2022, 1, 1), date(2022, 1, 1))
    assert rows[0][0] == datetime(2021, 12, 31, 15, tzinfo=UTC)
    assert rows[0][1] == {'temperature_2m': 0} and rows[0][2] == []
    assert rows[1][1] == {'temperature_2m': None} and rows[1][2] == ['temperature_2m']
    assert coverage['non_null_hours']['temperature_2m'] == 1 and units['temperature_2m'] == '°C'


def test_missing_array_and_hour_axis_are_not_successful_coverage():
    document = response_document()
    document['hourly']['temperature_2m_previous_day1'].pop()
    with pytest.raises(ValueError, match='unequal'):
        parse_hourly(document, ['temperature_2m'], 1, date(2022, 1, 1), date(2022, 1, 1))
    document = response_document()
    document['hourly']['time'][1] += 60
    with pytest.raises(ValueError, match='Non-hourly'):
        parse_hourly(document, ['temperature_2m'], 1, date(2022, 1, 1), date(2022, 1, 1))


def test_months_and_weighted_quota_include_leap_day():
    assert list(chunks(date(2024, 2, 28), date(2024, 3, 1))) == [
        (date(2024, 2, 28), date(2024, 2, 29)), (date(2024, 3, 1), date(2024, 3, 1))]
    assert call_cost(date(2022, 1, 1), date(2022, 1, 31)) == 6


def test_postgres_snapshot_replay_and_revision_do_not_overwrite():
    store = Store()
    at = datetime(2026, 11, 22, tzinfo=UTC)
    task = {'mode': 'historical_fixed_lead', 'model': 'jma_gsm', 'location_id': 'test',
            'lead_days': 1, 'start_date': date(2022, 1, 1), 'end_date': date(2022, 1, 1)}
    body = json.dumps(response_document()).encode()
    first, _ = store.save(task, {}, body, ['temperature_2m'], at, at)
    second, _ = store.save(task, {}, body, ['temperature_2m'], at, at + timedelta(hours=1))
    assert first == second
    assert store.query('SELECT count(*) FROM public.api_weather_hourly').fetchone()[0] == 24
    raw = store.query('SELECT body_gzip,received_at FROM public.api_weather_requests').fetchone()
    assert gzip.decompress(raw[0]) == body and raw[1] == at
    revised = response_document()
    revised['hourly']['temperature_2m_previous_day1'][0] = 5
    store.save(task, {}, json.dumps(revised).encode(), ['temperature_2m'], at, at + timedelta(hours=1))
    assert store.query('SELECT count(*) FROM public.api_weather_requests').fetchone()[0] == 2
    store.close()


def test_missing_fields_are_saved_once_and_next_period_is_selected(monkeypatch):
    store = Store()
    at = datetime.now(UTC)
    for task_id,start,end in [('partial','2022-01-01','2022-01-01'),
                              ('unavailable','2022-02-01','2022-02-01'),
                              ('next','2022-03-01','2022-03-01')]:
        store.query("""INSERT INTO public.api_weather_tasks(task_id,location_id,model,lead_days,start_date,end_date)
            VALUES(%s,'loc','gfs_global',1,%s,%s)""",(task_id,start,end))
    for task_id,month,empty in [('partial',1,False),('unavailable',2,True)]:
        body = response_document()
        origin = datetime(2022,month,1,tzinfo=UTC)-timedelta(hours=9)
        body['hourly']['time'] = [int((origin+timedelta(hours=i)).timestamp()) for i in range(24)]
        if empty:
            body['hourly']['temperature_2m_previous_day1'] = [None]*24
        task = {'task_id':task_id,'location_id':'loc','model':'gfs_global','mode':'historical_fixed_lead',
                'lead_days':1,'start_date':date(2022,month,1),'end_date':date(2022,month,1)}
        store.save(task,{},json.dumps(body).encode(),['temperature_2m'],at,at)
    assert store.query("SELECT state FROM public.api_weather_tasks WHERE task_id='partial'").fetchone()[0] == 'partial'
    assert store.query("SELECT state FROM public.api_weather_tasks WHERE task_id='unavailable'").fetchone()[0] == 'unavailable'
    collector = Collector(parser().parse_args(['--no-live']),store=store)
    collector.locations = [{'location_id':'loc'}]
    fetched = []
    monkeypatch.setattr(collector,'fetch',lambda task,location: fetched.append(task['task_id']))
    assert collector.history_one() and fetched == ['next']
    assert store.query('SELECT count(*) FROM public.api_weather_hourly').fetchone()[0] == 48
    store.close()


def test_history_quota_reserves_budget_for_live():
    store = Store()
    args = parser().parse_args([])
    collector = Collector(args, store=store)
    at = datetime.now(UTC)
    store.query("INSERT INTO public.api_weather_calls(at,cost,mode,status) VALUES(%s,8499,'historical_fixed_lead','received')",
                (at - timedelta(hours=2),))
    store.conn.commit()
    with pytest.raises(QuotaWait):
        collector.reserve(2, 'historical_fixed_lead', at)
    assert collector.reserve(2, 'live_forecast', at)
    store.close()


def test_no_live_uses_full_history_budget_and_never_calls_live_endpoint(monkeypatch):
    store = Store()
    collector = Collector(parser().parse_args(['--no-live']),store=store)
    at = datetime.now(UTC)
    store.query("INSERT INTO public.api_weather_calls(at,cost,mode,status) VALUES(%s,8499,'historical_fixed_lead','received')",
                (at-timedelta(hours=2),))
    store.conn.commit()
    assert collector.reserve(2,'historical_fixed_lead',at)
    monkeypatch.setattr(collector.session,'get',lambda *a,**k: pytest.fail('live HTTP call in history-only mode'))
    collector.collect_live(at)
    store.close()


@pytest.mark.parametrize('quota_wait',[False,True])
def test_no_live_does_not_fall_back_when_history_waits(tmp_path,monkeypatch,quota_wait):
    collector = Collector(parser().parse_args(['--no-live','--once','--output',str(tmp_path)]),store=Store())
    monkeypatch.setattr(collector,'seed',lambda today: None)
    def history():
        if quota_wait:
            raise QuotaWait(1)
        return False
    monkeypatch.setattr(collector,'history_one',history)
    monkeypatch.setattr(collector,'collect_live',lambda current: pytest.fail('live fallback must remain disabled'))
    monkeypatch.setattr(collector.stop,'wait',lambda timeout: collector.stop.set())
    collector.run()


def test_http_failure_is_checkpointed_and_retried_without_fake_success(monkeypatch):
    store = Store()
    store.query("""INSERT INTO public.api_weather_tasks(task_id,location_id,model,lead_days,start_date,end_date)
        VALUES('test','loc','gfs_global',1,'2022-01-01','2022-01-01')""")
    store.conn.commit()
    collector = Collector(parser().parse_args([]), store=store)
    monkeypatch.setattr(collector.session, 'get', lambda *a, **k: (_ for _ in ()).throw(requests.Timeout()))
    task = {'task_id': 'test', 'location_id': 'loc', 'model': 'gfs_global', 'lead_days': 1,
            'start_date': date(2022, 1, 1), 'end_date': date(2022, 1, 1), 'mode': 'historical_fixed_lead'}
    assert collector.fetch(task, {'latitude': 35, 'longitude': 127}) is None
    row = store.query('SELECT state,attempts,error,due_at FROM public.api_weather_tasks').fetchone()
    assert row[:3] == ('error', 1, 'Timeout') and row[3] > datetime.now(UTC)
    assert store.query('SELECT count(*) FROM public.api_weather_requests').fetchone()[0] == 0
    store.close()


def test_new_run_waits_for_replication_buffer_and_retains_tomorrow(monkeypatch):
    store = Store()
    args = parser().parse_args(['--models', 'gfs_global'])
    collector = Collector(args, store=store)
    collector.locations = [{'location_id': 'loc', 'latitude': 35, 'longitude': 127}]
    current = datetime(2026, 11, 22, 6, tzinfo=UTC)
    meta = {'last_run_initialisation_time': int((current - timedelta(hours=6)).timestamp()),
            'last_run_availability_time': int(current.timestamp()), 'update_interval_seconds': 21600}
    monkeypatch.setattr(collector.session, 'get', lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None, json=lambda: meta))
    fetched = []
    monkeypatch.setattr(collector, 'fetch', lambda task, *a: fetched.append(task) or ('request', {'non_null_hours': {'temperature_2m': 24, 'cloud_cover': 24}}))
    collector.collect_live(current + timedelta(minutes=9))
    assert not fetched
    collector.collect_live(current + timedelta(minutes=10))
    # The live fleet request includes two days of context on either side of tomorrow.
    assert fetched[0]['start_date'] == date(2026, 11, 21)
    assert fetched[0]['end_date'] == date(2026, 11, 25)
    collector.collect_live(current + timedelta(minutes=11))
    assert len(fetched) == 1
    store.close()


def test_split_live_models_collects_jma_once_even_with_missing_fields(monkeypatch):
    store = Store()
    collector = Collector(parser().parse_args(['--models', 'gfs_global', '--live-models', 'jma_gsm']), store=store)
    collector.locations = [{'location_id': 'loc', 'latitude': 35, 'longitude': 127}]
    current = datetime(2026, 11, 26, 3, tzinfo=UTC)
    meta = {'last_run_initialisation_time': int((current - timedelta(hours=6)).timestamp()),
            'last_run_availability_time': int((current - timedelta(hours=1)).timestamp()),
            'update_interval_seconds': 21600}
    urls, fetched = [], []
    def get(url, **kwargs):
        urls.append(url)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: meta)
    monkeypatch.setattr(collector.session, 'get', get)
    monkeypatch.setattr(collector, 'fetch', lambda task, *a: fetched.append(task) or ('request', {'non_null_hours': {}}))
    collector.collect_live(current)
    collector.collect_live(current + timedelta(minutes=5))
    assert len(fetched) == 1 and fetched[0]['model'] == 'jma_gsm'
    assert fetched[0]['start_date'] == date(2026, 11, 25)
    assert fetched[0]['end_date'] == date(2026, 11, 29)
    assert all('jma_gsm' in url for url in urls)
    store.close()


def test_split_live_checks_latest_before_gfs_history(tmp_path, monkeypatch):
    collector = Collector(parser().parse_args([
        '--models', 'gfs_global', '--live-models', 'jma_gsm', '--once', '--output', str(tmp_path)]), store=Store())
    events = []
    monkeypatch.setattr(collector, 'seed', lambda today: None)
    monkeypatch.setattr(collector, 'collect_live', lambda current: events.append('jma_latest'))
    monkeypatch.setattr(collector, 'history_one', lambda: events.append('gfs_history') or True)
    collector.run()
    assert events == ['jma_latest', 'gfs_history']


def test_latest_is_polled_before_pending_history(tmp_path, monkeypatch):
    store = Store()
    args = parser().parse_args(['--once', '--output', str(tmp_path)])
    collector = Collector(args, store=store)
    events = []
    monkeypatch.setattr(collector, 'seed', lambda today: events.append('seed'))
    monkeypatch.setattr(collector, 'history_one', lambda: events.append('history') or True)
    monkeypatch.setattr(collector, 'collect_live', lambda current: events.append('latest'))
    result = collector.run()
    assert events == ['seed', 'latest', 'history'] and result['state'] == 'bounded_run_complete'


def test_seed_resumes_and_only_adds_new_days(monkeypatch):
    import scripts.collect_open_meteo as module

    store = Store()
    args = parser().parse_args(['--start', '2022-01-01', '--models', 'jma_gsm', '--lead-days', '1'])
    collector = Collector(args, store=store)
    monkeypatch.setattr(module, 'known_locations', lambda s: [
        {'location_id': 'loc', 'latitude': 35, 'longitude': 127, 'members': []}])
    collector.seed(date(2022, 2, 1))
    collector.seed(date(2022, 2, 1))
    assert store.query('SELECT count(*) FROM public.api_weather_tasks').fetchone()[0] == 2
    collector.seed(date(2022, 2, 2))
    assert store.query('SELECT start_date,end_date FROM public.api_weather_tasks ORDER BY start_date DESC LIMIT 1').fetchone() == (date(2022, 2, 2), date(2022, 2, 2))
    store.close()


def test_jma_entire_backlog_precedes_earlier_gfs_and_waits_for_jma_retry(monkeypatch):
    store = Store()
    store.query("""INSERT INTO public.api_weather_tasks(task_id,location_id,model,lead_days,start_date,end_date)
        VALUES('gfs','loc','gfs_global',1,'2022-01-01','2022-01-31'),
              ('jma','loc','jma_gsm',1,'2026-11-01','2026-11-23')""")
    store.conn.commit()
    collector = Collector(parser().parse_args(['--no-live']),store=store)
    collector.locations = [{'location_id':'loc'}]
    fetched = []
    monkeypatch.setattr(collector,'fetch',lambda task,location: fetched.append(task['task_id']))
    assert collector.history_one() and fetched == ['jma']
    store.query("UPDATE public.api_weather_tasks SET state='error',due_at=now()+interval '1 hour' WHERE task_id='jma'")
    store.conn.commit()
    assert not collector.history_one() and fetched == ['jma']
    store.query("UPDATE public.api_weather_tasks SET state='partial' WHERE task_id='jma'")
    store.conn.commit()
    assert collector.history_one() and fetched == ['jma','gfs']
    store.close()


def test_jma_cutoff_skips_existing_later_tasks_without_limiting_gfs(monkeypatch):
    store = Store()
    store.query("""INSERT INTO public.api_weather_tasks(task_id,location_id,model,lead_days,start_date,end_date)
        VALUES('june','loc','jma_gsm',1,'2024-06-01','2024-06-30'),
              ('july','loc','jma_gsm',1,'2024-07-01','2024-07-31'),
              ('gfs','loc','gfs_global',1,'2025-01-01','2025-01-31')""")
    store.conn.commit()
    collector = Collector(parser().parse_args(['--no-live', '--jma-end', '2024-06-30']), store=store)
    collector.locations = [{'location_id': 'loc'}]
    fetched = []
    monkeypatch.setattr(collector, 'fetch', lambda task, location: fetched.append(task['task_id']))
    assert collector.history_one() and fetched == ['june']
    store.query("UPDATE public.api_weather_tasks SET state='partial' WHERE task_id='june'")
    store.conn.commit()
    assert collector.history_one() and fetched == ['june', 'gfs']
    assert store.query("SELECT state FROM public.api_weather_tasks WHERE task_id='july'").fetchone()[0] == 'pending'
    store.close()


def test_jma_cutoff_limits_seed_but_keeps_gfs_range(monkeypatch):
    import scripts.collect_open_meteo as module

    store = Store()
    args = parser().parse_args(['--end', '2024-07-31', '--jma-end', '2024-06-30'])
    collector = Collector(args, store=store)
    monkeypatch.setattr(module, 'known_locations', lambda s: [
        {'location_id': 'loc', 'latitude': 35, 'longitude': 127, 'members': []}])
    collector.seed(date(2024, 8, 1))
    assert dict(store.query('SELECT model,max(end_date) FROM public.api_weather_tasks GROUP BY model').fetchall()) == {
        'jma_gsm': date(2024, 6, 30), 'gfs_global': date(2024, 7, 31)}
    store.close()


def test_weather_only_handoff_keeps_registered_coordinates(tmp_path, monkeypatch):
    import scripts.collect_open_meteo as module

    store = Store()
    member = {'source': 'koen', 'resource_id': 'A:1', 'scope_id': 'KOEN_A',
              'latitude': 35, 'longitude': 127, 'coordinate_source': 'registered metadata'}
    from psycopg.types.json import Jsonb

    store.query("INSERT INTO public.api_weather_locations VALUES('saved',35,127,%s,now())", (Jsonb([member]),))
    store.conn.commit()
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    locations = module.known_locations(store)
    assert len(locations) == 1 and locations[0]['members'] == [member]
    assert locations[0]['latitude'] == 35 and locations[0]['longitude'] == 127
    store.close()


def test_model_locks_allow_gfs_while_jma_is_owned(tmp_path, monkeypatch):
    import os
    owner = Store()
    namespace = os.environ.get('COLLECTOR_SERVICE_SCHEMA', 'public')
    owner.conn.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))",
                       (namespace + ':open_meteo_collector:jma_gsm',))
    owner.conn.commit()
    collector = Collector(parser().parse_args(['--models','gfs_global','--no-history','--once',
                                              '--output',str(tmp_path)]), store=Store())
    monkeypatch.setattr(collector, 'seed', lambda today: None)
    monkeypatch.setattr(collector, 'collect_live', lambda current: None)
    assert collector.run()['state'] == 'bounded_run_complete'
    duplicate = Collector(parser().parse_args(['--models','jma_gsm']), store=Store())
    try:
        with pytest.raises(RuntimeError, match='jma_gsm'):
            duplicate.run()
    finally:
        duplicate.store.close()
        owner.close()


def test_two_model_workers_share_atomic_provider_quota():
    from concurrent.futures import ThreadPoolExecutor
    at = datetime.now(UTC)
    stores = [Store(), Store()]
    stores[0].query("INSERT INTO public.api_weather_calls(at,cost,mode,status) VALUES(%s,300,'live_forecast','received')", (at,))
    stores[0].conn.commit()
    workers = [Collector(parser().parse_args(['--models', model]), store=store)
               for model, store in zip(['jma_gsm','gfs_global'], stores)]
    def claim(worker):
        try:
            worker.reserve(100, 'live_forecast', at)
            return 'reserved'
        except QuotaWait:
            return 'waiting'
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(claim, workers)) == ['reserved','waiting']
        assert stores[0].query('SELECT sum(cost) FROM public.api_weather_calls').fetchone()[0] == 400
    finally:
        for store in stores:
            store.close()
