"""Set one channel's trust tag from a person's decision on the board. OURS (PROPOSED
2026-12-16, anooj, feat/channel-trust-suggestions).

    .venv/Scripts/python.exe port/channel_trust.py set <channel_id> <tag> --expect <tag now> \
        [--note "..."] [--board-decision <id>]

The board's To do suggests trusting a channel whose articles a person approves
often enough, or taking trust away (contract/lane_trust.yaml, judge/lane_trust.py).
A person's answer is stored on the board; scripts/sync_lane_admin.py runs this at
its next copy, as it runs article_review.py for an article.

One channel, one transaction: `channels.trust_tag` is set only when it still
reads `--expect` (the tag the person saw); otherwise nothing is written and the
command fails, so a tag changed since (by apply_trust_list.py, or by hand) is
never overwritten by a decision made on the old one. Every write is appended to
youtube_lane/var/channel_trust/decisions.jsonl (channel_trust_log.LOG, found from
this file's location, whatever folder the command runs in), which
apply_trust_list.py reads so a later run of the trusted-channel list does not
undo a newer board decision. The record is printed as the last line, as JSON.

A `trusted` tag makes the team's selection pick EVERY upload of the channel with
no model check (multi_signal_selection_agent, auto-select): this is a person's
decision, never this command's.
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime

import psycopg
from channel_trust_log import LANE, LOG
from dotenv import load_dotenv

load_dotenv(LANE / ".env")
sys.stdout.reconfigure(encoding="utf-8")

TAGS = {"trusted", "reliable", "mixed", "dubious", "unknown", "untrusted"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set", help="set one channel's trust tag")
    s.add_argument("channel_id")
    s.add_argument("tag")
    s.add_argument("--expect", required=True, help="the tag the person saw; refused if different")
    s.add_argument("--note", default="")
    s.add_argument("--board-decision", type=int, default=None)
    a = ap.parse_args(argv)

    if a.tag not in TAGS:
        sys.exit(f"refused: {a.tag!r} is not one of the team's trust_tags {sorted(TAGS)}")
    url = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("POSTGRES_URL / DATABASE_URL is not set (see .env)")
    with psycopg.connect(url) as conn, conn.transaction():
        row = conn.execute(
            "SELECT name, trust_tag FROM channels WHERE yt_channel_id = %s FOR UPDATE",
            (a.channel_id,),
        ).fetchone()
        if row is None:
            sys.exit(f"refused: channel {a.channel_id} is not in the lane's channels")
        name, before = row
        if before != a.expect:
            sys.exit(f"refused: {name or a.channel_id} is tagged {before!r} now, not "
                     f"{a.expect!r} as when the person decided; decide again on the new copy")
        if before != a.tag:
            conn.execute(
                "UPDATE channels SET trust_tag = %s, updated_at = now() WHERE yt_channel_id = %s",
                (a.tag, a.channel_id),
            )
    rec = {
        "at": datetime.now(UTC).isoformat(),
        "channel_id": a.channel_id,
        "name": name,
        "tag_before": before,
        "tag_after": a.tag,
        "note": a.note,
        "board_decision_id": a.board_decision,
    }
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"{name or a.channel_id}: {before} -> {a.tag}")
    print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
