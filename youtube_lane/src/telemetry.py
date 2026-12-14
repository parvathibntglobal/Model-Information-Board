from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from yaml import safe_load

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore


ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")


def _expand_env_placeholders(raw: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        default = match.group(2)
        value = os.getenv(key)
        if value is None:
            return "" if default is None else default
        return value

    return ENV_VAR_PATTERN.sub(replace, raw)


def _load_config(config_path: Path) -> Dict[str, Any]:
    raw = config_path.read_text(encoding="utf-8")
    expanded = _expand_env_placeholders(raw)
    data = safe_load(expanded)
    return data or {}


@dataclass(frozen=True)
class IngestionSource:
    SUBSCRIPTIONS: str = "SUBSCRIPTIONS"
    HOME: str = "HOME"
    KEYWORDS: str = "KEYWORDS"
    AI_FILTERED: str = "AI_FILTERED"
    NEW_TO_YOU: str = "NEW_TO_YOU"


@dataclass(frozen=True)
class IngestionStatus:
    SUCCESS: str = "SUCCESS"
    PARTIAL: str = "PARTIAL"
    FAILED: str = "FAILED"
    IN_PROGRESS: str = "IN_PROGRESS"


@dataclass
class TelemetryClient:
    """Telemetry client that records ingestion runs into Postgres and a JSON log."""
    postgres_url: Optional[str]
    log_path: Path

    def __post_init__(self) -> None:
        # log_path is kept for backward compat but writes go to daily folder
        self._log_dir = self.log_path.parent / "ingestion_runs"
        self._log_dir.mkdir(parents=True, exist_ok=True)

    def _daily_log_path(self) -> Path:
        return self._log_dir / f"{date.today().isoformat()}.log"

    def record_run(
        self,
        source: str,
        status: str,
        counters: Dict[str, int],
        error_summary: Optional[str] = None,
        started_at: Optional[datetime] = None,
        ended_at: Optional[datetime] = None,
    ) -> None:
        started_at = started_at or datetime.now(timezone.utc)
        ended_at = ended_at or datetime.now(timezone.utc)

        # Try DB insert if available
        inserted = False
        if self.postgres_url and psycopg is not None:
            try:
                from src.db_pool import get_bg_connection
                with get_bg_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO ingestion_runs (source, started_at, ended_at, status, counters, error_summary)
                            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                            """,
                            (
                                source,
                                started_at,
                                ended_at,
                                status,
                                json.dumps(counters, ensure_ascii=False),
                                error_summary,
                            ),
                        )
                        conn.commit()
                        inserted = True
            except Exception:
                inserted = False  # Fallback to file log

        # Always append to file log (acts as fallback too)
        record = {
            "source": source,
            "started_at": started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "status": status,
            "counters": counters,
            "error_summary": error_summary,
            "db_inserted": inserted,
        }
        with self._daily_log_path().open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False))
            handle.write("\n")

    def start_run(self, source: str, started_at: Optional[datetime] = None) -> Optional[int]:
        """Insert an IN_PROGRESS row and return its id (or None on failure)."""
        started_at = started_at or datetime.now(timezone.utc)
        if not self.postgres_url or psycopg is None:
            return None
        try:
            from src.db_pool import get_bg_connection
            with get_bg_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO ingestion_runs (source, started_at, status, counters)
                        VALUES (%s, %s, 'IN_PROGRESS', '{}'::jsonb)
                        RETURNING id
                        """,
                        (source, started_at),
                    )
                    row = cur.fetchone()
                    conn.commit()
                    if not row:
                        return None
                    # bg pool uses dict_row, so row is a dict
                    return int(row["id"]) if isinstance(row, dict) else int(row[0])
        except Exception:
            return None

    def finish_run(
        self,
        run_id: Optional[int],
        source: str,
        status: str,
        counters: Dict[str, int],
        error_summary: Optional[str] = None,
        started_at: Optional[datetime] = None,
        ended_at: Optional[datetime] = None,
    ) -> None:
        """Finish a run in a single connection: update the IN_PROGRESS row, or
        delete it and insert a fresh final row if the update fails."""
        started_at = started_at or datetime.now(timezone.utc)
        ended_at = ended_at or datetime.now(timezone.utc)
        counters_json = json.dumps(counters, ensure_ascii=False)

        db_done = False
        if self.postgres_url and psycopg is not None:
            try:
                from src.db_pool import get_bg_connection
                with get_bg_connection() as conn:
                    with conn.cursor() as cur:
                        if run_id is not None:
                            cur.execute(
                                """
                                UPDATE ingestion_runs
                                SET status = %s, ended_at = %s, counters = %s::jsonb, error_summary = %s
                                WHERE id = %s
                                RETURNING id
                                """,
                                (status, ended_at, counters_json, error_summary, run_id),
                            )
                            if cur.fetchone():
                                conn.commit()
                                db_done = True
                            else:
                                # Row gone — just insert below
                                pass
                        if not db_done:
                            # Delete orphaned IN_PROGRESS row if it exists
                            if run_id is not None:
                                cur.execute("DELETE FROM ingestion_runs WHERE id = %s", (run_id,))
                            cur.execute(
                                """
                                INSERT INTO ingestion_runs (source, started_at, ended_at, status, counters, error_summary)
                                VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                                """,
                                (source, started_at, ended_at, status, counters_json, error_summary),
                            )
                            conn.commit()
                            db_done = True
            except Exception:
                db_done = False

        # Always append to file log
        record = {
            "source": source,
            "started_at": started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "status": status,
            "counters": counters,
            "error_summary": error_summary,
            "db_inserted": db_done,
        }
        with self._daily_log_path().open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False))
            handle.write("\n")


