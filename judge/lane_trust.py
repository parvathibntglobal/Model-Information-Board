"""Suggest trusting a YouTube channel, or taking trust away, from a person's article
decisions; store the person's answer (PROPOSED 2026-12-16, anooj,
feat/channel-trust-suggestions; contract/lane_trust.yaml says when and why).

A SUGGESTION, NEVER A CHANGE. Each channel's record is its articles a person
approved and rejected: the status in the board's copy of the lane's articles,
or, where a board decision on the article is still waiting for the lane, that
decision. To do shows a suggestion when the rule holds; a person answers
Trust / Remove trust or Not now; `decide` stores it in lane_trust_decision. The
lane's machine applies trust and untrust at its next copy
(scripts/sync_lane_admin.py, through youtube_lane/port/channel_trust.py) and
closes the row here with the tag written or the error.

THE COUNTS ARE SHOWN, THE BOUNDS ARE NOT. The Wilson bounds decide whether a
suggestion appears and are discarded there; no payload field carries one (the
page says the rule in words and shows the counts it was computed from).

TRUST ALSO NEEDS SELECTION'S OWN PICKS (#765 review, point 1): the share of the
channel's scored videos selection picked, from the board's copy of the lane's
channels, must clear `min_selected_share` by its Wilson lower bound. The counts
ride on every channel item; the bound does not.

A copy made before the lane's articles read carried channel ids has none: the
answer then says so (`available` false and why), never "no channel qualifies"
(rule 6). A channels copy without SKIPPED counts cannot apply the selection floor:
a channel the article rule would suggest trusting is listed as `withheld` with
why, never left out without a word.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from judge import lane_admin_copy as copy

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contract" / "lane_trust.yaml"

PLATFORMS = ("youtube",)
DECISIONS = ("trust", "untrust", "keep")

#: The team's trust tags (youtube_lane/port/apply_trust_list.py TAGS).
TAGS = ("trusted", "reliable", "mixed", "dubious", "unknown", "untrusted")
TRUSTED = "trusted"

#: What the person's answer to each suggestion can be.
ANSWERS = {"trust": ("trust", "keep"), "untrust": ("untrust", "keep")}

NO_CHANNEL_IDS = ("the board's copy of the lane's articles does not carry channel ids "
                  "yet; it will after the lane's next copy made with "
                  "feat/channel-trust-suggestions")

NO_SELECTION_COUNTS = ("the board's copy of the lane's channels does not carry selection's "
                       "SKIPPED counts yet, so no channel can be checked against the "
                       "selection floor and none is suggested for trust; it will after the "
                       "lane's next copy made with feat/channel-trust-suggestions")


@dataclass(frozen=True)
class Rule:
    promote_at: float
    demote_below: float
    min_decided: int
    min_selected_share: float
    wilson_z: float
    untrust_to: str


_KEYS = ("promote_at", "demote_below", "min_decided", "min_selected_share", "wilson_z",
         "untrust_to")


def rule(path: Path = CONTRACT, platform: str = "youtube") -> Rule:
    """The platform's rule from the contract. Every key is required and checked;
    nothing has a default in code (rule 12)."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    r = doc.get(platform)
    if not isinstance(r, dict):
        raise ValueError(f"{path.name}: no {platform!r} rule")
    missing = [k for k in _KEYS if k not in r]
    extra = sorted(set(r) - set(_KEYS))
    if missing or extra:
        raise ValueError(f"{path.name} {platform}: missing {missing}, unknown {extra}")
    for k in ("promote_at", "demote_below", "min_selected_share"):
        v = r[k]
        if isinstance(v, bool) or not isinstance(v, int | float) or not 0 < v < 1:
            raise ValueError(f"{path.name} {platform}.{k} must be a number between 0 and 1")
    if r["demote_below"] >= r["promote_at"]:
        raise ValueError(f"{path.name} {platform}: demote_below must be below promote_at")
    md = r["min_decided"]
    if isinstance(md, bool) or not isinstance(md, int) or md < 1:
        raise ValueError(f"{path.name} {platform}.min_decided must be a whole number >= 1")
    z = r["wilson_z"]
    if isinstance(z, bool) or not isinstance(z, int | float) or z <= 0:
        raise ValueError(f"{path.name} {platform}.wilson_z must be a positive number")
    if r["untrust_to"] not in TAGS or r["untrust_to"] == TRUSTED:
        raise ValueError(f"{path.name} {platform}.untrust_to must be one of the team's tags "
                         f"other than {TRUSTED}: {[t for t in TAGS if t != TRUSTED]}")
    return Rule(float(r["promote_at"]), float(r["demote_below"]), md,
                float(r["min_selected_share"]), float(z), r["untrust_to"])


