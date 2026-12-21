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
import re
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
    with (
        psycopg.connect(
            _dsn(), options="-c default_transaction_read_only=on", row_factory=dict_row
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(sql, params or None)  # None: a literal % (ILIKE) is not a placeholder
        return [dict(r) for r in cur.fetchall()]


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _clean(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: _iso(v) for k, v in r.items()} for r in rows]


# ── dashboard ─────────────────────────────────────────────────────────────


@router.get("/overview")
def overview() -> dict[str, Any]:
    by_source = _clean(
        _rows(
            "SELECT coalesce(feed_type, '(none)') AS source, status, count(*)::int AS n "
            "FROM videos GROUP BY 1, 2 ORDER BY 1, 2"
        )
    )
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
    articles = {
        r["status"]: r["n"]
        for r in _rows("SELECT status, count(*)::int AS n FROM video_articles GROUP BY 1")
    }
    runs = _clean(
        _rows(
            "SELECT 'ingestion' AS kind, source::text AS name, started_at, ended_at, status::text, "
            "error_summary, chip_label FROM ingestion_runs "
            "UNION ALL SELECT 'job', cron_name::text, started_at, ended_at, status::text, "
            "error_summary, NULL "
            "FROM cron_runs ORDER BY started_at DESC NULLS LAST LIMIT 12"
        )
    )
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
        "waiting": waiting(),
        "by_day": by_day(),
        "llm_by_step": llm_by_step(),
        "runs_failed_7d": _rows(
            "SELECT count(*)::int AS n FROM ("
            "SELECT started_at, ended_at, status::text AS status FROM ingestion_runs "
            "UNION ALL SELECT started_at, ended_at, status::text FROM cron_runs) r "
            "WHERE r.started_at >= now() - interval '7 days' AND (r.status = 'FAILED' "
            "OR (r.ended_at IS NULL AND r.started_at < now() - interval '1 hour'))"
        )[0]["n"],
    }


# What is waiting, stage by stage (2026-12-17, after the team's dashboard: queue
# depth per stage and the oldest item in it, team docs/dashboard_api_spec.md
# 3.3, and their per-day "pending with no article", admin_observability_api.md).
# Each row is counted from the table that holds it. "oldest" is when the oldest
# waiting video was COLLECTED (videos.created_at), the one date every row has;
# "last" is when the stage last did its work, only where a column records that
# act, else None - never updated_at, which other writes move (view counts).

_IN_WINDOW = "v.duration_sec BETWEEN 600 AND 12600"
_HAS_CAPTIONS = (
    "EXISTS (SELECT 1 FROM video_texts t WHERE t.yt_video_id = v.yt_video_id "
    "AND coalesce(t.subtitle, '') <> '')"
)
_HAS_ARTICLE = "EXISTS (SELECT 1 FROM video_articles a WHERE a.yt_video_id = v.yt_video_id)"


def waiting() -> list[dict[str, Any]]:
    """One row per hand-off: how many wait at it, the oldest, and the last act."""
    sel = _rows(
        "SELECT count(*)::int AS n, "
        "count(*) FILTER (WHERE feed_type = 'HISTORY_COLLECTION')::int AS history, "
        "min(created_at) AS oldest FROM videos "
        "WHERE status NOT IN ('SELECTED', 'SKIPPED')"
    )[0]
    cap = _rows(
        "SELECT count(*)::int AS n, "
        "count(*) FILTER (WHERE coalesce(v.srt_attempt_count, 0) > 0)::int AS tried, "
        "min(v.created_at) AS oldest FROM videos v "
        f"WHERE v.status = 'SELECTED' AND {_IN_WINDOW} AND NOT {_HAS_CAPTIONS}"
    )[0]
    # selected but shorter than 10 min or longer than 3.5 h (or of unknown
    # length): the caption job never takes them, so they wait at no stage
    outside = _rows(
        "SELECT count(*)::int AS n FROM videos v "
        f"WHERE v.status = 'SELECTED' AND NOT coalesce({_IN_WINDOW}, false) "
        f"AND NOT {_HAS_ARTICLE}"
    )[0]["n"]
    cap_last = _rows("SELECT max(last_srt_attempt_at) AS last FROM videos")[0]["last"]
    art = _rows(
        "SELECT count(*)::int AS n, min(v.created_at) AS oldest FROM videos v "
        f"WHERE v.status = 'SELECTED' AND {_HAS_CAPTIONS} AND NOT {_HAS_ARTICLE}"
    )[0]
    art_last = _rows("SELECT max(created_at) AS last FROM video_articles")[0]["last"]
    person = _rows(
        "SELECT count(*)::int AS n, min(created_at) AS oldest FROM video_articles "
        "WHERE status = 'pending'"
    )[0]
    return _clean([
        {"stage": "selection", "n": sel["n"], "oldest": sel["oldest"], "last": None,
         "of_which_history": sel["history"]},
        {"stage": "captions", "n": cap["n"], "oldest": cap["oldest"], "last": cap_last,
         "tried": cap["tried"], "outside_window": outside},
        {"stage": "article", "n": art["n"], "oldest": art["oldest"], "last": art_last},
        {"stage": "person", "n": person["n"], "oldest": person["oldest"], "last": None},
    ])


