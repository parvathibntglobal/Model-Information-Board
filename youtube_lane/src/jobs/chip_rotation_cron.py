"""
chip_rotation_cron.py — Hourly chip rotation orchestrator (HIL).

This module implements the hourly chip rotation cron for AI_FILTERED-style chip
collectors. On each wake-up it picks **at most one** enabled chip per round-robin
fairness ordering, subject to:
  - Master toggle CHIP_ROTATION_ENABLED
  - A pause flag (settings.chip_collection_paused_until) that auto-pauses on
    captcha/blocked errors
  - Quiet hours (CHIP_ROTATION_QUIET_START_HOUR/END_HOUR, IST)
  - Daily cap across all chips (CHIP_ROTATION_DAILY_CAP)
  - Min gap between successful runs (CHIP_ROTATION_MIN_GAP_MINUTES)
  - Round-robin fairness: every chip gets round 1 (1 run today) before any chip
    gets round 2, etc., up to its configured daily_runs

It also folds the YouTube filter-bar inventory (collector._chip_inventory) into
the candidate_chips review queue so admins can promote new chips from the
admin HIL UI.

Public entry points:
  run_chip_rotation_hourly()  — APScheduler-friendly hourly entry point
  run_chip_rotation_now(force=False) — manual trigger via admin route
  get_rotation_status()       — status payload for admin UI

Settings keys (all DB-first via settings_provider, env fallback):
  CHIP_ROTATION_ENABLED              (bool, default False)
  CHIP_ROTATION_QUIET_START_HOUR     (int hour 0-23, default 0)
  CHIP_ROTATION_QUIET_END_HOUR       (int hour 0-23, default 6)
  CHIP_ROTATION_DAILY_CAP            (int, default 12)
  CHIP_ROTATION_MIN_GAP_MINUTES      (int, default 60)
  CHIP_ROTATION_JITTER_MINUTES       (int, default 15)
  CHIP_ROTATION_PAUSE_HOURS_ON_BLOCK (int, default 6)
  chip_collection_paused_until       (ISO timestamp string in settings table)
"""
from __future__ import annotations

import logging
import os
import random
import time as _time
from datetime import datetime, timedelta, timezone, time as dt_time
from typing import Any, Dict, List, Optional, Tuple

from psycopg.rows import dict_row

logger = logging.getLogger("yt.chip_rotation")


# ---------------------------------------------------------------------------
# Connection + settings helpers
# ---------------------------------------------------------------------------

def _get_conn():
    from src.api.utils import get_bg_db_connection
    return get_bg_db_connection()


def _get_setting(key: str, default):
    """Read from settings_provider with env fallback. default returned typed."""
    try:
        from src.settings_provider import get_setting_value, get_bool
        if isinstance(default, bool):
            return get_bool(key, default)
        val = get_setting_value(key)
        if val is None or str(val).strip() == "":
            return default
        if isinstance(default, int):
            try:
                return int(val)
            except Exception:
                return default
        return val
    except Exception:
        env_v = os.getenv(key)
        if env_v is None or env_v.strip() == "":
            return default
        if isinstance(default, bool):
            return env_v.strip().lower() in ("1", "true", "yes", "on")
        if isinstance(default, int):
            try:
                return int(env_v)
            except Exception:
                return default
        return env_v


# IST timezone for quiet hours (project standard from CLAUDE.md)
try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    _TZ = timezone.utc


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_CAPTCHA_TOKENS = (
    "captcha",
    "unusual traffic",
    "verify it's you",
    "are you a robot",
    "blocked",
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _ist_now() -> datetime:
    return _now_utc().astimezone(_TZ)


def _start_of_today_ist_utc() -> datetime:
    """Return the start-of-today (IST midnight) expressed as a UTC datetime."""
    now_ist = _ist_now()
    midnight_ist = datetime.combine(now_ist.date(), dt_time(0, 0, 0), tzinfo=_TZ)
    return midnight_ist.astimezone(timezone.utc)


def _read_paused_until(conn) -> Optional[datetime]:
    """Read settings.chip_collection_paused_until -> tz-aware datetime or None."""
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT value FROM settings WHERE key = %s LIMIT 1",
                ("chip_collection_paused_until",),
            )
            row = cur.fetchone()
            if not row:
                return None
            raw = row.get("value")
            if not raw:
                return None
            try:
                dt = datetime.fromisoformat(str(raw).strip())
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            except Exception:
                return None
    except Exception:
        logger.warning("Could not read chip_collection_paused_until setting", exc_info=True)
        return None


