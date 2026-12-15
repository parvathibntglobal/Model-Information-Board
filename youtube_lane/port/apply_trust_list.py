"""Write config/trusted_channels.yaml's tags into channels.trust_tag. OURS (LANE RULE, 2026-12-14).

    .venv/Scripts/python.exe port/apply_trust_list.py            # dry run: what would change
    .venv/Scripts/python.exe port/apply_trust_list.py --apply    # write, one transaction

A `trusted` tag makes the team's selection pick EVERY upload of that channel
with no model check (multi_signal_selection_agent, auto-select). So the list
is a person's decision: this refuses to write unless the file says
`status: approved` and names `approved_by` and `approved_on`. A proposal is
never written. Only the channels in the file are touched; every other row
keeps its tag. A channel a person decided on from the board's To do at or after
`approved_on` (a date, or a time with a timezone; port/channel_trust_log.py,
which also finds the log) keeps its tag too, and is listed as kept. The result
is written to youtube_lane/var/apply_trust_list/<UTC time>.json, wherever the
command runs from.
"""

import json
import os
import sys
from datetime import UTC, datetime

import channel_trust_log as trust_log
import psycopg
import yaml
from dotenv import load_dotenv

load_dotenv(trust_log.LANE / ".env")
sys.stdout.reconfigure(encoding="utf-8")
APPLY = "--apply" in sys.argv
LIST = trust_log.LANE / "config" / "trusted_channels.yaml"
TAGS = {"trusted", "reliable", "mixed", "dubious", "unknown", "untrusted"}

doc = yaml.safe_load(LIST.read_text(encoding="utf-8"))
approved = doc.get("status") == "approved" and doc.get("approved_by") and doc.get("approved_on")
if APPLY and not approved:
    sys.exit(
        f"refused: {LIST.name} is '{doc.get('status')}', not approved by a person "
        "(status: approved, approved_by, approved_on). A proposal is never written."
    )

url = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
if not url:
    sys.exit("POSTGRES_URL / DATABASE_URL is not set (see .env)")
# A board decision (port/channel_trust.py, from Admin -> Browser sources -> To do)
# made at or after the list's approval wins: re-running this list never undoes it.
# The log's path and the time comparison are channel_trust_log's (#765 review,
# point 2): whole times, and a path that does not depend on the working folder.
board_last = trust_log.board_last()
list_approved = trust_log.approved_at(doc.get("approved_on")) if approved else None

changes, missing, kept = [], [], []
with psycopg.connect(url) as conn:
    for ch in doc["channels"]:
        tag = ch.get("tag") or ch["proposed_tag"]
        if tag not in TAGS:
            sys.exit(
                f"refused: {ch['name']} has tag {tag!r}, "
                f"not one of the team's trust_tags {sorted(TAGS)}"
            )
        on = board_last.get(ch["channel_id"])
        # an unapproved list (a dry run) is compared as if approved now: it would
        # be newer than every logged board decision, so the preview shows the
        # list's tag winning, as it will once a person approves the list
        if trust_log.board_wins(on, list_approved or datetime.now(UTC)):
            kept.append({"channel_id": ch["channel_id"], "name": ch["name"],
                         "board_on": on.isoformat()})
            continue
        row = conn.execute(
            "SELECT trust_tag FROM channels WHERE yt_channel_id = %s", (ch["channel_id"],)
        ).fetchone()
        if row is None:
            missing.append(ch["channel_id"])
            continue
        if (row[0] or "unknown") != tag:
            changes.append(
                {"channel_id": ch["channel_id"], "name": ch["name"], "from": row[0], "to": tag}
            )
    for c in changes:
        print(f"{c['name']}: {c['from']} -> {c['to']}")
    if missing:
        print(f"not in the database, skipped: {missing}")
    for k in kept:
        print(f"{k['name']}: kept, a board decision on {k['board_on']} is newer than this list")
    if APPLY:
        with conn.transaction():
            for c in changes:
                conn.execute(
                    "UPDATE channels SET trust_tag = %s, updated_at = now() "
                    "WHERE yt_channel_id = %s",
                    (c["to"], c["channel_id"]),
                )

out = trust_log.LANE / "var" / "apply_trust_list"
out.mkdir(parents=True, exist_ok=True)
stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
(out / f"{stamp}.json").write_text(
    json.dumps(
        {
            "apply": APPLY,
            "status": doc.get("status"),
            "approved_by": doc.get("approved_by"),
            "changes": changes,
            "missing": missing,
            "kept_for_board_decision": kept,
        },
        indent=1,
    ),
    encoding="utf-8",
)
print(
    f"{len(changes)} change(s); {'written' if APPLY else 'dry run, nothing written'} "
    f"({'approved' if approved else 'NOT approved: --apply would refuse'})"
)