def wilson(k: int, n: int, z: float) -> tuple[float, float]:
    """(lower, upper) Wilson score interval of k successes in n trials."""
    if n <= 0:
        raise ValueError("wilson needs at least one trial")
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - h) / d, (c + h) / d


def by_articles(approved: int, rejected: int, tag: str | None, r: Rule) -> str | None:
    """What a person's article decisions alone say: 'trust', 'untrust' or None. A
    channel with no tag in the copy gets none: its tag is unknown, not "not
    trusted" (rule 6)."""
    n = approved + rejected
    if tag is None or n < r.min_decided:
        return None
    lo, hi = wilson(approved, n, r.wilson_z)
    if tag != TRUSTED and lo >= r.promote_at:
        return "trust"
    if tag == TRUSTED and hi < r.demote_below:
        return "untrust"
    return None


def selection_clears(sel: dict | None, r: Rule) -> bool:
    """Does selection already pick enough of the channel's scored videos to trust it?
    No counts, or nothing scored, is not a yes (rule 6)."""
    if not sel or sel["scored"] <= 0:
        return False
    return wilson(sel["selected"], sel["scored"], r.wilson_z)[0] >= r.min_selected_share


def suggest(approved: int, rejected: int, tag: str | None, r: Rule,
            selection: dict | None) -> str | None:
    """'trust', 'untrust' or None for one channel's record. Trust needs the article
    rule AND the selection floor; taking trust away needs the article rule only."""
    s = by_articles(approved, rejected, tag, r)
    if s == "trust" and not selection_clears(selection, r):
        return None
    return s


def selection(channels_got: dict | None) -> dict[str, dict] | None:
    """{channel_id: {selected, scored, collected, first_collected}} from the board's
    copy of the lane's channels. None when there is no channels copy, or it was
    made before the lane read SKIPPED per channel."""
    if channels_got is None:
        return None
    items = channels_got["payload"].get("items") or []
    if any("skipped" not in c for c in items):
        return None
    return {c["yt_channel_id"]: {"selected": c["selected"],
                                 "scored": c["selected"] + c["skipped"],
                                 "collected": c["videos"],
                                 "first_collected": c.get("first_collected")}
            for c in items}


def records(articles_got: dict, article_decisions: dict[int, dict] | None,
            channels_got: dict | None) -> dict | None:
    """{channel_id: {channel, tag, approved, rejected, selection}} from the articles
    copy, a waiting board decision on an article counting as that decision, and the
    channels copy's selection counts (None where the copy has none for it). None
    when the articles copy carries no channel ids (made before this change)."""
    items = articles_got["payload"].get("items") or []
    if items and not any("channel_id" in a for a in items):
        return None
    adec = article_decisions or {}
    sel = selection(channels_got) or {}
    out: dict[str, dict] = {}
    for a in items:
        cid = a.get("channel_id")
        if not cid:
            continue
        rec = out.setdefault(cid, {"channel_id": cid, "channel": a.get("channel"),
                                   "tag": a.get("channel_tag"), "approved": 0, "rejected": 0,
                                   "selection": sel.get(cid)})
        d = adec.get(a.get("article_id"))
        if d and d.get("waiting"):
            state = "approved" if d["decision"] == "approve" else "rejected"
        else:
            state = a.get("status")
        if state in ("approved", "rejected"):
            rec[state] += 1
    return out


def _held(rec: dict, latest: dict | None, r: Rule) -> bool:
    """After a keep, the suggestion stays hidden until min_decided more decisions."""
    if not latest or latest["decision"] != "keep":
        return False
    seen = latest["approved"] + latest["rejected"]
    return rec["approved"] + rec["rejected"] < seen + r.min_decided