def by_day(days: int = 14) -> list[dict[str, Any]]:
    """The team's observability row per day, for the videos COLLECTED that day
    (the lane database's own time zone): what became of them since."""
    return _clean(
        _rows(
            "SELECT v.created_at::date AS day, count(*)::int AS collected, "
            "count(*) FILTER (WHERE v.status = 'SELECTED')::int AS selected, "
            "count(*) FILTER (WHERE v.status = 'SKIPPED')::int AS skipped, "
            "count(*) FILTER (WHERE v.status NOT IN ('SELECTED', 'SKIPPED'))::int "
            "  AS not_scored, "
            f"count(*) FILTER (WHERE {_HAS_ARTICLE})::int AS with_article, "
            "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM video_articles a "
            "  WHERE a.yt_video_id = v.yt_video_id AND a.status = 'completed'))::int "
            "  AS approved, "
            f"count(*) FILTER (WHERE v.status = 'SELECTED' AND NOT {_HAS_ARTICLE})::int "
            "  AS selected_no_article "
            "FROM videos v WHERE v.created_at >= current_date - %s "
            "GROUP BY 1 ORDER BY 1 DESC",
            (days - 1,),
        )
    )


def llm_by_step(days: int = 7) -> list[dict[str, Any]]:
    """llm_usage_log over the last `days` days, one row per module and step.
    `cost_usd` is the column as the team's code wrote it (it can be their token
    estimate); `unpriced` counts rows with no cost, which are not $0 (rule 6).
    What the board paid is spend_ledger's, stage yt_lane."""
    return _clean(
        _rows(
            "SELECT coalesce(module, '(none)') AS module, step_label AS step, "
            "count(*)::int AS calls, "
            "count(*) FILTER (WHERE model ILIKE '%%by-hand%%' "
            "  OR model ILIKE '%%claude-code%%')::int AS by_hand, "
            "count(*) FILTER (WHERE error IS NOT NULL OR http_status >= 400)::int AS errors, "
            "sum(total_tokens)::bigint AS tokens, sum(cost_usd)::float AS cost_usd, "
            "count(*) FILTER (WHERE cost_usd IS NULL)::int AS unpriced, "
            "max(created_at) AS last_at FROM llm_usage_log "
            "WHERE created_at >= now() - make_interval(days => %s) "
            "GROUP BY 1, 2 ORDER BY calls DESC, 1, 2",
            (days,),
        )
    )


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
        f"ON c.yt_channel_id = v.yt_channel_id WHERE {w}",
        params,
    )[0]["n"]
    items = _clean(
        _rows(
            "SELECT v.yt_video_id, v.title, v.feed_type AS source, v.status, v.duration_sec, "
            "v.published_at, v.view_count, v.importance_score, v.reason, v.skip_reason, "
            "c.name AS channel, c.handle AS channel_handle, v.yt_channel_id, "
            "(SELECT coalesce(t.subtitle, '') <> '' FROM video_texts t "
            "  WHERE t.yt_video_id = v.yt_video_id LIMIT 1) AS has_captions, "
            "(SELECT a.article_id FROM video_articles a WHERE a.yt_video_id = v.yt_video_id "
            "  ORDER BY a.article_id DESC LIMIT 1) AS article_id, "
            "(SELECT a.status FROM video_articles a WHERE a.yt_video_id = v.yt_video_id "
            "  ORDER BY a.article_id DESC LIMIT 1) AS article_status, "
            # #748 point 2: a SKIPPED video drawn to go on (src/agents/skip_audit.py)
            "EXISTS (SELECT 1 FROM skip_audit_draw d "
            "  WHERE d.yt_video_id = v.yt_video_id AND d.drawn) AS skip_sample "
            f"FROM videos v LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id WHERE {w} "
            "ORDER BY v.published_at DESC NULLS LAST, v.id DESC LIMIT %s OFFSET %s",
            params + [limit, offset],
        )
    )
    for it in items:
        it["article_status"] = ARTICLE_STATES.get(it["article_status"], it["article_status"])
    return {"total": total, "items": items}


