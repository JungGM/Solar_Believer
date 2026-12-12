"""PostgreSQL-only collector persistence. There is no local database fallback."""

import hashlib
import os
from pathlib import Path
import json
import re

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from backend.app.config import get_settings
from scripts.db_layout import COLLECTOR_PATH_SCHEMAS
from backend.app.storage_layout import SEARCH_PATH

TEST_SCHEMAS = set()
TEST_STORES = []


def schema_name(directory):
    directory = Path(directory).resolve()
    if "kma_hub" in directory.parts or directory.name == "forecast":
        raise ValueError("Retired collection directory")
    root = Path(__file__).resolve().parents[1] / "data"
    try:
        logical = directory.relative_to(root).as_posix()
    except ValueError:
        logical = str(directory)
    test_prefix = os.environ.get("COLLECTOR_TEST_PREFIX")
    digest = hashlib.sha256(logical.encode()).hexdigest()[:20]
    if test_prefix:
        return test_prefix + "_" + digest
    if logical in COLLECTOR_PATH_SCHEMAS:
        return COLLECTOR_PATH_SCHEMAS[logical]
    # Custom collection directories remain isolated and have readable API names.
    import re

    label = re.sub(r"[^a-z0-9]+", "_", directory.name.lower()).strip("_")[:24] or "custom"
    return f"api_custom_{label}_{digest}"


def connect_postgres():
    config = get_settings()
    return psycopg.connect(
        host=config.postgres_host,
        port=config.postgres_port,
        dbname=config.postgres_db,
        user=config.postgres_user,
        password=config.postgres_password,
        connect_timeout=10,
    )


def store_exists(directory):
    with connect_postgres() as conn:
        return conn.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname=%s)"
            if os.environ.get("COLLECTOR_TEST_PREFIX")
            else "SELECT EXISTS(SELECT 1 FROM api.collection_streams WHERE stream_id=%s)",
            (schema_name(directory),),
        ).fetchone()[0]


