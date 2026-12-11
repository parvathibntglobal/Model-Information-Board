"""The text in a post's first picture, read after the session, in SHADOW.

Step 2 of the browser-feed trial (anooj, 2026-12-09). A chart, a screenshot or
a slide carries its detail in the picture, and the feed's words never see it.

What happens, for each organic photo post of a session (in feed order, at
most `platforms.<p>.pictures.max_per_session`; the rest are `over_cap`):

1. the FIRST picture link the page gave (parse._x_media's `photo_links`), as
   it is - never rewritten to ask for a larger size;
2. fetched by a plain request with the board's identifying User-Agent
   (collect.http.build_client), robots.txt asked for every hop (RobotsGate) -
   no browser, no cookies, no login;
3. into a temporary folder that is deleted whatever happens, read by Tesseract,
   and only the words are kept (collect/industry_ai/ocr.py's `read_one`, the
   Industry AI lane's reader, so both lanes read pictures one way).

The words go on the post as `picture`, beside its status, and are cleared with
the post's words by retention. They change NO selection: what Round 1 (the
lane's keyword pre-score, selection.round1) WOULD say with the picture's words
(each word under `min_confidence` left out) is recorded as `picture.would_be`,
so a person can check those posts against their pictures before picture words
may count (rule 8). Until 2026-12-11 this recorded the Industry AI tier the
words would give; the tiers are gone.

A picture is read once. A later run reads only posts with no `picture` yet,
or whose read may pass (`failed`, `over_cap`).
"""

from __future__ import annotations

import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from collect.browser_feeds import selection
from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import StateError
from collect.industry_ai.ocr import PictureRead, read_one

METHOD = "browser_feeds.pictures/1"
#: A status a later run may try again.
RETRY = ("failed", "over_cap")


def first_link(post: dict[str, Any]) -> str | None:
    links = (post.get("media") or {}).get("photo_links") or []
    return links[0] if links else None


