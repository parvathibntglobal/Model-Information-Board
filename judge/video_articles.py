"""Blogs -> Videos: the YouTube lane's approved caption articles, as copied here
(PROPOSED 2026-12-14, anooj, feat/yt-video-articles-public; for Parvathi's review).

WHERE THEY COME FROM. The lane (`youtube_lane/`) writes an article from a video's
captions, with the lane's own quote check before it stores anything (every quoted
passage must be an exact substring of the captions it was written from; one miss
and nothing is stored). A person approves each article in the lane. Only then does
`scripts/sync_yt_video_articles.py`, run by a person on the lane's machine, copy it
into `yt_video_article` through `sync()` below. The board never reaches the lane:
this module reads only its own table (tests/test_yt_lane_never_reaches_the_deployed_board.py).

WHICH ARTICLES THE LANE OFFERS (#749 review, point 3). The sync offers ONE
article per video, the newest approved one, for the videos one setting allows
(`publish` in `contract/video_articles.yaml`, which says which value is live):
videos the lane found through RapidAPI (channel history, keyword search), not ones
it knows only because the signed-in YouTube session was shown them on Home, in
"New to you" or in subscriptions. Publishing those would make public what a
logged-in session was shown, which the fifth exception's condition 6 is there to
prevent. The script applies that; `sync()` only sees what it was offered.

WHAT `sync()` DOES WITH ONE RUN'S ANSWER FROM THE LANE (`withdrawn_reason` in
brackets):

    offered, not here                        inserted
    offered, here, changed                   updated (and un-withdrawn if it was)
    offered, here, unchanged                 left alone
    here, withdrawn by a person here         left withdrawn, counted `person_withdrawn`
    here, the lane no longer approves it     withdrawn (lane)
    here, a newer article for its video
      was offered                            withdrawn (superseded)
    here, the lane still approves it but
      its video is no longer offered         withdrawn (not_eligible)
    here, the lane no longer has the row     KEPT, and counted as `gone_kept`

`gone_kept` is a decision the review should make: the lane's retention job
deletes videos uploaded more than 60 days ago, with their articles, and copying
that would take a public page down on a storage rule. So the copy stays, and the
run says how many it kept, never silently (rule 6). Once the lane has deleted a
row nothing there can withdraw it, so `withdraw()` is the board's own way: a
person runs `--withdraw <article_id> --reason "<why>"` (a wrong article, a
creator's request), and no later sync brings that row back. The sync's own
withdrawals are not like that: an article the lane approves again, that becomes
the newest for its video again, or whose video becomes eligible again, comes
back on the next sync.

A row failing `validate()` is refused and stored nowhere; the run names it. If it
was the newest article for a video already shown here, the shown one stays as it
is until the refusal is fixed: neither is withdrawn on a refusal.

WHAT THE PUBLIC READS SEND: our article (title, summary, takeaways, body), its
tags, categories and topics, the channel's name and id (for its link), the
video's id, thumbnail link and upload date, and its format (the lane selection's
label, NULL when it gave none; migration 20261217T1500). No transcript, no count
of anything, and nothing about why a withdrawn article was withdrawn.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_CHANNEL_ID = re.compile(r"^[A-Za-z0-9_-]+$")
#: A tag in the text. The page renders the body as text (web/src/ytlane/markdown.jsx
#: never sets HTML), so this is a second guard, not the first: an article carrying
#: markup is refused rather than shown with its tags as words.
_MARKUP = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")
TITLE_MAX = 200

#: The columns `sync()` compares and copies. `article_id` is the key; what the
#: board sets itself (first_published_at, synced_at, withdrawn_at,
#: withdrawn_reason) is not here.
FIELDS = ("yt_video_id", "title", "summary", "body", "key_takeaways", "tags",
          "categories", "topics", "channel_name", "yt_channel_id", "thumbnail_url",
          "video_published_at", "lane_updated_at", "video_format", "scored_high")
#: The lane selection's format labels (youtube_lane/src/agents/lane_rules.py
#: FORMATS); the table's CHECK holds the same four. None = no label given.
FORMATS = ("podcast", "interview", "educational", "other")
#: Every reason a row may be withdrawn; the table's CHECK holds the same four.
#: The sync's own three come back when the lane offers the article again;
#: `person` never does.
WITHDRAWN_REASONS = ("lane", "superseded", "not_eligible", "person")
OUTCOMES = ("inserted", "updated", "unchanged", "person_withdrawn", "withdrawn",
             "superseded", "not_eligible", "gone_kept", "refused")
_JSON = ("key_takeaways", "tags", "categories", "topics")

# THE SQL IS WRITTEN OUT, NOT BUILT FROM `FIELDS`, so the column audit
# (tests/test_column_states.py), which reads SQL from string literals, sees every
# column these write and read. Each lists FIELDS in FIELDS' order, and
# tests/test_video_articles.py pins that: a column added to one and not the other
# fails there, never as a value copied into the wrong column.
_STORED_SQL = (
    "SELECT article_id, yt_video_id, title, summary, body, key_takeaways, tags, categories, "
    "topics, channel_name, yt_channel_id, thumbnail_url, video_published_at, lane_updated_at, "
    "video_format, scored_high, withdrawn_at, withdrawn_reason FROM yt_video_article")
_INSERT_SQL = (
    "INSERT INTO yt_video_article (article_id, yt_video_id, title, summary, body, "
    "key_takeaways, tags, categories, topics, channel_name, yt_channel_id, thumbnail_url, "
    "video_published_at, lane_updated_at, video_format, scored_high) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")
_UPDATE_SQL = (
    "UPDATE yt_video_article SET yt_video_id = %s, title = %s, summary = %s, body = %s, "
    "key_takeaways = %s, tags = %s, categories = %s, topics = %s, channel_name = %s, "
    "yt_channel_id = %s, thumbnail_url = %s, video_published_at = %s, lane_updated_at = %s, "
    "video_format = %s, scored_high = %s, synced_at = now(), "
    "withdrawn_at = NULL, withdrawn_reason = NULL, withdrawn_note = NULL "
    "WHERE article_id = %s")


CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "video_articles.yaml"


def home_first(path: Path = CONTRACT) -> dict:
    """`home_first` from the contract: which formats, uploaded within how many
    days, the home page's video section shows first. Refuses a missing or
    malformed rule rather than defaulting (rule 12): a default would order the
    home page by a rule nobody wrote."""
    raw = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("home_first")
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: home_first is missing")
    formats, days = raw.get("formats"), raw.get("within_days")
    if not (isinstance(formats, list) and formats
            and all(f in FORMATS and f != "other" for f in formats)):
        raise ValueError(f"{path.name}: home_first.formats must be a non-empty list of "
                         f"{', '.join(f for f in FORMATS if f != 'other')}")
    if not (isinstance(days, int) and not isinstance(days, bool) and days > 0):
        raise ValueError(
            f"{path.name}: home_first.within_days must be a positive whole number")
    _scored_high_min(raw, path)
    # `scored_high: True` says the second group is on; the threshold itself is
    # never sent (scored_high_min, rule 3).
    return {"formats": list(formats), "within_days": days, "scored_high": True}


def _scored_high_min(raw: dict, path: Path) -> float:
    block = raw.get("scored_high")
    value = block.get("min_importance") if isinstance(block, dict) else None
    if not (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 < value <= 100):
        raise ValueError(f"{path.name}: home_first.scored_high.min_importance must be a "
                         "number above 0 and at most 100 (the lane's importance score)")
    return float(value)


def scored_high_min(path: Path = CONTRACT) -> float:
    """The lane importance score at or above which a video is "scored highly"
    (contract/video_articles.yaml `home_first.scored_high`). Read only by
    scripts/sync_yt_video_articles.py on the lane's machine, which stores the
    answer, never the score; no payload carries this number (rule 3). Refuses a
    missing or malformed value rather than defaulting (rule 12)."""
    raw = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("home_first")
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: home_first is missing")
    return _scored_high_min(raw, path)


def scored_high(score: Any, minimum: float) -> bool | None:
    """The answer the board stores for one video: None when the lane has no
    score (never read as low, rule 6), else whether it reaches `minimum`."""
    if score is None:
        return None
    return float(score) >= minimum


def validate(row: dict) -> list[str]:
    """Why this lane article may not be copied, or [] when it may."""
    reasons = []
    if not isinstance(row.get("article_id"), int):
        reasons.append("no integer article_id")
    if not _VIDEO_ID.match(str(row.get("yt_video_id") or "")):
        reasons.append("yt_video_id is not an 11-character YouTube id")
    title = (row.get("title") or "").strip()
    if not title:
        reasons.append("empty title")
    elif len(title) > TITLE_MAX:
        reasons.append(f"title longer than {TITLE_MAX} characters")
    if not (row.get("body") or "").strip():
        reasons.append("empty body")
    for key in ("key_takeaways", "tags", "topics"):
        v = row.get(key)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            reasons.append(f"{key} is not a list of strings")
    cats = row.get("categories")
    if cats is not None and not (isinstance(cats, list) and all(isinstance(x, str) for x in cats)):
        reasons.append("categories is neither null nor a list of strings")
    channel_id = row.get("yt_channel_id")
    if channel_id is not None and not (
            isinstance(channel_id, str) and _CHANNEL_ID.match(channel_id)):
        reasons.append("yt_channel_id is neither null nor a YouTube channel id")
    if not isinstance(row.get("lane_updated_at"), datetime):
        reasons.append("no lane_updated_at")
    if row.get("video_format") is not None and row.get("video_format") not in FORMATS:
        reasons.append(f"video_format is neither null nor one of {', '.join(FORMATS)}")
    if row.get("scored_high") not in (None, True, False):
        reasons.append("scored_high is neither null nor true or false")
    texts = [row.get("title"), row.get("summary"), row.get("body"),
             *(row.get("key_takeaways") or []), *(row.get("tags") or [])]
    if any(isinstance(t, str) and _MARKUP.search(t) for t in texts):
        reasons.append("carries markup")
    return reasons


def _comparable(row: dict) -> tuple:
    return tuple(json.dumps(row[k], sort_keys=True) if k in _JSON else row[k] for k in FIELDS)


def sync(conn, approved: Iterable[dict], lane_status: dict[int, str]) -> dict[str, Any]:
    """Bring `yt_video_article` in line with one read of the lane (see the module
    docstring for what happens to each row). `approved` is what the lane OFFERS:
    at most one article per video, only for videos the sync publishes, in FIELDS
    plus `article_id`. `lane_status` is EVERY lane article's id and status, so a
    row the lane rejected is told apart from one it deleted.

    The counts are keyed by outcome: `withdrawn` is the lane's withdrawals only;
    `superseded` and `not_eligible` are counted apart, so a run says why each page
    went down.

    One transaction: the caller's connection is committed by the caller."""
    out: dict[str, Any] = {k: [] for k in OUTCOMES}
    out["refusal_reasons"] = {}
    # (article_id, *FIELDS, withdrawn_at, withdrawn_reason)
    stored = {r[0]: r for r in conn.execute(_STORED_SQL)}
    seen: set[int] = set()
    offered_videos: set[str] = set()    # every video offered, refused or not
    shown_videos: set[str] = set()      # videos whose offered article passed
    for row in approved:
        offered_videos.add(row.get("yt_video_id"))
        reasons = validate(row)
        if reasons:
            out["refused"].append(row.get("article_id"))
            out["refusal_reasons"][row.get("article_id")] = reasons
            continue
        aid = row["article_id"]
        seen.add(aid)
        shown_videos.add(row["yt_video_id"])
        values = [json.dumps(row[k]) if k in _JSON and row[k] is not None else row[k]
                  for k in FIELDS]
        have = stored.get(aid)
        if have is None:
            conn.execute(_INSERT_SQL, [aid, *values])
            out["inserted"].append(aid)
            continue
        withdrawn_at, reason = have[-2], have[-1]
        if reason == "person":
            # A person took it down here; only a person brings it back.
            out["person_withdrawn"].append(aid)
            continue
        current = dict(zip(FIELDS, have[1:-2], strict=True))
        if _comparable(current) == _comparable(row) and withdrawn_at is None:
            out["unchanged"].append(aid)
            continue
        conn.execute(_UPDATE_SQL, [*values, aid])
        out["updated"].append(aid)
    for aid, have in stored.items():
        if aid in seen or have[-2] is not None:
            continue
        video = have[1]
        if aid not in lane_status:
            out["gone_kept"].append(aid)
            continue
        if lane_status[aid] != "completed":
            why = "lane"
        elif video in shown_videos:
            why = "superseded"
        elif video in offered_videos:
            # The newest article for this video was refused above: this one stays
            # as it was until that is fixed, and the refusal is named in `refused`.
            continue
        else:
            why = "not_eligible"
        _withdraw(conn, aid, why)
        out["withdrawn" if why == "lane" else why].append(aid)
    return out


