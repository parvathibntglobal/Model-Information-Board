"""Export one selection run's choices to a CSV a person can read and mark (ours).

    .venv/Scripts/python.exe port/export_choices.py var/selection_runs/<stamp>.json

Reads the sample that port/selection_run.py wrote and, for each video in it,
the stored outcome: status, importance score, the seven signals, reason and
rationale. Writes <stamp>-choices.csv beside the sample (UTF-8 with BOM, so
Excel opens it correctly), ordered by source then status. The last two
columns, reader_verdict and reader_note, are empty for the person reading.
Read-only against the database.
"""

import csv
import json
import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

SIGNALS = [
    "ai_relevance",
    "virality",
    "user_interest",
    "breaking_news",
    "channel_quality",
    "sentiment",
    "content_velocity",
]

def _skip_audit(r: dict) -> str:
    """The video's place in the SKIPPED sample (src/agents/skip_audit.py)."""
    if r["skip_drawn"] is True:
        return "sample"
    if r["skip_drawn"] is False:
        return "not drawn"
    return "no draw yet" if r["status"] == "SKIPPED" else ""


sample_path = sys.argv[1]
with open(sample_path, encoding="utf-8") as sample_file:
    sample = json.load(sample_file)["sample"]
ids = [v for vids in sample.values() for v in vids]

with psycopg.connect(os.environ["POSTGRES_URL"], row_factory=dict_row) as conn:
    conn.read_only = True
    rows = conn.execute(
        """
        SELECT v.feed_type, v.yt_video_id, v.title, COALESCE(c.name, c.handle) AS channel,
               v.published_at, v.duration_sec, v.view_count, v.language, v.status::text AS status,
               v.importance_score, v.importance_breakdown, v.reason, v.skip_reason,
               v.relevance_rationale, d.drawn AS skip_drawn
        FROM videos v LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        LEFT JOIN skip_audit_draw d ON d.yt_video_id = v.yt_video_id
        WHERE v.yt_video_id = ANY(%s)
        ORDER BY v.feed_type, v.status DESC, v.importance_score DESC
    """,
        (ids,),
    ).fetchall()

missing = set(ids) - {r["yt_video_id"] for r in rows}
if missing:
    sys.exit(f"{len(missing)} sampled videos not found: {sorted(missing)[:5]}")

out = sample_path.replace(".json", "-choices.csv")
now = datetime.now(UTC)
with open(out, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(
        [
            "source",
            "status",
            "importance_score",
            *SIGNALS,
            "selected_on",
            "title",
            "channel",
            "url",
            "published",
            "days_old",
            "duration_min",
            "views",
            "language",
            "reason",
            "rationale",
            # #748 point 2: 'sample' = a SKIPPED video drawn to go on to
            # captions and an article; 'not drawn' = SKIPPED, had its draw;
            # 'no draw yet' = SKIPPED, the caption job has not run since.
            "skip_audit",
            "reader_verdict",
            "reader_note",
        ]
    )
    for r in rows:
        bd = r["importance_breakdown"] or {}
        sig = bd.get("signals") or {}
        strong = [k for k in SIGNALS if (sig.get(k) or 0) >= 7]
        pub = r["published_at"]
        w.writerow(
            [
                r["feed_type"],
                r["status"],
                r["importance_score"],
                *[sig.get(k) for k in SIGNALS],
                ", ".join(strong) if r["status"] == "SELECTED" else "",
                r["title"],
                r["channel"] or "",
                f"https://www.youtube.com/watch?v={r['yt_video_id']}",
                pub.date().isoformat() if pub else "",
                (now - pub).days if pub else "",
                round(r["duration_sec"] / 60, 1) if r["duration_sec"] else "",
                r["view_count"],
                r["language"] or "",
                r["reason"] if r["status"] == "SELECTED" else r["skip_reason"],
                r["relevance_rationale"],
                _skip_audit(r),
                "",
                "",
            ]
        )
print(f"wrote {out}: {len(rows)} rows")
