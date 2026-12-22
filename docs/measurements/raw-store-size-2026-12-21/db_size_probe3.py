# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Read-only: classify raw_blob payloads by SHAPE only (JSON top-level keys / HTML), never printing text.

Samples blobs per size band; also lists columns elsewhere that hold raw-store refs.
"""
import json
import os
import zlib
from collections import Counter

import psycopg

BANDS = [("a <10 kB", 0, 10_000), ("b 10-100 kB", 10_000, 100_000),
         ("c 100 kB-1 MB", 100_000, 1_000_000), ("d >=1 MB", 1_000_000, 10**12)]


def shape(raw: bytes) -> str:
    s = raw.lstrip()[:1]
    if s in (b"{", b"["):
        try:
            obj = json.loads(raw)
        except ValueError:
            return "json? (unparsed)"
        if isinstance(obj, dict):
            keys = sorted(obj)[:4]
            return "json{" + ",".join(k[:18] for k in keys) + "}"
        return "json[list]"
    if s == b"<":
        return "html/xml"
    return "other"


with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '120s'")
    conn.execute("SET default_transaction_read_only = on")
    for name, lo, hi in BANDS:
        rows = conn.execute(
            "SELECT data FROM raw_blob TABLESAMPLE SYSTEM (5) "
            "WHERE octet_length(data) >= %s AND octet_length(data) < %s LIMIT 150", (lo, hi)).fetchall()
        c = Counter(shape(zlib.decompress(r[0])) for r in rows)
        print(f"\n== {name}: {len(rows)} sampled")
        for k, n in c.most_common(8):
            print(f"  {n:4d}  {k}")
    print("\n== columns that may hold raw-store refs")
    cur = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public' "
        "AND data_type='text' AND (column_name LIKE '%%ref' OR column_name LIKE '%%payload%%' OR column_name LIKE '%%blob%%')")
    for t, col in cur.fetchall():
        try:
            n = conn.execute(f'SELECT count(*) FROM "{t}" WHERE "{col}" LIKE %s', ("raw/%",)).fetchone()[0]
        except Exception as e:  # noqa: BLE001
            n = f"refused {type(e).__name__}"
        if n:
            print(f"  {t}.{col}: {n}")