def _withdraw(conn, article_id: int, reason: str, note: str | None = None) -> None:
    if reason not in WITHDRAWN_REASONS:
        raise ValueError(f"unknown withdrawn_reason {reason!r}")
    conn.execute("UPDATE yt_video_article SET withdrawn_at = now(), withdrawn_reason = %s, "
                 "withdrawn_note = %s, synced_at = now() WHERE article_id = %s",
                 (reason, note, article_id))


#: The longest note a person's withdrawal keeps: a reason, not a letter.
NOTE_MAX = 300


def withdraw(conn, article_id: int, note: str) -> str:
    """A person takes one article down from the board, whatever the lane says
    (#749 review, point 2): a wrong article, or a creator's request. `note` is
    their short reason, required. No later sync brings it back. Answers what it
    did: 'withdrawn', 'already' (a person had already withdrawn it), or 'no such
    article'. A row the sync had withdrawn for one of its own reasons becomes a
    person's withdrawal, so it stays down if the lane offers it again."""
    note = (note or "").strip()
    if not note:
        raise ValueError("a person's withdrawal needs a short reason")
    if len(note) > NOTE_MAX:
        raise ValueError(f"the reason is longer than {NOTE_MAX} characters")
    r = conn.execute("SELECT withdrawn_reason FROM yt_video_article WHERE article_id = %s",
                     (article_id,)).fetchone()
    if r is None:
        return "no such article"
    if r[0] == "person":
        return "already"
    _withdraw(conn, article_id, "person", note)
    return "withdrawn"