def candidates(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Organic posts with a picture link, not yet read to a final answer."""
    return [
        p
        for p in posts
        if selection.organic(p)
        and p.get("text") is not None
        and first_link(p) is not None
        and (p.get("picture") is None or p["picture"]["status"] in RETRY)
    ]


def size_of(link: str) -> str | None:
    """X's size name in the link (`name=small`), so the measure can say which sizes read."""
    return (parse_qs(urlparse(link).query).get("name") or [None])[0]


def kept_words(picture: dict[str, Any], min_confidence: int) -> list[str]:
    """The words Tesseract read at `min_confidence` or above."""
    words = (picture.get("text") or "").split()
    conf = picture.get("confidence") or []
    if len(words) != len(conf):
        raise StateError("picture words and confidences do not line up; re-read the picture")
    return [w for w, c in zip(words, conf, strict=True) if c >= min_confidence]


def would_be(
    post: dict[str, Any], platform: str, keywords: set[str], sel, min_confidence: int
) -> dict[str, Any] | None:
    """Round 1 on caption + the picture's kept words, beside Round 1 on the
    caption alone. None when the picture gave no kept word. Never written to
    the post's `selection`."""
    pic = post.get("picture") or {}
    if pic.get("status") != "ok":
        return None
    words = kept_words(pic, min_confidence)
    if not words:
        return None
    caption = selection.as_video(post, platform, sel, set(), set())
    probe = dict(post, text=f"{post.get('text') or ''}\n{' '.join(words)}".strip())
    with_picture = selection.as_video(probe, platform, sel, set(), set())
    before = selection.round1(caption, keywords, sel)[1]
    after = selection.round1(with_picture, keywords, sel)[1]
    return {
        "round1": after,
        "round1_caption_only": before,
        "changed": after != before,
        "kept_words": len(words),
    }


def relabel(rec: dict[str, Any], keywords: set[str], sel, min_confidence: int) -> None:
    """Recompute every post's `picture.would_be` and the session's summary; run
    after the keywords change, since what the picture would change may have moved."""
    for p in rec["posts"]:
        if p.get("picture") is not None:
            p["picture"]["would_be"] = would_be(p, rec["platform"], keywords, sel, min_confidence)
    rec["pictures"] = summary(rec, min_confidence)


def summary(rec: dict[str, Any], min_confidence: int) -> dict[str, Any]:
    """Counts with their denominators (rule 7)."""
    organic = [p for p in rec["posts"] if selection.organic(p) and p.get("text") is not None]
    with_link = [p for p in organic if first_link(p)]
    read = [p for p in with_link if p.get("picture")]
    ok = [p for p in read if p["picture"]["status"] == "ok"]
    changed = [p for p in ok if (p["picture"].get("would_be") or {}).get("changed")]
    return {
        "method": METHOD,
        "min_confidence": min_confidence,
        "organic_posts": len(organic),
        "with_picture_link": len(with_link),
        "status": dict(Counter(p["picture"]["status"] for p in read)),
        "by_size": dict(Counter(p["picture"]["size"] or "unknown" for p in read)),
        "ok_with_kept_words": sum(1 for p in ok if (p["picture"].get("would_be") or {})),
        "would_change_round1": len(changed),
        "would_change": dict(
            Counter(
                f"{p['picture']['would_be']['round1_caption_only']} -> "
                f"{p['picture']['would_be']['round1']}"
                for p in changed
            )
        ),
    }


def _as_dict(r: PictureRead, link: str) -> dict[str, Any]:
    return {
        "status": r.status,
        "size": size_of(link),
        "text": r.text,
        "confidence": list(r.confidence),
        "detail": r.detail,
        "read_at": datetime.now().astimezone().isoformat(),
    }


def read_session(
    cfg: Config,
    plat: Platform,
    rec: dict[str, Any],
    *,
    client,
    gate,
    keywords: set[str],
    reader=read_one,
) -> dict[str, Any]:
    """Read the session's pictures in place and return its summary.

    Refuses before any fetch when Tesseract is missing (rule 12): a run that
    fetched pictures it could not read would record them all as failed."""
    pc = plat.pictures
    if not pc.enabled:
        raise StateError(f"platforms.{plat.key}.pictures.enabled is false")
    todo = candidates(rec["posts"])
    if todo:
        check_reader(cfg)
    for i, p in enumerate(todo):
        link = first_link(p)
        if i >= pc.max_per_session:
            p["picture"] = _as_dict(PictureRead("over_cap"), link)
            continue
        r = reader(
            link,
            client=client,
            gate=gate,
            max_bytes=pc.max_bytes,
            timeout=pc.timeout_seconds,
            tesseract=cfg.tesseract_path,
        )
        p["picture"] = _as_dict(r, link)
    relabel(rec, keywords, cfg.selection, pc.min_confidence)
    return rec["pictures"]


def check_reader(cfg: Config) -> None:
    """Refuse when Tesseract is not where the contract says."""
    if shutil.which(cfg.tesseract_path) is None and not Path(cfg.tesseract_path).is_file():
        raise StateError(f"pictures.tesseract_path {cfg.tesseract_path!r} is not a program here")


def read_with_board_client(
    cfg: Config, plat: Platform, rec: dict[str, Any], *, user_agent: str, keywords: set[str]
) -> dict[str, Any]:
    """read_session with the board's identifying client and robots gate."""
    from collect.adapters.blog.robots import RobotsGate
    from collect.http import build_client

    with build_client(user_agent=user_agent) as client:
        gate = RobotsGate(client, user_agent=user_agent)
        return read_session(cfg, plat, rec, client=client, gate=gate, keywords=keywords)


def report_lines(s: dict[str, Any]) -> list[str]:
    st = ", ".join(f"{k} {v}" for k, v in s["status"].items()) or "none read"
    sizes = ", ".join(f"{k} {v}" for k, v in s["by_size"].items()) or "none"
    change = ", ".join(f"{k}: {v}" for k, v in s["would_change"].items()) or "none"
    return [
        f"pictures: {s['with_picture_link']} of {s['organic_posts']} organic posts had a picture "
        f"link; read: {st}; sizes: {sizes}",
        f"  with words at confidence {s['min_confidence']}+: {s['ok_with_kept_words']}; "
        f"would change Round 1 (SHADOW, not applied): {s['would_change_round1']} ({change})",
    ]
