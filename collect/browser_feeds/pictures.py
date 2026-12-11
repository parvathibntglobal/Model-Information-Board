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
the post's words by retention. They change NO tier: what the tier WOULD be
with the picture's words (each word under `min_confidence` left out) is
recorded as `picture.would_be`, so a person can check those posts against
their pictures before picture words may count (rule 8).

A picture is read once. A later run reads only posts with no `picture` yet,
or whose read may pass (`failed`, `over_cap`).
"""

from __future__ import annotations

import copy
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from collect.browser_feeds import relevance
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
        if p.get("promoted") is not True
        and (p.get("relevance") or {}).get("tier") not in (None, "ad")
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
    post: dict[str, Any], rules_cfg, priority: tuple[str, ...], makers, min_confidence: int
) -> dict[str, Any] | None:
    """The post's label if its words were caption + the picture's kept words.
    None when the picture gave no kept word. Never written to `relevance`.

    THE NAME MATCH READS THE CAPTION ONLY. A person's own name printed in
    their picture (a thumbnail title, a watermark) is not the account naming
    its own product: on 2026-12-09 it would have turned a person's video
    thumbnail into a "maker" post. So a maker found by name in the picture's
    words alone is not applied; `name_in_picture` records that it was there.
    The kept maker list and the "names other models" exemption still apply."""
    pic = post.get("picture") or {}
    if pic.get("status") != "ok":
        return None
    words = kept_words(pic, min_confidence)
    if not words:
        return None
    probe = copy.deepcopy(post)
    probe["text"] = f"{post.get('text') or ''}\n{' '.join(words)}".strip()
    label = relevance.label_post(probe, rules_cfg, priority, makers)
    name_in_picture = None
    caption_maker = post["relevance"].get("maker")
    if label.get("tier") == "maker" and label["maker"].get("by") == "name" and not caption_maker:
        name_in_picture = label["maker"].get("match")
        label = {**label, "tier": label["ai_tier"]}
    return {
        "tier": label.get("tier"),
        "content_type": label.get("content_type"),
        "domains": label.get("domains", []),
        "changed": label.get("tier") != post["relevance"].get("tier"),
        "kept_words": len(words),
        "name_in_picture": name_in_picture,
        # The maker exemption: the picture names other models or products.
        "names_others": (label.get("maker_check") or {}).get("names_others"),
    }


def relabel(rec: dict[str, Any], rules_cfg, priority, makers, min_confidence: int) -> None:
    """Recompute every post's `picture.would_be` and the session's summary; run
    after any relabel, since a tier the picture would change may have moved."""
    for p in rec["posts"]:
        if p.get("picture") is not None:
            p["picture"]["would_be"] = would_be(p, rules_cfg, priority, makers, min_confidence)
    rec["pictures"] = summary(rec, min_confidence)


def summary(rec: dict[str, Any], min_confidence: int) -> dict[str, Any]:
    """Counts with their denominators (rule 7)."""
    organic = [p for p in rec["posts"] if p.get("promoted") is not True and p.get("relevance")]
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
        "would_change_tier": len(changed),
        "would_change": dict(
            Counter(
                f"{p['relevance']['tier']} -> {p['picture']['would_be']['tier']}" for p in changed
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
    rules_cfg,
    makers,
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
    relabel(rec, rules_cfg, cfg.priority_types, makers, pc.min_confidence)
    return rec["pictures"]


def check_reader(cfg: Config) -> None:
    """Refuse when Tesseract is not where the contract says."""
    if shutil.which(cfg.tesseract_path) is None and not Path(cfg.tesseract_path).is_file():
        raise StateError(f"pictures.tesseract_path {cfg.tesseract_path!r} is not a program here")


def read_with_board_client(
    cfg: Config, plat: Platform, rec: dict[str, Any], *, user_agent: str, rules_cfg, makers
) -> dict[str, Any]:
    """read_session with the board's identifying client and robots gate."""
    from collect.adapters.blog.robots import RobotsGate
    from collect.http import build_client

    with build_client(user_agent=user_agent) as client:
        gate = RobotsGate(client, user_agent=user_agent)
        return read_session(
            cfg, plat, rec, client=client, gate=gate, rules_cfg=rules_cfg, makers=makers
        )


def report_lines(s: dict[str, Any]) -> list[str]:
    st = ", ".join(f"{k} {v}" for k, v in s["status"].items()) or "none read"
    sizes = ", ".join(f"{k} {v}" for k, v in s["by_size"].items()) or "none"
    change = ", ".join(f"{k}: {v}" for k, v in s["would_change"].items()) or "none"
    return [
        f"pictures: {s['with_picture_link']} of {s['organic_posts']} organic posts had a picture "
        f"link; read: {st}; sizes: {sizes}",
        f"  with words at confidence {s['min_confidence']}+: {s['ok_with_kept_words']}; "
        f"would change tier (SHADOW, not applied): {s['would_change_tier']} ({change})",
    ]