def _write_paused_until(conn, until_dt: datetime) -> None:
    """INSERT/UPDATE settings.chip_collection_paused_until with type='text'."""
    try:
        iso = until_dt.astimezone(timezone.utc).isoformat()
        with conn.cursor() as cur:
            # Try with updated_at; fall back if column missing.
            try:
                cur.execute(
                    """
                    INSERT INTO settings (key, value, type)
                    VALUES (%s, %s, 'text')
                    ON CONFLICT (key) DO UPDATE
                      SET value = EXCLUDED.value,
                          updated_at = NOW()
                    """,
                    ("chip_collection_paused_until", iso),
                )
            except Exception:
                conn.rollback()
                cur.execute(
                    """
                    INSERT INTO settings (key, value, type)
                    VALUES (%s, %s, 'text')
                    ON CONFLICT (key) DO UPDATE
                      SET value = EXCLUDED.value
                    """,
                    ("chip_collection_paused_until", iso),
                )
        conn.commit()
        logger.warning("chip_rotation: paused until %s", iso)
    except Exception:
        logger.exception("Failed to persist chip_collection_paused_until")
        try:
            conn.rollback()
        except Exception:
            pass


def _is_captcha_error(exc: Exception, collector: Any) -> bool:
    msg = str(exc or "").lower()
    if any(tok in msg for tok in _CAPTCHA_TOKENS):
        return True
    try:
        if bool(getattr(collector, "_blocked", False)):
            return True
    except Exception:
        pass
    return False


def _runs_today_total(conn, today_start_utc: datetime) -> int:
    """Count chip_rotation_runs scheduled today with status in active set."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM chip_rotation_runs
            WHERE scheduled_at >= %s
              AND status IN ('success', 'running', 'pending')
            """,
            (today_start_utc,),
        )
        row = cur.fetchone() or {}
        return int(row.get("cnt") or 0)


def _runs_today_for_chip(conn, chip_label: str, today_start_utc: datetime) -> int:
    """Count successful runs for a specific chip today."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM chip_rotation_runs
            WHERE chip_label = %s
              AND scheduled_at >= %s
              AND status = 'success'
            """,
            (chip_label, today_start_utc),
        )
        row = cur.fetchone() or {}
        return int(row.get("cnt") or 0)


def _last_finished_at(conn) -> Optional[datetime]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT MAX(finished_at) AS last_at
            FROM chip_rotation_runs
            WHERE status = 'success'
            """
        )
        row = cur.fetchone() or {}
        v = row.get("last_at")
        if v is None:
            return None
        if isinstance(v, datetime):
            return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return None


def _fetch_enabled_chips(conn) -> List[Dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT chip_label, feed_type, video_tag, daily_runs, enabled, auto_select_new,
                   last_run_at, last_run_status, total_runs
            FROM chip_collection_config
            WHERE enabled = TRUE
            """
        )
        return list(cur.fetchall() or [])


def _build_round_robin_pool(
    chips: List[Dict[str, Any]],
    today_start_utc: datetime,
    conn,
) -> List[Dict[str, Any]]:
    """Build round-robin pool: round 1 first, then round 2, etc.

    Round k contains every chip whose runs_today < k AND daily_runs >= k.
    Within a round, chips are shuffled randomly to break ties.
    """
    if not chips:
        return []
    # Annotate chips with runs_today
    annotated: List[Dict[str, Any]] = []
    for c in chips:
        runs_today = _runs_today_for_chip(conn, str(c["chip_label"]), today_start_utc)
        c2 = dict(c)
        c2["runs_today"] = runs_today
        c2["daily_runs"] = int(c.get("daily_runs") or 1)
        annotated.append(c2)
    max_rounds = max((c["daily_runs"] for c in annotated), default=0)
    pool: List[Dict[str, Any]] = []
    for k in range(1, max_rounds + 1):
        round_k = [
            c for c in annotated
            if c["runs_today"] < k and c["daily_runs"] >= k
        ]
        random.shuffle(round_k)
        pool.extend(round_k)
    return pool


