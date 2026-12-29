# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Read-only: where are news_report_picture ids referenced? Counts per table and column."""
import os

import psycopg

with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '120s'")
    conn.execute("SET default_transaction_read_only = on")
    ids = [r[0] for r in conn.execute("SELECT id FROM news_report_picture").fetchall()]
    print("picture ids:", len(ids))
    cols = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public' "
        "AND data_type IN ('text','jsonb','json') AND table_name <> 'news_report_picture' "
        "AND table_name IN (SELECT relname FROM pg_stat_user_tables WHERE n_live_tup < 200000)").fetchall()
    pattern = "(" + "|".join(ids) + ")"
    for t, c in cols:
        try:
            n = conn.execute(f'SELECT count(*) FROM "{t}" WHERE "{c}"::text ~ %s', (pattern,)).fetchone()[0]
        except Exception as e:  # noqa: BLE001
            print(f"  {t}.{c}: refused {type(e).__name__}")
            continue
        if n:
            print(f"  {t}.{c}: {n} rows")
    used = conn.execute(
        "SELECT count(DISTINCT p.id) FROM news_report_picture p JOIN news_report r "
        "ON r.public -> 'picture' ->> 'id' = p.id").fetchone()[0]
    approved = conn.execute(
        "SELECT count(DISTINCT p.id) FROM news_report_picture p JOIN news_report r "
        "ON r.public -> 'picture' ->> 'id' = p.id AND r.status = 'approved'").fetchone()[0]
    print("pictures named by a report's public.picture.id:", used, "; by an approved report:", approved)
