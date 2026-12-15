"""Fill in channel rows that have no name, from RapidAPI's channel details. OURS.

    .venv/Scripts/python.exe port/fill_channel_details.py            # dry run: plan only
    .venv/Scripts/python.exe port/fill_channel_details.py --apply    # write

anooj, 2026-12-14: the channel list needs every channel's name before a person
can judge it ("work on the channel list"). Rows were created with the id only
by the collectors that meet a channel through one video.

For each channel whose `name` is empty: one call to the team's
`get_channel_details_sync` (RapidAPI /channel/about, the same call the Home
collector makes), then name, description, subscriber count and video count
are written only where the row has none. `handle` is written only when the
answer's handle is not already on another row (idx_channels_lower_handle);
a clash is listed, never forced. Nothing is deleted. The plan and result go
to var/fill_channel_details/<UTC time>.json.
"""

import json
import os
import pathlib
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
# The lane's transport patches, as port/run_job.py: every RapidAPI call is then a
# rapidapi_call_log row. The first two runs (2026-12-14, 19 + 19 /channel/about
# calls) were made without this import and are NOT in that table; their records
# are var/fill_channel_details/20261214T022702Z.json and 20261214T022730Z.json.
import psycopg  # noqa: E402
import src.internal_api  # noqa: E402,F401
from psycopg.rows import dict_row  # noqa: E402
from src.services.rapidapi_channel_client import get_channel_details_sync  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
APPLY = "--apply" in sys.argv
URL = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
if not URL:
    sys.exit("POSTGRES_URL / DATABASE_URL is not set (see .env)")


def _int(v):
    try:
        return int(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def details(cid: str) -> dict:
    res = get_channel_details_sync(cid)
    if not isinstance(res, dict) or not res.get("ok"):
        return {
            "ok": False,
            "error": (res or {}).get("error") if isinstance(res, dict) else repr(res),
        }
    data = res.get("data") or {}
    src = data.get("meta") if isinstance(data.get("meta"), dict) else data
    return {
        "ok": True,
        "channel_id": str(src.get("channelId") or data.get("channelId") or cid),
        "name": (src.get("title") or src.get("name") or src.get("channelTitle") or "").strip()
        or None,
        "handle": (src.get("channelHandle") or src.get("handle") or "").strip() or None,
        "description": (src.get("description") or "").strip() or None,
        "subscribers": _int(src.get("subscriberCount") or src.get("subscribers")),
        "videos": _int(src.get("videosCount") or src.get("videoCount")),
    }


with psycopg.connect(URL, row_factory=dict_row) as conn:
    rows = conn.execute(
        "SELECT yt_channel_id, handle, description, subscribers_est, videos_count, is_subscribed "
        "FROM channels WHERE coalesce(name, '') = '' ORDER BY is_subscribed DESC, yt_channel_id"
    ).fetchall()
    plan = []
    for r in rows:
        d = details(r["yt_channel_id"])
        item = {"channel_id": r["yt_channel_id"], "subscribed": r["is_subscribed"], **d}
        if d["ok"] and d["channel_id"] != r["yt_channel_id"]:
            item["skip"] = f"RapidAPI answered for another id ({d['channel_id']})"
        elif d["ok"] and d.get("handle") and not r["handle"]:
            other = conn.execute(
                "SELECT yt_channel_id FROM channels WHERE lower(handle) = lower(%s) "
                "AND yt_channel_id <> %s",
                (d["handle"], r["yt_channel_id"]),
            ).fetchone()
            item["handle_clash"] = other["yt_channel_id"] if other else None
        plan.append(item)
        print(
            ("OK  " if d["ok"] else "ERR ") + r["yt_channel_id"],
            d.get("name") or d.get("error"),
            d.get("handle") or "",
            item.get("skip") or "",
            "handle on " + item["handle_clash"] if item.get("handle_clash") else "",
        )

    written = 0
    if APPLY:
        with conn.transaction():
            for it in plan:
                if not it["ok"] or it.get("skip") or not it.get("name"):
                    continue
                handle = it.get("handle") if not it.get("handle_clash") else None
                conn.execute(
                    """UPDATE channels SET name = %s,
                           handle = coalesce(handle, %s),
                           description = coalesce(description, %s),
                           subscribers_est = coalesce(subscribers_est, %s),
                           videos_count = coalesce(videos_count, %s),
                           updated_at = now()
                       WHERE yt_channel_id = %s AND coalesce(name, '') = ''""",
                    (
                        it["name"],
                        handle,
                        it.get("description"),
                        it.get("subscribers"),
                        it.get("videos"),
                        it["channel_id"],
                    ),
                )
                written += 1

out = pathlib.Path("var/fill_channel_details")
out.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
(out / f"{stamp}.json").write_text(
    json.dumps({"apply": APPLY, "written": written, "plan": plan}, indent=1, default=str),
    encoding="utf-8",
)
print(
    f"{len(plan)} nameless rows, {sum(1 for p in plan if p['ok'])} answered, "
    f"{'written ' + str(written) if APPLY else 'dry run, nothing written'}; "
    f"record var/fill_channel_details/{stamp}.json"
)