def persist_runtime_state(path, document):
    root = Path(__file__).resolve().parents[1] / "data"
    try:
        relative = Path(path).resolve().relative_to(root.resolve())
    except ValueError:
        return
    if "kma_hub" in relative.parts or "forecast" in relative.parts or relative.name.startswith("forecast_"):
        return
    if not (
        relative.name.endswith("queue.json")
        or relative.name.endswith("status.json")
        or relative.parts[0] == "source_catalogs"
    ):
        return
    with connect_postgres() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS system.ops_collector_state(
            name TEXT PRIMARY KEY,document JSONB NOT NULL,updated_at TIMESTAMPTZ DEFAULT now())""")
        conn.execute(
            """INSERT INTO system.ops_collector_state(name,document) VALUES(%s,%s)
            ON CONFLICT(name) DO UPDATE SET document=excluded.document,updated_at=now()""",
            (relative.as_posix(), Jsonb(document)),
        )


def restore_runtime_state(destination=None):
    root = Path(destination) if destination is not None else Path(__file__).resolve().parents[1] / "data"
    with connect_postgres() as conn:
        exists = conn.execute("SELECT to_regclass('system.ops_collector_state')").fetchone()[0]
        if not exists:
            return 0
        rows = conn.execute("SELECT name,document FROM system.ops_collector_state").fetchall()
    written = 0
    for name, document in rows:
        retired = Path(name)
        if "kma_hub" in retired.parts or "forecast" in retired.parts or retired.name.startswith("forecast_"):
            continue
        target = (root / name).resolve()
        if not target.is_relative_to(root.resolve()):
            raise ValueError("Invalid collector state path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        written += 1
    return written


class Record(tuple):
    def __new__(cls, values, names):
        obj = super().__new__(cls, values)
        obj.names = names
        return obj

    def __getitem__(self, key):
        return super().__getitem__(self.names.index(key) if isinstance(key, str) else key)


class Result:
    def __init__(self, cursor):
        self.cursor = cursor
        self.rowcount = cursor.rowcount
        self.names = [col.name for col in cursor.description] if cursor.description else []

    def fetchone(self):
        value = self.cursor.fetchone()
        return Record(value, self.names) if value is not None else None

    def fetchall(self):
        return [Record(value, self.names) for value in self.cursor.fetchall()]

    def __iter__(self):
        for value in self.cursor:
            yield Record(value, self.names)

    @property
    def lastrowid(self):
        return self.fetchone()[0]


PUBLIC_DDL = """
CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,status TEXT,path TEXT,metadata TEXT);
CREATE TABLE IF NOT EXISTS calls(id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,at TEXT,day TEXT);
CREATE TABLE IF NOT EXISTS records(day TEXT,resource TEXT,payload TEXT,fetched TEXT,request_id TEXT,PRIMARY KEY(day,resource));
CREATE TABLE IF NOT EXISTS revisions(day TEXT,resource TEXT,payload TEXT,fetched TEXT,request_id TEXT);
"""
USAGE_DDL = """
CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,source TEXT,at TEXT,day TEXT);
CREATE INDEX IF NOT EXISTS source_day ON calls(source,day);
CREATE UNIQUE INDEX IF NOT EXISTS source_call_time ON calls(source,at);
CREATE TABLE IF NOT EXISTS blocks(source TEXT,day TEXT,reason TEXT,PRIMARY KEY(source,day));
"""


RAW_FIELDS = {
    "requests": "id,status,path,metadata",
    "calls": "id,at,day",
    "records": "day,resource,payload,fetched,request_id",
    "revisions": "day,resource,payload,fetched,request_id",
    "raw_responses": "path,body_gzip,metadata",
}


def partition_name(stream, table):
    name = (
        "raw_"
        + stream.removeprefix("api_generation_").removeprefix("api_market_").removeprefix("api_")
        + "_"
        + table
    )
    # Leave room for local index/sequence suffixes within PostgreSQL's 63 bytes.
    return name if len(name) <= 52 else name[:31] + "_" + hashlib.sha256(name.encode()).hexdigest()[:20]


class PostgresStore:
    def __init__(self, directory, kind="public"):
        if kind not in {"public", "usage"}:
            raise ValueError("Unsupported collector kind")
        self.directory = Path(directory)
        self.kind = kind
        self.schema = schema_name(directory)
        self.connection = connect_postgres()
        self.total_changes = 0
        self.connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (self.schema,))
        self.isolated = bool(os.environ.get("COLLECTOR_TEST_PREFIX"))
        if self.isolated:
            self.connection.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.schema))
            )
            self.connection.execute(
                sql.SQL("SET search_path TO {}," + SEARCH_PATH).format(sql.Identifier(self.schema))
            )
            self.executescript({"public": PUBLIC_DDL, "usage": USAGE_DDL}[kind])
            self.execute(
                "CREATE TABLE IF NOT EXISTS raw_responses(path TEXT PRIMARY KEY,body_gzip BYTEA NOT NULL,metadata JSONB NOT NULL)"
            )
        else:
            self.connection.execute("SET search_path TO " + SEARCH_PATH)
            self._ensure_stream()
        self.commit()
        if os.environ.get("COLLECTOR_TEST_PREFIX"):
            TEST_SCHEMAS.add(self.schema)
            TEST_STORES.append(self)

    def table_name(self, table):
        if table not in {*RAW_FIELDS, "blocks"}:
            raise ValueError("Unsupported collector table")
        if self.isolated:
            return self.schema, table
        return "api", partition_name(self.schema, table)

    def _ensure_stream(self):
        # Every source is a row and every raw collection family is one parent
        # table in api. A partition retains source-local keys for safe upserts.
        if not self.connection.execute("SELECT to_regclass('api.collection_streams')").fetchone()[0]:
            raise RuntimeError("Run Alembic upgrade head before starting collectors")
        root = Path(__file__).resolve().parents[1] / "data"
        directory = self.directory.resolve()
        try:
            directory = directory.relative_to(root).as_posix()
        except ValueError:
            directory = str(directory)
        label = self.schema.removeprefix("api_generation_").removeprefix("api_market_").removeprefix("api_")
        source, _, mode = label.partition("_")
        self.connection.execute(
            """INSERT INTO api.collection_streams VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(stream_id) DO NOTHING""",
            (self.schema, source, mode or self.kind, directory, self.kind),
        )
        tables = ["calls", "blocks", "raw_responses"] if self.kind == "usage" else list(RAW_FIELDS)
        for table in tables:
            target = sql.Identifier(*self.table_name(table))
            if self.connection.execute(
                "SELECT to_regclass(%s)", (".".join(self.table_name(table)),)
            ).fetchone()[0]:
                continue
            if self.kind == "usage":
                ddl = {
                    "calls": "id TEXT PRIMARY KEY,source TEXT,at TEXT,day TEXT",
                    "blocks": "source TEXT,day TEXT,reason TEXT,PRIMARY KEY(source,day)",
                    "raw_responses": "path TEXT PRIMARY KEY,body_gzip BYTEA NOT NULL,metadata JSONB NOT NULL",
                }[table]
                self.connection.execute(
                    sql.SQL(
                        "CREATE TABLE {} ("
                        + ddl
                        + ",stream_id TEXT NOT NULL DEFAULT {} REFERENCES api.collection_streams(stream_id))"
                    ).format(target, sql.Literal(self.schema))
                )
            else:
                self.connection.execute(
                    sql.SQL("CREATE TABLE {} PARTITION OF {} FOR VALUES IN ({})").format(
                        target, sql.Identifier("api", "raw_" + table), sql.Literal(self.schema)
                    )
                )
                self.connection.execute(
                    sql.SQL("ALTER TABLE {} ALTER COLUMN stream_id SET DEFAULT {}").format(
                        target, sql.Literal(self.schema)
                    )
                )
                key = {
                    "requests": "id",
                    "calls": "id",
                    "records": "day,resource",
                    "raw_responses": "path",
                }.get(table)
                if key:
                    self.connection.execute(
                        sql.SQL("ALTER TABLE {} ADD PRIMARY KEY (" + key + ")").format(target)
                    )
                if table == "calls":
                    seq = sql.Identifier("api", self.table_name(table)[1] + "_seq")
                    self.connection.execute(sql.SQL("CREATE SEQUENCE {} OWNED BY {}.id").format(seq, target))
                    self.connection.execute(
                        sql.SQL("ALTER TABLE {} ALTER COLUMN id SET DEFAULT nextval({})").format(
                            target, sql.Literal("api." + self.table_name(table)[1] + "_seq")
                        )
                    )

    def statement(self, statement):
        if self.isolated:
            return statement
        # Legacy collector SQL addresses one stream. Only identifier tokens are
        # mapped; quoted values/comments remain untouched. No data predicates
        # are inferred or injected into arbitrary SQL.
        names = {name: '"api"."' + self.table_name(name)[1] + '"' for name in [*RAW_FIELDS, "blocks"]}
        if self.kind == "usage":
            fields = {**RAW_FIELDS, "calls": "id,source,at,day", "blocks": "source,day,reason"}
        else:
            fields = RAW_FIELDS
        # Explicit legacy projections exclude the new partition discriminator.
        statement = re.sub(
            r"(?i)SELECT \* FROM (\w+)",
            lambda m: "SELECT " + fields.get(m[1], "*") + " FROM " + m[1],
            statement,
        )
        statement = re.sub(
            r"(?i)INSERT INTO (\w+)\s+(?=VALUES|SELECT)",
            lambda m: "INSERT INTO " + m[1] + "(" + fields[m[1]] + ") " if m[1] in fields else m[0],
            statement,
        )
        tokens = r"'(?:''|[^'])*'|--[^\n]*|/\*[\s\S]*?\*/|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_]*"
        return re.sub(tokens, lambda m: names.get(m[0], m[0]), statement)

    def execute(self, statement, params=()):
        cursor = self.connection.execute(self.statement(statement).replace("?", "%s"), params)
        if not cursor.description:
            self.total_changes += max(cursor.rowcount, 0)
        return Result(cursor)

    def executemany(self, statement, rows):
        cursor = self.connection.cursor()
        cursor.executemany(self.statement(statement).replace("?", "%s"), rows)
        self.total_changes += max(cursor.rowcount, 0)
        return Result(cursor)

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def store_raw(self, path, compressed, metadata):
        self.execute(
            "INSERT INTO raw_responses VALUES(%s,%s,%s) ON CONFLICT(path) DO NOTHING",
            (str(path), compressed, Jsonb(metadata)),
        )

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.rollback() if exc_type else self.commit()
        self.close()


def open_store(directory, kind="public"):
    return PostgresStore(directory, kind)
