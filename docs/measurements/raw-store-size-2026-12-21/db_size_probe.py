# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Read-only size probe of the shared database (DATABASE_URL). Prints no credentials."""
import os

import psycopg

Q = {
    "databases": """
        SELECT datname, pg_size_pretty(pg_database_size(datname)) AS size, pg_database_size(datname) AS b
        FROM pg_database ORDER BY b DESC""",
    "tables": """
        SELECT n.nspname || '.' || c.relname AS rel,
               pg_size_pretty(pg_total_relation_size(c.oid)) AS total,
               pg_size_pretty(pg_relation_size(c.oid)) AS heap,
               pg_size_pretty(pg_indexes_size(c.oid)) AS idx,
               pg_size_pretty(pg_total_relation_size(c.oid) - pg_relation_size(c.oid) - pg_indexes_size(c.oid)) AS toast,
               s.n_live_tup, s.n_dead_tup,
               to_char(greatest(s.last_vacuum, s.last_autovacuum), 'YYYY-MM-DD HH24:MI') AS last_vac,
               pg_total_relation_size(c.oid) AS b
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
        WHERE c.relkind IN ('r', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
        ORDER BY b DESC LIMIT 30""",
    "unused_indexes_over_10MB": """
        SELECT s.relname, s.indexrelname, pg_size_pretty(pg_relation_size(s.indexrelid)) AS size, s.idx_scan
        FROM pg_stat_user_indexes s JOIN pg_index i ON i.indexrelid = s.indexrelid
        WHERE s.idx_scan = 0 AND NOT i.indisunique AND NOT i.indisprimary
          AND pg_relation_size(s.indexrelid) > 10 * 1024 * 1024
        ORDER BY pg_relation_size(s.indexrelid) DESC""",
    "stats_reset": "SELECT stats_reset FROM pg_stat_database WHERE datname = current_database()",
    "wal": "SELECT pg_size_pretty(sum(size)) AS wal, count(*) AS files FROM pg_ls_waldir()",
    "slots": "SELECT slot_name, active, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained FROM pg_replication_slots",
    "settings": """SELECT name, setting, unit FROM pg_settings
        WHERE name IN ('max_wal_size','min_wal_size','wal_keep_size','autovacuum','archive_mode')""",
}

with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20, autocommit=True) as conn:
    conn.execute("SET statement_timeout = '60s'")
    conn.execute("SET default_transaction_read_only = on")
    for name, sql in Q.items():
        print(f"\n== {name}")
        try:
            cur = conn.execute(sql)
            cols = [d.name for d in cur.description if d.name != "b"]
            print(" | ".join(cols))
            for row in cur.fetchall():
                print(" | ".join(str(v) for d, v in zip(cur.description, row, strict=True) if d.name != "b"))
        except Exception as e:  # noqa: BLE001 - a refused view is reported, not fatal
            print(f"refused: {type(e).__name__}: {str(e).splitlines()[0]}")
