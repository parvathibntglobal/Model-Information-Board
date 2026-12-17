"""Kite Pulse pieces in the content sections: which pieces, and how they end.

anooj, 2026-12-14: of every five pieces a section writes, one or two are about a
problem the company's product, Kite Pulse, solves, and point the reader to it.
The rule and its numbers are in contract/kite_pulse_mix.yaml (PROPOSED, for
Parvathi's review); this module is the code that checks it. No model is called
(rule 2): the writer proposes a piece, code counts and checks.

Two checks, both run where a section ingests a piece:

* `piece_problems` - one piece's shape. A piece that names Kite Pulse anywhere
  is a Kite Pulse piece, and it must name it ONLY in its closing section, under
  a heading that names it, link the product's address, keep that section within
  `piece.closing_max_share` of its words, and carry no figure there that the
  product overview does not. A piece that never names Kite Pulse has nothing to
  check.
* `window_problem` - the section's mix: over every `window.size` consecutive
  stored pieces, between `window.min` and `window.max` are Kite Pulse pieces.

Each section turns its own format into `Part`s (heading + text, in reading
order) and reads its own stored pieces with `recent` (newest last).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contract" / "kite_pulse_mix.yaml"

#: The product's name as a reader would write it, in any case and spacing:
#: "Kite Pulse", "KitePulse", "kitepulse.com". Matched on the piece's own text.
_NAME = re.compile(r"kite\s*-?\s*pulse", re.I)
#: A figure in prose: 80, 80%, 1.5, 2,000. A version or a date is a figure too,
#: and is held to the same check (it is a claim about the product).
_FIGURE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")

#: Where each section's stored pieces are read, newest first, with the moment each
#: was stored. Rejected, refused and withdrawn pieces are not counted (contract
#: header).
_RECENT = {
    "blogs": (
        "SELECT slug, doc::text, stored_at FROM blog_post "
        "WHERE state IN ('pending', 'approved') ORDER BY stored_at DESC LIMIT %s"
    ),
    "industry_blogs": (
        "SELECT slug, doc::text, stored_at FROM industry_blog_post "
        "WHERE status IN ('pending', 'approved') ORDER BY stored_at DESC LIMIT %s"
    ),
    "news_reports": (
        "SELECT slug, public::text, created_at FROM news_report "
        "WHERE status IN ('proposed', 'approved') ORDER BY created_at DESC LIMIT %s"
    ),
}

#: A recorded skip in a section's sequence (table kite_pulse_skip, migration
#: 20261214T1600). The window counts it toward `min` like a Kite Pulse piece and
#: never toward `max` (Parvathi, #752 review point 4: a skip rather than a weak
#: product piece).
SKIP = "skip"


class MixConfigError(ValueError):
    """contract/kite_pulse_mix.yaml is missing a key or carries a wrong value."""


@dataclass(frozen=True)
class Part:
    """One section of a piece in reading order: its heading ('' for the opening
    before any heading) and its text. A title, standfirst or summary is a Part
    with heading '' placed first, so naming the product there is caught."""

    heading: str
    text: str


def parse_rules(raw: Any) -> dict[str, Any]:
    """Every key required, nothing defaulted (rule 12)."""

    def need(d: Any, key: str, where: str) -> Any:
        if not isinstance(d, dict) or key not in d:
            raise MixConfigError(f"kite_pulse_mix.yaml: `{where}{key}` is required")
        return d[key]

    product = need(raw, "product", "")
    name, url, overview, areas, areas_section = (
        need(product, k, "product.")
        for k in ("name", "url", "overview", "areas", "areas_section")
    )
    host = urlparse(str(url)).hostname or ""
    if not (isinstance(url, str) and url.startswith("https://") and "." in host):
        raise MixConfigError(f"product.url must be an https address, not {url!r}")
    share = need(need(raw, "piece", ""), "closing_max_share", "piece.")
    if not (isinstance(share, (int, float)) and not isinstance(share, bool) and 0 < share < 1):
        raise MixConfigError(f"piece.closing_max_share must be between 0 and 1, not {share!r}")
    window = need(raw, "window", "")
    size, lo, hi = (need(window, k, "window.") for k in ("size", "min", "max"))
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (size, lo, hi)) or not (
        0 <= lo <= hi <= size and size >= 2
    ):
        raise MixConfigError(
            f"window needs whole numbers 0 <= min <= max <= size, size >= 2; "
            f"got size={size!r} min={lo!r} max={hi!r}"
        )
    sections = need(raw, "sections", "")
    if not isinstance(sections, list) or not set(sections) <= set(_RECENT):
        raise MixConfigError(f"sections must be a list from {sorted(_RECENT)}, not {sections!r}")
    return {
        "name": str(name),
        "url": url,
        "domain": host.removeprefix("www."),
        "overview": str(overview),
        "areas": str(areas),
        "areas_section": str(areas_section),
        "closing_max_share": float(share),
        "size": size,
        "min": lo,
        "max": hi,
        "sections": tuple(sections),
    }


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    return parse_rules(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def overview_text() -> str:
    """The product overview, the only source of product claims. A missing file
    raises: a piece cannot be checked against a source that is not there."""
    path = ROOT / rules()["overview"]
    if not path.is_file():
        raise MixConfigError(f"the product overview is missing: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8")


def applies(section: str) -> bool:
    return section in rules()["sections"]


def names_product(text: str) -> bool:
    return bool(_NAME.search(text or ""))


#: `_NAME` for a SQL `~*` match, where a query reads only part of a stored piece.
#: The same pattern: tests/test_kite_pulse_mix.py pins that the two agree.
NAME_SQL = _NAME.pattern


def is_piece(obj: Any) -> bool:
    """Is this stored piece (a dict as stored, any shape) a Kite Pulse piece? The
    same test the window counts with: its text names the product anywhere. This is
    the `kite_pulse` flag every payload carries, so the page can say so BEFORE the
    piece is read (Parvathi, #752 review point 1)."""
    import json

    return names_product(json.dumps(obj, ensure_ascii=False, default=str))


def _words(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def piece_problems(
    parts: list[Part], *, overview: str | None = None, r: dict[str, Any] | None = None
) -> tuple[bool, list[str]]:
    """(is it a Kite Pulse piece, what is wrong with its shape)."""
    r = r or rules()
    named = [i for i, p in enumerate(parts) if names_product(p.heading) or names_product(p.text)]
    if not named:
        return False, []
    problems: list[str] = []
    last = len(parts) - 1
    closing = parts[last]
    name = r["name"]
    if not names_product(closing.heading):
        problems.append(
            f"a {name} piece ends with one section whose heading names {name}; "
            f"this one's last heading is {closing.heading!r}"
        )
    early = [i for i in named if i != last]
    if early:
        where = ", ".join(repr(parts[i].heading or "the opening") for i in early)
        problems.append(
            f"{name} is named only in the closing section, after the problem is told; "
            f"it is also named in: {where}"
        )
    if r["domain"] not in closing.text.lower():
        problems.append(f"the closing section gives the product's address, {r['domain']}")
    total = sum(_words(p.heading) + _words(p.text) for p in parts)
    own = _words(closing.heading) + _words(closing.text)
    if total and own / total > r["closing_max_share"]:
        problems.append(
            f"the {name} section is {own} of the piece's {total} words; at most "
            f"{r['closing_max_share']:.0%} - the piece is about the problem"
        )
    source = overview if overview is not None else overview_text()
    figures = re.sub(r"(?<=\d),(?=\d{3})", "", source)
    unknown = sorted(
        {
            f
            for f in _FIGURE.findall(closing.heading + " " + closing.text)
            if not re.search(rf"(?<![\d.]){re.escape(f.replace(',', ''))}(?!\d)", figures)
        }
    )
    if unknown:
        problems.append(
            f"figures in the {name} section that the product overview does not give: "
            f"{', '.join(unknown)} ({r['overview']})"
        )
    return True, problems


def window_problem(
    recent: list[bool | str], is_kp: bool, section: str, *, r: dict[str, Any] | None = None
) -> str | None:
    """Would storing this piece break the section's mix? `recent` is the
    section's sequence, newest LAST: True for a Kite Pulse piece, False for any
    other, SKIP for a recorded skip. Only the last size-1 are read. A skip counts
    toward `min` and never toward `max`."""
    r = r or rules()
    size, lo, hi, name = r["size"], r["min"], r["max"], r["name"]
    before = recent[-(size - 1) :] if size > 1 else []
    kp = sum(1 for x in before if x is True)
    skips = sum(1 for x in before if x == SKIP)
    if kp + int(is_kp) > hi:
        return (
            f"{section}: this would be {kp + int(is_kp)} {name} pieces in the last {size}; at "
            f"most {hi} (contract/kite_pulse_mix.yaml). Write it without {name}, or wait"
        )
    if not is_kp and len(before) == size - 1 and kp + skips < lo:
        return (
            f"{section}: the last {size - 1} stored pieces have {kp} {name} piece(s) and no "
            f"recorded skip, so this one must be a {name} piece to keep {lo}-{hi} in every "
            f"{size} (contract/kite_pulse_mix.yaml). If no source shows an honest bridge, "
            f"do not stretch one: record a skip (scripts/kite_pulse_skip.py) and say why"
        )
    return None


def slot(recent: list[bool], section: str, *, r: dict[str, Any] | None = None) -> str:
    """What the NEXT piece may be, for a writing pack: 'must', 'may' or 'must not'."""
    must_not = window_problem(recent, True, section, r=r) is not None
    must = window_problem(recent, False, section, r=r) is not None
    return "must" if must else "must not" if must_not else "may"


def recent(conn, section: str, *, skip_slug: str | None = None) -> list[bool | str]:
    """The section's sequence, newest LAST: each stored piece as Kite Pulse (True)
    or not (False), and each recorded skip as SKIP, in the order they were stored.
    A piece being stored again under its own slug is left out of its own window."""
    size = rules()["size"]
    rows = conn.execute(_RECENT[section], (size + 1,)).fetchall()
    seq = [(at, names_product(text or "")) for slug, text, at in rows if slug != skip_slug]
    seq += [(at, SKIP) for (at,) in conn.execute(
        "SELECT at FROM kite_pulse_skip WHERE section = %s ORDER BY at DESC LIMIT %s",
        (section, size),
    ).fetchall()]
    # Newest first, then the last size-1 kept, then newest last. A skip and a piece
    # stored in the same instant keep the piece first (a skip is recorded after).
    seq.sort(key=lambda e: (e[0], e[1] == SKIP), reverse=True)
    return [flag for _, flag in reversed(seq[: size - 1])]


class SkipRefused(ValueError):
    """A skip was asked for where the next piece need not be a Kite Pulse piece."""


def record_skip(conn, section: str, *, reason: str, by: str) -> int:
    """Record that the section's next Kite Pulse slot is skipped, and why. Refused
    unless the next piece MUST be a Kite Pulse piece: a skip is the alternative to
    a stretched product piece, not a way to write fewer. Returns the row's id."""
    if not applies(section):
        raise SkipRefused(f"{section} is not in contract/kite_pulse_mix.yaml `sections`")
    if not (reason or "").strip() or not (by or "").strip():
        raise SkipRefused("a skip says why, and who skipped")
    which = slot(recent(conn, section), section)
    if which != "must":
        raise SkipRefused(
            f"{section}: the next piece {which} be a {rules()['name']} piece, so there is "
            f"nothing to skip"
        )
    (sid,) = conn.execute(
        "INSERT INTO kite_pulse_skip (section, reason, skipped_by) VALUES (%s, %s, %s) "
        "RETURNING id",
        (section, reason.strip(), by.strip()),
    ).fetchone()
    return sid


def skips(conn, section: str, limit: int) -> list[tuple]:
    """The section's recorded skips, newest first: (id, at, reason, skipped_by)."""
    return conn.execute(
        "SELECT id, at, reason, skipped_by FROM kite_pulse_skip WHERE section = %s "
        "ORDER BY at DESC LIMIT %s",
        (section, limit),
    ).fetchall()


def brief(section: str, which: str) -> str:
    """The instruction a writing pack carries for its next piece."""
    r = rules()
    name, domain = r["name"], r["domain"]
    head = (
        f"{name.upper()} SLOT ({section}; contract/kite_pulse_mix.yaml): {r['min']}-{r['max']} "
        f"of every {r['size']} pieces here are {name} pieces. This one "
    )
    if which == "must not":
        return head + f"MUST NOT name {name} anywhere."
    body = (
        f"reaches {name} by a sourced bridge: it is about its own subject, told from the "
        f"sources like any other piece, and one sentence, citing a source that shows the link, "
        f"ties that subject to an area {name} covers (for example team plan limits, AI spend, "
        f"shared seats, where AI-assisted work stalls, knowledge that leaves with a person, "
        f"project status, AI-written changes nobody checked; the full list is in "
        f"{r['areas']}, section \"{r['areas_section']}\"). It may open on a general subject, a "
        f"solution or a "
        f"result. It ENDS with one section whose heading names {name}, at most "
        f"{r['closing_max_share']:.0%} of its words, saying how {name} handles that area and "
        f"giving {domain}. That section is the only place {name} is named. Its product facts "
        f"come only from {r['overview']}: every figure in it must appear there. {name} is a "
        f"platform-management system that monitors a team's AI coding platform accounts; "
        f"never call it a coding tool."
    )
    if which == "must":
        return (
            head + "MUST be one, OR the slot is skipped. It " + body
            + f" IF NO SOURCE IN THIS PACK SHOWS AN HONEST BRIDGE TO {name.upper()}, do not "
            f"stretch one to fit: skip the slot instead and say why, with `python "
            f"scripts/kite_pulse_skip.py record --section {section} --reason \"...\" --by "
            f"<you> --dsn <the database the section stores in>`, then write this piece "
            f"without {name}. The window counts a skip; a weak product piece is worse than "
            f"a skip."
        )
    return head + f"MAY be one, if its subject is on {name}'s ground. If it is, it " + body
