"""Copy the YouTube lane's APPROVED caption articles into the board's database,
for Blogs -> Videos (PROPOSED 2026-12-14, anooj; judge/video_articles.py says what
happens to each row).

Run by a person on the machine that runs the lane, after approving articles there:

    .venv/Scripts/python.exe scripts/sync_yt_video_articles.py --dsn <board database>
    .venv/Scripts/python.exe scripts/sync_yt_video_articles.py --dsn <board database> --write

Without --write it is a dry run: the same reads and writes inside a transaction
that is rolled back, so the counts it prints are what --write would do.

THE LANE IS READ, NEVER WRITTEN: its connection is opened read only. Its address
is DATABASE_URL in youtube_lane/.env unless --lane-dsn is given. No connection
string is printed.

ONLY CAPTION ARTICLES (`source = 'srt'`). The lane's feed topic articles
(`topic_articles`) are another table and are not copied: they are written from
browser-feed posts, which CLAUDE.md's fifth exception keeps on one machine.
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LANE_ENV = ROOT / "youtube_lane" / ".env"

#: One row per video: the newest approved caption article, as the lane's own
#: readers' list picks it (youtube_lane/src/api/routes/user_articles.py, DISTINCT ON).
LANE_APPROVED = """
SELECT DISTINCT ON (va.yt_video_id)
       va.article_id, va.yt_video_id, va.title, va.summary, va.body,
       va.key_takeaways, va.tags, vt.categories_csv, c.name, v.thumbnail_url,
       v.published_at, va.updated_at,
       (SELECT coalesce(jsonb_agg(st.name ORDER BY st.sort_order, st.name), '[]'::jsonb)
          FROM video_system_topic_mappings m
          JOIN system_topics st ON st.id = m.system_topic_id AND st.active
         WHERE m.yt_video_id = va.yt_video_id) AS topics
  FROM video_articles va
  JOIN videos v ON v.yt_video_id = va.yt_video_id
  LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
  LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
 WHERE va.status = 'completed' AND va.source = 'srt'
 ORDER BY va.yt_video_id, va.updated_at DESC, va.article_id DESC
"""


def _lane_dsn() -> str:
    if not LANE_ENV.is_file():
        raise SystemExit(f"no {LANE_ENV.relative_to(ROOT)}; pass --lane-dsn")
    for line in LANE_ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(f"{LANE_ENV.relative_to(ROOT)} has no DATABASE_URL; pass --lane-dsn")


def _categories(csv: str | None) -> list[str] | None:
    """NULL stays None (the classifier left no answer); '' is an answer of none."""
    if csv is None:
        return None
    return [c.strip() for c in csv.split(",") if c.strip()]


def _list(v) -> list:
    return v if isinstance(v, list) else []


def read_lane(conn) -> tuple[list[dict], dict[int, str]]:
    approved = []
    for r in conn.execute(LANE_APPROVED):
        approved.append({
            "article_id": r[0], "yt_video_id": r[1], "title": (r[2] or "").strip(),
            "summary": r[3] or None, "body": r[4] or "",
            "key_takeaways": _list(r[5]), "tags": _list(r[6]),
            "categories": _categories(r[7]), "channel_name": r[8] or None,
            "thumbnail_url": r[9] or None, "video_published_at": r[10],
            "lane_updated_at": r[11], "topics": _list(r[12]),
        })
    status = {aid: st for aid, st in conn.execute("SELECT article_id, status FROM video_articles")}
    return approved, status


def main(argv: list[str] | None = None) -> int:
    import psycopg

    from judge import video_articles, writeguard

    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", required=True, help="the board database to copy into")
    ap.add_argument("--lane-dsn", help="the lane database (default: youtube_lane/.env)")
    ap.add_argument("--write", action="store_true", help="commit; without it, a dry run")
    args = ap.parse_args(argv)

    with psycopg.connect(args.lane_dsn or _lane_dsn(),
                         options="-c default_transaction_read_only=on") as lane:
        approved, status = read_lane(lane)
    print(f"lane: {len(approved)} approved caption articles, {len(status)} articles in all")

    if args.write:
        writeguard.check(args.dsn, command="sync_yt_video_articles --write")
    with psycopg.connect(args.dsn) as conn:
        got = video_articles.sync(conn, approved, status)
        if not args.write:
            conn.rollback()
    for k in ("inserted", "updated", "unchanged", "withdrawn", "gone_kept", "refused"):
        ids = got[k]
        more = " ..." if len(ids) > 20 else ""
        print(f"{k:10} {len(ids):4}  {' '.join(map(str, ids[:20]))}{more}")
    for aid, reasons in got["refusal_reasons"].items():
        print(f"REFUSED  {aid}: {'; '.join(reasons)}")
    if got["gone_kept"]:
        print("gone_kept: shown on the board, no longer in the lane (its retention may have "
              "deleted them); kept, see judge/video_articles.py")
    print("written" if args.write else "dry run: nothing written (add --write)")
    return 1 if got["refused"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
