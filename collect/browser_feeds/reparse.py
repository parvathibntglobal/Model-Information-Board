"""Re-read a stored session: its posts from the kept copy, then their selection.

A session's posts are re-read from `<id>.posts.html.gz` at the current
PARSER_VERSION, and selected again (selection.py): Round 1 at the current
keywords, and Round 3 from the replies already written for the current
prompt version (a post with no reply goes to the fallback, and its request is
written). Until 2026-12-11 this re-labelled with the Industry AI tiers. A record
from before the kept copy existed (snapshot `ref`s into the raw store, the
first session of 2026-12-09) is converted once: its snapshots are folded into
a Feed, the compact copy is written, and the refs are dropped, after which the
raw-store copies are no longer read by this record.

A record whose words were cleared by retention is refused: re-selecting it
would read no text and SKIP every post, replacing what was decided while
the words were kept.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds import jev, junk, selection, virality
from collect.browser_feeds.config import Config
from collect.browser_feeds.parse import PARSER_VERSION, Feed
from collect.browser_feeds.state import (
    StateError,
    session_path,
    write_session_file,
    write_session_record,
)


def _legacy_feed(root: Path, rec: dict[str, Any], limit: int) -> Feed:
    from collect.rawstore import RawStore

    store = RawStore(root / "raw", remote=None)
    feed = Feed(rec["platform"], limit)
    for snap in rec["snapshots"]:
        feed.add_snapshot(store.get(snap["ref"]).decode("utf-8"), snap["index"])
    return feed


def reparse(cfg: Config, root: Path, record_path: Path, inputs: dict) -> dict[str, Any]:
    """Re-read and re-select one session in place; return a short report.
    `inputs` is selection.load_inputs(cfg), read once by the caller."""
    rec = json.loads(record_path.read_text(encoding="utf-8"))
    if rec.get("text_cleared_at"):
        raise StateError(
            f"{rec['session_id']}: words cleared on {rec['text_cleared_at']}; "
            "nothing left to re-read or re-label"
        )
    limit = rec["limits"]["posts_per_session"]
    before = {"posts": len(rec.get("posts", [])), "parser_version": rec.get("parser_version")}
    converted = False
    if rec.get("posts_file"):
        data = session_path(root, rec, ".posts.html.gz").read_bytes()
        if hashlib.sha256(data).hexdigest() != rec["posts_sha256"]:
            raise StateError(f"{rec['posts_file']} does not match posts_sha256 on the record")
        feed = Feed.from_compact(rec["platform"], data, limit)
    elif rec.get("snapshots") and all("ref" in s for s in rec["snapshots"]):
        feed = _legacy_feed(root, rec, limit)
        converted = True
    else:
        if rec.get("posts"):
            raise StateError(f"{rec['session_id']}: posts listed but no kept copy to re-read")
        feed = Feed(rec["platform"], limit)

    # A picture is read once (pictures.py); a re-read of the posts keeps it.
    read = {p["post_id"]: p["picture"] for p in rec.get("posts", []) if p.get("picture")}
    # So is Jev's answer (jev.py): a re-read never pays for the same question twice.
    # Each Jev question set's answer is kept the same way (jev.FIELDS).
    asked = {f: {p["post_id"]: p[f] for p in rec.get("posts", []) if p.get(f)} for f in jev.FIELDS}
    for p in feed.posts:
        if p["post_id"] in read:
            p["picture"] = read[p["post_id"]]
        for f, by_id in asked.items():
            if p["post_id"] in by_id:
                p[f] = by_id[p["post_id"]]
    rec["posts"] = feed.posts
    rec["parser_version"] = PARSER_VERSION
    if converted:
        data = feed.compact()
        p = write_session_file(root, rec, ".posts.html.gz", data)
        rec["posts_file"] = p.name
        rec["posts_sha256"] = hashlib.sha256(data).hexdigest()
        rec["posts_bytes"] = len(data)
        for snap in rec["snapshots"]:
            snap.pop("ref", None)
        rec["converted_from_raw_store_at"] = datetime.now().astimezone().isoformat()
    # The pre-2026-12-11 tier summary described the posts just replaced; the
    # posts' own labels went with them. select_records labels each post's tier
    # again (tiers.py), beside its status.
    rec.pop("relevance", None)
    # Counts come from the kept copy, so a re-read measures them again; selection
    # reads the virality tier, so it runs first.
    rec["virality"] = virality.label_all(
        feed.posts,
        cfg.virality,
        rec["platform"],
        datetime.fromisoformat(rec["started_at"]),
    )
    rec["junk"] = junk.flag_all(feed.posts, cfg.junk)
    # Selection also recomputes what each kept picture's words would change.
    others = selection.select_records(cfg, root, [rec], inputs)
    rec["relabelled_at"] = datetime.now().astimezone().isoformat()
    write_session_record(root, rec)
    for other in others:  # a duplicate of one of its posts, SKIPPED in an earlier session
        write_session_record(root, other)
    return {
        "session_id": rec["session_id"],
        "before": before,
        "posts": len(feed.posts),
        "parser_version": PARSER_VERSION,
        "converted": converted,
        "posts_bytes": rec.get("posts_bytes"),
        "selection": rec["selection"],
        "duplicates_in_other_sessions": [o["session_id"] for o in others],
    }
