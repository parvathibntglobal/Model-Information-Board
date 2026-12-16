"""Which accounts a feed follows, and a person's decision to follow or unfollow one.

A feed's followed accounts are its seed list (for Reddit, the joined communities):
the session is "what this platform showed an account following THESE" (guard.py).
Following is a person's act in the signed-in browser, never this code's. So a
decision travels in three steps, and each is visible:

    1. decided     a person decides, in the deployed Admin (stored on the board,
                   lane_decision kind `account`) or here; the lane's copy
                   (scripts/sync_lane_admin.py) appends it to
                   state/<platform>-account-decisions.jsonl with `record`
    2. by hand     a person follows or unfollows it in the signed-in browser
    3. listed      `seed-add` / `seed-remove` puts the seed list in step with
                   what the account now follows

`waiting` is the difference between 1 and 3: a follow the seed list does not
name yet, an unfollow it still names. It is read from the two files every time,
so it cannot drift from them.

What the trust rule says about an account (trust.py) is shown beside it and
decides nothing: on 2026-12-15 no account on any of the five feeds had reached
the rule's `min_evaluated` posts, so every suggestion read `too_few`. A person
may decide without a suggestion; the counts are there to decide with.
Since 2026-12-16 the rule also reads the feed's own selection, and an account
not followed whose posts keep being SELECTED is marked worth a look below the
rule's bar (trust.py); keyword searches for accounts are switched off.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds import account_search, guard, review, trust, verdicts
from collect.browser_feeds.state import StateError, person_note

DECISIONS = ("follow", "unfollow")
VIA = ("command", "board")


def fold(account: str) -> str:
    """An account as the seed list and `review.account_of` compare it."""
    return account.split("#", 1)[0].strip().lower()


def decisions_path(root: Path, platform: str) -> Path:
    return root / "state" / f"{platform}-account-decisions.jsonl"


def record(root: Path, platform: str, account: str, decision: str, note: str | None, *,
           via: str, board_decision_id: int | None = None) -> dict[str, Any]:
    """Append one decision. The latest per account is the one that counts."""
    if decision not in DECISIONS:
        raise StateError(f"decision {decision!r} is not one of {DECISIONS}")
    if via not in VIA:
        raise StateError(f"via {via!r} is not one of {VIA}")
    acct = fold(account)
    if not acct or " " in acct:
        raise StateError(f"{account!r} is not an account")
    entry = {
        "at": datetime.now().astimezone().isoformat(),
        "account": acct,
        "decision": decision,
        "note": person_note(note, required=False),
        "via": via,
        "board_decision_id": board_decision_id,
    }
    p = decisions_path(root, platform)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load(root: Path, platform: str) -> dict[str, dict[str, Any]]:
    """The latest decision per account, in file order."""
    p = decisions_path(root, platform)
    out: dict[str, dict[str, Any]] = {}
    if not p.is_file():
        return out
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError as err:
            raise StateError(f"{p.name} line {n} is not JSON: {err}") from err
        out[e["account"]] = e
    return out


def waiting(decided: dict[str, dict[str, Any]], followed: set[str] | None) -> list[dict[str, Any]]:
    """Decisions the seed list does not reflect yet. With no seed list (None)
    nothing can be compared, and every decision is listed as waiting."""
    if followed is None:
        return list(decided.values())
    out = []
    for acct, e in decided.items():
        listed = acct in followed
        if (e["decision"] == "follow" and not listed) or (e["decision"] == "unfollow" and listed):
            out.append(e)
    return out


# ── the seed list, after the by-hand act ─────────────────────────────────


def _seed_path(plat) -> Path:
    if not plat.seed_list:
        raise StateError(f"platforms.{plat.key}.seed_list is empty")
    p = Path(plat.seed_list)
    if not p.is_file():
        raise StateError(f"seed list {p} does not exist")
    return p


def seed_add(plat, account: str, note: str | None) -> bool:
    """Name an account the person has followed BY HAND. False when the list
    already names it (nothing is written twice)."""
    p = _seed_path(plat)
    acct = fold(account)
    if not acct or " " in acct:
        raise StateError(f"{account!r} is not an account")
    note = person_note(note, required=False)
    text = p.read_text(encoding="utf-8-sig")
    if acct in {fold(ln) for ln in text.splitlines()}:
        return False
    day = datetime.now().astimezone().date().isoformat()
    sep = "" if text.endswith("\n") or not text else "\n"
    p.write_text(f"{text}{sep}{acct}  # {day}{' ' + note if note else ''}\n", encoding="utf-8")
    return True


def seed_remove(plat, account: str) -> int:
    """Take an account the person has unfollowed BY HAND off the list. Returns
    how many lines named it; refuses when none did, by name."""
    p = _seed_path(plat)
    acct = fold(account)
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    keep = [ln for ln in lines if fold(ln) != acct]
    gone = len(lines) - len(keep)
    if not gone:
        raise StateError(f"{acct} is not on {p.name}; nothing to remove")
    p.write_text("\n".join(keep) + "\n", encoding="utf-8")
    return gone


# ── what the board's copy carries ────────────────────────────────────────


def keyword_library(cfg) -> dict[str, Any] | None:
    """The lane's keyword library as this machine last read it (selection's
    lane_inputs_file): what Round 1 matches on every feed and what account_search
    searches. None when the file is missing, which is not "no keywords" (rule 6)."""
    from collect.browser_feeds import selection

    try:
        inputs = selection.load_lane_inputs(cfg.selection)
    except selection.LaneInputsMissing:
        return None
    return {"keywords": sorted(inputs["keywords"]), "read_at": inputs.get("read_at")}


def board_payload(cfg, plat, root: Path) -> dict[str, Any]:
    """One feed's accounts for the deployed Admin: the rule, the followed list,
    every account with evidence and what the rule says of it, and the decisions
    this machine holds. `followed` is None when there is no seed list (rule 6:
    "no list" is not "follows nobody")."""
    seeds = guard.seed_accounts(plat)
    followed = None if seeds is None else {fold(a) for a in seeds}
    ev = trust.gather(plat.key, review.records(root, plat.key), verdicts.load(root, plat.key),
                      followed or set(), cfg.trust)
    rows, used = trust.table(ev, cfg.trust)
    seen = {r["account"] for r in rows}
    for acct in sorted((followed or set()) - seen):
        rows.append(trust.empty_row(acct, True))
    search = None
    if cfg.account_search is not None and plat.key in cfg.account_search.platforms:
        # Accounts the keyword searches found (account_search.py): beside the
        # feed's own evidence when the feed showed them too, a row of their own
        # when only a search did. None when this platform is not searched, which
        # is not "searched and found nobody" (rule 6). With the search switched
        # off (`enabled: false`) what earlier searches found is still listed,
        # until `keep_days` passes, and `enabled` says no new search will run.
        lines = account_search.load(root, plat.key)
        by = {r["account"]: r for r in rows}
        for acct, f in account_search.found(lines).items():
            if acct in by:
                by[acct]["found"] = f
            else:
                rows.append({**trust.empty_row(acct, acct in (followed or set())), "found": f})
        search = {**account_search.summary(lines, keep_days=cfg.account_search.keep_days),
                  "after_each_run": cfg.account_search.after_each_run,
                  "enabled": cfg.account_search.enabled}
    decided = load(root, plat.key)
    return {
        "keyword_library": keyword_library(cfg),
        "rule": {
            "promote_above": used.promote_above,
            "demote_below": used.demote_below,
            "min_evaluated": used.min_evaluated,
            "jev_useful_at": used.jev_useful_at,
            "suggest_at_selected": used.suggest_at_selected,
        },
        "followed": None if followed is None else sorted(followed),
        "rows": [{**r, **{s: list(r[s]) for s in trust.SOURCES}} for r in rows],
        "decided": sorted(decided.values(), key=lambda e: e["at"]),
        "waiting": [e["account"] for e in waiting(decided, followed)],
        "search": search,
        # False where the parser records no quoted posts: an empty `quoted_by`
        # there is "not recorded", not "nobody quoted it" (rule 6).
        "quotes_recorded": plat.key in trust.QUOTES_RECORDED,
    }
