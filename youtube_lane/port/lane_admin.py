"""The YouTube lane's admin reads: OURS, READ ONLY, served only by serve_read_only.py.

Admin -> YouTube lane (web/src/ytlane/) shows a dashboard, videos, channels,
articles and the shared browser, modelled on the team's admin app
(docs/client/05_admin_app_analysis.md: Dashboard, Video list, Channel list,
Articles, Scheduler). The team's own admin routes for videos and channels are
not ported, and theirs need an admin token; these are plain GETs instead, so a
page served on this machine can read them without one.

Why that is safe enough, and the conditions that keep it so:
  * serve_read_only.py binds 127.0.0.1 only, and is the only thing that mounts
    this router (plain uvicorn on src.internal_api does not).
  * Every query runs in a READ ONLY transaction
    (`default_transaction_read_only=on`): Postgres refuses any write.
  * No route here calls the network, a collector, a job or a model. Status and
    approvals still change only through the team's routes and
    port/article_review.py, with a token.
"""
from __future__ import annotations

import ctypes
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Query
from psycopg.rows import dict_row

router = APIRouter(prefix="/api/v1/lane-admin", tags=["lane-admin (ours, read only)"])

#: Article status words as the lane stores them, and what the page calls them.
#: pending = written, waiting for a person; completed = approved; failed = rejected.
ARTICLE_STATES = {"pending": "waiting", "completed": "approved", "failed": "rejected"}


def _dsn() -> str:
    dsn = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip()
    if not dsn:
        raise HTTPException(503, "DATABASE_URL is not set for the lane")
    return dsn


def _rows(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with psycopg.connect(
        _dsn(), options="-c default_transaction_read_only=on", row_factory=dict_row
    ) as conn, conn.cursor() as cur:
        cur.execute(sql, params or None)  # None: a literal % (ILIKE) is not a placeholder
        return [dict(r) for r in cur.fetchall()]


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _clean(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: _iso(v) for k, v in r.items()} for r in rows]


# ── dashboard ─────────────────────────────────────────────────────────────


@router.get("/overview")
def overview() -> dict[str, Any]:
    by_source = _clean(_rows(
        "SELECT coalesce(feed_type, '(none)') AS source, status, count(*)::int AS n "
        "FROM videos GROUP BY 1, 2 ORDER BY 1, 2"
    ))
    totals = _rows(
        "SELECT count(*)::int AS videos, "
        "count(*) FILTER (WHERE status = 'SELECTED')::int AS selected, "
        "count(*) FILTER (WHERE status = 'SKIPPED')::int AS skipped, "
        "count(*) FILTER (WHERE status NOT IN ('SELECTED', 'SKIPPED'))::int AS not_scored, "
        "count(*) FILTER (WHERE status = 'SELECTED' AND duration_sec BETWEEN 600 AND 12600)::int "
        "  AS selected_in_window, "
        "coalesce(sum(duration_sec) FILTER (WHERE status = 'SELECTED' "
        "  AND duration_sec BETWEEN 600 AND 12600), 0)::int AS selected_in_window_sec "
        "FROM videos"
    )[0]
    totals["captions"] = _rows(
        "SELECT count(*)::int AS n FROM video_texts WHERE coalesce(subtitle, '') <> ''"
    )[0]["n"]
    articles = {r["status"]: r["n"] for r in _rows(
        "SELECT status, count(*)::int AS n FROM video_articles GROUP BY 1"
    )}
    runs = _clean(_rows(
        "SELECT 'ingestion' AS kind, source::text AS name, started_at, ended_at, status::text, "
        "error_summary, chip_label FROM ingestion_runs "
        "UNION ALL SELECT 'job', cron_name::text, started_at, ended_at, status::text, "
        "error_summary, NULL "
        "FROM cron_runs ORDER BY started_at DESC NULLS LAST LIMIT 12"
    ))
    llm = _rows(
        "SELECT count(*)::int AS calls, coalesce(sum(cost_usd), 0)::float AS cost_usd, "
        "count(*) FILTER (WHERE model ILIKE '%by-hand%' OR model ILIKE '%claude-code%')::int "
        "  AS by_hand, max(created_at) AS last_at FROM llm_usage_log"
    )[0]
    rapid = _rows(
        "SELECT count(*)::int AS calls_7d, max(ts) AS last_at FROM rapidapi_call_log "
        "WHERE ts >= now() - interval '7 days'"
    )[0]
    return {
        "read_at": datetime.now().astimezone().isoformat(),
        "totals": totals,
        "by_source": by_source,
        "articles": {ARTICLE_STATES.get(k, k): v for k, v in articles.items()},
        "runs": runs,
        "llm": {k: _iso(v) for k, v in llm.items()},
        "rapidapi": {k: _iso(v) for k, v in rapid.items()},
    }