def _insert_run_row(conn, chip_label: str) -> Tuple[int, datetime]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            INSERT INTO chip_rotation_runs
                (chip_label, scheduled_at, started_at, status)
            VALUES (%s, NOW(), NOW(), 'running')
            RETURNING id, started_at
            """,
            (chip_label,),
        )
        row = cur.fetchone() or {}
    conn.commit()
    started = row.get("started_at") or _now_utc()
    if isinstance(started, datetime) and started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return int(row.get("id") or 0), started


def _handle_chip_missing(
    chip_label: str, run_id: int, run_started_at: datetime
) -> None:
    """Record a chip_missing outcome; auto-disable only after N consecutive misses.

    Increments chip_collection_config.consecutive_misses by 1. When the counter
    reaches miss_threshold, the chip is flipped to enabled=false. Below the
    threshold the chip stays enabled — guards against single transient YouTube
    layout glitches (verified 2026-05-05: same chip flipped between
    chip_missing and success across two runs ~8 min apart).

    Also marks the chip_rotation_runs row with status='chip_missing' and stamps
    chip_label on the upstream ingestion_runs row.
    """
    err = "chip not found in YouTube filter bar"
    disabled = False
    misses_after = 0
    threshold = 0
    try:
        with _get_conn() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # Atomically bump the counter and read the new value alongside
                # the threshold so we can decide whether to disable.
                cur.execute(
                    """
                    UPDATE chip_collection_config
                    SET consecutive_misses = consecutive_misses + 1,
                        last_run_at = NOW(),
                        last_run_status = 'chip_missing',
                        updated_at = NOW()
                    WHERE chip_label = %s
                    RETURNING consecutive_misses, miss_threshold
                    """,
                    (chip_label,),
                )
                row = cur.fetchone() or {}
                misses_after = int(row.get("consecutive_misses") or 0)
                threshold = int(row.get("miss_threshold") or 3)

                if misses_after >= threshold:
                    cur.execute(
                        """
                        UPDATE chip_collection_config
                        SET enabled = FALSE,
                            notes = COALESCE(notes || E'\\n', '') ||
                                    'auto-disabled at ' ||
                                    to_char(NOW(), 'YYYY-MM-DD HH24:MI:SS TZ') ||
                                    ': ' || %s || ' consecutive chip_missing outcomes',
                            updated_at = NOW()
                        WHERE chip_label = %s
                        """,
                        (misses_after, chip_label),
                    )
                    disabled = True

                cur.execute(
                    """
                    UPDATE chip_rotation_runs
                    SET status = 'chip_missing',
                        finished_at = NOW(),
                        error = %s
                    WHERE id = %s
                    """,
                    (err, int(run_id)),
                )
            conn.commit()
        if disabled:
            logger.warning(
                "chip_rotation: auto-disabled chip=%r (run_id=%s) — %d consecutive misses (threshold=%d)",
                chip_label, run_id, misses_after, threshold,
            )
        else:
            logger.warning(
                "chip_rotation: chip_missing for chip=%r (run_id=%s) — miss %d/%d, chip remains enabled",
                chip_label, run_id, misses_after, threshold,
            )
    except Exception:
        logger.exception(
            "chip_rotation: failed to record chip_missing for chip=%r (run_id=%s)",
            chip_label,
            run_id,
        )
    # Still tag the FAILED ingestion_runs row so admin sees this chip's miss in logs
    _stamp_ingestion_run_chip_label(chip_label, run_started_at)


def _handle_feed_not_transitioned(
    chip_label: str, run_id: int, run_started_at: datetime
) -> None:
    """Record a transient 'feed did not transition' outcome — chip is fine but
    YouTube returned the same 'All' feed grid.

    Crucially does NOT increment consecutive_misses (chip stays at full health)
    and does NOT touch the enabled flag. Marks the chip_rotation_runs row with
    status='feed_not_transitioned' so admins can see how often this happens.
    """
    err = "chip clicked (aria-selected=true) but YouTube did not refresh the grid"
    try:
        with _get_conn() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    UPDATE chip_collection_config
                    SET last_run_at = NOW(),
                        last_run_status = 'feed_not_transitioned',
                        updated_at = NOW()
                    WHERE chip_label = %s
                    """,
                    (chip_label,),
                )
                cur.execute(
                    """
                    UPDATE chip_rotation_runs
                    SET status = 'feed_not_transitioned',
                        finished_at = NOW(),
                        error = %s
                    WHERE id = %s
                    """,
                    (err, int(run_id)),
                )
            conn.commit()
        logger.warning(
            "chip_rotation: feed_not_transitioned for chip=%r (run_id=%s) — "
            "chip click registered but grid did not refresh; skipped scrape, "
            "chip remains enabled, no strike toward auto-disable",
            chip_label, run_id,
        )
    except Exception:
        logger.exception(
            "chip_rotation: failed to record feed_not_transitioned for chip=%r (run_id=%s)",
            chip_label,
            run_id,
        )
    _stamp_ingestion_run_chip_label(chip_label, run_started_at)