@dataclass
class RunTracker:
    """Convenience tracker for a single ingestion run to accumulate counters and persist at the end."""
    client: TelemetryClient
    source: str
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # Include baseline keys so empty/early runs serialize predictable counters,
    # and to surface ai_filtered explicitly for AI_FILTERED feed runs
    counters: Dict[str, int] = field(default_factory=lambda: {
        "found": 0,
        "new": 0,
        "updated": 0,
        "skipped": 0,
        "selected": 0,
        "ai_filtered": 0,
        "existing": 0,
    })
    error_summary: Optional[str] = None
    _run_id: Optional[int] = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._run_id = self.client.start_run(self.source, self.started_at)

    def inc(self, key: str, by: int = 1) -> None:
        self.counters[key] = int(self.counters.get(key, 0)) + by

    def set(self, key: str, value: int) -> None:
        """Set a counter to an explicit value.

        Some collectors prefer assigning exact counts (e.g., selected items)
        rather than incrementing. Provide a small helper for that to keep the
        call sites simple and to mirror the existing ``inc`` helper.
        """
        self.counters[key] = int(value)

    def set_error(self, message: str) -> None:
        self.error_summary = message

    def finish(self, status: str) -> None:
        self.client.finish_run(
            run_id=self._run_id,
            source=self.source,
            status=status,
            counters=self.counters,
            error_summary=self.error_summary,
            started_at=self.started_at,
        )


def build_client_from_config(config_path: Path | str) -> TelemetryClient:
    cfg_path = Path(config_path).expanduser().resolve()
    data = _load_config(cfg_path)
    storage = data.get("storage", {}) or {}
    postgres_url = storage.get("postgres_url")

    # Default log path under logs/
    log_path = Path.cwd() / "logs" / "ingestion_runs.log"
    return TelemetryClient(postgres_url=postgres_url, log_path=log_path)


class RateLimiter:
    """Simple request-per-minute limiter used by collectors when emitting telemetry around navigation pacing."""
    def __init__(self, max_rpm: Optional[int]) -> None:
        self.max_rpm = max(1, int(max_rpm)) if (max_rpm is not None and int(max_rpm) > 0) else None
        self._timestamps: list[float] = []

    def before(self) -> None:
        if self.max_rpm is None:
            return
        now = time.time()
        cutoff = now - 60.0
        self._timestamps = [ts for ts in self._timestamps if ts >= cutoff]
        if len(self._timestamps) >= self.max_rpm:
            sleep_s = self._timestamps[0] + 60.0 - now
            if sleep_s > 0:
                time.sleep(sleep_s)

    def after(self) -> None:
        if self.max_rpm is None:
            return
        self._timestamps.append(time.time())
