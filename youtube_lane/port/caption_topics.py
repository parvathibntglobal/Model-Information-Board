"""Topics and clustering from captions (OURS, LANE RULE, anooj 2026-12-14).

    PY=.venv/Scripts/python.exe
    $PY port/caption_topics.py candidates             # selected videos with captions and no topics
    env LLM_BY_HAND_WAIT_SECONDS=3600 $PY port/caption_topics.py run <video_id> [<video_id> ...]
    $PY port/caption_topics.py show <video_id>        # the stored topics and their segments

`run` does one video at a time: captions -> segments -> the team's quality
gate -> the team's run_enriched (one by-hand request per section) -> the code
checks -> the team's tables. What each step does and what is ours:
src/agents/caption_topics.py. Each run writes var/caption_topics/<id>-<stamp>.json.

src.internal_api is imported first, so the model call goes to the by-hand
transport (var/llm_by_hand/). `run` refuses with no wait set: with
LLM_BY_HAND_WAIT_SECONDS=0 every call is answered 503 at once.
"""

import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
# isort: off  (src.internal_api must load first: it installs the by-hand transport)
import src.internal_api  # noqa: E402,F401,I001  (builds the app, starts no scheduler)
from psycopg.rows import dict_row  # noqa: E402

from src.agents import caption_topics as ct  # noqa: E402
from src.db_pool import get_bg_connection  # noqa: E402
from src.settings_provider import get_setting_value  # noqa: E402
# isort: on

sys.stdout.reconfigure(encoding="utf-8")


def cmd_candidates(_args) -> int:
    with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT v.yt_video_id, v.duration_sec, v.srt_path, left(v.title, 70) AS title
            FROM videos v
            WHERE v.status = 'SELECTED'
              AND NOT EXISTS (SELECT 1 FROM topics t
                              WHERE t.source_id = v.yt_video_id AND t.source = 'youtube')
            ORDER BY v.duration_sec NULLS LAST
            """
        )
        rows = cur.fetchall()
    n = 0
    for r in rows:
        if ct._srt_path(r["yt_video_id"], r["srt_path"]) is None:
            continue
        n += 1
        print(f"{r['yt_video_id']}  {r['duration_sec'] or '?':>5}s  {r['title']}")
    print(f"{n} of {len(rows)} selected videos without topics have a caption file")
    return 0


def cmd_run(args) -> int:
    if float(os.getenv("LLM_BY_HAND_WAIT_SECONDS") or 0) <= 0:
        sys.exit("set LLM_BY_HAND_WAIT_SECONDS: with 0 the by-hand call is refused at once")
    model = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL")
    if model != "claude-code-by-hand":
        sys.exit(f"OPENROUTER_MODEL is {model!r}; in the lane it is claude-code-by-hand")
    for vid in args.video:
        report = asyncio.run(ct.run_for_video(vid))
        print(json.dumps({k: v for k, v in report.items() if k != "refused"}, ensure_ascii=False))
        for r in report.get("refused") or []:
            print(f"  REFUSED {r['title']!r}: {'; '.join(r['problems'])}")
    return 0


def cmd_show(args) -> int:
    with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT t.topic_id, t.title, t.summary, t.transcript_quality_score,
                   (SELECT string_agg(fc.name, ', ') FROM topic_categories tc
                      JOIN feed_categories fc ON fc.id = tc.category_id
                      WHERE tc.topic_id = t.topic_id) AS categories,
                   (SELECT string_agg(s.start_time || '-' || s.end_time, ' '
                                      ORDER BY s.segment_order)
                      FROM video_topic_segments s WHERE s.topic_id = t.topic_id) AS spans
            FROM topics t WHERE t.source_id = %s AND t.source = 'youtube' ORDER BY t.topic_id
            """,
            (args.video,),
        )
        rows = cur.fetchall()
    for r in rows:
        print(f"#{r['topic_id']} {r['title']}\n   {r['summary']}")
        print(f"   categories: {r['categories'] or '-'}\n   segments: {r['spans']}\n")
    quality = rows[0]["transcript_quality_score"] if rows else "-"
    print(f"{len(rows)} topic(s); quality score {quality}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates")
    sp = sub.add_parser("run")
    sp.add_argument("video", nargs="+")
    sp = sub.add_parser("show")
    sp.add_argument("video")
    args = ap.parse_args()
    return {"candidates": cmd_candidates, "run": cmd_run, "show": cmd_show}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
