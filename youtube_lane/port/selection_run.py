"""Phase 3 selection run on a small sample, through the team's own entry point (ours).

    LLM_BY_HAND_WAIT_SECONDS=1800 .venv/Scripts/python.exe port/selection_run.py [per_source]

Why not `port/run_job.py multi_signal_scoring`: that job scores the newest
unscored videos first (`ORDER BY created_at DESC LIMIT n`), so a small limit
takes one or two collectors' latest runs and says nothing about the others,
and it is gated by ENABLE_MULTI_SIGNAL_SCORING. This calls the same function
the job calls, `run_multi_signal_selection`, with its `video_ids` argument (the
one the subscriptions collector's Round 3 uses), on `per_source` unscored
videos from each `feed_type` (default 12). The sample is ordered by
md5(yt_video_id), so it is the same sample on a re-run against the same rows.

Everything after the sample is the team's code: the RapidAPI view refresh
(MULTI_SIGNAL_REFRESH_GROWTH, one call per video), the pre-scores, chunks of
MULTI_SIGNAL_CHUNK_SIZE (20) per model call, port fix 7, and the save. The
model is Claude Code by hand (src/services/llm_by_hand.py): each chunk waits
LLM_BY_HAND_WAIT_SECONDS for its reply file; with 0 the team's fallback runs.

The sample is written to var/selection_runs/<stamp>.json before any call.
"""

import json
import logging
import os
import sys
from datetime import datetime

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)

import src.internal_api  # noqa: E402,F401  (installs llm_by_hand, then the team's monitor)
from src.agents.multi_signal_selection_agent import (  # noqa: E402
    _get_db_connection,
    _return_db_connection,
    run_multi_signal_selection,
)

per_source = int(sys.argv[1]) if len(sys.argv) > 1 else 12

conn = _get_db_connection()
try:
    from psycopg.rows import tuple_row  # the team's pool hands out dict-row connections

    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(
            """
            SELECT feed_type, yt_video_id FROM (
                SELECT feed_type, yt_video_id,
                       row_number() OVER (PARTITION BY feed_type ORDER BY md5(yt_video_id)) AS n
                FROM videos WHERE importance_score IS NULL
            ) s WHERE n <= %s ORDER BY feed_type, n
        """,
            (per_source,),
        )
        rows = cur.fetchall()
finally:
    _return_db_connection(conn)

sample = {}
for feed_type, vid in rows:
    sample.setdefault(feed_type or "(none)", []).append(vid)
ids = [vid for _, vid in rows]
if not ids or any(len(v) != 11 for v in ids):
    sys.exit(f"sample is empty or not video ids: {ids[:3]}")

out = os.path.join("var", "selection_runs")
os.makedirs(out, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
with open(os.path.join(out, f"{stamp}.json"), "w", encoding="utf-8") as f:
    json.dump({"per_source": per_source, "sample": sample}, f, indent=1)
print(
    "sample:",
    {k: len(v) for k, v in sample.items()},
    "->",
    f"var/selection_runs/{stamp}.json",
    flush=True,
)

result = run_multi_signal_selection(limit=len(ids), video_ids=ids, recent_hours=0, dry_run=False)
print("result:", json.dumps(result, default=str), flush=True)