def _stamp_ingestion_run_chip_label(chip_label: str, started_after_utc: datetime) -> None:
    """Tag the ingestion_runs row that the base collector created during this
    chip-rotation run with source='CHIP_ROTATION' and chip_label.

    Matches the most recent chip-launched ingestion_runs row (started after our
    chip-rotation run began, chip_label still NULL, original source one of the
    values the home base collector emits). Round-robin guarantees one chip
    runs at a time so the match is unambiguous.
    """
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE ingestion_runs
                    SET source = 'CHIP_ROTATION', chip_label = %s
                    WHERE id = (
                        SELECT id FROM ingestion_runs
                        WHERE started_at >= %s
                          AND chip_label IS NULL
                          AND source::text IN ('HOME', 'AI_FILTERED', 'NEW_TO_YOU')
                        ORDER BY started_at ASC
                        LIMIT 1
                    )
                    """,
                    (chip_label, started_after_utc),
                )
            conn.commit()
    except Exception:
        logger.exception(
            "chip_rotation: failed to stamp ingestion_runs.chip_label=%r", chip_label
        )


def _update_run_success(conn, run_id: int, videos_collected: int, chip_label: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE chip_rotation_runs
            SET status = 'success',
                finished_at = NOW(),
                videos_collected = %s
            WHERE id = %s
            """,
            (int(videos_collected), int(run_id)),
        )
        # Reset consecutive_misses on any success — we proved the chip is reachable.
        cur.execute(
            """
            UPDATE chip_collection_config
            SET last_run_at = NOW(),
                last_run_status = 'success',
                total_runs = COALESCE(total_runs, 0) + 1,
                consecutive_misses = 0,
                updated_at = NOW()
            WHERE chip_label = %s
            """,
            (chip_label,),
        )
    conn.commit()


