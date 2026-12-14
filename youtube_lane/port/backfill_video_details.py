"""Fill the upload date (and other EMPTY fields) of videos stored without one.

    .venv/Scripts/python.exe port/backfill_video_details.py [--limit N]

Ours, not the team's (anooj 2026-12-11: "fetch those dates, that are missing").
The mechanism is theirs: one RapidAPI YT-API /video/info call per video through
their RapidAPIClient, and their field mapping from subscription_feed_collector
Round 2 (uploadDate or publishDate -> published_at::timestamptz, description
only where empty) plus home_recommendations_collector (lengthSeconds ->
duration_sec). Their Round 2 runs on at most 50 SELECTED subscription videos a
run; this runs once over every video with published_at IS NULL.

Only EMPTY fields are written. Counts (views, likes, comments) are left alone:
the growth refresh owns them and a write here would skew its snapshots.

Title (team defect #32): a subscription title scraped from the feed carries the
length text ("... 6 minutes, 10 seconds"). It is replaced by the API's title
ONLY when the stored title is exactly the API title followed by such a length
text; any other difference is left as it is and counted.

Writes var/backfill_runs/<stamp>.json with one line per video. Prints no key.
"""

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.getcwd(), ".env"))

import psycopg  # noqa: E402
from psycopg.rows import tuple_row  # noqa: E402
from src.services.rapidapi_client import RapidAPIClient  # noqa: E402

_LENGTH_TAIL = re.compile(r"^\s*(\d+\s+(hours?|minutes?|seconds?),?\s*)+$")


def _parse_date(raw):
    """ISO date or datetime -> aware datetime; None when absent or unreadable."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    conn = psycopg.connect(os.environ["POSTGRES_URL"])
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(
            "SELECT yt_video_id, title, duration_sec, COALESCE(description,'') "
            "FROM videos WHERE published_at IS NULL ORDER BY yt_video_id"
            + (" LIMIT %s" if args.limit else ""),
            (args.limit,) if args.limit else None,
        )
        rows = cur.fetchall()
    rows = [r for r in rows if isinstance(r[0], str) and len(r[0]) == 11]
    print(f"videos without an upload date: {len(rows)}")
    if not rows:
        return

    client = RapidAPIClient()
    if not client.api_key:
        sys.exit("no RapidAPI key found (settings table or env); nothing fetched")
    results = client.fetch_videos_details_sync([r[0] for r in rows])

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    log = []
    tally = {
        "dated": 0,
        "failed_call": 0,
        "no_date_in_reply": 0,
        "duration_filled": 0,
        "description_filled": 0,
        "title_fixed": 0,
        "title_differs_left": 0,
    }
    with conn.cursor(row_factory=tuple_row) as cur:
        for (vid, title, dur, desc), res in zip(rows, results, strict=False):
            entry = {"video_id": vid, "ok": res.get("ok"), "status_code": res.get("status_code")}
            data = res.get("data") if res.get("ok") else None
            if not isinstance(data, dict):
                tally["failed_call"] += 1
                entry["error"] = (res.get("error") or "")[:200]
                log.append(entry)
                continue
            sets, vals = [], []
            raw_date = data.get("uploadDate") or data.get("publishDate")
            pub = _parse_date(raw_date)
            entry["raw_date"] = raw_date
            if pub:
                sets.append("published_at = %s")
                vals.append(pub)
                tally["dated"] += 1
            else:
                tally["no_date_in_reply"] += 1
            length = _to_int(data.get("lengthSeconds"))
            if dur is None and length is not None:
                sets.append("duration_sec = %s")
                vals.append(length)
                tally["duration_filled"] += 1
            api_desc = data.get("description")
            if not desc and isinstance(api_desc, str) and len(api_desc) > 10:
                sets.append("description = %s")
                vals.append(api_desc[:2000])
                tally["description_filled"] += 1
            api_title = data.get("title")
            if isinstance(api_title, str) and api_title and title and title != api_title:
                if title.startswith(api_title) and _LENGTH_TAIL.match(title[len(api_title) :]):
                    sets.append("title = %s")
                    vals.append(api_title)
                    tally["title_fixed"] += 1
                    entry["title_was"] = title
                else:
                    tally["title_differs_left"] += 1
                    entry["title_differs"] = True
            entry["set"] = [s.split(" =")[0] for s in sets]
            if sets:
                cur.execute(
                    f"UPDATE videos SET {', '.join(sets)}, updated_at = NOW() "
                    "WHERE yt_video_id = %s AND published_at IS NULL",
                    vals + [vid],
                )
            log.append(entry)
    conn.commit()

    out_dir = os.path.join("var", "backfill_runs")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(
            {"stamp": stamp, "asked": len(rows), "tally": tally, "videos": log},
            f,
            indent=1,
            ensure_ascii=False,
            default=str,
        )
    print(json.dumps(tally))
    print("written:", path)


if __name__ == "__main__":
    main()
