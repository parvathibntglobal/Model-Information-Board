"""
Shared psycopg connection pool.

Provides a module-level singleton ``ConnectionPool`` (lazy-initialised on first
use) so that every module can borrow connections instead of creating raw ones.

Usage::

    from src.db_pool import get_connection

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from typing import Optional

try:
    from src.settings_provider import get_secret, get_setting_value
except Exception:
    get_secret = lambda key, default=None: os.getenv(key, default)  # type: ignore
    get_setting_value = lambda key, default=None: os.getenv(key, default)  # type: ignore

import psycopg  # type: ignore
from psycopg.conninfo import make_conninfo  # type: ignore
from psycopg.rows import dict_row  # type: ignore
from psycopg_pool import ConnectionPool  # type: ignore

logger = logging.getLogger("yt.db_pool")

_pool: Optional[ConnectionPool] = None
_pool_lock = threading.Lock()

_bg_pool: Optional[ConnectionPool] = None
_bg_pool_lock = threading.Lock()

_stats_thread_started = False
_stats_thread_lock = threading.Lock()
_stall_state: "dict[str, tuple[int, int]]" = {}
POOL_STATS_INTERVAL_SECONDS = float(os.getenv("DB_POOL_STATS_INTERVAL_SECONDS", "30"))

# Identifies our backends in pg_stat_activity so the sampler can filter to
# this app and ignore other clients on shared Postgres. Must be ≤63 chars.
APPLICATION_NAME = os.getenv("DB_APPLICATION_NAME", "ytvc-api")

# API pool — serves short-lived route handlers; sized for high concurrency.
API_POOL_MIN_SIZE = int(os.getenv("DB_API_POOL_MIN", "5"))
API_POOL_MAX_SIZE = int(os.getenv("DB_API_POOL_MAX", "30"))

# Background pool — serves long-running pipelines (AI PIS, transcription,
# cron jobs) so they cannot starve API routes. Sized to match pgbouncer's
# default_pool_size (see docs/pgbouncer-setup.md) so the upstream pooler is
# the bottleneck, not this client-side pool.
BG_POOL_MIN_SIZE = int(os.getenv("DB_BG_POOL_MIN", "2"))
BG_POOL_MAX_SIZE = int(os.getenv("DB_BG_POOL_MAX", "25"))

# Legacy aliases kept for any code that reads the old constants.
POOL_MIN_SIZE = API_POOL_MIN_SIZE
POOL_MAX_SIZE = API_POOL_MAX_SIZE


def _build_dsn() -> str:
    """Build a Postgres DSN from settings_provider (DB first) with env fallbacks."""
    # Prefer a full DSN/URL if available
    dsn = get_setting_value("POSTGRES_URL") or os.getenv("POSTGRES_URL")
    if dsn:
        return dsn

    # Fall back to individual components
    host = get_setting_value("POSTGRES_HOST") or os.getenv("POSTGRES_HOST", "localhost")
    port = get_setting_value("POSTGRES_PORT") or os.getenv("POSTGRES_PORT", "5432")
    dbname = get_setting_value("POSTGRES_DB") or os.getenv("POSTGRES_DB", "ytvideocollection")
    user = get_setting_value("POSTGRES_USER") or os.getenv("POSTGRES_USER", "postgres")
    password = get_secret("POSTGRES_PASSWORD") or os.getenv("POSTGRES_PASSWORD", "")

    # PORT FIX: keyword form via make_conninfo (quotes a password with spaces or
    # quotes, which the old URL f-string did not escape).
    return make_conninfo(host=host, port=port, dbname=dbname, user=user,
                         password=password or None)


def _configure_connection(conn: psycopg.Connection) -> None:
    """Called by the pool for every new connection."""
    conn.row_factory = dict_row
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            cur.execute("SET idle_in_transaction_session_timeout = '300000'")
            cur.execute("SET statement_timeout = '60000'")
            # Tag every connection so pg_stat_activity / SHOW POOLS can filter
            # to our app. Quoted to survive any odd chars in the name.
            cur.execute("SET application_name = %s", (APPLICATION_NAME,))
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.warning("Failed to apply Postgres-side timeouts on new connection: %r", exc)


def _sample_pg_stat_activity(conn) -> "dict[str, Optional[int]]":
    """Roll up pg_stat_activity for our application. Returns dict of counts.

    Filtered to `application_name LIKE '<APPLICATION_NAME>%'` so we don't pick
    up other apps on a shared Postgres. Caller's connection is reused; we open
    our own cursor and never touch the surrounding transaction state.
    """
    out: "dict[str, Optional[int]]" = {
        "pg_total": None,
        "pg_active": None,
        "pg_idle": None,
        "pg_idle_in_tx": None,
        "pg_max_age_sec": None,
        "pg_max_idle_in_tx_sec": None,
    }
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*)::int                                                       AS pg_total,
                    COUNT(*) FILTER (WHERE state = 'active')::int                       AS pg_active,
                    COUNT(*) FILTER (WHERE state = 'idle')::int                         AS pg_idle,
                    COUNT(*) FILTER (WHERE state = 'idle in transaction')::int          AS pg_idle_in_tx,
                    COALESCE(EXTRACT(EPOCH FROM MAX(now() - backend_start)), 0)::int    AS pg_max_age_sec,
                    COALESCE(
                        EXTRACT(EPOCH FROM MAX(now() - xact_start)
                                FILTER (WHERE state = 'idle in transaction')),
                        0
                    )::int                                                              AS pg_max_idle_in_tx_sec
                FROM pg_stat_activity
                WHERE backend_type = 'client backend'
                  AND application_name LIKE %s
                """,
                (f"{APPLICATION_NAME}%",),
            )
            row = cur.fetchone()
            if row:
                out.update({
                    "pg_total": row.get("pg_total"),
                    "pg_active": row.get("pg_active"),
                    "pg_idle": row.get("pg_idle"),
                    "pg_idle_in_tx": row.get("pg_idle_in_tx"),
                    "pg_max_age_sec": row.get("pg_max_age_sec"),
                    "pg_max_idle_in_tx_sec": row.get("pg_max_idle_in_tx_sec"),
                })
    except Exception as exc:
        logger.debug("pg_stat_activity sample failed: %r", exc)
    return out