def _update_run_failed(
    conn, run_id: int, err: str, chip_label: str, status: str = "failed"
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE chip_rotation_runs
            SET status = %s,
                finished_at = NOW(),
                error = %s
            WHERE id = %s
            """,
            (status, err[:2000] if err else None, int(run_id)),
        )
        cur.execute(
            """
            UPDATE chip_collection_config
            SET last_run_at = NOW(),
                last_run_status = %s,
                updated_at = NOW()
            WHERE chip_label = %s
            """,
            (status, chip_label),
        )
    conn.commit()


def _existing_chip_labels_lower(conn) -> set:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT chip_label FROM chip_collection_config")
        rows = cur.fetchall() or []
    return {str(r["chip_label"]).strip().lower() for r in rows if r.get("chip_label")}


def _fold_inventory_into_candidates(conn, inventory: List[str]) -> int:
    """Fold filter-bar labels into candidate_chips review queue.

    For each label:
      - skip if it matches an existing chip_collection_config row (LOWER)
      - skip if a candidate already exists with status approved/rejected
      - if no candidate row exists, INSERT new (status=pending, frequency=1)
      - if a pending candidate exists, bump frequency + last_seen_at
    Returns count of (insert+bump) operations.
    """
    if not inventory:
        return 0
    config_labels = _existing_chip_labels_lower(conn)
    seen_in_batch: set = set()
    touched = 0
    with conn.cursor(row_factory=dict_row) as cur:
        for raw in inventory:
            try:
                label = str(raw or "").strip()
            except Exception:
                continue
            if not label:
                continue
            ll = label.lower()
            if ll in seen_in_batch:
                continue
            seen_in_batch.add(ll)
            if ll in config_labels:
                continue
            try:
                cur.execute(
                    "SELECT id, status FROM candidate_chips WHERE LOWER(chip_label) = LOWER(%s) LIMIT 1",
                    (label,),
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        """
                        INSERT INTO candidate_chips (chip_label, frequency, status)
                        VALUES (%s, 1, 'pending')
                        """,
                        (label,),
                    )
                    touched += 1
                else:
                    status = str(row.get("status") or "").lower()
                    if status == "pending":
                        cur.execute(
                            """
                            UPDATE candidate_chips
                            SET frequency = COALESCE(frequency, 0) + 1,
                                last_seen_at = NOW()
                            WHERE id = %s
                            """,
                            (row["id"],),
                        )
                        touched += 1
                    # approved/rejected: leave alone
            except Exception:
                logger.exception("Failed to fold candidate chip label=%r", label)
    conn.commit()
    return touched


# ---------------------------------------------------------------------------
# Core orchestration
# ---------------------------------------------------------------------------

def _decide_pick(
    conn, *, force: bool = False
) -> Tuple[Optional[Dict[str, Any]], Optional[str], Dict[str, Any]]:
    """Run all gating checks and return (chip_to_run, skip_reason, ctx).

    ctx contains supporting values (runs_today, paused_until, etc.).
    """
    ctx: Dict[str, Any] = {
        "runs_today": 0,
        "paused_until": None,
        "cap": _get_setting("CHIP_ROTATION_DAILY_CAP", 12),
        "gap_min": _get_setting("CHIP_ROTATION_MIN_GAP_MINUTES", 60),
        "quiet_start": _get_setting("CHIP_ROTATION_QUIET_START_HOUR", 0),
        "quiet_end": _get_setting("CHIP_ROTATION_QUIET_END_HOUR", 6),
    }
    today_start_utc = _start_of_today_ist_utc()

    # 1. Master toggle
    if not _get_setting("CHIP_ROTATION_ENABLED", False):
        return None, "disabled", ctx

    # 2. Pause flag
    paused_until = _read_paused_until(conn)
    if paused_until is not None and paused_until > _now_utc():
        ctx["paused_until"] = paused_until.isoformat()
        return None, "paused", ctx

    if not force:
        # 3. Quiet hours (in IST)
        try:
            qs = int(ctx["quiet_start"])
            qe = int(ctx["quiet_end"])
        except Exception:
            qs, qe = 0, 6
        hr = _ist_now().hour
        in_quiet = False
        if qs == qe:
            in_quiet = False  # zero-length window
        elif qs < qe:
            in_quiet = qs <= hr < qe
        else:  # wraps midnight
            in_quiet = hr >= qs or hr < qe
        if in_quiet:
            return None, "quiet_hours", ctx

        # 4. Daily cap
        try:
            cap = int(ctx["cap"])
        except Exception:
            cap = 12
        runs_today = _runs_today_total(conn, today_start_utc)
        ctx["runs_today"] = runs_today
        if cap > 0 and runs_today >= cap:
            return None, "daily_cap_reached", ctx

        # 5. Min gap since last success
        try:
            gap_min = int(ctx["gap_min"])
        except Exception:
            gap_min = 60
        last = _last_finished_at(conn)
        if last is not None and gap_min > 0:
            elapsed = (_now_utc() - last).total_seconds()
            if elapsed < gap_min * 60:
                ctx["last_finished_at"] = last.isoformat()
                return None, "min_gap_not_met", ctx

    # 6. Round-robin pool
    chips = _fetch_enabled_chips(conn)
    if not chips:
        return None, "no_enabled_chips", ctx
    pool = _build_round_robin_pool(chips, today_start_utc, conn)
    if not pool:
        return None, "all_chips_satisfied", ctx
    return pool[0], None, ctx


def _execute_pick(chip: Dict[str, Any]) -> Dict[str, Any]:
    """Insert run row, run collector, persist results.

    Uses short-lived DB connections per write — never holds a connection across
    the collector run (Playwright, several minutes) which would otherwise be
    closed by Postgres/pgbouncer idle timeouts.
    """
    chip_label = str(chip["chip_label"])
    feed_type = str(chip.get("feed_type") or "")
    video_tag = str(chip.get("video_tag") or "")
    auto_select_new = bool(chip.get("auto_select_new"))

    # 8. Insert run row (fresh conn)
    with _get_conn() as conn:
        run_id, run_started_at = _insert_run_row(conn, chip_label)
    logger.info("chip_rotation: run_id=%s started for chip=%r", run_id, chip_label)

    # 9. Run collector (no DB conn held)
    videos_collected = 0
    inventory: List[str] = []
    collector = None
    try:
        from src.chip_filtered_collector import ChipFilteredRecommendationsCollector
        collector = ChipFilteredRecommendationsCollector(
            chip_label=chip_label,
            feed_type=feed_type,
            video_tag=video_tag,
            auto_select_new=auto_select_new,
        )
        videos = collector.collect()
        try:
            videos_collected = len(videos) if videos is not None else 0
        except Exception:
            videos_collected = 0
        try:
            inv = getattr(collector, "_chip_inventory", None) or []
            inventory = [str(x) for x in inv if x]
        except Exception:
            inventory = []
    except Exception as exc:
        # 12. On failure
        err_msg = str(exc)
        logger.exception(
            "chip_rotation: collector failed for chip=%r run_id=%s",
            chip_label,
            run_id,
        )
        try:
            with _get_conn() as conn:
                _update_run_failed(conn, run_id, err_msg, chip_label, status="failed")
        except Exception:
            logger.exception("chip_rotation: failed to mark run %s failed", run_id)
        _stamp_ingestion_run_chip_label(chip_label, run_started_at)
        # Captcha auto-pause
        try:
            if _is_captcha_error(exc, collector):
                hours = _get_setting("CHIP_ROTATION_PAUSE_HOURS_ON_BLOCK", 6)
                try:
                    hours = int(hours)
                except Exception:
                    hours = 6
                until_dt = _now_utc() + timedelta(hours=max(1, hours))
                with _get_conn() as conn:
                    _write_paused_until(conn, until_dt)
                return {
                    "ok": False,
                    "ran": chip_label,
                    "videos_collected": 0,
                    "skipped": None,
                    "paused_until": until_dt.isoformat(),
                    "error": err_msg,
                }
        except Exception:
            logger.exception("chip_rotation: captcha auto-pause logic failed")
        return {
            "ok": False,
            "ran": chip_label,
            "videos_collected": 0,
            "skipped": None,
            "paused_until": None,
            "error": err_msg,
        }

    # Chip auto-disable: base collector swallowed ChipMissingError, returning
    # an empty list. The collector instance carries the flag — react here.
    if collector is not None and getattr(collector, "_chip_missing", False):
        _handle_chip_missing(chip_label, run_id, run_started_at)
        # Best-effort fold of the visible chip-bar labels so admin can re-add
        # the chip via the candidate approval flow if YouTube reintroduces it.
        try:
            if inventory:
                with _get_conn() as conn:
                    _fold_inventory_into_candidates(conn, inventory)
        except Exception:
            logger.exception("chip_rotation: candidate fold failed (chip_missing path)")
        return {
            "ok": True,
            "ran": chip_label,
            "videos_collected": 0,
            "skipped": "chip_missing",
            "paused_until": None,
        }

    # Feed-not-transitioned: chip was clicked successfully but YouTube did not
    # refresh the underlying grid. Collector returned [] to avoid contaminating
    # this chip's feed_type with 'All' feed videos. Skip cleanly — no strike
    # toward auto-disable, chip remains enabled for the next rotation tick.
    if collector is not None and getattr(collector, "_feed_not_transitioned", False):
        _handle_feed_not_transitioned(chip_label, run_id, run_started_at)
        return {
            "ok": True,
            "ran": chip_label,
            "videos_collected": 0,
            "skipped": "feed_not_transitioned",
            "paused_until": None,
        }

    # 10. On success
    try:
        with _get_conn() as conn:
            _update_run_success(conn, run_id, videos_collected, chip_label)
    except Exception:
        logger.exception("chip_rotation: failed to mark run %s success", run_id)

    _stamp_ingestion_run_chip_label(chip_label, run_started_at)

    # 11. Fold inventory into candidate_chips
    try:
        if inventory:
            with _get_conn() as conn:
                n = _fold_inventory_into_candidates(conn, inventory)
            logger.info(
                "chip_rotation: folded %d candidate-chip touches from inventory size=%d",
                n,
                len(inventory),
            )
    except Exception:
        logger.exception("chip_rotation: candidate fold failed (non-fatal)")

    return {
        "ok": True,
        "ran": chip_label,
        "videos_collected": videos_collected,
        "skipped": None,
        "paused_until": None,
    }


def _resolve_jitter_seconds() -> float:
    if os.getenv("CHIP_ROTATION_NO_JITTER", "").strip() == "1":
        return 0.0
    jitter = _get_setting("CHIP_ROTATION_JITTER_MINUTES", 15)
    try:
        jitter_int = int(jitter)
    except Exception:
        jitter_int = 15
    if jitter_int <= 0:
        return 0.0
    return random.uniform(0.0, float(jitter_int) * 60.0)


def run_chip_rotation_hourly() -> Dict[str, Any]:
    """Hourly entry point: pick at most one chip and run it."""
    logger.info("chip_rotation: hourly tick starting")
    today_start_utc = _start_of_today_ist_utc()
    try:
        # Phase 1: decide (short conn)
        with _get_conn() as conn:
            chip, skip_reason, ctx = _decide_pick(conn)
        if chip is None:
            logger.info("chip_rotation: skipped reason=%s ctx=%s", skip_reason, ctx)
            return {
                "ok": True,
                "ran": None,
                "skipped": skip_reason,
                "runs_today": ctx.get("runs_today", 0),
                "runs_today_after": ctx.get("runs_today", 0),
                "videos_collected": 0,
                "paused_until": ctx.get("paused_until"),
            }

        # Phase 2: jitter (no DB connection held — sleep can be up to 15 min)
        jitter_s = _resolve_jitter_seconds()
        if jitter_s > 0:
            try:
                logger.info("chip_rotation: jitter sleep %.1fs before run", jitter_s)
                _time.sleep(jitter_s)
            except Exception:
                pass

        # Phase 3: execute (short conns inside)
        res = _execute_pick(chip)

        # Phase 4: post-run count (short conn)
        with _get_conn() as conn:
            runs_after = _runs_today_total(conn, today_start_utc)
        return {
            "ok": bool(res.get("ok")),
            "ran": res.get("ran"),
            "skipped": res.get("skipped"),
            "runs_today": ctx.get("runs_today", 0),
            "runs_today_after": runs_after,
            "videos_collected": int(res.get("videos_collected") or 0),
            "paused_until": res.get("paused_until"),
            "error": res.get("error"),
        }
    except Exception as exc:
        logger.exception("chip_rotation: hourly tick crashed: %s", exc)
        return {
            "ok": False,
            "ran": None,
            "skipped": "internal_error",
            "runs_today": 0,
            "runs_today_after": 0,
            "videos_collected": 0,
            "paused_until": None,
            "error": str(exc),
        }


def run_chip_rotation_now(*, force: bool = False) -> Dict[str, Any]:
    """Manually trigger a single rotation pick.

    If force=True, bypass quiet-hours, daily-cap, and min-gap checks. Always
    respects the master toggle and the pause flag.
    """
    logger.info("chip_rotation: manual run_now (force=%s) starting", force)
    today_start_utc = _start_of_today_ist_utc()
    try:
        with _get_conn() as conn:
            chip, skip_reason, ctx = _decide_pick(conn, force=force)
        if chip is None:
            logger.info(
                "chip_rotation: manual skipped reason=%s force=%s ctx=%s",
                skip_reason,
                force,
                ctx,
            )
            return {
                "ok": True,
                "ran": None,
                "skipped": skip_reason,
                "runs_today": ctx.get("runs_today", 0),
                "runs_today_after": ctx.get("runs_today", 0),
                "videos_collected": 0,
                "paused_until": ctx.get("paused_until"),
                "force": bool(force),
            }
        # No jitter on manual trigger; _execute_pick uses short-lived conns inside
        res = _execute_pick(chip)
        with _get_conn() as conn:
            runs_after = _runs_today_total(conn, today_start_utc)
        return {
            "ok": bool(res.get("ok")),
            "ran": res.get("ran"),
            "skipped": res.get("skipped"),
            "runs_today": ctx.get("runs_today", 0),
            "runs_today_after": runs_after,
            "videos_collected": int(res.get("videos_collected") or 0),
            "paused_until": res.get("paused_until"),
            "error": res.get("error"),
            "force": bool(force),
        }
    except Exception as exc:
        logger.exception("chip_rotation: manual run_now crashed: %s", exc)
        return {
            "ok": False,
            "ran": None,
            "skipped": "internal_error",
            "runs_today": 0,
            "runs_today_after": 0,
            "videos_collected": 0,
            "paused_until": None,
            "error": str(exc),
            "force": bool(force),
        }


def get_rotation_status() -> Dict[str, Any]:
    """Return current rotation status for admin UI."""
    today_start_utc = _start_of_today_ist_utc()
    try:
        with _get_conn() as conn:
            paused_until = _read_paused_until(conn)
            paused_iso = paused_until.isoformat() if paused_until else None
            paused_active = bool(paused_until and paused_until > _now_utc())

            runs_today = _runs_today_total(conn, today_start_utc)
            last_at = _last_finished_at(conn)
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT id, chip_label, scheduled_at, started_at, finished_at,
                           status, error, videos_collected
                    FROM chip_rotation_runs
                    ORDER BY scheduled_at DESC
                    LIMIT 1
                    """
                )
                last_row = cur.fetchone()

                cur.execute("SELECT COUNT(*) AS cnt FROM chip_collection_config WHERE enabled = TRUE")
                enabled_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute("SELECT COUNT(*) AS cnt FROM chip_collection_config")
                total_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
                cur.execute("SELECT COUNT(*) AS cnt FROM candidate_chips WHERE status = 'pending'")
                pending_candidates = int((cur.fetchone() or {}).get("cnt") or 0)

        last_run = None
        if last_row:
            last_run = {
                "id": int(last_row["id"]),
                "chipLabel": str(last_row.get("chip_label") or ""),
                "scheduledAt": last_row["scheduled_at"].isoformat() if last_row.get("scheduled_at") else None,
                "startedAt": last_row["started_at"].isoformat() if last_row.get("started_at") else None,
                "finishedAt": last_row["finished_at"].isoformat() if last_row.get("finished_at") else None,
                "status": str(last_row.get("status") or ""),
                "error": last_row.get("error"),
                "videosCollected": int(last_row.get("videos_collected") or 0),
            }
        return {
            "enabled": bool(_get_setting("CHIP_ROTATION_ENABLED", False)),
            "pausedUntil": paused_iso,
            "pausedActive": paused_active,
            "runsToday": runs_today,
            "dailyCap": int(_get_setting("CHIP_ROTATION_DAILY_CAP", 12) or 0),
            "minGapMinutes": int(_get_setting("CHIP_ROTATION_MIN_GAP_MINUTES", 60) or 0),
            "quietStartHour": int(_get_setting("CHIP_ROTATION_QUIET_START_HOUR", 0) or 0),
            "quietEndHour": int(_get_setting("CHIP_ROTATION_QUIET_END_HOUR", 6) or 0),
            "jitterMinutes": int(_get_setting("CHIP_ROTATION_JITTER_MINUTES", 15) or 0),
            "pauseHoursOnBlock": int(_get_setting("CHIP_ROTATION_PAUSE_HOURS_ON_BLOCK", 6) or 0),
            "lastFinishedAt": last_at.isoformat() if last_at else None,
            "lastRun": last_run,
            "enabledChipCount": enabled_cnt,
            "totalChipCount": total_cnt,
            "pendingCandidateChips": pending_candidates,
        }
    except Exception as exc:
        logger.exception("chip_rotation: get_rotation_status crashed: %s", exc)
        return {
            "enabled": False,
            "pausedUntil": None,
            "pausedActive": False,
            "runsToday": 0,
            "dailyCap": 0,
            "minGapMinutes": 0,
            "quietStartHour": 0,
            "quietEndHour": 0,
            "jitterMinutes": 0,
            "pauseHoursOnBlock": 0,
            "lastFinishedAt": None,
            "lastRun": None,
            "enabledChipCount": 0,
            "totalChipCount": 0,
            "pendingCandidateChips": 0,
            "error": str(exc),
        }