#: The fields of a card, in the order the card queries below select them.
CARD_KEYS = ("article_id", "yt_video_id", "title", "summary", "tags", "categories", "topics",
             "channel_name", "yt_channel_id", "thumbnail_url", "video_published_at",
             "first_published_at", "video_format", "scored_high")
_CARDS_SQL = (
    "SELECT article_id, yt_video_id, title, summary, tags, categories, topics, "
    "channel_name, yt_channel_id, thumbnail_url, video_published_at, first_published_at, "
    "video_format, scored_high FROM yt_video_article WHERE withdrawn_at IS NULL")
_ONE_SQL = (
    "SELECT article_id, yt_video_id, title, summary, tags, categories, topics, "
    "channel_name, yt_channel_id, thumbnail_url, video_published_at, first_published_at, "
    "video_format, scored_high, key_takeaways, body, withdrawn_at FROM yt_video_article "
    "WHERE article_id = %s")


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _card(r: tuple) -> dict:
    return {k: _iso(v) for k, v in zip(CARD_KEYS, r, strict=True)}


_ORDER = "ORDER BY video_published_at DESC NULLS LAST, article_id DESC"


def published(conn) -> list[dict]:
    """Every article not withdrawn, as cards (no body), newest video first."""
    return [_card(r) for r in conn.execute(f"{_CARDS_SQL} {_ORDER}")]