# ── videos ────────────────────────────────────────────────────────────────


@router.get("/videos")
def videos(
    status: str | None = None,
    source: str | None = None,
    q: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    where, params = ["true"], []
    if status:
        where.append("v.status = %s")
        params.append(status)
    if source:
        where.append("v.feed_type = %s")
        params.append(source)
    if q:
        where.append("(v.title ILIKE %s OR c.name ILIKE %s)")
        params += [f"%{q}%", f"%{q}%"]
    w = " AND ".join(where)
    total = _rows(
        f"SELECT count(*)::int AS n FROM videos v LEFT JOIN channels c "
        f"ON c.yt_channel_id = v.yt_channel_id WHERE {w}", params
    )[0]["n"]
    items = _clean(_rows(
        "SELECT v.yt_video_id, v.title, v.feed_type AS source, v.status, v.duration_sec, "
        "v.published_at, v.view_count, v.importance_score, v.reason, v.skip_reason, "
        "c.name AS channel, c.handle AS channel_handle, v.yt_channel_id, "
        "(SELECT coalesce(t.subtitle, '') <> '' FROM video_texts t "
        "  WHERE t.yt_video_id = v.yt_video_id LIMIT 1) AS has_captions, "
        "(SELECT a.article_id FROM video_articles a WHERE a.yt_video_id = v.yt_video_id "
        "  ORDER BY a.article_id DESC LIMIT 1) AS article_id, "
        "(SELECT a.status FROM video_articles a WHERE a.yt_video_id = v.yt_video_id "
        "  ORDER BY a.article_id DESC LIMIT 1) AS article_status "
        f"FROM videos v LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id WHERE {w} "
        "ORDER BY v.published_at DESC NULLS LAST, v.id DESC LIMIT %s OFFSET %s",
        params + [limit, offset],
    ))
    for it in items:
        it["article_status"] = ARTICLE_STATES.get(it["article_status"], it["article_status"])
    return {"total": total, "items": items}


# ── channels ──────────────────────────────────────────────────────────────


@router.get("/channels")
def channels(
    q: str | None = None,
    subscribed: bool | None = None,
    with_selected: bool = False,
    limit: int = Query(50, ge=1, le=300),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    where, params = ["true"], []
    if q:
        where.append("(c.name ILIKE %s OR c.handle ILIKE %s)")
        params += [f"%{q}%", f"%{q}%"]
    if subscribed is not None:
        where.append("coalesce(c.is_subscribed, false) = %s")
        params.append(subscribed)
    having = "HAVING count(v.*) FILTER (WHERE v.status = 'SELECTED') > 0" if with_selected else ""
    base = (
        "SELECT c.yt_channel_id, c.name, c.handle, c.trust_tag, c.score, c.subscribers_est, "
        "coalesce(c.is_subscribed, false) AS is_subscribed, "
        "count(v.*)::int AS videos, "
        "count(v.*) FILTER (WHERE v.status = 'SELECTED')::int AS selected, "
        "count(a.*) FILTER (WHERE a.status = 'completed')::int AS approved_articles "
        "FROM channels c LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id "
        "LEFT JOIN video_articles a ON a.yt_video_id = v.yt_video_id "
        f"WHERE {' AND '.join(where)} GROUP BY c.id {having}"
    )
    total = _rows(f"SELECT count(*)::int AS n FROM ({base}) s", params)[0]["n"]
    items = _clean(_rows(
        f"{base} ORDER BY approved_articles DESC, selected DESC, videos DESC, c.name "
        "LIMIT %s OFFSET %s", params + [limit, offset],
    ))
    for it in items:
        it["url"] = f"https://www.youtube.com/channel/{it['yt_channel_id']}"
    trust = {r["trust_tag"]: r["n"] for r in _rows(
        "SELECT coalesce(trust_tag, '(none)') AS trust_tag, count(*)::int AS n "
        "FROM channels GROUP BY 1"
    )}
    return {"total": total, "items": items, "trust_tags": trust}


# ── articles, every status ───────────────────────────────────────────────


@router.get("/articles")
def articles(status: str | None = None) -> dict[str, Any]:
    inverse = {v: k for k, v in ARTICLE_STATES.items()}
    where, params = "true", []
    if status:
        where, params = "a.status = %s", [inverse.get(status, status)]
    items = _clean(_rows(
        "SELECT a.article_id, a.title, a.status, a.source, a.created_at, a.updated_at, "
        "a.yt_video_id, v.title AS video_title, v.duration_sec, c.name AS channel, "
        "length(coalesce(t.subtitle, ''))::int AS caption_chars "
        "FROM video_articles a LEFT JOIN videos v ON v.yt_video_id = a.yt_video_id "
        "LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id "
        "LEFT JOIN video_texts t ON t.yt_video_id = a.yt_video_id "
        f"WHERE {where} ORDER BY a.article_id", params,
    ))
    for it in items:
        it["status"] = ARTICLE_STATES.get(it["status"], it["status"])
    return {"items": items}


# ── the shared browser: YouTube + the browser feeds ──────────────────────


def _pid_alive(pid: Any) -> bool | None:
    """Windows-safe liveness (os.kill(pid, 0) TERMINATES a process on Windows)."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def _last_record(root: Path, platform: str, session_id: str | None) -> dict[str, Any] | None:
    if not session_id:
        return None
    stamp = session_id.rsplit("-", 1)[-1]
    try:
        day = datetime.strptime(stamp[:8], "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return None
    p = root / "sessions" / day / f"{session_id}.json"
    if not p.exists():
        return None
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    posts = rec.get("posts")
    return {"posts": len(posts) if isinstance(posts, list) else None,
            "feed": rec.get("feed"), "stop_reason": rec.get("stop_reason")}


def browser_status(root: Path, youtube_profile: str | None) -> dict[str, Any]:
    """Every platform under the shared browser, read from the feeds' files."""
    now = datetime.now().astimezone()
    week = now - timedelta(days=7)
    platforms = []
    state_dir = root / "state"
    names = sorted(p.stem for p in state_dir.glob("*.json")) if state_dir.exists() else []
    if "youtube" not in names:
        names.append("youtube")
    for name in names:
        p = state_dir / f"{name}.json"
        st = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {
            "sessions": [], "paused": None, "stops": [], "resumes": [], "switched_off": None}
        if not isinstance(st, dict) or "sessions" not in st:
            continue  # another file in state/ (lane-inputs.json): not a platform
        sessions = st.get("sessions") or []
        last = max(sessions, key=lambda s: s.get("started_at", ""), default=None)
        recent = [s for s in sessions
                  if s.get("started_at") and datetime.fromisoformat(s["started_at"]) >= week]
        if name == "youtube":
            profile = youtube_profile
        else:
            profile = str(root / "profiles" / name)
        platforms.append({
            "platform": name,
            "state": ("switched_off" if st.get("switched_off")
                      else "paused" if st.get("paused") else "ready"),
            "paused": st.get("paused"),
            "switched_off": st.get("switched_off"),
            "last_session": last,
            "last_record": _last_record(root, name, (last or {}).get("id")),
            "sessions_7d": len(recent),
            "outcomes_7d": {o: sum(1 for s in recent if s.get("outcome") == o)
                            for o in sorted({s.get("outcome") for s in recent})},
            "stops_total": len(st.get("stops") or []),
            "last_resume": (st.get("resumes") or [None])[-1],
            "profile_exists": bool(profile) and Path(profile).is_dir(),
            "never_run": not sessions,
        })
    lock = None
    lp = root / "browser.lock"
    if lp.exists():
        try:
            lock = json.loads(lp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock = {"holder": "unreadable lock file"}
        lock["pid_alive"] = _pid_alive(lock.get("pid"))
    return {"read_at": now.isoformat(), "root": str(root), "lock": lock, "platforms": platforms}


@router.get("/browser")
def browser() -> dict[str, Any]:
    raw = os.getenv("BROWSER_FEEDS_DIR", "").strip()
    if not raw:
        raise HTTPException(503, "BROWSER_FEEDS_DIR is not set for the lane (.env)")
    return browser_status(Path(raw), os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR"))
