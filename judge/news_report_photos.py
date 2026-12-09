"""Real photographs for the News page's analysis pieces, from Unsplash's
official API (2026-11-30, anooj: no model-generated pictures; "Free photo
library"). PROPOSED with feat/data-representation - CLAUDE.md rule 2, Our reports.

The reporter (Claude Code) searches (`search`), looks at the candidates and
names one photo by id in the report. At ingest code fetches that photo
(`resolve`) and the report shows it as Unsplash's terms ask:

  - HOTLINKED: the page loads the photo from Unsplash's own address; no bytes
    are kept here.
  - CREDITED: "Photo by <photographer> on Unsplash", both linked, each link
    carrying `utm_source` and `utm_medium=referral`.
  - DOWNLOAD RECORDED: the photo's `download_location` is called once when a
    report using it is stored - Unsplash's way of counting a use.

A sponsored result (an advertisement in the search) is never offered. Nothing
here calls a language or image model, and nothing is spent.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlencode

import httpx

API = "https://api.unsplash.com"


class PhotoError(RuntimeError):
    """A photo that could not be found or used, with the reason."""


#: The collector's placeholder markers (collect/http.py PLACEHOLDER_MARKERS),
#: repeated here because judge/ never imports collect/ (tests/test_lane_boundary.py).
_PLACEHOLDERS = (
    "your-contact-url.example",
    "example.com",
    "example.org",
    "localhost",
    "todo",
    "changeme",
)


def _headers() -> dict[str, str]:
    """The key, and the board's identifying User-Agent - refused when empty,
    without a contact URL, or still a placeholder: the collector's NFR-5 rule
    (collect/http.py `assert_identifying_user_agent`), applied on this side."""
    key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        raise PhotoError("UNSPLASH_ACCESS_KEY is not set")
    ua = os.getenv("USER_AGENT", "").strip()
    if not ua:
        raise PhotoError("USER_AGENT is empty; every request carries an identifying one (NFR-5)")
    if "http://" not in ua and "https://" not in ua:
        raise PhotoError("USER_AGENT carries no contact URL (NFR-5)")
    if any(m in ua.lower() for m in _PLACEHOLDERS):
        raise PhotoError("USER_AGENT is still the placeholder (NFR-5)")
    return {"Authorization": f"Client-ID {key}", "Accept-Version": "v1", "User-Agent": ua}


def _get(path: str, settings: dict[str, Any], params: dict | None = None, get=httpx.get):
    r = get(f"{API}{path}", params=params or {}, headers=_headers(), timeout=30)
    if r.status_code != 200:
        raise PhotoError(f"Unsplash answered {r.status_code} for {path}")
    return r.json()


def _utm(url: str, settings: dict[str, Any]) -> str:
    sep = "&" if "?" in url else "?"
    return (
        f"{url}{sep}{urlencode({'utm_source': settings['utm_source'], 'utm_medium': 'referral'})}"
    )


def _shape(p: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    user = p.get("user") or {}
    return {
        "id": p["id"],
        "alt": (p.get("alt_description") or p.get("description") or "").strip(),
        "thumb": (p.get("urls") or {}).get("small"),
        "url": (p.get("urls") or {}).get("regular"),
        "width": p.get("width"),
        "height": p.get("height"),
        "photographer": user.get("name") or user.get("username") or "",
        "photographer_url": _utm(
            (user.get("links") or {}).get("html") or "https://unsplash.com", settings
        ),
        "photo_url": _utm((p.get("links") or {}).get("html") or "https://unsplash.com", settings),
        "download_location": (p.get("links") or {}).get("download_location"),
        "sponsored": bool(p.get("sponsorship")),
    }


def search(query: str, settings: dict[str, Any], *, get=httpx.get) -> list[dict[str, Any]]:
    """Candidates for one query, sponsored results left out."""
    body = _get(
        "/search/photos",
        settings,
        {
            "query": query,
            "per_page": settings["per_page"],
            "orientation": settings["orientation"],
            "content_filter": "high",
        },
        get=get,
    )
    return [
        s
        for s in (_shape(p, settings) for p in body.get("results") or [])
        if not s["sponsored"] and s["url"]
    ]


def resolve(photo_id: str, settings: dict[str, Any], *, get=httpx.get) -> dict[str, Any]:
    """The public form of one chosen photo, and its use recorded with Unsplash."""
    s = _shape(_get(f"/photos/{photo_id}", settings, get=get), settings)
    if s["sponsored"]:
        raise PhotoError(f"photo {photo_id} is a sponsored result")
    if not s["url"] or not s["photographer"]:
        raise PhotoError(f"photo {photo_id} has no address or no photographer to credit")
    if s["download_location"]:
        # Unsplash's terms: a photo used in an app has its download recorded.
        try:
            get(s["download_location"], headers=_headers(), timeout=30)
        except httpx.HTTPError as exc:
            raise PhotoError(f"could not record the photo's use with Unsplash: {exc}") from exc
    return {
        "kind": "photo",
        "provider": "Unsplash",
        "id": s["id"],
        "url": s["url"],
        "alt": s["alt"],
        "credit": {
            "photographer": s["photographer"],
            "photographer_url": s["photographer_url"],
            "photo_url": s["photo_url"],
            "provider_url": _utm("https://unsplash.com/", settings),
        },
    }