def find(conn, article_id: int) -> dict | None:
    """One article with its body and two labelled groups of related cards, or
    None when there is no such row. A withdrawn article answers
    {"withdrawn": True} and nothing of its text."""
    r = conn.execute(_ONE_SQL, (article_id,)).fetchone()
    if r is None:
        return None
    if r[-1] is not None:
        return {"article_id": article_id, "withdrawn": True}
    art = _card(r[:-3])
    art["key_takeaways"], art["body"] = r[-3], r[-2]
    art["withdrawn"] = False

    # TWO GROUPS, EACH NEWEST VIDEO FIRST, NAMED ON THE PAGE BY WHAT THEY SHARE.
    # No score orders them (rule 3): same channel, then same first category.
    channel = art["channel_name"]
    from_channel = [] if not channel else [_card(x) for x in conn.execute(
        f"{_CARDS_SQL} AND channel_name = %s AND article_id <> %s {_ORDER} LIMIT 3",
        (channel, article_id))]
    category = (art["categories"] or [None])[0]
    skip = [article_id, *(c["article_id"] for c in from_channel)]
    in_category = [] if not category else [_card(x) for x in conn.execute(
        f"{_CARDS_SQL} AND categories ? %s AND NOT (article_id = ANY(%s)) {_ORDER} LIMIT 3",
        (category, skip))]
    art["related"] = {"channel": channel, "from_channel": from_channel,
                      "category": category, "in_category": in_category}
    return art
