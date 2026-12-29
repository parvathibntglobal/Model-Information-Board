# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Verify the re-keyed pictures through judge.news_report_pictures.served (the route's own read), then
VACUUM FULL news_report_picture so the freed space returns to the disk."""
import hashlib
import io
import os
import sys

sys.path.insert(0, "C:/Users/anooj/mib-repeat-check")
import psycopg  # noqa: E402
from PIL import Image  # noqa: E402

from judge.news_report_pictures import served  # noqa: E402

with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '300s'")
    refs = conn.execute(
        "SELECT r.id, r.status, r.public -> 'picture' ->> 'id', (r.public -> 'picture' ->> 'width')::int, "
        "(r.public -> 'picture' ->> 'height')::int FROM news_report r "
        "WHERE r.public -> 'picture' ->> 'kind' = 'generated'").fetchall()
    ok = bad = 0
    for rid, status, pid, w, h in refs:
        got = served(conn, pid, approved_only=(status == "approved"))
        if got is None:
            print("MISSING", rid, status, pid)
            bad += 1
            continue
        kind, data = got
        im = Image.open(io.BytesIO(data))
        im.load()
        if kind != "image/webp" or im.format != "WEBP" or im.size != (w, h) or \
                hashlib.sha256(data).hexdigest()[:24] != pid:
            print("WRONG", rid, pid, kind, im.format, im.size, (w, h))
            bad += 1
        else:
            ok += 1
    n, size = conn.execute("SELECT count(*), sum(octet_length(bytes)) FROM news_report_picture").fetchone()
    orphans = conn.execute(
        "SELECT count(*) FROM news_report_picture p WHERE NOT EXISTS (SELECT 1 FROM news_report r "
        "WHERE r.public -> 'picture' ->> 'id' = p.id)").fetchone()[0]
    print(f"served and decoded: {ok} ok, {bad} failed, of {len(refs)} reports; table {n} rows, "
          f"{size / 1e6:.1f} MB of bytes; {orphans} rows no report names")
    if bad == 0 and "--vacuum" in sys.argv:
        t0 = conn.execute("SELECT pg_size_pretty(pg_total_relation_size('news_report_picture'))").fetchone()[0]
        conn.execute("VACUUM FULL news_report_picture")
        t1 = conn.execute("SELECT pg_size_pretty(pg_total_relation_size('news_report_picture'))").fetchone()[0]
        db = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
        print(f"VACUUM FULL news_report_picture: {t0} -> {t1}; database now {db}")