# ── channels ──────────────────────────────────────────────────────────────


TRUST_LIST = Path(__file__).resolve().parent.parent / "config" / "trusted_channels.yaml"


def _trust_list() -> dict[str, Any]:
    """config/trusted_channels.yaml as written (a file read; nothing is written)."""
    import yaml

    if not TRUST_LIST.exists():
        raise HTTPException(503, f"{TRUST_LIST.name} is missing")
    return yaml.safe_load(TRUST_LIST.read_text(encoding="utf-8"))


@router.get("/trust-list")
def trust_list() -> dict[str, Any]:
    """The trusted-channel list (proposal or approved).

    Each channel is shown with its tag in the database now.
    """
    doc = _trust_list()
    ids = [c["channel_id"] for c in doc.get("channels", [])]
    live = (
        {
            r["yt_channel_id"]: r
            for r in _rows(
                "SELECT c.yt_channel_id, c.trust_tag, "
                "coalesce(c.is_subscribed, false) AS is_subscribed, "
                "count(v.*) FILTER (WHERE v.status = 'SELECTED')::int AS selected "
                "FROM channels c LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id "
                "WHERE c.yt_channel_id = ANY(%s) GROUP BY c.id",
                (ids,),
            )
        }
        if ids
        else {}
    )
    for c in doc.get("channels", []):
        row = live.get(c["channel_id"]) or {}
        c["db_tag"] = row.get("trust_tag")
        c["is_subscribed"] = row.get("is_subscribed")
        c["selected"] = row.get("selected", 0)
    return doc


@router.get("/channels")
def channels(
    q: str | None = None,
    subscribed: bool | None = None,
    with_selected: bool = False,
    hide_news: bool = True,
    limit: int = Query(50, ge=1, le=300),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    where, params = ["true"], []
    news_ids = [
        c["channel_id"] for c in _trust_list().get("channels", []) if c.get("kind") == "news"
    ]
    if hide_news and news_ids:
        where.append("NOT (c.yt_channel_id = ANY(%s))")
        params.append(news_ids)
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
        # DISTINCT: the join to video_articles repeats a video once per article
        "count(DISTINCT v.yt_video_id)::int AS videos, "
        "count(DISTINCT v.yt_video_id) FILTER (WHERE v.status = 'SELECTED')::int AS selected, "
        "count(DISTINCT v.yt_video_id) FILTER (WHERE v.status = 'SKIPPED')::int AS skipped, "
        "min(v.created_at) AS first_collected, "
        "count(a.*) FILTER (WHERE a.status = 'completed')::int AS approved_articles "
        "FROM channels c LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id "
        "LEFT JOIN video_articles a ON a.yt_video_id = v.yt_video_id "
        f"WHERE {' AND '.join(where)} GROUP BY c.id {having}"
    )
    total = _rows(f"SELECT count(*)::int AS n FROM ({base}) s", params)[0]["n"]
    items = _clean(
        _rows(
            f"{base} ORDER BY approved_articles DESC, selected DESC, videos DESC, c.name "
            "LIMIT %s OFFSET %s",
            params + [limit, offset],
        )
    )
    for it in items:
        it["url"] = f"https://www.youtube.com/channel/{it['yt_channel_id']}"
    trust = {
        r["trust_tag"]: r["n"]
        for r in _rows(
            "SELECT coalesce(trust_tag, '(none)') AS trust_tag, count(*)::int AS n "
            "FROM channels GROUP BY 1"
        )
    }
    return {
        "total": total,
        "items": items,
        "trust_tags": trust,
        "news_hidden": len(news_ids) if hide_news else 0,
    }