def _sample_pgbouncer_stats() -> "dict[str, Optional[int]]":
    """Open a short-lived connection to PgBouncer admin and parse SHOW POOLS.

    Returns counts for the app's database, summed across pool entries.
    All-None on failure (missing creds, network, PgBouncer not in front, etc.).
    """
    out: "dict[str, Optional[int]]" = {
        "pgb_active": None, "pgb_waiting": None, "pgb_idle": None, "pgb_used": None,
    }
    try:
        if not _bool_setting("POOL_HEALTH_MONITORING_ENABLED", False):
            return out
        if not _bool_setting("DB_POOL_PGBOUNCER_ADMIN_ENABLED", False):
            return out
        # Build admin DSN — same host/port as POSTGRES_URL but db=pgbouncer.
        dsn = _build_dsn()
        if not dsn:
            return out
        admin_user = get_setting_value("DB_POOL_PGBOUNCER_ADMIN_USER") or os.getenv("DB_POOL_PGBOUNCER_ADMIN_USER")
        admin_pwd = get_secret("DB_POOL_PGBOUNCER_ADMIN_PASSWORD") or os.getenv("DB_POOL_PGBOUNCER_ADMIN_PASSWORD")
        if not admin_user:
            return out
        # Substitute db name → pgbouncer; preserve host:port from main DSN.
        admin_dsn = _rewrite_dsn_for_pgbouncer_admin(dsn, admin_user, admin_pwd)
        if not admin_dsn:
            return out
        # PgBouncer admin requires autocommit + simple-query protocol.
        with psycopg.connect(admin_dsn, autocommit=True, connect_timeout=5) as admin_conn:
            with admin_conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SHOW POOLS")
                rows = cur.fetchall() or []
        # Filter to rows for our database (the original DSN's dbname). Sum counts.
        target_db = _extract_dbname(dsn)
        cl_waiting = sv_active = sv_idle = sv_used = 0
        for r in rows:
            db = (r.get("database") or "").lower()
            if target_db and db != target_db.lower():
                continue
            cl_waiting += int(r.get("cl_waiting") or 0)
            sv_active  += int(r.get("sv_active") or 0)
            sv_idle    += int(r.get("sv_idle") or 0)
            sv_used    += int(r.get("sv_used") or 0)
        out["pgb_active"]  = sv_active
        out["pgb_waiting"] = cl_waiting
        out["pgb_idle"]    = sv_idle
        out["pgb_used"]    = sv_used
    except Exception as exc:
        logger.debug("pgbouncer SHOW POOLS sample failed: %r", exc)
    return out


