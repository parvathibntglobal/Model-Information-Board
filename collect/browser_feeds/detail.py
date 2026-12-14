"""What a person needs to judge "fresh and detailed", RECORDED beside each post.

The team's bar (2026-12-09) is posts that are fresh, really detailed and not
AI junk. None of these values decides anything (rule 8: unmeasured); the
review page shows them and `verdicts` counts each against a person's verdicts.

Kept from the tier labels when they were removed (2026-12-11), less the
Industry AI lane's order signals (use_case_story, reasoned_view,
selling_pitch): those read the lane's content type, which only the tiers
computed. A session labelled before then keeps its signals under
`relevance.detail`; `verdicts` reads either place.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

_FIGURE = re.compile(r"\d[\d,.]*%?")
_URL_OR_MENTION = re.compile(r"https?://\S+|@\w+")


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def post_format(post: dict[str, Any]) -> str | None:
    """One word for what a reader meets first; None where media was not read."""
    m = post.get("media")
    if m is None:
        return None
    if m["videos"]:
        return "video"
    if m["photos"]:
        return "photo"
    if m["x_article"]:
        return "x_article"
    if m["card"]:
        return "link"
    return "text"


def detail_of(post: dict[str, Any], seen_at: str | None) -> dict[str, Any]:
    """words      of the text the feed showed; with `truncated` the post is longer
                  than this - the feed cut it at "Show more"
    figures       numbers in the words (a measured claim has some)
    format        video / photo / x_article / link / text
    age_hours     from the post's time to the session's start; None when either
                  is missing, never guessed"""
    text = post.get("text") or ""
    made, seen = _when(post.get("created_at")), _when(seen_at)
    return {
        "words": len(text.split()),
        "truncated": post.get("truncated"),
        "expanded": post.get("expanded"),
        "figures": len(_FIGURE.findall(_URL_OR_MENTION.sub(" ", text))),
        "format": post_format(post),
        "quoted": post.get("quoted"),
        "age_hours": round((seen - made).total_seconds() / 3600, 1) if made and seen else None,
    }


def of(post: dict[str, Any]) -> dict[str, Any] | None:
    """A post's detail: the current place, else where the tier labels kept it."""
    return post.get("detail") or (post.get("relevance") or {}).get("detail")


def label(record: dict[str, Any]) -> None:
    """Give every organic post with text its detail, in place."""
    for p in record.get("posts", []):
        if p.get("post_id") and p.get("promoted") is not True and p.get("text") is not None:
            p["detail"] = detail_of(p, record.get("started_at"))
