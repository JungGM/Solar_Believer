"""Export the running DB structure and a read-only handoff inventory."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from psycopg import sql

from scripts.postgres_store import connect_postgres
from scripts.db_layout import TABLE_RENAMES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("docs/db"))
    parser.add_argument("--stamp", default=datetime.now(timezone.utc).strftime("%Y%m%d"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='90s'")
        db, user, version, size = conn.execute(
            "SELECT current_database(),current_user,version(),pg_database_size(current_database())"
        ).fetchone()
        columns = conn.execute("""SELECT table_schema,table_name,column_name,data_type,is_nullable,column_default
            FROM information_schema.columns WHERE table_schema='public' OR (table_schema LIKE 'collector_%' OR table_schema LIKE 'api_%')
            ORDER BY table_schema,table_name,ordinal_position""").fetchall()
        keys = conn.execute("""SELECT tc.table_schema,tc.table_name,kcu.column_name,
            ccu.table_schema,ccu.table_name,ccu.column_name FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu ON tc.constraint_name=kcu.constraint_name
                AND tc.constraint_schema=kcu.constraint_schema
            JOIN information_schema.constraint_column_usage ccu ON tc.constraint_name=ccu.constraint_name
                AND tc.constraint_schema=ccu.constraint_schema
            WHERE tc.constraint_type='FOREIGN KEY' AND tc.table_schema='public'
            ORDER BY tc.table_name,kcu.column_name""").fetchall()
        tables = conn.execute("""SELECT schemaname,relname,n_live_tup FROM pg_stat_user_tables
            WHERE schemaname='public' OR (schemaname LIKE 'collector_%' OR schemaname LIKE 'api_%') ORDER BY schemaname,relname""").fetchall()
        counted = ["forecast_auto_inputs", "forecast_auto_runs", "forecast_auto_outputs", "forecast_auto_workers",
                   "forecast_lab_runs", "forecast_lab_models", "model_versions", "model_artifact_blobs",
                   "api_weather_locations", "api_resources"]
        existing = {r[0] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'")}
        legacy = {new: old for old, new in TABLE_RENAMES.items()}
        resolved = {name: name if name in existing else legacy.get(name, name) for name in counted}
        counts = {table: conn.execute(sql.SQL("SELECT count(*) FROM public.{}").format(
            sql.Identifier(table))).fetchone()[0] for table in resolved.values() if table in existing}
        models = conn.execute("""SELECT m.version,m.status,m.active,b.size_bytes,m.sha256 FROM model_versions m
            LEFT JOIN model_artifact_blobs b USING(sha256) ORDER BY m.id""").fetchall()
        runs = conn.execute(sql.SQL("""SELECT target_date,status,count(*),count(DISTINCT model_id)
            FROM {} GROUP BY target_date,status ORDER BY target_date,status""").format(
                sql.Identifier(resolved["forecast_auto_runs"]))).fetchall()
        report = dict(captured_at_utc=datetime.now(timezone.utc).isoformat(), database=db, database_user=user,
                      postgres_version=version, database_bytes=size,
                      alembic_versions=[r[0] for r in conn.execute("SELECT version_num FROM alembic_version")],
                      columns=[dict(zip(["schema", "table", "column", "type", "nullable", "default"], r))
                               for r in columns],
                      foreign_keys=[dict(zip(["schema", "table", "column", "referenced_schema", "referenced_table",
                                             "referenced_column"], r)) for r in keys],
                      table_estimates=[dict(schema=s, table=t, estimated_rows=n) for s, t, n in tables],
                      exact_counts=counts, logical_table_names=resolved,
                      models=[dict(zip(["version", "status", "active", "bytes", "sha256"], r)) for r in models],
                      auto_forecast_runs_by_day=[dict(date=str(d), status=s, runs=n, models=m)
                                                 for d, s, n, m in runs])
    snapshot = args.output / f"runtime_snapshot_{args.stamp}.json"
    snapshot.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    schema = args.output / f"schema_{args.stamp}.sql"
    with schema.open("wb") as stream:
        subprocess.run(["docker", "exec", "solar-db-postgres", "pg_dump", "-U", user, "-d", db,
                        "--schema-only", "--no-owner", "--no-acl", "--exclude-schema=test_*",
                        "--exclude-schema=tcol_*"], stdout=stream, check=True)
    print(json.dumps(dict(snapshot=str(snapshot), schema=str(schema), schema_bytes=schema.stat().st_size,
                          database_bytes=size, tables=len(tables), foreign_keys=len(keys), counts=counts)))


if __name__ == "__main__":
    main()