def todo_part(articles_got: dict, article_decisions: dict[int, dict] | None,
              trust_decisions: dict[str, dict] | None, r: Rule, *,
              channels_got: dict | None, now: datetime | None = None) -> dict:
    """The channel items for To do: {"queue", "decided", "withheld", "available",
    "why", "selection_why", "rule"}.

    Queue: a suggestion no person has answered, or one whose decision the lane
    could not apply (shown with its error). Decided: a decision waiting for the
    lane, or one applied or kept in the last DECIDED_DAYS. Withheld: a channel the
    article rule alone would suggest trusting that the selection floor holds back,
    or cannot check (no counts). `trust_decisions` None means this database cannot
    record them yet: the suggestions still show."""
    now = now or datetime.now(UTC)
    words = {"promote_at": r.promote_at, "demote_below": r.demote_below,
             "min_decided": r.min_decided, "min_selected_share": r.min_selected_share,
             "untrust_to": r.untrust_to}
    recs = records(articles_got, article_decisions, channels_got)
    if recs is None:
        return {"queue": [], "decided": [], "withheld": [], "available": False,
                "why": NO_CHANNEL_IDS, "selection_why": None, "rule": words}
    sel_why = NO_SELECTION_COUNTS if selection(channels_got) is None else None
    tdec = trust_decisions or {}
    queue, decided, withheld = [], [], []
    for cid, rec in sorted(recs.items(), key=lambda kv: (kv[1]["channel"] or "", kv[0])):
        d = tdec.get(cid)
        s = suggest(rec["approved"], rec["rejected"], rec["tag"], r, rec["selection"])
        item = {"key": f"channel:youtube:{cid}", "kind": "channel", "platform": "youtube",
                "target": cid, "channel": rec["channel"], "tag": rec["tag"],
                "approved": rec["approved"], "rejected": rec["rejected"],
                "selection": rec["selection"], "suggests": s, "decision": d}
        if s is None and by_articles(rec["approved"], rec["rejected"], rec["tag"], r) == "trust":
            withheld.append({**item, "why": "below_floor" if rec["selection"] else "no_counts"})
        recent = bool(d) and copy._recent(d, now)
        if d and d["waiting"]:
            decided.append(item)
        elif d and d.get("apply_error"):
            if s:                       # back in the queue, the page shows the error
                queue.append(item)
        elif d and d["decision"] == "keep":
            if s and not _held(rec, d, r):
                queue.append(item)
            elif recent:
                decided.append(item)
        elif d and recent and s in (None, d["decision"]):
            # applied; a copy older than the apply still suggests what was done
            decided.append(item)
        elif s:
            queue.append(item)
    return {"queue": queue, "decided": decided, "withheld": withheld, "available": True,
            "why": None, "selection_why": sel_why, "rule": words}


# ── storing a person's answer ────────────────────────────────────────────────

_COLS = ("decision_id", "platform", "target", "decision", "approved", "rejected",
         "tag_before", "decided_by", "note", "decided_at", "applied_at", "applied_status",
         "apply_error")

# Written out, not joined from _COLS, so the column audit sees each read.
_SELECT = ("SELECT decision_id, platform, target, decision, approved, rejected, tag_before, "
           "decided_by, note, decided_at, applied_at, applied_status, apply_error "
           "FROM lane_trust_decision ")

_LOCK_SQL = ("SELECT decision_id FROM lane_trust_decision "
             "WHERE platform = %s AND target = %s AND applied_at IS NULL FOR UPDATE NOWAIT")

_DECIDE_SQL = """
INSERT INTO lane_trust_decision (platform, target, decision, approved, rejected, tag_before,
                                 decided_by, note)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (platform, target) WHERE applied_at IS NULL DO UPDATE
   SET decision = EXCLUDED.decision, approved = EXCLUDED.approved,
       rejected = EXCLUDED.rejected, tag_before = EXCLUDED.tag_before,
       decided_by = EXCLUDED.decided_by, note = EXCLUDED.note, decided_at = now()
RETURNING decision_id, platform, target, decision, approved, rejected, tag_before,
          decided_by, note, decided_at, applied_at, applied_status, apply_error
"""

_KEEP_SQL = """
INSERT INTO lane_trust_decision (platform, target, decision, approved, rejected, tag_before,
                                 decided_by, note, applied_at, applied_status)
VALUES (%s, %s, 'keep', %s, %s, %s, %s, %s, now(), 'kept')
RETURNING decision_id, platform, target, decision, approved, rejected, tag_before,
          decided_by, note, decided_at, applied_at, applied_status, apply_error
"""


def _row(r) -> dict:
    d = dict(zip(_COLS, r, strict=True))
    for k in ("decided_at", "applied_at"):
        if d[k] is not None:
            d[k] = d[k].isoformat()
    d["waiting"] = d["applied_at"] is None
    return d


def _claim(conn, platform: str, target: str) -> None:
    """Lock the channel's open decision, or refuse at once while the lane applies it
    (the same apply window as an article's, lane_admin_copy._claim)."""
    import psycopg

    try:
        conn.execute(_LOCK_SQL, (platform, target))
    except psycopg.errors.LockNotAvailable:
        raise copy.DecisionBusy(copy.BUSY) from None


def _picked(sel: dict | None) -> str:
    if not sel:
        return "selection's counts not in the copy"
    return f"selection picked {sel['selected']} of {sel['scored']} scored"