# ── articles, every status ───────────────────────────────────────────────


@router.get("/articles")
def articles(status: str | None = None) -> dict[str, Any]:
    inverse = {v: k for k, v in ARTICLE_STATES.items()}
    where, params = "true", []
    if status:
        where, params = "a.status = %s", [inverse.get(status, status)]
    items = _clean(
        _rows(
            "SELECT a.article_id, a.title, a.status, a.source, a.created_at, a.updated_at, "
            "a.yt_video_id, v.title AS video_title, v.duration_sec, c.name AS channel, "
            # the channel's id and trust tag: the board's To do suggests trusting a
            # channel from its approved articles (judge/lane_trust.py)
            "v.yt_channel_id AS channel_id, c.trust_tag AS channel_tag, "
            # the selection's format label, as the article sync copies it to the
            # board (#813 review): shown beside the title where a person approves,
            # since the home page orders by it. NULL when the selection gave none.
            "v.importance_breakdown->>'format' AS video_format, "
            "length(coalesce(t.subtitle, ''))::int AS caption_chars, "
            "EXISTS (SELECT 1 FROM skip_audit_draw d "
            "  WHERE d.yt_video_id = a.yt_video_id AND d.drawn) AS skip_sample "
            "FROM video_articles a LEFT JOIN videos v ON v.yt_video_id = a.yt_video_id "
            "LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id "
            "LEFT JOIN video_texts t ON t.yt_video_id = a.yt_video_id "
            f"WHERE {where} ORDER BY a.article_id",
            params,
        )
    )
    for it in items:
        it["status"] = ARTICLE_STATES.get(it["status"], it["status"])
    return {"items": items}


def article_texts() -> dict[str, dict[str, Any]]:
    """{str(article_id): its summary, key takeaways, tags and body}, for every
    article. Not a route: scripts/sync_lane_admin.py copies it to the board so a
    person can read an article there before approving or rejecting it. A column
    the article has not filled stays None, never ''."""
    rows = _clean(
        _rows(
            "SELECT article_id, summary, key_takeaways, tags, body "
            "FROM video_articles ORDER BY article_id",
            [],
        )
    )
    return {
        str(r["article_id"]): {k: r[k] for k in ("summary", "key_takeaways", "tags", "body")}
        for r in rows
    }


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
    return {
        "posts": len(posts) if isinstance(posts, list) else None,
        "feed": rec.get("feed"),
        "stop_reason": rec.get("stop_reason"),
    }


_RUN_START = re.compile(
    r"=====\s+(\d{1,2})-(\d{2})-(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})\.\d+\s+(\S+)\s+run"
)
_RUN_EXIT = re.compile(r"=====\s+exit\s+(-?\d+)")


