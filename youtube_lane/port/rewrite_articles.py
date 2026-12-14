"""Rewrite named caption articles, one at a time, back to 'pending' (OURS, anooj 2026-12-14).

    LLM_BY_HAND_WAIT_SECONDS=3600 .venv/Scripts/python.exe port/rewrite_articles.py <article_id> ...

For each article: the stored row is copied to var/article_rewrites/<stamp>-<id>.json
first (its text, status and approval, so nothing a person approved is lost), then
the team's caption writer runs again with refresh=True. The writer's own path
does the rest: the full captions up to _SRT_MAX_CHARS, the lane's quote check
(an article with a quote not in the captions is refused and NOT stored), and
status 'pending', so a person approves the new text before any reader sees it.

src.internal_api is imported first, so the model call goes to the by-hand
transport (var/llm_by_hand/) and is logged. Refuses to run with no wait set:
with LLM_BY_HAND_WAIT_SECONDS=0 every call is answered 503 at once.
"""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
# isort: off  (src.internal_api must load first: it installs the by-hand transport)
import src.internal_api  # noqa: E402,F401,I001  (builds the app, starts no scheduler)
from psycopg.rows import dict_row  # noqa: E402

from src.agents.srt_article_generation_agent import generate_srt_article_for_video  # noqa: E402
from src.db_pool import get_bg_connection  # noqa: E402
# isort: on

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path("var/article_rewrites")


def main() -> int:
    ids = [int(a) for a in sys.argv[1:]]
    if not ids:
        sys.exit("name the article ids to rewrite")
    if float(os.getenv("LLM_BY_HAND_WAIT_SECONDS") or 0) <= 0:
        sys.exit("set LLM_BY_HAND_WAIT_SECONDS: with 0 the by-hand call is refused at once")
    OUT.mkdir(parents=True, exist_ok=True)
    for aid in ids:
        with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT * FROM video_articles WHERE article_id = %s AND source = 'srt'", (aid,)
            )
            old = cur.fetchone()
        if not old:
            print(f"#{aid}: no caption article with that id; skipped")
            continue
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        kept = OUT / f"{stamp}-{aid}.json"
        kept.write_text(
            json.dumps(old, default=str, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"#{aid} ({old['yt_video_id']}): old row kept in {kept}; writing", flush=True)
        res = asyncio.run(generate_srt_article_for_video(old["yt_video_id"], refresh=True))
        print(f"#{aid}: {json.dumps(res, ensure_ascii=False)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