def _bool_setting(key: str, default: bool) -> bool:
    try:
        from src.settings_provider import get_bool as _gb
        return _gb(key, default)
    except Exception:
        v = os.getenv(key)
        if v is None:
            return default
        return v.strip().lower() in {"1", "true", "yes", "on"}


def _extract_dbname(dsn: str) -> Optional[str]:
    """Pull the database name out of a libpq URL or keyword DSN."""
    try:
        if "://" in dsn:
            from urllib.parse import urlparse
            path = urlparse(dsn).path or ""
            return path.lstrip("/") or None
        for part in dsn.split():
            if part.startswith("dbname="):
                return part.split("=", 1)[1]
    except Exception:
        return None
    return None


def _rewrite_dsn_for_pgbouncer_admin(dsn: str, user: str, password: Optional[str]) -> Optional[str]:
    """Return a keyword DSN pointing at the same host:port but db=pgbouncer.

    PORT FIX: built with make_conninfo, not a URL f-string."""
    try:
        if "://" in dsn:
            from urllib.parse import urlparse
            u = urlparse(dsn)
            host = u.hostname or "localhost"
            port = u.port or 6432
        else:
            # Keyword form: take host/port from the DSN's own fields
            host = "localhost"
            port = "6432"
            for part in dsn.split():
                if part.startswith("host="):
                    host = part.split("=", 1)[1]
                elif part.startswith("port="):
                    port = part.split("=", 1)[1]
        return make_conninfo(host=host, port=port, dbname="pgbouncer", user=user,
                             password=password or None)
    except Exception:
        return None


