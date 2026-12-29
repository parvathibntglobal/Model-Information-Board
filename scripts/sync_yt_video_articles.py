"""Copy the YouTube lane's APPROVED caption articles into the board's database,
for Blogs -> Videos (PROPOSED 2026-12-14, anooj; judge/video_articles.py says what
happens to each row).

Run by a person on the machine that runs the lane, after approving articles there:

    .venv/Scripts/python.exe scripts/sync_yt_video_articles.py
    .venv/Scripts/python.exe scripts/sync_yt_video_articles.py --write
    .venv/Scripts/python.exe scripts/sync_yt_video_articles.py \
        --withdraw 123 --reason "creator's request"

Without --write a sync is a dry run: the same reads and writes inside a
transaction that is rolled back, so the counts it prints are what --write would do.

--withdraw is a person taking one article down from the board, whatever the lane
says (a wrong article, a creator's request), with a short --reason, which is
required and stored with it; no later sync brings it back. It writes at once,
through the same write guard as --write; it reads nothing from the lane.

THE BOARD'S DATABASE is VIDEO_ARTICLES_DATABASE_URL, from the environment or the
`.env` beside this repository. Never a command-line argument (#749 review: it
would land in the shell history and the process list), never DATABASE_URL (on the
lane's machine that may be a local database, and a sync there would look like a
published one), and never printed.

THE LANE IS READ, NEVER WRITTEN: its connection is opened read only. Its address
is DATABASE_URL in youtube_lane/.env, also never printed.

ONLY CAPTION ARTICLES (`source = 'srt'`). The lane's feed topic articles
(`topic_articles`) are another table and are not copied: they are written from
browser-feed posts, which CLAUDE.md's fifth exception keeps on one machine.

WHICH VIDEOS ARE PUBLISHED IS ONE SETTING (#749 review, point 3): `publish` in
contract/video_articles.yaml. `rapidapi_only`: a video whose feed type is one of
`rapidapi_feed_types`, and never one the signed-in session was shown
(`home_run_items`, which holds subscriptions too, and `recommendations`), whatever
its feed type says now. `rapidapi_first` (live since 2026-12-29, #868) also takes one the
session was shown, when the lane's channel-history record of it is older.
`all_approved` drops the filter. That file says why, and which one is live.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
#: The sync's last line starts with this, then its counts as JSON (port/run_job.py).
RESULT_PREFIX = "result: "
LANE_ENV = ROOT / "youtube_lane" / ".env"
BOARD_ENV = ROOT / ".env"
BOARD_DSN_KEY = "VIDEO_ARTICLES_DATABASE_URL"
CONTRACT = ROOT / "contract" / "video_articles.yaml"

#: One row per video: the newest approved caption article, as the lane's own
#: readers' list picks it (youtube_lane/src/api/routes/user_articles.py, DISTINCT ON),
#: among videos the sync publishes. The video filter sits in WHERE, before
#: DISTINCT ON picks, so it decides which VIDEOS are offered, never which article.
#: The last OR is rapidapi_first: a missing date makes the comparison NULL, which is
#: not true, so a video with no dated RapidAPI record is refused (rule 6). LEAST
#: skips a NULL, so one of the two tables alone is enough to date the sighting.
LANE_APPROVED = """
SELECT DISTINCT ON (va.yt_video_id)
       va.article_id, va.yt_video_id, va.title, va.summary, va.body,
       va.key_takeaways, va.tags, vt.categories_csv, c.name, v.thumbnail_url,
       v.published_at, va.updated_at,
       (SELECT coalesce(jsonb_agg(st.name ORDER BY st.sort_order, st.name), '[]'::jsonb)
          FROM video_system_topic_mappings m
          JOIN system_topics st ON st.id = m.system_topic_id AND st.active
         WHERE m.yt_video_id = va.yt_video_id) AS topics,
       v.yt_channel_id,
       v.importance_breakdown->>'format' AS video_format,
       -- A trusted channel's auto-selected upload gets a FIXED 90, not a
       -- reading of the video (multi_signal_selection_agent, auto_selected),
       -- so it counts as no score: it is never "scored highly" for its channel.
       CASE WHEN v.importance_breakdown->>'auto_selected' = 'true' THEN NULL
            ELSE v.importance_score END AS importance_score
  FROM video_articles va
  JOIN videos v ON v.yt_video_id = va.yt_video_id
  LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
  LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
 WHERE va.status = 'completed' AND va.source = 'srt'
   AND (%(all_approved)s OR (
        v.feed_type = ANY(%(feed_types)s)
        AND ((NOT EXISTS (SELECT 1 FROM home_run_items h WHERE h.yt_video_id = va.yt_video_id)
              AND NOT EXISTS (SELECT 1 FROM recommendations r
                               WHERE r.yt_video_id = va.yt_video_id))
             OR (%(rapidapi_first)s
                 AND (SELECT min(c.collected_at) FROM channel_history_run_items c
                       WHERE c.yt_video_id = va.yt_video_id)
                   < LEAST((SELECT min(h.collected_at) FROM home_run_items h
                             WHERE h.yt_video_id = va.yt_video_id),
                           (SELECT min(r.discovered_at) FROM recommendations r
                             WHERE r.yt_video_id = va.yt_video_id))))))
 ORDER BY va.yt_video_id, va.updated_at DESC, va.article_id DESC
