from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Dict, Optional, Sequence, Set, Tuple

logger = logging.getLogger("yt.storage")

try:
    import psycopg
    from psycopg.rows import tuple_row  # type: ignore
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]
    tuple_row = None  # type: ignore[assignment]

try:
    from src.db_pool import _get_bg_pool
except Exception:  # pragma: no cover
    _get_bg_pool = None  # type: ignore[assignment]


@dataclass(frozen=True)
class ChannelIngestionState:
    """Persisted ingestion metadata for a channel."""
    yt_channel_id: str
    initial_full_scrape_completed: bool
    initial_scraped_at: Optional[datetime]
    last_ingested_at: Optional[datetime]


class PostgresStorage:
    """Minimal Postgres helper for subscriptions ingestion persistence."""

    def __init__(self, dsn: str) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not dsn:
            raise ValueError("Postgres DSN must be provided.")
        self._dsn = dsn
        self._pool = None
        self._conn: Optional[Any] = None
        # Borrow from the background pool when available; fall back to raw connect.
        if _get_bg_pool is not None:
            try:
                self._pool = _get_bg_pool()
                self._conn = self._pool.getconn()
                self._conn.row_factory = tuple_row
                self._conn.autocommit = False
            except Exception:
                self._pool = None
                self._conn = psycopg.connect(dsn)  # type: ignore[assignment]
                self._conn.autocommit = False
        else:
            self._conn = psycopg.connect(dsn)  # type: ignore[assignment]
            self._conn.autocommit = False

    def close(self) -> None:
        if self._conn is not None:
            if self._pool is not None:
                try:
                    self._pool.putconn(self._conn)
                except Exception:
                    pass
            else:
                self._conn.close()
            self._conn = None
            self._pool = None

    def get_channel_states(self, channel_ids: Sequence[str]) -> Dict[str, ChannelIngestionState]:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not channel_ids:
            return {}
        conn = self._ensure_conn()
        placeholders = ", ".join(["%s"] * len(channel_ids))
        query = f"""
            SELECT yt_channel_id,
                   COALESCE(initial_full_scrape_completed, FALSE) AS initial_full_scrape_completed,
                   initial_scraped_at,
                   updated_at
            FROM channels
            WHERE yt_channel_id IN ({placeholders})
        """
        with conn.cursor() as cur:
            cur.execute(query, list(channel_ids))
            rows = cur.fetchall()

        states: Dict[str, ChannelIngestionState] = {
            row[0]: ChannelIngestionState(
                yt_channel_id=row[0],
                initial_full_scrape_completed=bool(row[1]),
                initial_scraped_at=row[2],
                last_ingested_at=row[3],
            )
            for row in rows
        }
        for channel_id in channel_ids:
            states.setdefault(
                channel_id,
                ChannelIngestionState(
                    yt_channel_id=channel_id,
                    initial_full_scrape_completed=False,
                    initial_scraped_at=None,
                    last_ingested_at=None,
                ),
            )
        return states

    def get_known_video_ids(self, yt_channel_id: str, limit: int = 500) -> Set[str]:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not yt_channel_id:
            return set()
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT yt_video_id
                FROM videos
                WHERE yt_channel_id = %s
                ORDER BY published_at DESC NULLS LAST, updated_at DESC
                LIMIT %s
                """,
                (yt_channel_id, max(1, int(limit))),
            )
            rows = cur.fetchall()
        return {(row["yt_video_id"] if isinstance(row, dict) else row[0]) for row in rows if row}

    def get_existing_video_ids(self, video_ids: Sequence[str]) -> Set[str]:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        sanitized = [str(video_id).strip() for video_id in video_ids if str(video_id or "").strip()]
        if not sanitized:
            return set()
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT yt_video_id
                FROM videos
                WHERE yt_video_id = ANY(%s)
                """,
                (sanitized,),
            )
            rows = cur.fetchall()
        return {(row["yt_video_id"] if isinstance(row, dict) else row[0]) for row in rows if row}

    def get_followed_channel_lookup(
        self,
        *,
        custom_urls: Sequence[str] = (),
        channel_ids: Sequence[str] = (),
        names: Sequence[str] = (),
    ) -> Dict[str, Any]:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        normalized_urls = [
            self._normalize_channel_key(url)
            for url in custom_urls
            if url and self._normalize_channel_key(url)
        ]
        normalized_ids = [
            self._normalize_channel_key(identifier)
            for identifier in channel_ids
            if identifier and self._normalize_channel_key(identifier)
        ]
        normalized_names = [
            self._normalize_name(name)
            for name in names
            if name and self._normalize_name(name)
        ]
        # Short-circuit if nothing to look up
        if not normalized_urls and not normalized_ids and not normalized_names:
            return {"channel_ids": set(), "by_custom_url": {}, "by_name": {}}
        clauses: list[str] = []
        params: list[Sequence[str]] = []
        if normalized_ids:
            clauses.append("LOWER(yt_channel_id) = ANY(%s)")
            params.append(normalized_ids)
        if normalized_urls:
            clauses.append("LOWER(COALESCE(custom_url, '')) = ANY(%s)")
            params.append(normalized_urls)
        if normalized_names:
            clauses.append("LOWER(COALESCE(name, '')) = ANY(%s)")
            params.append(normalized_names)
        query = "SELECT yt_channel_id, custom_url, name FROM channels WHERE " + " OR ".join(clauses)
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        lookup: Dict[str, Any] = {
            "channel_ids": set(),
            "by_custom_url": {},
            "by_name": {},
        }
        for row in rows:
            yt_channel_id = (row[0] or "").strip()
            custom_url = (row[1] or "").strip()
            name = (row[2] or "").strip()
            if yt_channel_id:
                lookup["channel_ids"].add(self._normalize_channel_key(yt_channel_id))
            if custom_url:
                lookup["by_custom_url"][self._normalize_channel_key(custom_url)] = yt_channel_id
            if name:
                lookup["by_name"][self._normalize_name(name)] = yt_channel_id
        return lookup

    def upsert_channel(
        self,
        *,
        yt_channel_id: str,
        name: Optional[str],
        canonical_url: Optional[str],
        handle: Optional[str],
        subscriber_text: Optional[str],
        is_subscribed: Optional[bool] = None,
        thumbnail_url: Optional[str] = None,
        description: Optional[str] = None,
    ) -> None:
        """
        Upsert a channel record with extended profile fields.
        - Stores: name, custom_url, handle, thumbnail_url, description, subscribers_text, subscribers_est, is_subscribed
        - Merges by normalized custom_url when it maps to a different yt_channel_id to avoid duplicates.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
 
        # Skip invalid/bogus channel IDs and enforce canonical UC… format
        try:
            _cid = (yt_channel_id or "").strip()
            if not _cid or _cid.lower() in {"unknown", "(unknown)", "null", "none"}:
                return
            # Enforce UCxxxxxxxxxxxxxxxxxxxxxx pattern (24 chars; starts with 'UC')
            if not re.match(r"^UC[0-9A-Za-z_-]{22}$", _cid):
                # Do not persist non-UC identifiers here; callers must resolve to UC beforehand
                return
            # Normalize the input param to the sanitized UC id
            yt_channel_id = _cid
        except Exception:
            return
 
        # Derive numeric estimate from textual subscriber text
        subscribers_est = self._parse_subscriber_count(subscriber_text)

        # Normalize/derive canonical URL and handle
        custom_url = self._sanitize_custom_url(canonical_url or handle)
        normalized_custom_url = self._normalize_channel_key(custom_url) if custom_url else None

        def _normalize_handle(value: Optional[str]) -> Optional[str]:
            if not value:
                return None
            h = str(value).strip()
            while h.startswith("@@"):
                h = h[1:]
            if not h:
                return None
            return h if h.startswith("@") else f"@{h}"

        norm_handle = _normalize_handle(handle)

        subs_text_clean: Optional[str]
        if isinstance(subscriber_text, str):
            st = subscriber_text.strip()
            subs_text_clean = st if st else None
        else:
            subs_text_clean = None

        def _normalize_is_subscribed(value: Optional[object]) -> Optional[bool]:
            if isinstance(value, bool):
                return value
            if value is None:
                return None
            if isinstance(value, (int, float)):
                return bool(value)
            if isinstance(value, str):
                token = value.strip().lower()
                if token in {"true", "1", "yes", "y", "t"}:
                    return True
                if token in {"false", "0", "no", "n", "f"}:
                    return False
                return None
            return None

        normalized_is_subscribed = _normalize_is_subscribed(is_subscribed)
        insert_is_subscribed = normalized_is_subscribed if normalized_is_subscribed is not None else False

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # 0) If another row already uses the same handle (case-insensitive), merge to avoid unique violations
                existing_by_handle_id: Optional[str] = None
                if norm_handle:
                    try:
                        cur.execute(
                            """
                            SELECT yt_channel_id
                            FROM channels
                            WHERE LOWER(COALESCE(handle, '')) = LOWER(%s)
                            LIMIT 1
                            """,
                            (norm_handle,),
                        )
                        row_h = cur.fetchone()
                        if row_h:
                            existing_by_handle_id = (row_h[0] or "").strip() or None
                    except Exception:
                        existing_by_handle_id = existing_by_handle_id or None

                if existing_by_handle_id and existing_by_handle_id != yt_channel_id:
                    # Decide which row should own the handle using the same preference heuristic (favor UC... ids)
                    def _is_uc(x: Optional[str]) -> bool:
                        return bool(x) and str(x).strip().upper().startswith("UC")

                    preferred_id = existing_by_handle_id if _is_uc(existing_by_handle_id) or not _is_uc(yt_channel_id) else yt_channel_id
                    non_preferred_id = yt_channel_id if preferred_id == existing_by_handle_id else existing_by_handle_id

                    # Ensure existence flags
                    cur.execute("SELECT 1 FROM channels WHERE yt_channel_id = %s", (yt_channel_id,))
                    upsert_row_exists = cur.fetchone() is not None
                    cur.execute("SELECT 1 FROM channels WHERE yt_channel_id = %s", (existing_by_handle_id,))
                    existing_row_exists = cur.fetchone() is not None

                    if preferred_id == existing_by_handle_id:
                        # Merge metadata into the existing row that already owns the handle
                        cur.execute(
                            """
                            UPDATE channels
                            SET name = COALESCE(%s, channels.name),
                                custom_url = COALESCE(%s, channels.custom_url),
                                handle = COALESCE(%s, channels.handle),
                                thumbnail_url = COALESCE(%s, channels.thumbnail_url),
                                description = COALESCE(%s, channels.description),
                                subscribers_text = COALESCE(%s, channels.subscribers_text),
                                subscribers_est = COALESCE(%s, channels.subscribers_est),
                                is_subscribed = COALESCE(%s::BOOLEAN, channels.is_subscribed),
                                updated_at = NOW()
                            WHERE yt_channel_id = %s
                            """,
                            (
                                name,
                                custom_url,
                                norm_handle,
                                thumbnail_url,
                                description,
                                subs_text_clean,
                                subscribers_est,
                                normalized_is_subscribed,
                                existing_by_handle_id,
                            ),
                        )
                        # If the upsert target exists as a separate row, move its videos and clear conflicting attributes
                        if upsert_row_exists:
                            cur.execute(
                                """
                                UPDATE videos
                                SET yt_channel_id = %s
                                WHERE yt_channel_id = %s
                                """,
                                (existing_by_handle_id, yt_channel_id),
                            )
                            cur.execute(
                                """
                                UPDATE channels
                                SET custom_url = NULL,
                                    handle = NULL,
                                    updated_at = NOW()
                                WHERE yt_channel_id = %s
                                """,
                                (yt_channel_id,),
                            )
                        return
                    else:
                        # Preferred id is the incoming yt_channel_id. To satisfy unique(lower(handle)), clear it on the other row first.
                        if existing_row_exists:
                            cur.execute(
                                """
                                UPDATE channels
                                SET handle = NULL,
                                    updated_at = NOW()
                                WHERE yt_channel_id = %s
                                """,
                                (existing_by_handle_id,),
                            )
                        # Upsert/merge into preferred (incoming) id
                        cur.execute(
                            """
                            INSERT INTO channels (
                                yt_channel_id,
                                name,
                                custom_url,
                                handle,
                                thumbnail_url,
                                description,
                                subscribers_text,
                                subscribers_est,
                                is_subscribed,
                                updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                            ON CONFLICT (yt_channel_id) DO UPDATE
                            SET name = COALESCE(EXCLUDED.name, channels.name),
                                custom_url = COALESCE(EXCLUDED.custom_url, channels.custom_url),
                                handle = COALESCE(EXCLUDED.handle, channels.handle),
                                thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, channels.thumbnail_url),
                                description = COALESCE(EXCLUDED.description, channels.description),
                                subscribers_text = COALESCE(EXCLUDED.subscribers_text, channels.subscribers_text),
                                subscribers_est = COALESCE(EXCLUDED.subscribers_est, channels.subscribers_est),
                                is_subscribed = COALESCE(%s::BOOLEAN, channels.is_subscribed),
                                updated_at = NOW()
                            """,
                            (
                                yt_channel_id,
                                name,
                                custom_url,
                                norm_handle,
                                thumbnail_url,
                                description,
                                subs_text_clean,
                                subscribers_est,
                                insert_is_subscribed,
                                normalized_is_subscribed,
                            ),
                        )
                        if existing_row_exists:
                            cur.execute(
                                """
                                UPDATE videos
                                SET yt_channel_id = %s
                                WHERE yt_channel_id = %s
                                """,
                                (yt_channel_id, existing_by_handle_id),
                            )
                            cur.execute(
                                """
                                UPDATE channels
                                SET custom_url = NULL,
                                    handle = NULL,
                                    updated_at = NOW()
                                WHERE yt_channel_id = %s
                                """,
                                (existing_by_handle_id,),
                            )
                        return

                # If another row with the same normalized custom_url exists, merge/retarget it
                existing_channel_id: Optional[str] = None
                if normalized_custom_url:
                    cur.execute(
                        """
                        SELECT yt_channel_id
                        FROM channels
                        WHERE LOWER(COALESCE(custom_url, '')) = %s
                        LIMIT 1
                        """,
                        (normalized_custom_url,),
                    )
                    row = cur.fetchone()
                    if row:
                        existing_channel_id = (row[0] or "").strip() or None

                if existing_channel_id and existing_channel_id != yt_channel_id:
                    # Prefer canonical UC... id when merging; otherwise keep the row that already owns the custom_url
                    def _is_uc(x: Optional[str]) -> bool:
                        return bool(x) and str(x).strip().upper().startswith("UC")

                    preferred_id = existing_channel_id if _is_uc(existing_channel_id) or not _is_uc(yt_channel_id) else yt_channel_id
                    non_preferred_id = yt_channel_id if preferred_id == existing_channel_id else existing_channel_id

                    # Ensure existence flags
                    cur.execute("SELECT 1 FROM channels WHERE yt_channel_id = %s", (yt_channel_id,))
                    upsert_row_exists = cur.fetchone() is not None
                    cur.execute("SELECT 1 FROM channels WHERE yt_channel_id = %s", (existing_channel_id,))
                    existing_row_exists = cur.fetchone() is not None

                    if preferred_id == existing_channel_id:
                        # Merge metadata into the existing row (the one that already owns the custom_url)
                        cur.execute(
                            """
                            UPDATE channels
                            SET name = COALESCE(%s, channels.name),
                                custom_url = COALESCE(%s, channels.custom_url),
                                handle = COALESCE(%s, channels.handle),
                                thumbnail_url = COALESCE(%s, channels.thumbnail_url),
                                description = COALESCE(%s, channels.description),
                                subscribers_text = COALESCE(%s, channels.subscribers_text),
                                subscribers_est = COALESCE(%s, channels.subscribers_est),
                                is_subscribed = COALESCE(%s::BOOLEAN, channels.is_subscribed),
                                updated_at = NOW()
                            WHERE yt_channel_id = %s
                            """,
                            (
                                name,
                                custom_url,
                                norm_handle,
                                thumbnail_url,
                                description,
                                subs_text_clean,
                                subscribers_est,
                                normalized_is_subscribed,
                                existing_channel_id,
                            ),
                        )
                        # If the upsert id exists as a separate row, move its videos and clear its custom_url
                        if upsert_row_exists:
                            cur.execute(
                                """
                                UPDATE videos
                                SET yt_channel_id = %s
                                WHERE yt_channel_id = %s
                                """,
                                (existing_channel_id, yt_channel_id),
                            )
                            cur.execute(
                                """
                                UPDATE channels
                                SET custom_url = NULL,
                                    handle = NULL,
                                    updated_at = NOW()
                                WHERE yt_channel_id = %s
                                """,
                                (yt_channel_id,),
                            )
                        return
                    else:
                        # Preferred id is the incoming yt_channel_id (likely UC...). Upsert/merge into it,
                        # then migrate videos from the existing row and clear its custom_url.
                        cur.execute(
                            """
                            INSERT INTO channels (
                                yt_channel_id,
                                name,
                                custom_url,
                                handle,
                                thumbnail_url,
                                description,
                                subscribers_text,
                                subscribers_est,
                                is_subscribed,
                                updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                            ON CONFLICT (yt_channel_id) DO UPDATE
                            SET name = COALESCE(EXCLUDED.name, channels.name),
                                custom_url = COALESCE(EXCLUDED.custom_url, channels.custom_url),
                                handle = COALESCE(EXCLUDED.handle, channels.handle),
                                thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, channels.thumbnail_url),
                                description = COALESCE(EXCLUDED.description, channels.description),
                                subscribers_text = COALESCE(EXCLUDED.subscribers_text, channels.subscribers_text),
                                subscribers_est = COALESCE(EXCLUDED.subscribers_est, channels.subscribers_est),
                                is_subscribed = COALESCE(%s::BOOLEAN, channels.is_subscribed),
                                updated_at = NOW()
                            """,
                            (
                                yt_channel_id,
                                name,
                                custom_url,
                                norm_handle,
                                thumbnail_url,
                                description,
                                subs_text_clean,
                                subscribers_est,
                                insert_is_subscribed,
                                normalized_is_subscribed,
                            ),
                        )
                        if existing_row_exists:
                            cur.execute(
                                """
                                UPDATE videos
                                SET yt_channel_id = %s
                                WHERE yt_channel_id = %s
                                """,
                                (yt_channel_id, existing_channel_id),
                            )
                            cur.execute(
                                """
                                UPDATE channels
                                SET custom_url = NULL,
                                    handle = NULL,
                                    updated_at = NOW()
                                WHERE yt_channel_id = %s
                                """,
                                (existing_channel_id,),
                            )
                        return

                # Standard upsert on primary key
                cur.execute(
                    """
                    INSERT INTO channels (
                        yt_channel_id,
                        name,
                        custom_url,
                        handle,
                        thumbnail_url,
                        description,
                        subscribers_text,
                        subscribers_est,
                        is_subscribed,
                        updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (yt_channel_id) DO UPDATE
                    SET name = COALESCE(EXCLUDED.name, channels.name),
                        custom_url = COALESCE(EXCLUDED.custom_url, channels.custom_url),
                        handle = COALESCE(EXCLUDED.handle, channels.handle),
                        thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, channels.thumbnail_url),
                        description = COALESCE(EXCLUDED.description, channels.description),
                        subscribers_text = COALESCE(EXCLUDED.subscribers_text, channels.subscribers_text),
                        subscribers_est = COALESCE(EXCLUDED.subscribers_est, channels.subscribers_est),
                        is_subscribed = COALESCE(%s::BOOLEAN, channels.is_subscribed),
                        updated_at = NOW()
                    """,
                    (
                        yt_channel_id,
                        name,
                        custom_url,
                        norm_handle,
                        thumbnail_url,
                        description,
                        subs_text_clean,
                        subscribers_est,
                        insert_is_subscribed,
                        normalized_is_subscribed,
                    ),
                )

        self._run(_operation)

    def ensure_channels_exist(self, channel_ids: Sequence[str]) -> None:
        """Insert minimal placeholder rows into channels for any IDs not yet present.

        Unlike upsert_channel, this accepts ANY yt_channel_id format (UC…, @handle, etc.)
        so that subsequent video inserts do not violate the FK constraint.
        Existing rows are left untouched (ON CONFLICT DO NOTHING).
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        cleaned = []
        for cid in channel_ids:
            c = (cid or "").strip()
            if c and c.lower() not in {"unknown", "(unknown)", "null", "none"}:
                cleaned.append(c)
        if not cleaned:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                for cid in cleaned:
                    cur.execute(
                        """
                        INSERT INTO channels (yt_channel_id, updated_at)
                        VALUES (%s, NOW())
                        ON CONFLICT (yt_channel_id) DO NOTHING
                        """,
                        (cid,),
                    )

        self._run(_operation)

    def upsert_home_recommendations(self, records: Sequence[Dict[str, Any]]) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not records:
            return

        def _to_int(value: Any) -> Optional[int]:
            if value is None:
                return None
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, (int, float)):
                return int(value)
            if isinstance(value, str):
                value = value.strip()
                if not value:
                    return None
                try:
                    return int(value)
                except ValueError:
                    parsed = PostgresStorage._parse_view_count(value)
                    return parsed
            return None

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # Ensure recommendations.id sequence is in sync to avoid PK collisions
                try:
                    cur.execute("SELECT pg_get_serial_sequence('recommendations','id')")
                    seq_row = cur.fetchone()
                    seq_name = seq_row[0] if seq_row else None
                    if seq_name:
                        cur.execute("SELECT COALESCE(MAX(id), 0) FROM recommendations")
                        max_id = cur.fetchone()[0] or 0
                        cur.execute(f"SELECT last_value FROM {seq_name}")
                        last_value = cur.fetchone()[0] or 0
                        target_val = max_id + 1
                        if last_value < target_val:
                            cur.execute(
                                "SELECT setval(pg_get_serial_sequence('recommendations','id'), %s, false)",
                                (target_val,),
                            )
                except Exception:
                    # Non-fatal; continue with inserts even if sequence sync fails
                    pass

                for record in records:
                    video_id = str(record.get("yt_video_id") or "").strip()
                    discovered_at = record.get("discovered_at")
                    if not video_id or not isinstance(discovered_at, datetime):
                        continue

                    raw_surface = record.get("surface")
                    if isinstance(raw_surface, str):
                        surface = raw_surface.strip() or None
                    elif raw_surface is not None:
                        surface = str(raw_surface).strip() or None
                    else:
                        surface = None

                    feed_type_raw = record.get("feed_type")
                    if isinstance(feed_type_raw, str):
                        feed_type = feed_type_raw.strip() or None
                    elif feed_type_raw is not None:
                        feed_type = str(feed_type_raw).strip() or None
                    else:
                        feed_type = None
                    if not feed_type:
                        feed_type = surface or "UNKNOWN"
                    feed_type = feed_type.upper()

                    rank_position_raw = record.get("rank_position")
                    rank_position: Optional[int]
                    if isinstance(rank_position_raw, int):
                        rank_position = rank_position_raw
                    elif isinstance(rank_position_raw, str):
                        rank_position = _to_int(rank_position_raw)
                    else:
                        rank_position = None

                    yt_channel_id = str(record.get("yt_channel_id") or "").strip() or None
                    watch_url = str(record.get("watch_url") or "").strip() or None
                    title = str(record.get("title") or "").strip() or None
                    channel_name = str(record.get("channel_name") or "").strip() or None
                    channel_url = str(record.get("channel_url") or "").strip() or None
                    duration_sec = _to_int(record.get("duration_sec"))
                    view_count = _to_int(record.get("view_count"))
                    like_count = _to_int(record.get("like_count"))
                    comment_count = _to_int(record.get("comment_count"))

                    is_live_raw = record.get("is_live")
                    if isinstance(is_live_raw, bool):
                        is_live = is_live_raw
                    elif isinstance(is_live_raw, str):
                        is_live = is_live_raw.strip().lower() in {"true", "1", "yes", "live"}
                    else:
                        is_live = None

                    if is_live is None:
                        rp = record.get("raw_payload") or {}
                        if isinstance(rp, dict):
                            v = rp.get("isLive")
                            if isinstance(v, bool):
                                is_live = v
                            elif isinstance(v, str) and v.strip().lower() in {"true", "1", "yes", "live"}:
                                is_live = True

                    thumbnail_url = str(record.get("thumbnail_url") or "").strip() or None

                    raw_payload_obj = record.get("raw_payload") or {}
                    if not isinstance(raw_payload_obj, dict):
                        raw_payload_obj = {"payload": raw_payload_obj}
                    try:
                        raw_payload_json = json.dumps(raw_payload_obj, ensure_ascii=False)
                    except (TypeError, ValueError):
                        raw_payload_json = json.dumps({"payload": str(raw_payload_obj)}, ensure_ascii=False)

                    context_dict = record.get("context") or {}
                    if not isinstance(context_dict, dict):
                        context_dict = {"payload": context_dict}
                    try:
                        context_json = json.dumps(context_dict, ensure_ascii=False)
                    except (TypeError, ValueError):
                        context_json = json.dumps({"payload": str(context_dict)}, ensure_ascii=False)

                    created_at = record.get("created_at")
                    if not isinstance(created_at, datetime):
                        created_at = discovered_at
                    updated_at = record.get("updated_at")
                    if not isinstance(updated_at, datetime):
                        updated_at = discovered_at

                    cur.execute(
                        """
                        INSERT INTO recommendations (
                            yt_video_id,
                            yt_channel_id,
                            discovered_at,
                            surface,
                            feed_type,
                            rank_position,
                            watch_url,
                            title,
                            channel_name,
                            channel_url,
                            duration_sec,
                            view_count,
                            like_count,
                            comment_count,
                            is_live,
                            thumbnail_url,
                            raw_payload,
                            context,
                            created_at,
                            updated_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s,
                            %s::jsonb, %s::jsonb, %s, %s
                        )
                        ON CONFLICT (yt_video_id, surface, discovered_at)
                        DO UPDATE
                        SET
                            yt_channel_id = COALESCE(EXCLUDED.yt_channel_id, recommendations.yt_channel_id),
                            rank_position = COALESCE(EXCLUDED.rank_position, recommendations.rank_position),
                            feed_type = COALESCE(EXCLUDED.feed_type, recommendations.feed_type),
                            watch_url = COALESCE(EXCLUDED.watch_url, recommendations.watch_url),
                            title = COALESCE(EXCLUDED.title, recommendations.title),
                            channel_name = COALESCE(EXCLUDED.channel_name, recommendations.channel_name),
                            channel_url = COALESCE(EXCLUDED.channel_url, recommendations.channel_url),
                            duration_sec = COALESCE(EXCLUDED.duration_sec, recommendations.duration_sec),
                            view_count = COALESCE(EXCLUDED.view_count, recommendations.view_count),
                            like_count = COALESCE(EXCLUDED.like_count, recommendations.like_count),
                            comment_count = COALESCE(EXCLUDED.comment_count, recommendations.comment_count),
                            is_live = COALESCE(EXCLUDED.is_live, recommendations.is_live),
                            thumbnail_url = COALESCE(EXCLUDED.thumbnail_url, recommendations.thumbnail_url),
                            raw_payload = COALESCE(EXCLUDED.raw_payload, recommendations.raw_payload),
                            context = COALESCE(EXCLUDED.context, recommendations.context),
                            updated_at = GREATEST(EXCLUDED.updated_at, recommendations.updated_at)
                        """,
                        (
                            video_id,
                            yt_channel_id,
                            discovered_at,
                            surface,
                            feed_type,
                            rank_position,
                            watch_url,
                            title,
                            channel_name,
                            channel_url,
                            duration_sec,
                            view_count,
                            like_count,
                            comment_count,
                            is_live,
                            thumbnail_url,
                            raw_payload_json,
                            context_json,
                            created_at,
                            updated_at,
                        ),
                    )

        self._run(_operation)

    def update_video_statuses(
        self,
        updates: Sequence[Tuple[str, str, Optional[str]]],
    ) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not updates:
            return

        sanitized: list[Tuple[str, str, Optional[str]]] = []
        for video_id, status, skip_reason in updates:
            normalized_id = (video_id or "").strip()
            normalized_status = (status or "").strip().upper()
            if not normalized_id or not normalized_status:
                continue
            normalized_reason: Optional[str]
            if skip_reason is None:
                normalized_reason = None
            else:
                normalized_reason = str(skip_reason).strip() or None
            sanitized.append((normalized_id, normalized_status, normalized_reason))

        if not sanitized:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                for normalized_id, normalized_status, normalized_reason in sanitized:
                    # No-downgrade rule:
                    # - Never overwrite an existing SELECTED with SKIPPED (heuristic writes)
                    # - Allow upgrades to SELECTED
                    # - For SELECTED writes, force skip_reason = NULL
                    cur.execute(
                        """
                        UPDATE videos
                        SET status = %s::video_status,
                            skip_reason = CASE WHEN %s::video_status = 'SELECTED' THEN NULL ELSE %s END,
                            selection_status = COALESCE(
                                selection_status,
                                CASE WHEN %s::video_status IN ('SELECTED','SKIPPED','AI_FILTERED') THEN %s::video_status ELSE NULL END
                            ),
                            updated_at = NOW()
                        WHERE yt_video_id = %s
                          AND (status != 'SELECTED' OR %s::video_status = 'SELECTED')
                        """,
                        (
                            normalized_status,
                            normalized_status,
                            normalized_reason,
                            normalized_status,
                            normalized_status,
                            normalized_id,
                            normalized_status,
                        ),
                    )

        self._run(_operation)

    def update_video_selection_with_score(
        self,
        updates: Sequence[Tuple[Any, ...]],
        record_selection: bool = True,
    ) -> None:
        """
        Update videos with status, skip_reason, optional SELECT reason, relevance_score (LLM output),
        and optional relevance_rationale (one-sentence justification for the score).

        record_selection=False leaves selection_status untouched (LANE RULE, anooj
        2026-12-14): for a heuristic fallback's verdict, which must not become the
        video's recorded first selection.
 
        Accepts tuples in either shape for backward compatibility:
          - (yt_video_id, status, skip_reason, relevance_score)
          - (yt_video_id, status, skip_reason, select_reason, relevance_score)
          - (yt_video_id, status, skip_reason, select_reason, relevance_score, relevance_rationale)
 
        The select_reason (when provided) will be stored in videos.reason.
        The relevance_rationale (when provided) will be stored in videos.relevance_rationale.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not updates:
            return

        # Normalize updates into (vid, status, skip_reason, select_reason, score, rationale)
        normalized: list[Tuple[str, str, Optional[str], Optional[str], Optional[float], Optional[str]]] = []
        for entry in updates:
            try:
                # Default all optional fields
                video_id = status = None  # type: ignore[assignment]
                skip_reason = select_reason = rationale = None  # type: ignore[assignment]
                score = None
                if len(entry) == 4:
                    video_id, status, skip_reason, score = entry  # type: ignore[misc]
                elif len(entry) == 5:
                    video_id, status, skip_reason, select_reason, score = entry  # type: ignore[misc]
                elif len(entry) >= 6:
                    # Accept 6+ tuple; take first 6 as (vid, status, skip_reason, select_reason, score, rationale)
                    video_id, status, skip_reason, select_reason, score, rationale = entry[0], entry[1], entry[2], entry[3], entry[4], entry[5]  # type: ignore[misc]
            except Exception:
                # Skip malformed entries
                continue

            vid = (video_id or "").strip()
            st = (status or "").strip().upper()
            if not vid or not st:
                continue

            # Normalize skip reason: trim only (keep original sentence casing)
            if skip_reason is None:
                skip_val: Optional[str] = None
            else:
                try:
                    skip_val = str(skip_reason).strip() or None
                except Exception:
                    skip_val = None

            # Normalize select reason similarly (may be None when not provided); keep sentence casing
            if select_reason is None:
                sel_val: Optional[str] = None
            else:
                try:
                    sel_val = str(select_reason).strip() or None
                except Exception:
                    sel_val = None

            # Coerce score to float where possible
            try:
                s_val: Optional[float] = float(score) if score is not None else None
            except Exception:
                s_val = None

            # Normalize rationale
            if rationale is None:
                rat_val: Optional[str] = None
            else:
                try:
                    rat_val = str(rationale).strip() or None
                except Exception:
                    rat_val = None

            # Enforce non-empty reason sentences per prompt:
            # - SELECTED: ensure select_reason is present; skip_reason must be NULL
            # - SKIPPED: ensure skip_reason is present; select_reason must be NULL
            def _clip(txt: Optional[str]) -> Optional[str]:
                if not isinstance(txt, str):
                    return None
                t = txt.strip()
                return t[:200] if t else None

            if st == "SELECTED":
                sel_val = _clip(sel_val) or "Selected because the title/description indicate AI/tech relevance."
                skip_val = None
            else:
                skip_val = _clip(skip_val) or "Skipped because it does not appear related to AI/technology."
                sel_val = None

            normalized.append((vid, st, skip_val, sel_val, s_val, rat_val))

        if not normalized:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # Detect available columns once to build a robust UPDATE (handles partially migrated schemas)
                try:
                    cur.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = 'videos'
                        """
                    )
                    _cols = cur.fetchall() or []
                    cols = {str(row[0]) for row in _cols}
                except Exception:
                    cols = set()
                has_reason = "reason" in cols
                has_rel_score = "relevance_score" in cols
                has_rel_rationale = "relevance_rationale" in cols
                has_selection_status = "selection_status" in cols

                for vid, st, skip_val, sel_val, s_val, rat_val in normalized:
                    # Build dynamic UPDATE based on existing columns
                    set_clauses = [
                        "status = %s::video_status",
                        "skip_reason = %s",
                    ]
                    params: list[Any] = [st, skip_val]

                    if has_reason:
                        set_clauses.append("reason = %s")
                        params.append(sel_val)
                    if has_rel_score:
                        set_clauses.append("relevance_score = %s")
                        params.append(s_val)
                    if has_rel_rationale:
                        set_clauses.append("relevance_rationale = %s")
                        params.append(rat_val)
                    if has_selection_status and record_selection:
                        set_clauses.append(
                            "selection_status = COALESCE(selection_status, CASE WHEN %s::video_status IN ('SELECTED','SKIPPED','AI_FILTERED') THEN %s::video_status ELSE NULL END)"
                        )
                        params.extend([st, st])

                    set_clauses.append("updated_at = NOW()")
                    sql = f"UPDATE videos SET {', '.join(set_clauses)} WHERE yt_video_id = %s"
                    params.append(vid)
                    cur.execute(sql, params)

        self._run(_operation)
 
    def set_videos_reason(self, video_ids: Sequence[str], reason: str) -> None:
        """
        Set videos.reason for a batch of video IDs without altering status or skip_reason.
        Safe no-op if 'reason' column is unavailable in the current schema.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        sanitized = [str(v).strip() for v in video_ids if str(v or "").strip()]
        if not sanitized:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # Verify the 'reason' column exists to avoid failures on partially migrated schemas
                try:
                    cur.execute(
                        """
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = 'videos' AND column_name = 'reason'
                        """
                    )
                    if not cur.fetchone():
                        return
                except Exception:
                    return

                # Update reason in bulk without touching status/skip_reason
                cur.execute(
                    """
                    UPDATE videos
                    SET reason = %s,
                        updated_at = NOW()
                    WHERE yt_video_id = ANY(%s)
                    """,
                    (reason, sanitized),
                )

        self._run(_operation)

    def add_video_tags(self, video_ids: Sequence[str], tags: Sequence[str]) -> None:
        """
        Add one or more tags into videos.tags (TEXT[]) for the given video IDs.
        - Ensures tags[] exists in schema before updating (safe no-op otherwise)
        - Deduplicates tags with DISTINCT
        - Upper-cases provided tags for canonical consistency (e.g., 'TRUSTED_VIDEO')
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        sanitized_ids = [str(v).strip() for v in video_ids if str(v or "").strip()]
        sanitized_tags = [str(t).strip().upper() for t in tags if str(t or "").strip()]
        if not sanitized_ids or not sanitized_tags:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # Verify the 'tags' column exists to avoid failures on partially migrated schemas
                try:
                    cur.execute(
                        """
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = 'videos' AND column_name = 'tags'
                        """
                    )
                    if not cur.fetchone():
                        return
                except Exception:
                    return

                # Merge tags with DISTINCT deduplication
                cur.execute(
                    """
                    UPDATE videos
                    SET tags = (
                        SELECT array(
                            SELECT DISTINCT unnest(COALESCE(tags, '{}'::text[]) || %s::text[])
                        )
                    ),
                        updated_at = NOW()
                    WHERE yt_video_id = ANY(%s)
                    """,
                    (sanitized_tags, sanitized_ids),
                )

        self._run(_operation)

    def get_trusted_channel_ids(self, channel_ids: Sequence[str]) -> Set[str]:
        """
        Return the subset of provided channel_ids whose assigned trust tag has auto_select = TRUE.
        Comparison is case-insensitive on yt_channel_id.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        # Normalize and sanitize incoming ids
        sanitized = [self._normalize_channel_key(c) for c in channel_ids if str(c or "").strip()]
        if not sanitized:
            return set()
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT LOWER(c.yt_channel_id)
                FROM channels c
                LEFT JOIN trust_tags tt ON tt.name = c.trust_tag
                WHERE LOWER(c.yt_channel_id) = ANY(%s)
                  AND COALESCE(tt.auto_select, FALSE) = TRUE
                """,
                (sanitized,),
            )
            rows = cur.fetchall() or []
        return {(row["yt_video_id"] if isinstance(row, dict) else row[0]) for row in rows if row}

    def get_untrusted_channel_ids(self, channel_ids: Sequence[str]) -> Set[str]:
        """
        Return the subset of provided channel_ids whose assigned trust tag has auto_reject = TRUE.
        Comparison is case-insensitive on yt_channel_id.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        sanitized = [self._normalize_channel_key(c) for c in channel_ids if str(c or "").strip()]
        if not sanitized:
            return set()
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT LOWER(c.yt_channel_id)
                FROM channels c
                LEFT JOIN trust_tags tt ON tt.name = c.trust_tag
                WHERE LOWER(c.yt_channel_id) = ANY(%s)
                  AND COALESCE(tt.auto_reject, FALSE) = TRUE
                """,
                (sanitized,),
            )
            rows = cur.fetchall() or []
        return {(row["yt_video_id"] if isinstance(row, dict) else row[0]) for row in rows if row}

    def get_existing_recommended_video_ids(self, video_ids: Sequence[str]) -> Set[str]:
        """
        Return the subset of provided video_ids that already exist in recommendations (any surface).
        Used to restrict recommendations inserts to first-seen items only.
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        sanitized = [str(v).strip() for v in video_ids if str(v or "").strip()]
        if not sanitized:
            return set()
        conn = self._ensure_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT yt_video_id
                FROM recommendations
                WHERE yt_video_id = ANY(%s)
                """,
                (sanitized,),
            )
            rows = cur.fetchall() or []
        return {(row["yt_video_id"] if isinstance(row, dict) else row[0]) for row in rows if row}

    def insert_home_run_items(self, items: Sequence[Dict[str, Any]]) -> None:
        """
        Bulk insert mapping rows into home_run_items (run_id + yt_video_id + optional fields).
        On conflict (run_id, yt_video_id) do nothing.
        Each item may include:
          - run_id: str (UUID) required
          - yt_video_id: str required
          - surface: str (default 'HOME')
          - rank_position: int | None
          - is_short: bool (default False)
          - collected_at: datetime | None (defaults NOW())
          - context: dict | None (serialized to JSONB)
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not items:
            return

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                for it in items:
                    run_id = str(it.get("run_id") or "").strip()
                    yt_video_id = str(it.get("yt_video_id") or "").strip()
                    if not run_id or not yt_video_id:
                        continue
                    surface = (it.get("surface") or "HOME").strip().upper()
                    rank_position = it.get("rank_position")
                    is_short = bool(it.get("is_short") or False)
                    collected_at = it.get("collected_at")
                    ctx = it.get("context") or {}
                    try:
                        ctx_json = json.dumps(ctx, ensure_ascii=False)
                    except Exception:
                        ctx_json = json.dumps({"payload": str(ctx)}, ensure_ascii=False)

                    cur.execute(
                        """
                        INSERT INTO home_run_items (
                            run_id, yt_video_id, surface, rank_position, is_short, collected_at, context
                        )
                        VALUES (%s, %s, %s, %s, %s, COALESCE(%s, NOW()), %s::jsonb)
                        ON CONFLICT (run_id, yt_video_id) DO NOTHING
                        """,
                        (run_id, yt_video_id, surface, rank_position, is_short, collected_at, ctx_json),
                    )
        self._run(_operation)

    def add_home_feed_chips(self, chips: Sequence[str]) -> int:
        """
        Upsert chip labels observed on the Home feed into home_feed_chip_catalog.
        - Case-insensitive uniqueness: treat rows equal by LOWER(chip) as the same chip
        - Preserves original casing of the first-seen value
        - Updates freshness metadata when schema supports it:
            * last_seen_at = NOW() for chips present in the current run
            * present_in_last_run = TRUE for the current run; cleared to FALSE for others
        Returns number of NEW rows inserted (best-effort).
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not chips:
            return 0

        # Normalize inputs (trim and collapse whitespace)
        norm: list[str] = []
        seen_ci: set[str] = set()
        for ch in chips:
            try:
                t = " ".join(str(ch).split()).strip()
            except Exception:
                t = None  # type: ignore[assignment]
            if not t:
                continue
            key = t.lower()
            # Skip the generic 'All' chip; do not persist this sentinel
            if key == "all":
                continue
            if key in seen_ci:
                continue
            seen_ci.add(key)
            norm.append(t)

        if not norm:
            return 0

        inserted = 0

        def _operation(conn: Any) -> None:
            nonlocal inserted
            with conn.cursor() as cur:
                # Detect optional columns for presence/last_seen tracking
                has_present = False
                has_last_seen = False
                try:
                    cur.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'public'
                          AND table_name = 'home_feed_chip_catalog'
                          AND column_name IN ('present_in_last_run','last_seen_at')
                        """
                    )
                    cols = {str(r[0]) for r in (cur.fetchall() or [])}
                    has_present = 'present_in_last_run' in cols
                    has_last_seen = 'last_seen_at' in cols
                except Exception:
                    # Table may not exist on older schemas
                    pass

                # Clear previous run flags so only current-run chips remain marked TRUE
                if has_present:
                    try:
                        cur.execute(
                            "UPDATE home_feed_chip_catalog SET present_in_last_run = FALSE WHERE present_in_last_run = TRUE"
                        )
                    except Exception:
                        # Best-effort; continue
                        pass

                for chip in norm:
                    try:
                        # First, update existing row matched case-insensitively
                        if has_present and has_last_seen:
                            cur.execute(
                                """
                                UPDATE home_feed_chip_catalog
                                SET last_seen_at = NOW(), present_in_last_run = TRUE
                                WHERE LOWER(chip) = LOWER(%s)
                                """,
                                (chip,),
                            )
                        elif has_last_seen:
                            cur.execute(
                                """
                                UPDATE home_feed_chip_catalog
                                SET last_seen_at = NOW()
                                WHERE LOWER(chip) = LOWER(%s)
                                """,
                                (chip,),
                            )
                        elif has_present:
                            cur.execute(
                                """
                                UPDATE home_feed_chip_catalog
                                SET present_in_last_run = TRUE
                                WHERE LOWER(chip) = LOWER(%s)
                                """,
                                (chip,),
                            )
                        else:
                            # No metadata columns; fallback to a no-op update attempt
                            cur.execute(
                                """
                                UPDATE home_feed_chip_catalog
                                SET chip = chip
                                WHERE LOWER(chip) = LOWER(%s)
                                """,
                                (chip,),
                            )

                        # If no row was updated, insert a new one with available metadata
                        if cur.rowcount == 0:
                            if has_present and has_last_seen:
                                cur.execute(
                                    """
                                    INSERT INTO home_feed_chip_catalog (chip, last_seen_at, present_in_last_run)
                                    VALUES (%s, NOW(), TRUE)
                                    ON CONFLICT DO NOTHING
                                    """,
                                    (chip,),
                                )
                            elif has_last_seen:
                                cur.execute(
                                    """
                                    INSERT INTO home_feed_chip_catalog (chip, last_seen_at)
                                    VALUES (%s, NOW())
                                    ON CONFLICT DO NOTHING
                                    """,
                                    (chip,),
                                )
                            elif has_present:
                                cur.execute(
                                    """
                                    INSERT INTO home_feed_chip_catalog (chip, present_in_last_run)
                                    VALUES (%s, TRUE)
                                    ON CONFLICT DO NOTHING
                                    """,
                                    (chip,),
                                )
                            else:
                                # Legacy schema: insert chip only; avoid duplicates by generic DO NOTHING
                                cur.execute(
                                    """
                                    INSERT INTO home_feed_chip_catalog (chip)
                                    VALUES (%s)
                                    ON CONFLICT DO NOTHING
                                    """,
                                    (chip,),
                                )
                            if cur.rowcount and cur.rowcount > 0:
                                inserted += int(cur.rowcount)
                    except Exception:
                        # If the table/columns are missing, best-effort: attempt legacy behavior
                        try:
                            cur.execute(
                                """
                                SELECT 1 FROM home_feed_chip_catalog
                                WHERE LOWER(chip) = LOWER(%s)
                                LIMIT 1
                                """,
                                (chip,),
                            )
                            if not cur.fetchone():
                                cur.execute(
                                    """
                                    INSERT INTO home_feed_chip_catalog (chip)
                                    VALUES (%s)
                                    ON CONFLICT DO NOTHING
                                    """,
                                    (chip,),
                                )
                                if cur.rowcount and cur.rowcount > 0:
                                    inserted += int(cur.rowcount)
                        except Exception:
                            # give up for this chip
                            continue

        self._run(_operation)
        return inserted

    def mark_initial_scrape_completed(self, yt_channel_id: str) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE channels
                    SET initial_full_scrape_completed = TRUE,
                        initial_scraped_at = COALESCE(initial_scraped_at, NOW()),
                        updated_at = NOW()
                    WHERE yt_channel_id = %s
                    """,
                    (yt_channel_id,),
                )
        self._run(_operation)

    def merge_video_matched_keywords(self, video_id: str, keyword_entry: dict) -> None:
        """Append a keyword match entry to videos.matched_keywords JSONB array (B8)."""
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        import json as _json

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE videos
                    SET matched_keywords = COALESCE(matched_keywords, '[]'::jsonb) || %s::jsonb,
                        updated_at = NOW()
                    WHERE yt_video_id = %s
                    """,
                    (_json.dumps([keyword_entry]), video_id),
                )

        self._run(_operation)

    def update_keyword_stats(self, keyword_id: int, found: int, selected: int, skipped: int) -> None:
        """Increment yield counters on relevance_keywords (E3)."""
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE relevance_keywords
                    SET total_videos_found  = total_videos_found  + %s,
                        total_selected      = total_selected      + %s,
                        total_skipped       = total_skipped       + %s
                    WHERE id = %s
                    """,
                    (found, selected, skipped, keyword_id),
                )

        self._run(_operation)

    def update_keyword_last_triggered(self, keyword_id: int) -> None:
        """Set last_triggered_at = NOW() for the given keyword (E3)."""
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")

        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE relevance_keywords SET last_triggered_at = NOW() WHERE id = %s",
                    (keyword_id,),
                )

        self._run(_operation)

    # Class-level flag: sequence check only needs to run once per session, not per-video
    _sequence_checked = False

    def upsert_videos(self, videos: Sequence[Dict[str, Any]]) -> None:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not videos:
            return
        def _operation(conn: Any) -> None:
            with conn.cursor() as cur:
                # Ensure videos.id sequence is in sync — only once per session to avoid
                # running 4 extra queries on every single video insert (was causing timeouts).
                if not PostgresStorage._sequence_checked:
                    try:
                        cur.execute("SELECT pg_get_serial_sequence('videos','id')")
                        seq_row = cur.fetchone()
                        seq_name = seq_row[0] if seq_row else None
                        if seq_name:
                            cur.execute("SELECT COALESCE(MAX(id), 0) FROM videos")
                            max_id = cur.fetchone()[0] or 0
                            cur.execute(f"SELECT last_value FROM {seq_name}")
                            last_value = cur.fetchone()[0] or 0
                            target_val = max_id + 1
                            if last_value < target_val:
                                cur.execute("SELECT setval(pg_get_serial_sequence('videos','id'), %s, false)", (target_val,))
                                logger.info("Synced videos.id sequence: last_value=%d -> %d", last_value, target_val)
                        PostgresStorage._sequence_checked = True
                    except Exception:
                        pass
                for video in videos:
                    video_id = str(video.get("yt_video_id") or "").strip()
                    raw_channel_id = str(video.get("yt_channel_id") or "").strip()
                    # Guard against bad placeholders being treated as actual channel IDs
                    bad_tokens = {"unknown", "(unknown)", "null", "none"}
                    channel_id = "" if raw_channel_id.lower() in bad_tokens else raw_channel_id
                    title = (video.get("title") or "").strip()
                    watch_url = (video.get("watch_url") or "").strip()
                    if not video_id or not channel_id:
                        continue
                    # Normalize bad placeholders like "Unknown"/"Untitled" to empty so we fallback to video_id
                    if not title or title.lower() in {"unknown", "(unknown)", "untitled"}:
                        title = video_id
                    if not watch_url:
                        watch_url = f"https://www.youtube.com/watch?v={video_id}"
                    duration_sec = self._parse_duration_seconds(video.get("duration_text"))
                    raw = video.get("raw_payload", {}) or {}
                    if duration_sec is None and isinstance(raw, dict):
                        for _key in ("durationText", "duration_text", "lengthText", "duration"):
                            _val = raw.get(_key)
                            if _val:
                                duration_sec = self._parse_duration_seconds(str(_val))
                                if duration_sec is not None:
                                    break
                        if duration_sec is None:
                            _ls = raw.get("lengthSeconds")
                            if isinstance(_ls, (int, float)):
                                duration_sec = int(_ls)
                            elif isinstance(_ls, str) and _ls.strip().isdigit():
                                duration_sec = int(_ls.strip())
                        if duration_sec is None:
                            _rapid = raw.get("rapidapi")
                            if isinstance(_rapid, dict):
                                for _key in ("lengthText", "durationText"):
                                    _val = _rapid.get(_key)
                                    if _val:
                                        duration_sec = self._parse_duration_seconds(str(_val))
                                        if duration_sec is not None:
                                            break
                                if duration_sec is None:
                                    _ls = _rapid.get("lengthSeconds")
                                    if isinstance(_ls, (int, float)):
                                        duration_sec = int(_ls)
                                    elif isinstance(_ls, str) and _ls.strip().isdigit():
                                        duration_sec = int(_ls.strip())
                    # Prefer numeric viewCount if present, else parse from any known text key
                    vc_raw = raw.get("viewCount")
                    if isinstance(vc_raw, (int, float)):
                        view_count = int(vc_raw)
                    elif isinstance(vc_raw, str) and vc_raw.strip():
                        view_count = self._parse_view_count(vc_raw)
                    else:
                        view_count_text = (
                            raw.get("viewCountText")
                            or raw.get("view_count_text")
                            or raw.get("views")
                        )
                        view_count = self._parse_view_count(view_count_text) if view_count_text else None
                    # Derive published_at from scraped payload (uploaded/publishedTimeText or ld+json uploadDate/datePublished)
                    published_at_dt = PostgresStorage._extract_published_at_from_payload(raw)
                    # Derive description from top-level or raw payload (List view: #description-text)
                    description: Optional[str] = None
                    try:
                        desc_top = video.get("description")
                        if isinstance(desc_top, str) and desc_top.strip():
                            description = " ".join(desc_top.split())
                        if not description and isinstance(raw, dict):
                            md = raw.get("metadata")
                            if isinstance(md, dict):
                                d = md.get("description")
                                if isinstance(d, str) and d.strip():
                                    description = d.strip()
                            if not description:
                                for key in ("description", "description_text", "descriptionText"):
                                    d = raw.get(key)
                                    if isinstance(d, str) and d.strip():
                                        description = " ".join(d.split())
                                        break
                    except Exception:
                        description = description or None
                    raw_payload = json.dumps(video.get("raw_payload", {}), ensure_ascii=False)
                    # Optional instruction from caller to preserve feed_type on conflict (do not overwrite existing)
                    preserve_existing_feed_type = bool(video.get("preserve_existing_feed_type") or False)
                    feed_type_raw = video.get("feed_type")
                    if isinstance(feed_type_raw, str):
                        feed_type = feed_type_raw.strip().upper() or "SUBSCRIPTION"
                    elif feed_type_raw is None:
                        feed_type = "SUBSCRIPTION"
                    else:
                        feed_type = str(feed_type_raw).strip().upper() or "SUBSCRIPTION"
                    # Derive initial status from feed_type: AI_FILTERED videos start with AI_FILTERED status
                    initial_status: Optional[str] = None
                    if feed_type == "AI_FILTERED":
                        initial_status = "AI_FILTERED"
                    # Allow explicit status override if provided in the video dict
                    status_override = video.get("status")
                    if isinstance(status_override, str) and status_override.strip():
                        initial_status = status_override.strip().upper()
                    # Extract matched_keywords JSON string for new video inserts (B5)
                    matched_kw_json: Optional[str] = None
                    try:
                        mk = video.get("matched_keywords")
                        if isinstance(mk, str) and mk.strip():
                            matched_kw_json = mk.strip()
                    except Exception:
                        matched_kw_json = None

                    # Build INSERT dynamically based on whether status is provided
                    if initial_status:
                        # Persist the initial selection decision (only for selection-like statuses)
                        selection_status_initial: Optional[str] = (
                            initial_status if initial_status in {"SELECTED", "SKIPPED", "AI_FILTERED"} else None
                        )
                        # Build feed_type update clause depending on preserve flag
                        feed_type_update_sql = (
                            "feed_type = videos.feed_type"
                            if preserve_existing_feed_type
                            else "feed_type = COALESCE(EXCLUDED.feed_type, videos.feed_type)"
                        )
                        cur.execute(
                            """
                            INSERT INTO videos (
                                yt_video_id,
                                yt_channel_id,
                                title,
                                watch_url,
                                description,
                                duration_sec,
                                view_count,
                                raw_payload,
                                feed_type,
                                selection_status,
                                status,
                                matched_keywords,
                                published_at,
                                updated_at
                            )
                            VALUES (
                                %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s,
                                %s::video_status,
                                %s::video_status,
                                %s::jsonb, %s, NOW()
                            )
                            ON CONFLICT (yt_video_id) DO UPDATE
                            SET title = EXCLUDED.title,
                                yt_channel_id = EXCLUDED.yt_channel_id,
                                watch_url = COALESCE(EXCLUDED.watch_url, videos.watch_url),
                                description = COALESCE(NULLIF(EXCLUDED.description, ''), videos.description),
                                duration_sec = COALESCE(EXCLUDED.duration_sec, videos.duration_sec),
                                view_count = COALESCE(EXCLUDED.view_count, videos.view_count),
                                raw_payload = EXCLUDED.raw_payload,
                                {feed_type_update_sql},
                                selection_status = COALESCE(videos.selection_status, EXCLUDED.selection_status),
                                matched_keywords = COALESCE(EXCLUDED.matched_keywords, videos.matched_keywords),
                                -- For scraped inserts: only set when DB is NULL; do not overwrite existing (RapidAPI will later replace)
                                published_at = COALESCE(videos.published_at, EXCLUDED.published_at),
                                updated_at = NOW()
                            """.format(feed_type_update_sql=feed_type_update_sql),
                            (
                                video_id,
                                channel_id,
                                title,
                                watch_url,
                                description,
                                duration_sec,
                                view_count,
                                raw_payload,
                                feed_type,
                                selection_status_initial,
                                initial_status,
                                matched_kw_json,
                                published_at_dt,
                            ),
                        )
                    else:
                        feed_type_update_sql = (
                            "feed_type = videos.feed_type"
                            if preserve_existing_feed_type
                            else "feed_type = COALESCE(EXCLUDED.feed_type, videos.feed_type)"
                        )
                        cur.execute(
                            """
                            INSERT INTO videos (
                                yt_video_id,
                                yt_channel_id,
                                title,
                                watch_url,
                                description,
                                duration_sec,
                                view_count,
                                raw_payload,
                                feed_type,
                                matched_keywords,
                                published_at,
                                updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, NOW())
                            ON CONFLICT (yt_video_id) DO UPDATE
                            SET title = EXCLUDED.title,
                                yt_channel_id = EXCLUDED.yt_channel_id,
                                watch_url = COALESCE(EXCLUDED.watch_url, videos.watch_url),
                                description = COALESCE(NULLIF(EXCLUDED.description, ''), videos.description),
                                duration_sec = COALESCE(EXCLUDED.duration_sec, videos.duration_sec),
                                view_count = COALESCE(EXCLUDED.view_count, videos.view_count),
                                raw_payload = EXCLUDED.raw_payload,
                                {feed_type_update_sql},
                                matched_keywords = COALESCE(EXCLUDED.matched_keywords, videos.matched_keywords),
                                -- For scraped inserts: only set when DB is NULL; do not overwrite existing (RapidAPI will later replace)
                                published_at = COALESCE(videos.published_at, EXCLUDED.published_at),
                                updated_at = NOW()
                            """.format(feed_type_update_sql=feed_type_update_sql),
                            (
                                video_id,
                                channel_id,
                                title,
                                watch_url,
                                description,
                                duration_sec,
                                view_count,
                                raw_payload,
                                feed_type,
                                matched_kw_json,
                                published_at_dt,
                            ),
                        )
        self._run(_operation)
 
    def update_channel_details_bulk(self, items: Sequence[Dict[str, Any]]) -> int:
        """
        Best-effort bulk update of channel profile details after scraping.
        Accepts a sequence of dicts with keys (when available):
          - channelId: str (required)
          - channelUrl: str | None
          - channelName: str | None
          - handle: str | None
          - description: str | None
          - country: str | None
          - videosCount: int | None
          - subscribersText: str | None
          - subscribersCount: int | None
          - joinedDateISO: str | None (YYYY-MM-DD or ISO8601)
          - views: int | None
        Fields will only be persisted if matching columns exist in the 'channels' table.
        Returns number of UPDATE statements executed (best-effort).
        """
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if not items:
            return 0

        def _to_int(val: Any) -> Optional[int]:
            if val is None:
                return None
            if isinstance(val, bool):
                return int(val)
            if isinstance(val, (int, float)):
                try:
                    return int(val)
                except Exception:
                    return None
            try:
                s = str(val).strip()
                if not s:
                    return None
                import re as _re
                digits = _re.sub(r"[^\d]", "", s)
                return int(digits) if digits else None
            except Exception:
                return None

        def _to_date_or_dt(iso: Optional[str]) -> Optional[Any]:
            if not iso or not isinstance(iso, str) or not iso.strip():
                return None
            try:
                dt = PostgresStorage._parse_iso_dt(iso.strip())
                if dt:
                    return dt  # TIMESTAMPTZ compatible
            except Exception:
                pass
            # Try as simple date token 'YYYY-MM-DD'
            try:
                from datetime import date as _date
                return _date.fromisoformat(iso.strip())
            except Exception:
                return None

        updated = 0

        def _operation(conn: Any) -> None:
            nonlocal updated
            with conn.cursor() as cur:
                # Inspect available columns once
                cur.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'channels'
                    """
                )
                cols = {row[0] for row in (cur.fetchall() or [])}
                has_country = "country" in cols
                # Try common variants for totals/videos/joined
                col_total_views = "total_views" if "total_views" in cols else ("views" if "views" in cols else None)
                col_videos_count = "videos_count" if "videos_count" in cols else ("video_count" if "video_count" in cols else None)
                col_joined_date = "joined_date" if "joined_date" in cols else ("joined_at" if "joined_at" in cols else None)
                # Always-available standard fields guarded by schema used in upsert_channel
                has_name = "name" in cols
                has_custom_url = "custom_url" in cols
                has_description = "description" in cols
                has_subs_text = "subscribers_text" in cols
                has_subs_est = "subscribers_est" in cols

                for it in items:
                    ch_id = str(it.get("channelId") or "").strip()
                    if not ch_id:
                        continue
                    name = it.get("channelName")
                    url = it.get("channelUrl")
                    # Optional handle (e.g., '@TheUrbanNemophilist')
                    handle = it.get("handle")
                    handle_norm = None
                    try:
                        if isinstance(handle, str):
                            h = handle.strip()
                            if h:
                                while h.startswith("@@"):
                                    h = h[1:]
                                handle_norm = h if h.startswith("@") else f"@{h}"
                    except Exception:
                        handle_norm = None
                    # Normalized custom_url token for robust matching
                    try:
                        custom_url_norm = PostgresStorage._normalize_channel_key(PostgresStorage._sanitize_custom_url(url)) if url else None
                    except Exception:
                        custom_url_norm = None
                    description = it.get("description")
                    country = it.get("country") if has_country else None
                    videos_count = _to_int(it.get("videosCount")) if col_videos_count else None
                    subscribers_text = it.get("subscribersText") if has_subs_text else None
                    subscribers_est = _to_int(it.get("subscribersCount")) if has_subs_est else None
                    joined_ts = _to_date_or_dt(it.get("joinedDateISO")) if col_joined_date else None
                    total_views = _to_int(it.get("views")) if col_total_views else None

                    set_fragments: list[str] = []
                    params: list[Any] = []

                    if has_name:
                        set_fragments.append("name = COALESCE(%s, channels.name)")
                        params.append(name)
                    if has_custom_url:
                        set_fragments.append("custom_url = COALESCE(%s, channels.custom_url)")
                        params.append(url)
                    if has_description:
                        set_fragments.append("description = COALESCE(%s, channels.description)")
                        params.append(description)
                    if has_subs_text:
                        set_fragments.append("subscribers_text = COALESCE(%s, channels.subscribers_text)")
                        params.append(subscribers_text)
                    if has_subs_est:
                        set_fragments.append("subscribers_est = COALESCE(%s, channels.subscribers_est)")
                        params.append(subscribers_est)
                    if has_country:
                        set_fragments.append("country = COALESCE(%s, channels.country)")
                        params.append(country)
                    if col_total_views:
                        set_fragments.append(f"{col_total_views} = COALESCE(%s, {col_total_views})")
                        params.append(total_views)
                    if col_videos_count:
                        set_fragments.append(f"{col_videos_count} = COALESCE(%s, {col_videos_count})")
                        params.append(videos_count)
                    if col_joined_date:
                        # Let Postgres coerce date/timestamptz
                        set_fragments.append(f"{col_joined_date} = COALESCE(%s, {col_joined_date})")
                        params.append(joined_ts)

                    if not set_fragments:
                        continue

                    set_fragments.append("updated_at = NOW()")
                    # Build robust WHERE to match by canonical UC id, legacy @handle id, custom_url, or handle column
                    where_clauses: list[str] = ["yt_channel_id = %s"]
                    where_params: list[Any] = [ch_id]
                    if handle_norm:
                        where_clauses.append("LOWER(yt_channel_id) = LOWER(%s)")
                        where_params.append(handle_norm)
                        where_clauses.append("LOWER(COALESCE(handle, '')) = LOWER(%s)")
                        where_params.append(handle_norm)
                    if custom_url_norm:
                        where_clauses.append("LOWER(COALESCE(custom_url, '')) = %s")
                        where_params.append(custom_url_norm)
                    sql = f"UPDATE channels SET {', '.join(set_fragments)} WHERE " + " OR ".join(f"({cl})" for cl in where_clauses)
                    try:
                        cur.execute(sql, params + where_params)
                        if cur.rowcount and cur.rowcount > 0:
                            updated += int(cur.rowcount)
                    except Exception:
                        # Do not abort batch for one failure
                        continue

        self._run(_operation)
        return updated

    def reconnect_if_needed(self) -> None:
        """Check if the DB connection is still alive; reconnect if it died (e.g. PgBouncer idle timeout)."""
        if self._conn is None:
            return
        try:
            self._conn.execute("SELECT 1")
            if self._conn.info.transaction_status != 0:  # IDLE = 0
                logger.debug("PostgresStorage: clearing stale transaction state")
                self._conn.rollback()
        except Exception as exc:
            logger.warning("PostgresStorage: DB connection lost (%s), reconnecting...", exc)
            old = self._conn
            self._conn = None

            if self._pool is not None:
                try:
                    self._pool.putconn(old, close=True)
                except Exception:
                    pass
                try:
                    self._conn = self._pool.getconn()
                    self._conn.row_factory = tuple_row
                    self._conn.autocommit = False
                    logger.info("PostgresStorage: reconnected via pool successfully")
                    return
                except Exception as pool_err:
                    logger.warning("PostgresStorage: pool reconnect failed (%s), falling back to raw connect", pool_err)
                    self._pool = None

            try:
                self._conn = psycopg.connect(self._dsn)
                self._conn.autocommit = False
                logger.info("PostgresStorage: reconnected via raw connect successfully")
            except Exception as e:
                logger.error("PostgresStorage: failed to reconnect to DB: %s", e)
                raise RuntimeError(f"Failed to reconnect to DB: {e}")

    def _ensure_conn(self) -> Any:
        if psycopg is None:
            raise RuntimeError("psycopg is required for Postgres interactions.")
        if self._conn is None:
            raise RuntimeError("Storage connection has been closed.")
        try:
            if self._conn.closed or self._conn.info.transaction_status == 4:  # BAD = 4
                logger.warning("PostgresStorage: detected dead connection (closed=%s, status=%s), auto-healing",
                               self._conn.closed, self._conn.info.transaction_status)
                self.reconnect_if_needed()
        except Exception:
            self.reconnect_if_needed()
        return self._conn

    def _run(self, operation: Callable[[Any], None]) -> None:
        self.reconnect_if_needed()
        conn = self._ensure_conn()
        try:
            operation(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _parse_subscriber_count(text: Optional[str]) -> Optional[int]:
        if not text:
            return None
        normalized = text.lower().strip()
        normalized = normalized.replace("subscribers", "").replace("subscriber", "").strip()
        if not normalized or normalized in {"no", "none"}:
            return None
        match = re.search(r"([\d,.]+)\s*([kmb])?", normalized)
        if not match:
            stripped = re.sub(r"[^\d]", "", normalized)
            return int(stripped) if stripped else None
        number_part = match.group(1).replace(",", "")
        try:
            value = float(number_part)
        except ValueError:
            return None
        suffix = match.group(2) or ""
        multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(suffix.lower(), 1)
        return int(value * multiplier)

    @staticmethod
    def _parse_duration_seconds(value: Optional[str]) -> Optional[int]:
        if not value:
            return None
        token = value.strip()
        if not token:
            return None
        # Reject "Unknown" and similar placeholders
        if token.lower() in {"unknown", "(unknown)", "none", "null", "n/a", ""}:
            return None
        # Format 1: "H:MM:SS" or "M:SS" (colon-separated)
        if ":" in token:
            segments = [segment.strip() for segment in token.split(":") if segment.strip()]
            if segments:
                try:
                    parts = [int(segment) for segment in segments]
                    seconds = 0
                    multiplier = 1
                    for segment in reversed(parts):
                        seconds += segment * multiplier
                        multiplier *= 60
                    return seconds
                except ValueError:
                    pass
        # Format 2: "N hours, M minutes, S seconds" / "M minutes, S seconds" / "S seconds" (YouTube aria-label)
        # Require at least two time units OR "minutes, seconds" combo to avoid false positives
        # like "12 Hour Livestream" in titles (which isn't a duration).
        import re as _re_dur
        # Must have both minutes AND seconds OR hours AND minutes (reliable YouTube format)
        _strict = _re_dur.search(
            r"(?:(\d+)\s*hours?[,\s]+)?(\d+)\s*minutes?[,\s]+(\d+)\s*seconds?\b",
            token,
            flags=_re_dur.IGNORECASE,
        )
        if _strict:
            _h = int(_strict.group(1) or 0)
            _mn = int(_strict.group(2) or 0)
            _s = int(_strict.group(3) or 0)
            _total = _h * 3600 + _mn * 60 + _s
            if _total > 0:
                return _total
        # Hours + minutes without seconds (rare but valid): "2 hours, 15 minutes"
        _hm = _re_dur.search(
            r"(\d+)\s*hours?[,\s]+(\d+)\s*minutes?\b(?!\s*[,\s]*\d+\s*seconds?)",
            token,
            flags=_re_dur.IGNORECASE,
        )
        if _hm:
            _h = int(_hm.group(1))
            _mn = int(_hm.group(2))
            _total = _h * 3600 + _mn * 60
            if _total > 0:
                return _total
        # Single unit: match only if at string END or pure standalone
        # (YouTube aria-label/title always appends duration at the very end,
        # e.g. "...video title 13 minutes" — but reject "12 Hour Stream..." mid-text)
        _single_end = _re_dur.search(
            r"(?:^|\s)(\d+)\s*(hours?|minutes?|seconds?)\s*$",
            token,
            flags=_re_dur.IGNORECASE,
        )
        if _single_end:
            _n = int(_single_end.group(1))
            _unit = _single_end.group(2).lower()
            if _unit.startswith("hour"):
                return _n * 3600
            if _unit.startswith("minute"):
                return _n * 60
            if _unit.startswith("second"):
                return _n
        return None

    @staticmethod
    def _parse_view_count(value: Optional[str]) -> Optional[int]:
        """
        Parse human-readable view counts into integers.
        Supports:
          - 1.2k / 3.4m / 5b
          - Indian numbering: '20 lakh', '3.5 crore', '1 cr'
          - Plain numbers with punctuation or stray tokens (e.g., '20 lakh views')
        """
        if not value:
            return None
        try:
            s = str(value).strip().lower()
        except Exception:
            return None
        if not s:
            return None
        # Remove common noise tokens and NBSP
        for marker in ("views", "view", "watching", "current", "currently"):
            s = s.replace(marker, "")
        s = s.replace("\xa0", " ").strip()
        if not s or s in {"no", "none"}:
            return None

        # Indian numbering: lakh = 100,000; crore|cr = 10,000,000
        try:
            m = re.search(r"([\d.,]+)\s*lakh\b", s)
            if m:
                num = float(m.group(1).replace(",", ""))
                return int(num * 100_000)
            m = re.search(r"([\d.,]+)\s*(crore|cr)\b", s)
            if m:
                num = float(m.group(1).replace(",", ""))
                return int(num * 10_000_000)
        except Exception:
            pass

        # Standard K/M/B suffixes
        m = re.search(r"([\d.,]+)\s*([kmb])\b", s)
        if m:
            try:
                number = float(m.group(1).replace(",", ""))
                suffix = (m.group(2) or "").lower()
                multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(suffix, 1)
                return int(number * multiplier)
            except Exception:
                return None

        # Plain digits fallback (drop all non-digits)
        digits = re.sub(r"[^\d]", "", s)
        return int(digits) if digits else None

    @staticmethod
    def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
        """
        Parse ISO8601 timestamps like '2014-11-12T09:00:38-08:00' or '2014-11-12T17:00:38Z' to UTC datetime.
        """
        if not value or not isinstance(value, str):
            return None
        s = value.strip()
        if not s:
            return None
        try:
            # Normalize 'Z' to +00:00 for fromisoformat
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    @staticmethod
    def _parse_absolute_date_text(text: Optional[str]) -> Optional[datetime]:
        """
        Try common absolute date formats like 'Jan 2, 2024' or 'February 21, 2023' (no time -> 00:00Z).
        """
        if not text:
            return None
        src = text.strip()
        if not src:
            return None
        from datetime import datetime as _dt
        # Try abbreviated and full month names
        for fmt in ("%b %d, %Y", "%B %d, %Y"):
            try:
                return _dt.strptime(src, fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue
        # Could not parse
        return None

    @staticmethod
    def _parse_relative_time(text: Optional[str]) -> Optional[datetime]:
        """
        Parse strings like '3 hours ago', '1 day ago', '2 weeks ago', or prefixes like 'Streamed 2 years ago',
        'Premiered Jan 1, 2024', 'Scheduled for Feb 3, 2025', 'Today', 'Yesterday'.
        Returns an approximate UTC datetime.
        """
        if not text:
            return None
        s = text.strip().lower()
        if not s:
            return None

        # Strip common prefixes
        for p in ("streamed", "premiered", "scheduled", "uploaded"):
            if s.startswith(p):
                s = s[len(p):].strip()

        now = datetime.now(timezone.utc)

        # Today/Yesterday tokens
        if s == "today":
            return now
        if s == "yesterday":
            return now - timedelta(days=1)

        # Absolute Month day, year forms
        abs_try = PostgresStorage._parse_absolute_date_text(s.title())
        if abs_try:
            return abs_try

        # Relative '<n> <unit> ago'
        m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", s)
        if not m:
            return None
        qty = int(m.group(1))
        unit = m.group(2)
        if unit == "second":
            delta = timedelta(seconds=qty)
        elif unit == "minute":
            delta = timedelta(minutes=qty)
        elif unit == "hour":
            delta = timedelta(hours=qty)
        elif unit == "day":
            delta = timedelta(days=qty)
        elif unit == "week":
            delta = timedelta(weeks=qty)
        elif unit == "month":
            # Approximate months as 30 days
            delta = timedelta(days=30 * qty)
        else:  # year
            # Approximate years as 365 days
            delta = timedelta(days=365 * qty)
        return now - delta

    @staticmethod
    def _extract_published_at_from_payload(raw: Dict[str, Any]) -> Optional[datetime]:
        """
        Derive a best-effort published_at datetime from scraped payload.
        Priority:
          1) metadata.uploadDate | metadata.datePublished | metadata.publishDate (ISO)
          2) 'uploaded' relative/absolute text (subscriptions)
          3) 'publishedTimeText' relative/absolute text (home feed)
        """
        if not isinstance(raw, dict):
            return None

        # 1) Schema.org JSON-LD metadata inside the card (if present)
        md = raw.get("metadata")
        if isinstance(md, dict):
            for key in ("uploadDate", "datePublished", "publishDate", "upload_date", "publish_date"):
                val = md.get(key)
                if isinstance(val, str) and val.strip():
                    iso = PostgresStorage._parse_iso_dt(val)
                    if iso:
                        return iso

        # 2) Relative/absolute strings from subscription feed scraping
        up = raw.get("uploaded")
        if isinstance(up, str) and up.strip():
            dt = PostgresStorage._parse_relative_time(up)
            if dt:
                return dt
            dt2 = PostgresStorage._parse_absolute_date_text(up.title())
            if dt2:
                return dt2

        # 3) Home feed publishedTimeText
        ptt = raw.get("publishedTimeText") or raw.get("published_time_text")
        if isinstance(ptt, str) and ptt.strip():
            dt = PostgresStorage._parse_relative_time(ptt)
            if dt:
                return dt
            dt2 = PostgresStorage._parse_absolute_date_text(ptt.title())
            if dt2:
                return dt2

        return None
    @staticmethod
    def _normalize_channel_key(value: str) -> str:
        return value.strip().rstrip("/").lower()

    @staticmethod
    def _sanitize_custom_url(value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        token = str(value).strip()
        if not token:
            return None
        if token.startswith("@"):
            token = f"https://www.youtube.com/{token}"
        elif token.startswith("channel/") or token.startswith("c/"):
            token = f"https://www.youtube.com/{token}"
        elif token.startswith("/"):
            token = f"https://www.youtube.com{token}"
        token = token.split("?", 1)[0]
        token = token.split("#", 1)[0]
        token = token.rstrip("/")
        return token or None

    @staticmethod
    def _normalize_name(value: str) -> str:
        condensed = re.sub(r"\s+", " ", value).strip()
        return condensed.lower()


# ---------------------------------------------------------------------------
# T1-6: Deep-link URL helper
# ---------------------------------------------------------------------------

def _parse_srt_time_to_seconds(time_str: str) -> int:
    """
    Convert an SRT-format timestamp or plain seconds string to integer seconds.

    Handles:
      - SRT: "HH:MM:SS,mmm" or "HH:MM:SS.mmm"
      - M:SS.mmm or M:SS
      - Plain float/int seconds: "83.4" or "83"
    Returns 0 on any parse error.
    """
    if not time_str:
        return 0
    s = str(time_str).strip().replace(",", ".")
    parts = s.split(":")
    try:
        if len(parts) == 3:
            return int(int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]))
        if len(parts) == 2:
            return int(int(parts[0]) * 60 + float(parts[1]))
        return int(float(parts[0]))
    except (ValueError, IndexError):
        return 0


def segment_deep_link_url(yt_video_id: str, start_time: str) -> str:
    """
    Generate a YouTube deep-link URL pointing to a specific moment in a video (T1-6 / Audit §12).

    Args:
        yt_video_id: 11-character YouTube video ID (e.g. "dQw4w9WgXcQ")
        start_time:  Segment start timestamp — SRT format ("HH:MM:SS,mmm"),
                     colon-separated ("M:SS"), or plain seconds ("83").

    Returns:
        "https://www.youtube.com/watch?v={yt_video_id}&t={seconds}s"
        Falls back to the plain video URL if start_time cannot be parsed.
    """
    base = f"https://www.youtube.com/watch?v={yt_video_id}"
    seconds = _parse_srt_time_to_seconds(start_time)
    if seconds > 0:
        return f"{base}&t={seconds}s"
    return base
