"""Write config/trusted_channels.yaml's tags into channels.trust_tag. OURS (LANE RULE, 2026-12-14).

    .venv/Scripts/python.exe port/apply_trust_list.py            # dry run: what would change
    .venv/Scripts/python.exe port/apply_trust_list.py --apply    # write, one transaction

A `trusted` tag makes the team's selection pick EVERY upload of that channel
with no model check (multi_signal_selection_agent, auto-select). So the list
is a person's decision: this refuses to write unless the file says
`status: approved` and names `approved_by` and `approved_on`. A proposal is
never written. Only the channels in the file are touched; every other row
keeps its tag. A channel a person decided on from the board's To do on or after
`approved_on` (var/channel_trust/decisions.jsonl, port/channel_trust.py) keeps
its tag too, and is listed as kept. The result is written to
var/apply_trust_list/<UTC time>.json.
"""

import json
import os
import pathlib
import sys
from datetime import UTC, datetime

import psycopg
import yaml
from dotenv import load_dotenv

load_dotenv()
sys.stdout.reconfigure(encoding="utf-8")
APPLY = "--apply" in sys.argv
LIST = pathlib.Path(__file__).resolve().parent.parent / "config" / "trusted_channels.yaml"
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
# made on or after the list's approval wins: re-running this list never undoes it.
BOARD_LOG = pathlib.Path("var/channel_trust/decisions.jsonl")
board_last: dict[str, str] = {}
if BOARD_LOG.is_file():
    for line in BOARD_LOG.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            board_last[e["channel_id"]] = max(board_last.get(e["channel_id"], ""), e["at"][:10])
approved_on = str(doc.get("approved_on") or "")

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
        if on and on >= approved_on:
            kept.append({"channel_id": ch["channel_id"], "name": ch["name"], "board_on": on})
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

out = pathlib.Path("var/apply_trust_list")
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
