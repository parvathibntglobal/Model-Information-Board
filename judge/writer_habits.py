"""Writer habits refused in our own words: contract/writer_habits.yaml.

Read by two checks, so a blog post and a news report are held to one list:
generate_sample_blogs.py (`check`) and judge/news_reports.py (`check`, part
"habits"). Each calls `prose_problems` per field and `piece_problems` once over
all of them, and gets the reasons, never a corrected text (rule 12).
`advisory_problems` reports the `advisory` patterns, which refuse nothing: the
blog check prints them as style lines and the news check stores them as advice
beside its parts (rule 8, Parvathi's #853 review). The
contract file records what each pattern matched on our stored writing, and why
the handover's other candidates are not listed.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

CONTRACT = Path(__file__).resolve().parent.parent / "contract" / "writer_habits.yaml"

# A source's own words inside our text: «...» in a blog post. They keep
# whatever punctuation the source wrote.
_QUOTED = re.compile(r"«[^»]*»")


def load(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """The contract, validated and compiled. Nothing is defaulted (rule 12): a
    missing block or a bad pattern raises."""
    if raw is None:
        raw = yaml.safe_load(CONTRACT.read_text("utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("contract/writer_habits.yaml: not a mapping")
    tl = raw.get("title_label")
    if not isinstance(tl, dict) or not tl.get("pattern") or not tl.get("why"):
        raise ValueError("contract/writer_habits.yaml: title_label needs pattern and why")
    phrases = raw.get("phrases")
    if not isinstance(phrases, list) or not phrases:
        raise ValueError("contract/writer_habits.yaml: phrases must be a non-empty list")
    for p in phrases:
        if not isinstance(p, dict) or not p.get("pattern") or not p.get("why"):
            raise ValueError(f"contract/writer_habits.yaml: a phrase needs pattern and why: {p!r}")
    dash = raw.get("long_dash")
    ok = isinstance(dash, dict) and isinstance(dash.get("refused"), bool) and dash.get("why")
    if not ok:
        raise ValueError(
            "contract/writer_habits.yaml: long_dash needs refused (true/false) and why"
        )
    advisory = raw.get("advisory")
    if not isinstance(advisory, list):
        raise ValueError("contract/writer_habits.yaml: advisory must be a list (empty for none)")
    for a in advisory:
        if not isinstance(a, dict) or not a.get("pattern") or not a.get("why"):
            raise ValueError(
                f"contract/writer_habits.yaml: an advisory line needs pattern and why: {a!r}"
            )
    capped = raw.get("capped")
    if not isinstance(capped, list):
        raise ValueError("contract/writer_habits.yaml: capped must be a list (empty for none)")
    for c in capped:
        ok = (isinstance(c, dict) and c.get("pattern") and c.get("why")
              and isinstance(c.get("max"), int) and not isinstance(c.get("max"), bool)
              and c["max"] >= 0)
        if not ok:
            raise ValueError(
                "contract/writer_habits.yaml: a capped phrase needs pattern, why and "
                f"max >= 0: {c!r}"
            )
    return {
        "title": (re.compile(tl["pattern"], re.I), tl["why"]),
        "phrases": [(re.compile(p["pattern"], re.I), p["why"]) for p in phrases],
        "dash": dash["why"] if dash["refused"] else None,
        "advisory": [(re.compile(a["pattern"], re.I), a["why"]) for a in advisory],
        "capped": [(re.compile(c["pattern"], re.I), c["max"], c["why"]) for c in capped],
    }


@lru_cache(maxsize=1)
def _rules() -> dict[str, Any]:
    return load()


def title_problems(title: str, rules: dict[str, Any] | None = None) -> list[str]:
    """Why a title is refused: a label before it, or any prose habit."""
    r = rules or _rules()
    pat, why = r["title"]
    out = [why] if pat.search(title or "") else []
    return out + prose_problems(title, r)


def prose_problems(text: str, rules: dict[str, Any] | None = None) -> list[str]:
    """Why a piece of our prose is refused. Text inside «» is a source's and
    is not read."""
    r = rules or _rules()
    own = _QUOTED.sub(" ", text or "")
    out = [f"{why} ({m.group(0).strip()!r})" for pat, why in r["phrases"] if (m := pat.search(own))]
    if r["dash"] and "\u2014" in own:
        out.append(r["dash"])
    return out


def advisory_problems(text: str, rules: dict[str, Any] | None = None) -> list[str]:
    """What a piece of our prose shows from the `advisory` list: reported, never
    a refusal. Text inside «» is a source's and is not read."""
    r = rules or _rules()
    own = _QUOTED.sub(" ", text or "")
    return [
        f"{why} ({m.group(0).strip()!r})" for pat, why in r["advisory"] if (m := pat.search(own))
    ]


def piece_problems(texts: list[str], rules: dict[str, Any] | None = None) -> list[str]:
    """Why a WHOLE piece is refused: a capped phrase used more often than its
    `max`, counted over every text given (the same fields `prose_problems`
    reads, one call per piece). Text inside «» is a source's and is not read."""
    r = rules or _rules()
    own = [_QUOTED.sub(" ", t or "") for t in texts]
    out = []
    for pat, cap, why in r["capped"]:
        n = sum(len(pat.findall(t)) for t in own)
        if n > cap:
            out.append(f"{why} ({n} times; at most {cap})")
    return out
