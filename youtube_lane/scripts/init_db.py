#!/usr/bin/env python3
"""
Init script to create the PostgreSQL schema on first run and seed baseline data.

- Loads full schema from db/yt_video_collection_schema (idempotent enough to run only on a clean DB)
- Seeds data from db/yt_video_collection_data by extracting INSERT and sequence setval statements
  and executing them in an idempotent way (INSERT ... ON CONFLICT DO NOTHING).

Environment:
  DATABASE_URL (preferred) (a libpq URL or keyword DSN; the host, user and password are your own)
  or PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE

Usage:
  python scripts/init_db.py
"""

import os
import sys
import re
from typing import List, Tuple

try:
    import psycopg
except ImportError as e:
    print("psycopg v3 is required. Install with: pip install psycopg[binary]", file=sys.stderr)
    raise


BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCHEMA_PATH = os.path.join(BASE_DIR, "db", "yt_video_collection_schema")
DATA_PATH = os.path.join(BASE_DIR, "db", "yt_video_collection_data")


def _build_dsn() -> str:
    """Build a DSN string from DATABASE_URL or PG* environment variables."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url

    parts = {
        "host": os.getenv("PGHOST", "localhost"),
        "port": os.getenv("PGPORT", "5432"),
        "dbname": os.getenv("PGDATABASE", ""),
        "user": os.getenv("PGUSER", "postgres"),
        "password": os.getenv("PGPASSWORD", ""),
    }

    dsn = f"host={parts['host']} port={parts['port']} dbname={parts['dbname']} user={parts['user']}"
    if parts["password"]:
        dsn += f" password={parts['password']}"
    return dsn


def _connect():
    dsn = _build_dsn()
    conn = psycopg.connect(dsn, autocommit=True)
    return conn


def _object_exists(cur, qualified_name: str) -> bool:
    """Return True if a table/view/seq/type/function/etc exists (by regclass when applicable)."""
    # to_regclass works for relations (tables, views, sequences, indexes). Not types or functions.
    # For our sentinel check, we only need core tables.
    cur.execute("SELECT to_regclass(%s) IS NOT NULL", (qualified_name,))
    return bool(cur.fetchone()[0])


def _is_fresh_database(cur) -> bool:
    """
    Heuristic: treat DB as fresh only if none of the core relations exist.
    This avoids re-running a full schema dump on a partially initialized DB (which would error).
    """
    sentinels = [
        "public.users",
        "public.settings",
        "public.videos",
        "public.channels",
    ]
    for name in sentinels:
        if _object_exists(cur, name):
            return False
    return True


def _read_file(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _sanitize_pg_dump(sql: str) -> str:
    """
    Sanitize pg_dump SQL for broader Postgres compatibility by removing SET/config lines
    that older Postgres versions may not recognize (e.g., transaction_timeout).
    Keeps DDL/DML intact.
    """
    try:
        lines = sql.splitlines()
        filtered: list[str] = []
        for ln in lines:
            stripped = ln.strip()
            low = stripped.lower()
            # Drop common pg_dump session config lines that can fail on older servers
            if low.startswith("set "):
                # e.g., SET statement_timeout = 0; SET lock_timeout = 0; SET transaction_timeout = '5min';
                #      SET default_table_access_method = heap; SET row_security = off;
                continue
            if low.startswith("select pg_catalog.set_config("):
                # e.g., SELECT pg_catalog.set_config('search_path', '', false);
                continue
            filtered.append(ln)
        return "\n".join(filtered)
    except Exception:
        # Fallback to original SQL if sanitization fails
        return sql


def _execute_sql(cur, sql: str, label: str) -> None:
    """Execute a large SQL script string."""
    if not sql.strip():
        return
    try:
        cur.execute(sql)
    except Exception as e:
        print(f"[ERROR] Failed executing {label}: {e}", file=sys.stderr)
        raise


def _extract_seed_statements_from_dump(dump_text: str) -> Tuple[List[str], List[str]]:
    """
    From a pg_dump file, extract only the data rows and sequence set commands we need.

    Returns:
      (insert_statements, setval_statements)
    """
    inserts: List[str] = []
    setvals: List[str] = []

    # We only care about INSERT INTO public.* ...; lines (pg_dump 1-line per insert in provided file)
    insert_re = re.compile(r"^\s*INSERT INTO public\.[a-zA-Z0-9_]+\s*\(.*?\)\s*VALUES\s*\(.*\);\s*$")
    setval_re = re.compile(r"^\s*SELECT pg_catalog\.setval\('public\.[a-zA-Z0-9_]+',\s*\d+,\s*(true|false)\);\s*$")

    for line in dump_text.splitlines():
        line_stripped = line.strip()
        if insert_re.match(line_stripped):
            # Make idempotent: INSERT ... ON CONFLICT DO NOTHING;
            # Safe because every referenced table in the dump has a unique/primary key constraint.
            # Insert lines are single-line in the provided dump.
            # Inject "ON CONFLICT DO NOTHING" before the trailing semicolon.
            line_no_semicolon = line_stripped[:-1] if line_stripped.endswith(";") else line_stripped
            inserts.append(f"{line_no_semicolon} ON CONFLICT DO NOTHING;")
        elif setval_re.match(line_stripped):
            setvals.append(line_stripped)

    return inserts, setvals


def _seed_data(conn) -> None:
    """Extract INSERTs and sequence setvals from data dump and apply idempotently."""
    dump_text = _read_file(DATA_PATH)
    insert_sqls, setval_sqls = _extract_seed_statements_from_dump(dump_text)

    with conn.cursor() as cur:
        if insert_sqls:
            print(f"[INFO] Seeding rows with {len(insert_sqls)} INSERT statements (idempotent)...")
            _execute_sql(cur, "\n".join(insert_sqls), "seed inserts")

        if setval_sqls:
            print(f"[INFO] Applying {len(setval_sqls)} sequence setval statements...")
            _execute_sql(cur, "\n".join(setval_sqls), "sequence setvals")


def _apply_schema(conn) -> None:
    """Execute full schema dump once on a fresh database."""
    schema_sql_raw = _read_file(SCHEMA_PATH)
    schema_sql = _sanitize_pg_dump(schema_sql_raw)
    with conn.cursor() as cur:
        print(f"[INFO] Applying schema from {SCHEMA_PATH} (sanitized) ...")
        _execute_sql(cur, schema_sql, "schema")


def _apply_repo_base_schema(conn) -> None:
    """Apply base schema from repo db/schema.sql (preferred for compatibility)."""
    base_schema_path = os.path.join(BASE_DIR, "db", "schema.sql")
    if not os.path.exists(base_schema_path):
        raise FileNotFoundError(f"Missing base schema: {base_schema_path}")
    base_sql = _read_file(base_schema_path)
    with conn.cursor() as cur:
        print("[INFO] Applying base schema from db/schema.sql ...")
        _execute_sql(cur, base_sql, "repo base schema")


def _apply_migrations(conn) -> None:
    """Apply SQL migrations from db/migrations using a simple migration_history registry."""
    migrations_dir = os.path.join(BASE_DIR, "db", "migrations")
    if not os.path.isdir(migrations_dir):
        print(f"[WARN] Migrations directory not found: {migrations_dir} -- skipping.", file=sys.stderr)
        return
    with conn.cursor() as cur:
        # Ensure migration registry exists
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS migration_history (
                id SERIAL PRIMARY KEY,
                filename TEXT NOT NULL UNIQUE,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        # Determine migrations to apply
        try:
            filenames = sorted([f for f in os.listdir(migrations_dir) if f.lower().endswith(".sql")])
        except Exception as e:
            print(f"[ERROR] Failed to list migrations: {e}", file=sys.stderr)
            return
        for fname in filenames:
            cur.execute("SELECT 1 FROM migration_history WHERE filename = %s", (fname,))
            if cur.fetchone():
                # Already applied
                continue
            path = os.path.join(migrations_dir, fname)
            try:
                sql = _read_file(path)
            except Exception as e:
                print(f"[ERROR] Failed to read migration {fname}: {e}", file=sys.stderr)
                raise
            print(f"[INFO] Applying migration: {fname} ...")
            try:
                _execute_sql(cur, sql, f"migration {fname}")
                cur.execute("INSERT INTO migration_history (filename) VALUES (%s)", (fname,))
            except Exception as e:
                print(f"[ERROR] Migration failed: {fname}: {e}", file=sys.stderr)
                raise


def main() -> int:
    # Verify files exist
    if not os.path.exists(SCHEMA_PATH):
        print(f"[ERROR] Missing schema file: {SCHEMA_PATH}", file=sys.stderr)
        return 2
    if not os.path.exists(DATA_PATH):
        print(f"[ERROR] Missing data file: {DATA_PATH}", file=sys.stderr)
        return 2

    try:
        conn = _connect()
    except Exception as e:
        print(f"[ERROR] Could not connect to database: {e}", file=sys.stderr)
        return 1

    try:
        with conn.cursor() as cur:
            fresh = _is_fresh_database(cur)

        if fresh:
            print("[INFO] Detected fresh database. Creating schema (repo base preferred) ...")
            try:
                _apply_repo_base_schema(conn)
            except Exception as base_exc:
                print(f"[WARN] Failed to apply db/schema.sql ({base_exc}); falling back to sanitized dump.", file=sys.stderr)
                _apply_schema(conn)
        else:
            print("[INFO] Existing schema detected. Skipping schema creation.")

        print("[INFO] Applying migrations from db/migrations ...")
        _apply_migrations(conn)

        print("[INFO] Seeding baseline data ...")
        _seed_data(conn)

        print("[SUCCESS] Database initialization/migration complete.")
        return 0
    finally:
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())