def decide(conn, platform: str, target: str, decision: str, *, by: str, note: str | None,
           records_now: dict | None, r: Rule) -> dict:
    """Store a person's answer to one channel's suggestion.

    Refused: an unknown platform or decision, an empty name, a note over NOTE_MAX,
    a copy without channel ids (`records_now` None), a channel not in the copy, and
    an answer that is not to the channel's suggestion as the copy stands now (the
    page offers buttons only on a suggestion; a stale page is told why). A keep is
    stored closed, and takes back an open trust / untrust on the channel."""
    if platform not in PLATFORMS:
        raise copy.DecisionRefused(f"platform must be one of {', '.join(PLATFORMS)}")
    if decision not in DECISIONS:
        raise copy.DecisionRefused(f"decision must be one of {', '.join(DECISIONS)}; "
                                   f"got {decision!r}")
    by = (by or "").strip()
    if not by:
        raise copy.DecisionRefused("type your name: every decision records who made it")
    note = (note or "").strip() or None
    if note is not None and len(note) > copy.NOTE_MAX:
        raise copy.DecisionRefused(f"the note is {len(note)} characters; at most {copy.NOTE_MAX}")
    if records_now is None:
        raise copy.DecisionRefused(NO_CHANNEL_IDS)
    rec = records_now.get(target)
    if rec is None:
        raise copy.DecisionRefused(f"channel {target} has no articles in the board's copy")
    s = suggest(rec["approved"], rec["rejected"], rec["tag"], r, rec["selection"])
    if s is None or decision not in ANSWERS[s]:
        raise copy.DecisionRefused(
            f"{rec['channel'] or target} is not suggested for {decision} now "
            f"({rec['approved']} approved, {rec['rejected']} rejected, tag {rec['tag']}, "
            f"{_picked(rec['selection'])}); reload To do")
    _claim(conn, platform, target)
    if decision == "keep":
        conn.execute("DELETE FROM lane_trust_decision "
                     "WHERE platform = %s AND target = %s AND applied_at IS NULL",
                     (platform, target))
        got = conn.execute(_KEEP_SQL, (platform, target, rec["approved"], rec["rejected"],
                                       rec["tag"], by, note)).fetchone()
    else:
        got = conn.execute(_DECIDE_SQL, (platform, target, decision, rec["approved"],
                                         rec["rejected"], rec["tag"], by, note)).fetchone()
    return _row(got)


def withdraw(conn, platform: str, target: str) -> bool:
    """Take back an open trust / untrust before the lane applies it. A keep is
    closed when stored and is not taken back here: the next decision replaces it."""
    _claim(conn, platform, target)
    cur = conn.execute("DELETE FROM lane_trust_decision "
                       "WHERE platform = %s AND target = %s AND applied_at IS NULL",
                       (platform, target))
    return cur.rowcount > 0


def open_decisions(conn) -> list[dict]:
    """Every trust / untrust the lane has not applied yet, oldest first."""
    rows = conn.execute(_SELECT + "WHERE applied_at IS NULL "
                        "ORDER BY decided_at, decision_id").fetchall()
    return [_row(x) for x in rows]


def lock_open(conn, decision_id: int) -> dict | None:
    """The lane's side: lock one open decision for the length of its apply and
    return it as it is now, or None when it was taken back meanwhile."""
    got = conn.execute(_SELECT + "WHERE decision_id = %s AND applied_at IS NULL FOR UPDATE",
                       (decision_id,)).fetchone()
    return _row(got) if got else None


def mark_applied(conn, decision_id: int, *, status: str | None = None,
                 error: str | None = None) -> None:
    """Close one decision with the tag the lane wrote, or the error. Exactly one."""
    if (status is None) == (error is None):
        raise ValueError("mark_applied needs exactly one of status and error")
    conn.execute("UPDATE lane_trust_decision SET applied_at = now(), "
                 "applied_status = %s, apply_error = %s "
                 "WHERE decision_id = %s AND applied_at IS NULL",
                 (status, error, decision_id))


def latest_by_channel(conn, platform: str = "youtube") -> dict[str, dict]:
    """{channel_id: its latest decision}: the open one when there is one, else the
    most recently decided."""
    rows = conn.execute(
        _SELECT + "WHERE platform = %s "
        "ORDER BY target, (applied_at IS NULL) DESC, decided_at DESC, decision_id DESC",
        (platform,)).fetchall()
    out: dict[str, dict] = {}
    for x in rows:
        out.setdefault(x[2], _row(x))
    return out


def tag_for(decision: str, r: Rule) -> str:
    """The tag the lane writes for a trust / untrust."""
    if decision == "trust":
        return TRUSTED
    if decision == "untrust":
        return r.untrust_to
    raise ValueError(f"{decision!r} writes no tag")