def _persist_snapshot(pool_label: str, pool_stats: dict, pg_stats: dict, pgb_stats: dict) -> None:
    """Insert one row into pool_health_snapshots. No-op on any failure."""
    # Master switch: disables ALL new monitoring side effects (snapshot
    # persistence, pg_stat_activity probe, PgBouncer probe). The basic
    # pool.get_stats() log line keeps working independently.
    # Default OFF — opt-in via env or settings.
    if not _bool_setting("POOL_HEALTH_MONITORING_ENABLED", False):
        return
    if not _bool_setting("DB_POOL_SNAPSHOT_PERSIST_ENABLED", False):
        return
    try:
        # Use BG pool to avoid feeding back into API-pool exhaustion alerts.
        # Lazy import to avoid early pool init at module import time.
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO pool_health_snapshots (
                        pool_name,
                        pool_size, pool_max, pool_available, requests_waiting,
                        requests_num, requests_errors, usage_ms, requests_wait_ms, connections_errors,
                        pgb_active, pgb_waiting, pgb_idle, pgb_used,
                        pg_total, pg_active, pg_idle, pg_idle_in_tx,
                        pg_max_age_sec, pg_max_idle_in_tx_sec
                    ) VALUES (
                        %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s
                    )
                    """,
                    (
                        pool_label,
                        pool_stats.get("pool_size"), pool_stats.get("pool_max"),
                        pool_stats.get("pool_available"), pool_stats.get("requests_waiting"),
                        pool_stats.get("requests_num"), pool_stats.get("requests_errors"),
                        pool_stats.get("usage_ms"), pool_stats.get("requests_wait_ms"),
                        pool_stats.get("connections_errors"),
                        pgb_stats.get("pgb_active"), pgb_stats.get("pgb_waiting"),
                        pgb_stats.get("pgb_idle"), pgb_stats.get("pgb_used"),
                        pg_stats.get("pg_total"), pg_stats.get("pg_active"),
                        pg_stats.get("pg_idle"), pg_stats.get("pg_idle_in_tx"),
                        pg_stats.get("pg_max_age_sec"), pg_stats.get("pg_max_idle_in_tx_sec"),
                    ),
                )
            conn.commit()
    except Exception as exc:
        logger.debug("pool_health_snapshots insert failed for %s: %r", pool_label, exc)


def _start_stats_sampler() -> None:
    """Spawn a daemon thread that periodically logs both pools' stats to logs/db_pool/.

    Idempotent: only the first call starts the thread. The interval is controlled
    by DB_POOL_STATS_INTERVAL_SECONDS (default 30). Logs each tick as a single line
    so it survives a hard server crash (file is flushed per emit).
    """
    global _stats_thread_started
    if _stats_thread_started:
        return
    with _stats_thread_lock:
        if _stats_thread_started:
            return

        try:
            from src.pipeline_logger import db_pool_logger
        except Exception:
            return
        stat_log = db_pool_logger()

        def _sample_loop():
            import time as _time
            while True:
                try:
                    parts = []
                    stall_warnings = []
                    # Sample PgBouncer once per cycle (shared across pools).
                    pgb_stats = _sample_pgbouncer_stats()
                    # Sample pg_stat_activity once per cycle using the BG pool
                    # so we don't reach into the API pool while sampling it.
                    pg_stats = {
                        "pg_total": None, "pg_active": None, "pg_idle": None,
                        "pg_idle_in_tx": None, "pg_max_age_sec": None,
                        "pg_max_idle_in_tx_sec": None,
                    }
                    if _bg_pool is not None and _bool_setting("POOL_HEALTH_MONITORING_ENABLED", False):
                        try:
                            with get_bg_connection() as _aconn:
                                pg_stats = _sample_pg_stat_activity(_aconn)
                        except Exception as exc:
                            logger.debug("pg_stat_activity outer sample failed: %r", exc)

                    for label, ref in (("api", _pool), ("bg", _bg_pool)):
                        if ref is None:
                            continue
                        try:
                            stats = ref.get_stats()
                        except Exception as exc:
                            parts.append(f"{label}=stats_err:{type(exc).__name__}")
                            continue
                        parts.append(
                            f"{label} "
                            f"size={stats.get('pool_size', '-')}/"
                            f"{stats.get('pool_max', '-')} "
                            f"avail={stats.get('pool_available', '-')} "
                            f"waiting={stats.get('requests_waiting', 0)} "
                            f"queued_total={stats.get('requests_queued', 0)} "
                            f"req_total={stats.get('requests_num', 0)} "
                            f"errors={stats.get('requests_errors', 0)} "
                            f"usage_ms={stats.get('usage_ms', 0)} "
                            f"wait_ms={stats.get('requests_wait_ms', 0)} "
                            f"conn_errors={stats.get('connections_errors', 0)}"
                        )

                        pool_available = stats.get("pool_available", 0) or 0
                        requests_waiting = stats.get("requests_waiting", 0) or 0
                        usage_ms = stats.get("usage_ms", 0) or 0
                        last_usage_ms, stall_samples = _stall_state.get(label, (usage_ms, 0))
                        if pool_available == 0 and requests_waiting > 0 and usage_ms == last_usage_ms:
                            stall_samples += 1
                        else:
                            stall_samples = 0
                            last_usage_ms = usage_ms
                        _stall_state[label] = (last_usage_ms, stall_samples)

                        if stall_samples >= 5:
                            pool_size = stats.get("pool_size", "-")
                            pool_max = stats.get("pool_max", "-")
                            stall_warnings.append(
                                f"pool {label} STALLED: usage_ms unchanged at {usage_ms} "
                                f"for {stall_samples} samples while size={pool_size}/{pool_max} "
                                f"waiting={requests_waiting}"
                            )

                        # Persist snapshot row (per-pool; pg/pgb stats are
                        # global so they're recorded on both rows).
                        _persist_snapshot(label, stats, pg_stats, pgb_stats)
                    if parts:
                        # Append global counts so log line tells the full story.
                        suffix_bits = []
                        if pg_stats.get("pg_total") is not None:
                            suffix_bits.append(
                                f"pg total={pg_stats['pg_total']} "
                                f"active={pg_stats['pg_active']} "
                                f"idle={pg_stats['pg_idle']} "
                                f"idle_tx={pg_stats['pg_idle_in_tx']} "
                                f"max_age={pg_stats['pg_max_age_sec']}s "
                                f"max_idle_tx={pg_stats['pg_max_idle_in_tx_sec']}s"
                            )
                        if pgb_stats.get("pgb_active") is not None:
                            suffix_bits.append(
                                f"pgb active={pgb_stats['pgb_active']} "
                                f"waiting={pgb_stats['pgb_waiting']} "
                                f"idle={pgb_stats['pgb_idle']} "
                                f"used={pgb_stats['pgb_used']}"
                            )
                        if suffix_bits:
                            parts.extend(suffix_bits)
                        stat_log.info(" | ".join(parts))
                    for msg in stall_warnings:
                        stat_log.warning(msg)
                except Exception as exc:
                    try:
                        stat_log.error("stats sampler iteration failed: %r", exc)
                    except Exception:
                        pass
                _time.sleep(POOL_STATS_INTERVAL_SECONDS)

        t = threading.Thread(target=_sample_loop, name="db-pool-stats-sampler", daemon=True)
        t.start()
        _stats_thread_started = True


def _get_pool() -> ConnectionPool:
    """Return the API connection pool (singleton, lazy-initialised).

    This pool is intended for short-lived API route handlers.  Background /
    pipeline code should use ``_get_bg_pool()`` instead.
    """
    global _pool
    if _pool is not None:
        return _pool

    with _pool_lock:
        if _pool is not None:
            return _pool

        dsn = _build_dsn()
        if not dsn:
            raise RuntimeError("Cannot determine Postgres DSN; set POSTGRES_URL or individual PG* vars.")

        logger.info("Initialising API connection pool (min=%d, max=%d)", API_POOL_MIN_SIZE, API_POOL_MAX_SIZE)
        _pool = ConnectionPool(
            conninfo=dsn,
            min_size=API_POOL_MIN_SIZE,
            max_size=API_POOL_MAX_SIZE,
            configure=_configure_connection,
            check=ConnectionPool.check_connection,
            max_idle=10 * 60.0,
            max_lifetime=60 * 60.0,
            reconnect_timeout=5 * 60.0,
            # prepare_threshold=None disables psycopg3's automatic server-side
            # prepared statements. Required under pgbouncer transaction pooling
            # (docs/pgbouncer-setup.md): prepared plans live on a specific
            # server backend, but pgbouncer may route the next transaction to
            # a different backend → "prepared statement does not exist" errors.
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
        )
        try:
            _start_stats_sampler()
        except Exception:
            pass
        return _pool


def _get_bg_pool() -> ConnectionPool:
    """Return the background / pipeline connection pool (singleton, lazy-initialised).

    Intended for long-running work: AI PIS orchestration, transcription,
    cron jobs, etc.  Separate from the API pool so heavy pipelines cannot
    starve lightweight route handlers.
    """
    global _bg_pool
    if _bg_pool is not None:
        return _bg_pool

    with _bg_pool_lock:
        if _bg_pool is not None:
            return _bg_pool

        dsn = _build_dsn()
        if not dsn:
            raise RuntimeError("Cannot determine Postgres DSN; set POSTGRES_URL or individual PG* vars.")

        logger.info("Initialising background connection pool (min=%d, max=%d)", BG_POOL_MIN_SIZE, BG_POOL_MAX_SIZE)
        _bg_pool = ConnectionPool(
            conninfo=dsn,
            min_size=BG_POOL_MIN_SIZE,
            max_size=BG_POOL_MAX_SIZE,
            configure=_configure_connection,
            check=ConnectionPool.check_connection,
            max_idle=10 * 60.0,
            max_lifetime=60 * 60.0,
            reconnect_timeout=5 * 60.0,
            # prepare_threshold=None disables psycopg3's automatic server-side
            # prepared statements. Required under pgbouncer transaction pooling
            # (docs/pgbouncer-setup.md): prepared plans live on a specific
            # server backend, but pgbouncer may route the next transaction to
            # a different backend → "prepared statement does not exist" errors.
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
        )
        try:
            _start_stats_sampler()
        except Exception:
            pass
        return _bg_pool


@contextmanager
def get_connection():
    """Borrow a connection from the API pool.

    The connection is returned to the pool when the context manager exits.
    On normal exit the transaction is committed; on exception it is rolled back.

    Usage::

        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    """
    pool = _get_pool()
    with pool.connection() as conn:
        yield conn


@contextmanager
def get_bg_connection():
    """Borrow a connection from the background pool.

    Same semantics as ``get_connection()`` but draws from the background pool
    so long-running work does not compete with API route handlers.
    """
    pool = _get_bg_pool()
    with pool.connection() as conn:
        yield conn


def close_pool() -> None:
    """Shut down both pools gracefully (e.g. on application shutdown)."""
    global _pool, _bg_pool
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.close()
                logger.info("API connection pool closed.")
            except Exception as exc:
                logger.warning("Error closing API connection pool: %s", exc)
            finally:
                _pool = None
    with _bg_pool_lock:
        if _bg_pool is not None:
            try:
                _bg_pool.close()
                logger.info("Background connection pool closed.")
            except Exception as exc:
                logger.warning("Error closing background connection pool: %s", exc)
            finally:
                _bg_pool = None
