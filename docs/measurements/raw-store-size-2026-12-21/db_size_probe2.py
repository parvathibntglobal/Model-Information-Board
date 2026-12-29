# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Read-only composition probe of the three largest tables in the shared database."""
import os

import psycopg

Q = {
    "raw_blob by month stored": """
        SELECT to_char(stored_at, 'YYYY-MM') AS month, count(*) AS rows,
               pg_size_pretty(sum(octet_length(data))) AS stored, pg_size_pretty(sum(size)) AS uncompressed
        FROM raw_blob GROUP BY 1 ORDER BY 1""",
    "raw_blob by stored size band": """
        SELECT CASE WHEN octet_length(data) < 10000 THEN 'a <10 kB' WHEN octet_length(data) < 100000 THEN 'b 10-100 kB'
                    WHEN octet_length(data) < 1000000 THEN 'c 100 kB-1 MB' ELSE 'd >=1 MB' END AS band,
               count(*) AS rows, pg_size_pretty(sum(octet_length(data))) AS stored
        FROM raw_blob GROUP BY 1 ORDER BY 1""",
    "raw_blob tombstones": "SELECT count(*) FROM raw_blob WHERE key LIKE '%.tombstone'",
    "columns naming a raw ref": """
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND (column_name LIKE '%raw_ref%' OR column_name LIKE '%raw_key%')
        ORDER BY 1""",
    "iai_item by verdict and drop stage": """
        SELECT verdict, coalesce(drop_stage, '-') AS drop_stage, count(*) AS rows,
               pg_size_pretty(sum(pg_column_size(i.*))) AS row_bytes,
               count(*) FILTER (WHERE body <> '' OR title <> '') AS with_text
        FROM iai_item i GROUP BY 1, 2 ORDER BY sum(pg_column_size(i.*)) DESC""",
    "iai_item widest columns": """
        SELECT pg_size_pretty(sum(pg_column_size(body))) AS body, pg_size_pretty(sum(pg_column_size(title))) AS title,
               pg_size_pretty(sum(pg_column_size(engagement))) AS engagement,
               pg_size_pretty(sum(pg_column_size(matched_terms))) AS matched_terms,
               pg_size_pretty(sum(pg_column_size(i.*))) AS whole_rows
        FROM iai_item i""",
    "news_report_picture": """
        SELECT model, to_char(min(created_at), 'YYYY-MM-DD') AS first, to_char(max(created_at), 'YYYY-MM-DD') AS last,
               count(*) AS rows, pg_size_pretty(sum(octet_length(bytes))) AS bytes
        FROM news_report_picture GROUP BY 1 ORDER BY 1""",
    "bench_snapshot": """
        SELECT count(*) AS rows, pg_size_pretty(sum(pg_column_size(b.*))) AS bytes FROM bench_snapshot b""",
    "blog_post status": """
        SELECT status, count(*) AS rows, pg_size_pretty(sum(pg_column_size(b.*))) AS bytes FROM blog_post b GROUP BY 1""",
}

with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '120s'")
    conn.execute("SET default_transaction_read_only = on")
    for name, sql in Q.items():
        print(f"\n== {name}")
        try:
            cur = conn.execute(sql)
            print(" | ".join(d.name for d in cur.description))
            for row in cur.fetchall():
                print(" | ".join(str(v) for v in row))
        except Exception as e:  # noqa: BLE001 - a refused query is reported, not fatal
            print(f"refused: {type(e).__name__}: {str(e).splitlines()[0]}")