"""


def _env_value(path: pathlib.Path, key: str) -> str | None:
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def _lane_dsn() -> str:
    dsn = _env_value(LANE_ENV, "DATABASE_URL")
    if not dsn:
        raise SystemExit(f"{LANE_ENV.relative_to(ROOT)} has no DATABASE_URL")
    return dsn


def _board_dsn() -> str:
    """No fallback to DATABASE_URL: it would succeed on exactly the wrong input,
    a local database, and look like a published sync (rule 12)."""
    dsn = os.environ.get(BOARD_DSN_KEY) or _env_value(BOARD_ENV, BOARD_DSN_KEY)
    if not dsn:
        raise SystemExit(f"{BOARD_DSN_KEY} is not set (environment or .env): the board "
                         "database to copy into. It is not DATABASE_URL.")
    return dsn


def _environment_from_repo_env() -> None:
    """ENVIRONMENT from this repository's .env when the shell sets none, as a run
    has it: port/run_job.py starts this script from a process that has read the
    lane's .env, so a run's publish passes the write guard, while the same sync
    run by hand saw "development" on a machine whose .env says staging and was
    refused (2026-12-22). The guard reads only ENVIRONMENT (judge/writeguard.py
    `environment`), so only ENVIRONMENT is taken: no other key of that .env is put
    into the environment. An ENVIRONMENT set in the shell still wins, and a .env
    that says development is still refused."""
    if os.environ.get("ENVIRONMENT"):
        return
    value = _env_value(BOARD_ENV, "ENVIRONMENT")
    if value:
        os.environ["ENVIRONMENT"] = value


PUBLISH_MODES = ("rapidapi_only", "rapidapi_first", "all_approved")


def publish_rule(path: pathlib.Path = CONTRACT) -> tuple[str, list[str]]:
    """(`publish`, `rapidapi_feed_types`) from the contract. Both are required,
    whatever `publish` says, so switching the one setting never meets a list that
    was left out (rule 12)."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    mode = raw.get("publish")
    if mode not in PUBLISH_MODES:
        raise SystemExit(f"{path.relative_to(ROOT)}: publish must be one of "
                         f"{', '.join(PUBLISH_MODES)}")
    types = raw.get("rapidapi_feed_types")
    if not (isinstance(types, list) and types
            and all(isinstance(t, str) and t.strip() for t in types)):
        raise SystemExit(f"{path.relative_to(ROOT)}: rapidapi_feed_types must be a "
                         "non-empty list of feed type names")
    return mode, [t.strip().upper() for t in types]


def _categories(csv: str | None) -> list[str] | None:
    """NULL stays None (the classifier left no answer); '' is an answer of none."""
    if csv is None:
        return None
    return [c.strip() for c in csv.split(",") if c.strip()]


def _list(v) -> list:
    return v if isinstance(v, list) else []


def video_formats() -> tuple[str, ...]:
    from judge.video_articles import FORMATS

    return FORMATS


