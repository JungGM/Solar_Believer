"""Export the running DB structure and a read-only handoff inventory."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from psycopg import sql

from scripts.postgres_store import connect_postgres
from backend.app.storage_layout import TABLE_SCHEMAS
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
            FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog','information_schema') AND table_schema NOT LIKE 'test_%' AND table_schema NOT LIKE 'tcol_%'
            ORDER BY table_schema,table_name,ordinal_position""").fetchall()
        keys = conn.execute("""SELECT ns.nspname,c.relname,a.attname,rns.nspname,rc.relname,ra.attname,fk.conname
            FROM pg_constraint fk JOIN pg_class c ON c.oid=fk.conrelid
            JOIN pg_namespace ns ON ns.oid=c.relnamespace JOIN pg_class rc ON rc.oid=fk.confrelid
            JOIN pg_namespace rns ON rns.oid=rc.relnamespace
            CROSS JOIN LATERAL unnest(fk.conkey,fk.confkey) AS k(child_att,parent_att)
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.child_att
            JOIN pg_attribute ra ON ra.attrelid=rc.oid AND ra.attnum=k.parent_att
            WHERE fk.contype='f' AND fk.conparentid=0 AND ns.nspname NOT LIKE 'test_%' AND ns.nspname NOT LIKE 'tcol_%'
            ORDER BY ns.nspname,c.relname,fk.conname,a.attnum""").fetchall()
        tables = conn.execute("""SELECT schemaname,relname,n_live_tup FROM pg_stat_user_tables
            WHERE schemaname NOT LIKE 'test_%' AND schemaname NOT LIKE 'tcol_%' ORDER BY schemaname,relname""").fetchall()
        counted = ["forecast_auto_inputs", "forecast_auto_runs", "forecast_auto_outputs", "forecast_auto_workers",
                   "forecast_lab_runs", "forecast_lab_models", "model_versions", "model_artifact_blobs",
                   "api_weather_locations", "api_resources"]
        counted += ["measurements","prices","service_forecasts","demo_observations","assets","providers","weather_members", "optimization_runs","dispatch_steps","distributions","actual_comparisons"]
        existing = {(schema, table) for schema, table in conn.execute("SELECT table_schema,table_name FROM information_schema.tables")}
        legacy = {new: old for old, new in TABLE_RENAMES.items()}
        resolved = {}
        for name in counted:
            candidates = [(TABLE_SCHEMAS.get(name,"public"),name),("public",name),("public",legacy.get(name,name))]
            target = next((pair for pair in candidates if pair in existing),None)
            if target:
                resolved[name] = target
        counts = {name: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(*target))).fetchone()[0]
                  for name,target in resolved.items()}
        models = conn.execute("""SELECT m.version,m.status,m.active,b.size_bytes,m.sha256 FROM model_versions m
            LEFT JOIN model_artifact_blobs b USING(sha256) ORDER BY m.id""").fetchall()
        runs = conn.execute(sql.SQL("""SELECT target_date,status,count(*),count(DISTINCT model_id)
            FROM {} GROUP BY target_date,status ORDER BY target_date,status""").format(
                sql.Identifier(*resolved["forecast_auto_runs"]))).fetchall()
        report = dict(captured_at_utc=datetime.now(timezone.utc).isoformat(), database=db, database_user=user,
                      postgres_version=version, database_bytes=size,
                      alembic_versions=[r[0] for r in conn.execute("SELECT version_num FROM alembic_version")],
                      columns=[dict(zip(["schema", "table", "column", "type", "nullable", "default"], r))
                               for r in columns],
                      foreign_keys=[dict(zip(["schema", "table", "column", "referenced_schema", "referenced_table",
                                             "referenced_column", "constraint"], r)) for r in keys],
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
                          database_bytes=size, tables=len(tables), foreign_key_columns=len(keys), foreign_key_constraints=len({(r[0],r[1],r[6]) for r in keys}), counts=counts)))


if __name__ == "__main__":
    main()
