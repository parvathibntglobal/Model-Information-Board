"""What a `--relabel` WOULD change, written nowhere (`run_industry_ai.py
--relabel-dry-run`; #747, ask 4: the re-check of the posts already stored).

A relabel re-applies the current rules to every stored post that still has its text.
Before it runs on the shared database the team sees, from this report:

  * verdicts: how many posts go from kept to dropped and why, and back;
  * flags: which flags posts kept before and after gain or lose, and how many kept posts each public
    page would newly hide or newly show (its flag hide list, passed in by the caller
    from contract/community_trends.yaml and contract/news_sources.yaml);
  * industry filing: kept posts filed under different industries, and posts moving
    to or from General AI;
  * NOT RE-CHECKED: posts whose text retention already cleared. The rules cannot
    re-read them, so a relabel leaves their labels as they are; how many there are,
    and how many are kept, is reported so the team can decide what to do with them.

Each count is split by where the post is listed, as judge/industry_ai/view.py
`WATCH_ARM` splits it: AI Watch (General AI, or found by watch lists only) or AI in
industries. A row a failed run left unlabelled is counted apart, under its first
label. Read-only: it opens no transaction that writes.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from collect.industry_ai.rules import WATCH_KEY_PREFIX

WATCH = "AI Watch"
KEYWORD = "AI in industries"


def found_by(query_keys, flags=()) -> str:
    """Where a post is listed, as `view.WATCH_ARM` reads it: AI Watch when it is
    General AI or was found by watch lists only; AI in industries otherwise (a post
    with no key is in no watch bucket). Read on the STORED flags, so a post is
    counted where it is listed now."""
    keys = list(query_keys or [])
    watch_only = bool(keys) and all(k.startswith(WATCH_KEY_PREFIX) for k in keys)
    return WATCH if "general_ai" in (flags or ()) or watch_only else KEYWORD


def stored_labels(conn) -> dict[str, dict[str, Any]]:
    """The labels stored now, for every row with its text (the rows a relabel reads)."""
    return {
        r[0]: {"verdict": r[1], "reason": r[2], "flags": list(r[3] or []),
               "domains": list(r[4] or []), "query_keys": list(r[5] or []),
               "pending": r[6] == "pending"}
        for r in conn.execute(
            "SELECT id, verdict, drop_reason, flags, domains, query_keys, drop_stage "
            "FROM iai_item WHERE text_cleared_at IS NULL")
    }


def not_rechecked(conn) -> dict[str, Any]:
    """Rows whose text retention cleared: a relabel leaves them as they are. Counted
    by how they were found and their stored verdict, with their oldest and newest
    first sighting."""
    by: Counter = Counter()
    oldest = newest = None
    for keys, flags, verdict, first in conn.execute(
            "SELECT query_keys, flags, verdict, first_seen_at FROM iai_item "
            "WHERE text_cleared_at IS NOT NULL"):
        by[(found_by(keys, flags), verdict)] += 1
        if first is not None:
            oldest = first if oldest is None or first < oldest else oldest
            newest = first if newest is None or first > newest else newest
    return {
        "rows": sum(by.values()),
        "by": {f"{arm} / {verdict}": n for (arm, verdict), n in sorted(by.items())},
        "first_seen": [oldest.date().isoformat() if oldest else None,
                       newest.date().isoformat() if newest else None],
    }


def compare(stored: dict[str, dict], results: dict, hide_lists: dict[str, list[str]]
            ) -> dict[str, Any]:
    """Stored labels against the rules' new answer, row by row. `results`: the
    pipeline's Result per item id; a stored row the rules did not return (none
    should be) is counted under `unmatched`, never read as unchanged."""
    verdicts: Counter = Counter()
    first_label: Counter = Counter()
    gained: Counter = Counter()
    lost: Counter = Counter()
    hidden_new: Counter = Counter()
    shown_new: Counter = Counter()
    filing: Counter = Counter()
    changed = unmatched = 0
    hide = {page: set(flags) for page, flags in hide_lists.items()}
    for iid, old in stored.items():
        new = results.get(iid)
        if new is None:
            unmatched += 1
            continue
        arm = found_by(old["query_keys"], old["flags"])
        if old.get("pending"):
            # NEVER LABELLED (a failed run saved it): its first label, not a change.
            changed += 1
            first_label[(arm, new.verdict, new.reason or "-")] += 1
            continue
        old_flags, new_flags = set(old["flags"]), set(new.flags)
        old_doms, new_doms = sorted(old["domains"]), sorted(new.domains)
        if (old["verdict"], old["reason"], old_flags, old_doms) != (
                new.verdict, new.reason, new_flags, new_doms):
            changed += 1
        if old["verdict"] != new.verdict:
            why = new.reason if new.verdict == "dropped" else old["reason"]
            verdicts[(arm, f"{old['verdict']} -> {new.verdict}", why or "-")] += 1
        # Flags, hide lists and filing: posts kept BEFORE AND AFTER. A post whose
        # verdict changes is counted once, under `verdicts`.
        if new.verdict != "kept" or old["verdict"] != "kept":
            continue
        for f in new_flags - old_flags:
            gained[(arm, f)] += 1
        for f in old_flags - new_flags:
            lost[(arm, f)] += 1
        for page, flags in hide.items():
            before, after = bool(old_flags & flags), bool(new_flags & flags)
            if after and not before:
                hidden_new[(arm, page)] += 1
            if before and not after:
                shown_new[(arm, page)] += 1
        if old_doms != new_doms:
            old_g, new_g = "general_ai" in old_flags, "general_ai" in new_flags
            kind = ("to General AI" if new_g and not old_g else
                    "from General AI" if old_g and not new_g else
                    "different industries")
            filing[(arm, kind)] += 1

    def flat(c: Counter) -> dict[str, int]:
        return {" / ".join(k): n for k, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))}

    return {
        "read": len(stored),
        "would_change": changed,
        "unmatched": unmatched,
        "verdicts": flat(verdicts),
        "first_label": flat(first_label),
        "flags_gained": flat(gained),
        "flags_lost": flat(lost),
        "newly_hidden": flat(hidden_new),
        "newly_shown": flat(shown_new),
        "filing": flat(filing),
    }