def read_lane(conn, mode: str, feed_types: list[str]) -> tuple[list[dict], dict[int, str]]:
    if mode not in PUBLISH_MODES:
        raise ValueError(f"unknown publish mode {mode!r}")
    from judge.video_articles import scored_high, scored_high_min

    # THE SCORE STAYS HERE (contract/video_articles.yaml, home_first.scored_high):
    # it is compared with the threshold on the lane's machine and only the
    # answer is copied, true, false, or None when the lane has no score.
    minimum = scored_high_min()
    approved = []
    for r in conn.execute(LANE_APPROVED, {"all_approved": mode == "all_approved",
                                          "rapidapi_first": mode == "rapidapi_first",
                                          "feed_types": feed_types}):
        approved.append({
            "article_id": r[0], "yt_video_id": r[1], "title": (r[2] or "").strip(),
            "summary": r[3] or None, "body": r[4] or "",
            "key_takeaways": _list(r[5]), "tags": _list(r[6]),
            "categories": _categories(r[7]), "channel_name": r[8] or None,
            "thumbnail_url": r[9] or None, "video_published_at": r[10],
            "lane_updated_at": r[11], "topics": _list(r[12]),
            "yt_channel_id": r[13] or None,
            # The selection's label (lane rule 4). A value outside the four is
            # stored as unknown, as the lane itself treats it (format_unknown),
            # never refused: the article is fine, only the label is not.
            "video_format": r[14] if r[14] in video_formats() else None,
            "scored_high": scored_high(r[15], minimum),
        })
    status = {aid: st for aid, st in conn.execute("SELECT article_id, status FROM video_articles")}
    return approved, status


def _withdraw(dsn: str, ids: list[int], note: str) -> int:
    import psycopg

    from judge import video_articles, writeguard

    writeguard.check(dsn, command="sync_yt_video_articles --withdraw")
    with psycopg.connect(dsn) as conn:
        answers = {aid: video_articles.withdraw(conn, aid, note) for aid in ids}
    for aid, what in answers.items():
        print(f"{aid}: {what}")
    return 1 if any(w == "no such article" for w in answers.values()) else 0


def main(argv: list[str] | None = None) -> int:
    import psycopg

    from judge import video_articles, writeguard

    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="commit a sync; without it, a dry run")
    ap.add_argument("--withdraw", type=int, action="append", metavar="ARTICLE_ID",
                    help="take this article down from the board (repeatable); writes at once")
    ap.add_argument("--reason", metavar="WHY",
                    help="with --withdraw, required: a short reason, e.g. \"creator's request\"")
    args = ap.parse_args(argv)
    _environment_from_repo_env()

    if args.withdraw:
        if args.write:
            ap.error("--withdraw writes at once; it does not run a sync, so leave out --write")
        if not (args.reason or "").strip():
            ap.error("--withdraw needs --reason: a short reason, kept with the withdrawal")
        return _withdraw(_board_dsn(), args.withdraw, args.reason)
    if args.reason:
        ap.error("--reason goes with --withdraw")
    dsn = _board_dsn()

    mode, feed_types = publish_rule()
    with psycopg.connect(_lane_dsn(), options="-c default_transaction_read_only=on") as lane:
        approved, status = read_lane(lane, mode, feed_types)
    which = {
        "rapidapi_only": f"RapidAPI videos only: {', '.join(feed_types)}, never seen signed in",
        "rapidapi_first": f"RapidAPI videos: {', '.join(feed_types)}, never seen signed in "
                          "or found by channel history before that",
        "all_approved": "every approved video",
    }[mode]
    print(f"publish: {mode} ({which})")
    print(f"lane: {len(approved)} approved caption articles offered, "
          f"{len(status)} articles in all")

    if args.write:
        writeguard.check(dsn, command="sync_yt_video_articles --write")
    with psycopg.connect(dsn) as conn:
        got = video_articles.sync(conn, approved, status)
        if not args.write:
            conn.rollback()
    for k in video_articles.OUTCOMES:
        ids = got[k]
        more = " ..." if len(ids) > 20 else ""
        print(f"{k:16} {len(ids):4}  {' '.join(map(str, ids[:20]))}{more}")
    for aid, reasons in got["refusal_reasons"].items():
        print(f"REFUSED  {aid}: {'; '.join(reasons)}")
    if got["gone_kept"]:
        print("gone_kept: shown on the board, no longer in the lane (its retention may have "
              "deleted them); kept, see judge/video_articles.py. --withdraw takes one down.")
    print("written" if args.write else "dry run: nothing written (add --write)")
    # ONE MACHINE-READABLE LINE, LAST (#807 review): port/run_job.py reads it after
    # every run and records the step in the lane's cron_runs, so a sync that
    # publishes nothing for a week shows in Admin, not only in a log.
    # waiting_for_person: the lane's articles a person has not yet approved or
    # rejected (video_articles.status 'pending'), counted from the same read.
    result = {k: len(got[k]) for k in video_articles.OUTCOMES}
    result["waiting_for_person"] = sum(1 for s in status.values() if s == "pending")
    result["written"] = bool(args.write)
    print(RESULT_PREFIX + json.dumps(result, sort_keys=True))
    return 1 if got["refused"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