def run_attempts(root: Path, platform: str, keep: int = 5) -> list[dict[str, Any]]:
    """The scheduled runs as the feeds' wrapper logged them (logs/<platform>.log).

    The state file records only sessions that started a browser. A run the lock
    refused, or one skipped for quiet hours, is in this log alone: from 12 to
    14 Dec 2026 every feed run refused on a stale lock while the state still
    read "ready" (Task Scheduler showed success, the wrapper ending on echo).
    A run with no `===== exit` line was stopped before it finished.
    """
    p = root / "logs" / f"{platform}.log"
    if not p.exists():
        return []
    runs: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.replace("\x03", "")  # a run stopped by Ctrl-C leaves ^C before the next header
        m = _RUN_START.search(line)
        if m:
            if cur:
                runs.append(cur)
            d, mo, y, h, mi, s, _ = m.groups()
            cur = {
                "at": f"{y}-{mo}-{int(d):02d}T{int(h):02d}:{mi}:{s}",
                "exit": None,
                "refused": None,
                "not_run": [],
                "note": None,
            }
            continue
        if cur is None:
            continue
        e = _RUN_EXIT.search(line)
        if e:
            cur["exit"] = int(e.group(1))
            runs.append(cur)
            cur = None
        elif line.lstrip().startswith("refused:"):
            cur["refused"] = line.split("refused:", 1)[1].strip()[:300]
        elif line.strip().startswith("- ") and cur.get("not_run") is not None:
            cur["not_run"].append(line.strip()[2:][:160])
        elif cur["note"] is None and line.strip() and not line.startswith("Jev spend"):
            cur["note"] = line.strip()[:200]
    if cur:
        runs.append(cur)
    for r in runs:
        r["result"] = (
            "stopped before it finished"
            if r["exit"] is None
            else "refused"
            if r["refused"]
            else "not run"
            if r["not_run"]
            else "ran"
            if r["exit"] == 0
            else f"exit {r['exit']}"
        )
    return runs[-keep:][::-1]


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
        st = (
            json.loads(p.read_text(encoding="utf-8"))
            if p.exists()
            else {"sessions": [], "paused": None, "stops": [], "resumes": [], "switched_off": None}
        )
        if not isinstance(st, dict) or "sessions" not in st:
            continue  # another file in state/ (lane-inputs.json): not a platform
        sessions = st.get("sessions") or []
        last = max(sessions, key=lambda s: s.get("started_at", ""), default=None)
        recent = [
            s
            for s in sessions
            if s.get("started_at") and datetime.fromisoformat(s["started_at"]) >= week
        ]
        profile = youtube_profile if name == "youtube" else str(root / "profiles" / name)
        platforms.append(
            {
                "platform": name,
                "state": (
                    "switched_off"
                    if st.get("switched_off")
                    else "paused"
                    if st.get("paused")
                    else "ready"
                ),
                "paused": st.get("paused"),
                "switched_off": st.get("switched_off"),
                "last_session": last,
                "last_record": _last_record(root, name, (last or {}).get("id")),
                "sessions_7d": len(recent),
                "outcomes_7d": {
                    o: sum(1 for s in recent if s.get("outcome") == o)
                    for o in sorted({s.get("outcome") for s in recent})
                },
                "stops_total": len(st.get("stops") or []),
                "last_resume": (st.get("resumes") or [None])[-1],
                "profile_exists": bool(profile) and Path(profile).is_dir(),
                "never_run": not sessions,
                "attempts": run_attempts(root, name),
            }
        )
    lock = None
    lp = root / "browser.lock"
    if lp.exists():
        try:
            lock = json.loads(lp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            lock = {"holder": "unreadable lock file"}
        lock["pid_alive"] = _pid_alive(lock.get("pid"))
    return {"read_at": now.isoformat(), "root": str(root), "lock": lock, "platforms": platforms}


def _feeds_root() -> Path:
    raw = os.getenv("BROWSER_FEEDS_DIR", "").strip()
    if not raw:
        raise HTTPException(503, "BROWSER_FEEDS_DIR is not set for the lane (.env)")
    return Path(raw)


@router.get("/browser")
def browser() -> dict[str, Any]:
    return browser_status(_feeds_root(), os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR"))


# ── what each browser feed collected (anooj 2026-12-14: "each browser control
#    platform should get space in showcasing the content") ─────────────────

FEED_PLATFORMS = ("x", "reddit", "github", "dailydev", "substack", "medium")


def _feed_sessions(root: Path, platform: str) -> list[dict[str, Any]]:
    """Every session record the feeds kept for one platform, newest first."""
    if platform not in FEED_PLATFORMS:
        raise HTTPException(404, f"unknown platform {platform!r}")
    out = []
    for p in root.glob(f"sessions/*/{platform}-*.json"):
        if p.name.endswith(".sample.json"):
            continue
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out.append({"session_id": p.stem, "unreadable": True, "posts": []})
            continue
        rec.setdefault("session_id", p.stem)
        out.append(rec)
    return sorted(out, key=lambda r: r.get("session_id", ""), reverse=True)


def _verdicts(root: Path, platform: str) -> dict[tuple[str, str], dict[str, Any]]:
    """A person's verdicts (state/<platform>-verdicts.jsonl); the last one per post wins."""
    p = root / "state" / f"{platform}-verdicts.jsonl"
    out: dict[tuple[str, str], dict[str, Any]] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            key = (v.get("session_id"), str(v.get("post_id")))
            if v.get("verdict") == "clear":
                # taken back (verdicts.CLEAR): not judged, as verdicts.load reads it,
                # so the post comes back to To do rather than showing "clear"
                out.pop(key, None)
                continue
            out[key] = {
                "verdict": v.get("verdict"),
                "note": v.get("note"),
            }
    return out


def _status(post: dict[str, Any]) -> str:
    st = (post.get("selection") or {}).get("status")
    return st if st in ("SELECTED", "SKIPPED") else "NOT_JUDGED"


@router.get("/feeds")
def feeds() -> dict[str, Any]:
    """One line per browser feed: sessions kept, posts, and what selection made of them."""
    root = _feeds_root()
    out = []
    for platform in FEED_PLATFORMS:
        recs = _feed_sessions(root, platform)
        posts = [p for r in recs for p in (r.get("posts") or [])]
        with_posts = [r for r in recs if r.get("posts")]
        out.append(
            {
                "platform": platform,
                "sessions": len(recs),
                "sessions_with_posts": len(with_posts),
                "posts": len(posts),
                "selected": sum(_status(p) == "SELECTED" for p in posts),
                "skipped": sum(_status(p) == "SKIPPED" for p in posts),
                "not_judged": sum(_status(p) == "NOT_JUDGED" for p in posts),
                "verdicts": len(_verdicts(root, platform)),
                "last_session": recs[0].get("session_id") if recs else None,
                "last_started": recs[0].get("started_at") if recs else None,
                "last_with_posts": with_posts[0].get("started_at") if with_posts else None,
            }
        )
    return {"root": str(root), "platforms": out}


@router.get("/feed-posts")
def feed_posts(
    platform: str,
    status: str | None = None,
    session: str | None = None,
    q: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    """The posts one browser feed collected, with selection's answer and a person's verdict."""
    root = _feeds_root()
    recs = _feed_sessions(root, platform)
    verdicts = _verdicts(root, platform)
    rows = []
    for r in recs:
        sid = r.get("session_id")
        if session and sid != session:
            continue
        for p in r.get("posts") or []:
            sel = p.get("selection") or {}
            rows.append(
                {
                    "session_id": sid,
                    "started_at": r.get("started_at"),
                    "position": p.get("position"),
                    "post_id": p.get("post_id"),
                    "url": p.get("url"),
                    "author": p.get("author"),
                    "community": p.get("community"),
                    "kind": p.get("kind"),
                    "time_text": p.get("time_text"),
                    "created_at": p.get("created_at"),
                    "text": (p.get("text") or "")[:700],
                    "text_cut": len(p.get("text") or "") > 700,
                    "promoted": bool(p.get("promoted")),
                    "media": p.get("media"),
                    "engagement": {
                        k: v
                        for k, v in (p.get("engagement") or {}).items()
                        if not k.endswith("_shown") and v is not None
                    },
                    "status": _status(p),
                    "reason": sel.get("reason"),
                    "answered_by": sel.get("answered_by"),
                    "importance": sel.get("importance"),
                    "relevance_tier": (p.get("relevance") or {}).get("tier"),
                    "verdict": verdicts.get((sid, str(p.get("post_id")))),
                }
            )
    counts = {
        s: sum(1 for x in rows if x["status"] == s) for s in ("SELECTED", "SKIPPED", "NOT_JUDGED")
    }
    if status:
        rows = [x for x in rows if x["status"] == status]
    if q:
        ql = q.lower()
        rows = [
            x
            for x in rows
            if ql in (x["text"] or "").lower()
            or ql in (x["author"] or "").lower()
            or ql in (x["community"] or "").lower()
        ]
    sessions = [
        {
            "session_id": r.get("session_id"),
            "started_at": r.get("started_at"),
            "posts": len(r.get("posts") or []),
            "outcome": r.get("outcome"),
        }
        for r in recs
    ]
    return {
        "platform": platform,
        "counts": counts,
        "total": len(rows),
        "sessions": sessions,
        "items": rows[offset : offset + limit],
    }
