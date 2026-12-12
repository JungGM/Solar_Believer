"""Re-request missing daytime generation for currently eligible solar resources.

Uses the dashboard's three-calendar-month eligibility rule. First receipt is
only a conservative collection boundary, never a commissioning date. Valid
existing observations (including zero) are preserved. Raw retries and results
are retained separately; the shared provider ledger reserves live polling.
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

from collector_credentials import get_api_key
from scripts.collect_public_history import APIError, KST, LIMITS, ROOT, dump, now, record_identity
from scripts.maintain_public_data import ManagedDownload, Singleton, month_params, reserve_live_calls
from scripts.postgres_ingest import SERVICE_SOURCES, numeric
from scripts.postgres_store import connect_postgres

SOURCES = ('koen', 'kospo', 'komipo', 'iwest', 'ewp')
DAY_MASK = sum(1 << hour for hour in range(6, 22))


def months_before(day, count):
    year, month = divmod(day.year * 12 + day.month - 1 - count, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def build_plan(registry, daily, today):
    cutoff = months_before(today, 3)
    grouped = defaultdict(dict)
    for source, resource, day, mask, valid in daily:
        grouped[(source, resource)][day] = (mask, valid)
    source_ends = {}
    for (source, _), days in grouped.items():
        valid_days = [day for day, (_, valid) in days.items() if valid]
        if valid_days:
            source_ends[source] = max(source_ends.get(source, date.min), max(valid_days))
    eligible, excluded, gaps = [], [], []
    for row in registry:
        source, resource, name, solar = row
        days = grouped.get((source, resource), {})
        valid_days = [day for day, (_, valid) in days.items() if valid]
        if not solar or not valid_days or max(valid_days) < cutoff:
            excluded.append(dict(source=source, resource=resource, name=name,
                                 reason='non_solar' if not solar else 'no_valid_generation_in_three_months'))
            continue
        first, last = min(valid_days), min(source_ends[source], today - timedelta(days=1))
        eligible.append(dict(source=source, resource=resource, name=name,
                             first_collected_date=str(first), latest_source_date=str(last)))
        cursor = first
        while cursor <= last:
            mask = days.get(cursor, (0, False))[0]
            missing = DAY_MASK & ~mask
            if missing:
                gaps.append(dict(source=source, resource=resource, day=str(cursor),
                                 missing_hours=[h for h in range(6, 22) if missing & (1 << h)]))
            cursor += timedelta(days=1)
    batches = {}
    for gap in gaps:
        # KOMIPO has a mandatory equipment filter; other APIs return all plants.
        key = (gap['source'], gap['resource'] if gap['source'] == 'komipo' else '', gap['day'][:7])
        task = batches.setdefault(key, dict(source=gap['source'], targets=[], state='pending', attempts=0))
        task['targets'].append(gap)
    for task in batches.values():
        task['start'] = min(g['day'] for g in task['targets'])
        task['end'] = max(g['day'] for g in task['targets'])
    return dict(created_at_utc=now(), as_of_kst=str(today), eligibility_cutoff_kst=str(cutoff),
                policy='three_month_eligible_solar; daytime_06_21; no_inferred_operation_dates',
                eligible=eligible, excluded=excluded, gaps=gaps, tasks=list(batches.values()))


def audit():
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET statement_timeout='180s'")
        registry = conn.execute("""SELECT source,resource,name,
            coalesce((metadata->>'is_solar_by_name')::boolean,false)
            FROM api_location.api_resources WHERE source=ANY(%s)""", (list(SOURCES),)).fetchall()
        services = {SERVICE_SOURCES.get(source, source): source for source in SOURCES}
        rows = conn.execute("""SELECT source,\"values\"->>'source_resource',
            (observed_at AT TIME ZONE 'Asia/Seoul')::date,
            bit_or(CASE WHEN jsonb_typeof(\"values\"::jsonb->'generation_raw')='number'
                        THEN 1::bigint << extract(hour FROM observed_at AT TIME ZONE 'Asia/Seoul')::int
                        ELSE 0 END),
            bool_or(jsonb_typeof(\"values\"::jsonb->'generation_raw')='number')
            FROM api_data.api_observations WHERE kind='generation' AND NOT is_demo
            AND source=ANY(%s) AND available_at<=now() AND observed_at<now()
            GROUP BY 1,2,3""", (list(services),)).fetchall()
    daily = [(services[s], r, d, mask, bool(valid)) for s, r, d, mask, valid in rows]
    return build_plan(registry, daily, datetime.now(KST).date())


def summary(plan):
    return dict(as_of_kst=plan['as_of_kst'], eligible_resources=dict(Counter(r['source'] for r in plan['eligible'])),
                excluded_resources=dict(Counter(r['source'] for r in plan['excluded'])),
                missing_resource_days=dict(Counter(r['source'] for r in plan['gaps'])),
                missing_daytime_hours=sum(len(g['missing_hours']) for g in plan['gaps']),
                tasks=dict(Counter(t['source'] for t in plan['tasks'])),
                task_states=dict(Counter(t['state'] for t in plan['tasks'])),
                recovered_daytime_hours=sum(t.get('recovered_daytime_hours',0) for t in plan['tasks']))


def preserve_existing(row, source, values):
    row = dict(row)
    prefix = {'koen': 'qhorGen', 'kospo': 'qhorgen', 'komipo': 'q', 'iwest': 'q'}[source]
    for hour, value in values:
        if numeric(value) is not None:
            row[f'{prefix}{hour + 1:02d}'] = value
    return row


def resumable_pages(job, task, params, page_key, size_key, size):
    while True:
        page = task.get('page_cursor',1)
        rows,total,_,request_id,metadata = job.request({**params,page_key:page,size_key:size})
        fingerprint = hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if rows and fingerprint == task.get('last_page_fingerprint'):
            raise APIError('PAGINATION_STALLED','Repeated API page; retained earlier pages')
        yield rows,request_id,metadata
        task['last_page_fingerprint'] = fingerprint
        task['page_cursor'] = page+1
        task['received_api_rows'] = task.get('received_api_rows',0)+len(rows)
        if (not rows or (total is not None and task['received_api_rows']>=total)
                or (total is None and len(rows)<size)):
            return


def execute_task(task, args, key):
    source = task['source']
    current = datetime.now(KST)
    reserve_args = argparse.Namespace(interval_minutes=5, lookback_days=2,
        output=ROOT / 'data/continuous_collection', komipo_resources=[None] * 26)
    limit = max(0, LIMITS[source] - reserve_live_calls(source, reserve_args, current))
    if source == 'iwest':
        limit = max(0, 90 - reserve_live_calls(source, reserve_args, current))
    job = ManagedDownload(args.output / 'raw', source, key, ROOT / 'data/public_api_usage',
                          args.output / 'STOP', cache_seconds=0,
                          max_calls=args.calls_per_task, call_limit=limit)
    left, right = date.fromisoformat(task['start']), date.fromisoformat(task['end'])
    targets = {(g['resource'], g['day']): set(g['missing_hours']) for g in task['targets']}
    received = set()
    recovered = set()
    previous_recovered = task.get('recovered_daytime_hours',0)
    previous_received = task.get('returned_target_days',0)
    attempted = False
    try:
        if source == 'komipo':
            code, unit = task['targets'][0]['resource'].split(':')
            params = dict(strDateS=left.strftime('%Y%m%d'),strDateE=right.strftime('%Y%m%d'),
                          strOrgNo=code,strHoki=unit)
            pages = [job.request(params)]
            pages = ((rows, rid, meta) for rows, _, _, rid, meta in pages)
        else:
            params, page_key, size_key, size = month_params(source,left,right)
            pages = resumable_pages(job,task,params,page_key,size_key,size)
        for rows, request_id, metadata in pages:
            attempted = True
            selected = []
            for row in rows:
                day, resource, _ = record_identity(source,row)
                if (resource,str(day)) not in targets:
                    continue
                prior = job.db.connection.execute("""SELECT extract(hour FROM observed_at AT TIME ZONE
                    'Asia/Seoul')::int,\"values\"->>'generation_raw' FROM api_data.api_observations
                    WHERE source=%s AND kind='generation' AND NOT is_demo
                    AND \"values\"->>'source_resource'=%s AND observed_at>=%s AND observed_at<%s""",
                    (SERVICE_SOURCES[source],resource,datetime.combine(day,datetime.min.time(),KST),
                     datetime.combine(day+timedelta(days=1),datetime.min.time(),KST))).fetchall()
                merged = preserve_existing(row,source,prior)
                prefix = {'koen':'qhorGen','kospo':'qhorgen','komipo':'q','iwest':'q'}[source]
                recovered.update((resource,str(day),hour) for hour in targets[(resource,str(day))]
                                 if numeric(merged.get(f'{prefix}{hour+1:02d}')) is not None)
                selected.append(merged)
                received.add((resource,str(day)))
            job.save_records(selected,request_id,metadata,left,right)
        task['state'] = 'requested'
        task.pop('error',None)
    except APIError as exc:
        task['state'] = 'pending' if exc.code in {'LOCAL_DAILY_BUDGET','22','CYCLE_BUDGET','HTTP_429'} else 'provider_error'
        task['error'] = dict(code=exc.code,message=exc.message)
        attempted = attempted or job.calls_this_cycle > 0
    finally:
        task['api_calls'] = task.get('api_calls',0) + job.calls_this_cycle
        task['returned_target_days'] = previous_received+len(received)
        task['recovered_daytime_hours'] = previous_recovered+len(recovered)
        task['attempts'] += int(attempted)
        task['checked_at_utc'] = now()
        job.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--follow',action='store_true',help='Resume quota-deferred tasks until every task has been requested')
    parser.add_argument('--calls-per-task',type=int,default=60)
    parser.add_argument('--output',type=Path,default=ROOT / 'data/generation_gap_repair_20261127')
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    with_lock = Singleton(args.output / 'repair.lock')
    try:
        path = args.output / 'plan.json'
        plan = json.loads(path.read_text(encoding='utf-8')) if args.run and path.exists() else audit()
        dump(path,plan)
        print(json.dumps(summary(plan)),flush=True)
        if not args.run:
            return 0
        key = unquote(get_api_key('DATA_GO_KR_API_KEY',ROOT / '.env')).strip()
        while True:
            blocked = set()
            for task in plan['tasks']:
                if task['state'] != 'pending' or task['source'] in blocked:
                    continue
                execute_task(task,args,key)
                if task['state'] == 'pending':
                    blocked.add(task['source'])
                dump(path,plan)
                report = dict(updated_at_utc=now(), **summary(plan))
                dump(args.output / 'status.json',report)
                print(json.dumps(dict(source=task['source'],start=task['start'],end=task['end'],
                      state=task['state'],api_calls=task['api_calls'],error=task.get('error'))),flush=True)
            if not any(t['state']=='pending' for t in plan['tasks']):
                after = audit()
                dump(args.output / 'after.json',after)
                report = dict(state='completed',finished_at_utc=now(),before=summary(plan),after=summary(after))
                dump(args.output / 'status.json',report)
                print(json.dumps(report),flush=True)
                return 0
            if not args.follow:
                return 0
            dump(args.output / 'status.json',dict(state='waiting_for_quota',updated_at_utc=now(),
                 next_attempt_at_utc=(datetime.now(KST)+timedelta(hours=1)).isoformat(),**summary(plan)))
            # Keep the unfinished run alive without creating a recurring task.
            for _ in range(60):
                if (args.output / 'STOP').exists():
                    return 0
                time.sleep(60)
    finally:
        with_lock.close()


if __name__ == '__main__':
    raise SystemExit(main())
