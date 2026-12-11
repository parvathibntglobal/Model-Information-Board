"""Load contract/coding_lane.yaml. Every key is required and an unknown key is
refused (rule 12): a missing setting must fail here, never fall back to a value
that looks right."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

CONTRACT = Path(__file__).resolve().parents[2] / "contract" / "coding_lane.yaml"

_TOP = {
    "version",
    "status",
    "proposed_on",
    "proposed_by",
    "pipeline_version",
    "ambiguous_window",
    "platforms",
    "topics",
    "signals",
}
_PLATFORM = {"name", "group", "terms"}
_PLATFORM_OPTIONAL = {"ambiguous"}
_GROUPS = {"kite_pulse", "other"}
_TOPIC = {"name", "strong", "with_platform"}
_SIGNALS = {
    "stored_length_unknown",
    "words_floor",
    "words_long",
    "indented_code_lines",
    "inline_code_spans",
    "specifics_min",
    "structure_min",
    "emoji_heavy",
    "ai_tells_min",
    "ai_tells",
    "first_hand",
    "listicle",
    "engagement_bait",
    "promo",
    "question_open",
}
_PATTERN_LISTS = ("ai_tells", "engagement_bait", "promo")
_PATTERNS = ("first_hand", "listicle", "question_open")


class ContractError(ValueError):
    """The contract file is missing a key, has an unknown one, or a bad value."""


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    group: str
    terms: tuple[str, ...]
    #: ordinary-word name -> the context words that make it this platform
    ambiguous: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class Topic:
    key: str
    name: str
    strong: tuple[str, ...]
    with_platform: tuple[str, ...]


@dataclass(frozen=True)
class Config:
    pipeline_version: str
    ambiguous_window: int
    platforms: dict[str, Platform]
    topics: dict[str, Topic]
    signals: dict


def _keys(where: str, got: dict, required: set, optional: set = frozenset()) -> None:
    missing = required - set(got)
    unknown = set(got) - required - set(optional)
    if missing:
        raise ContractError(f"{where}: missing {sorted(missing)}")
    if unknown:
        raise ContractError(f"{where}: unknown {sorted(unknown)}")


def _words(where: str, values) -> tuple[str, ...]:
    if (
        not isinstance(values, list)
        or not values
        or not all(isinstance(v, str) and v.strip() for v in values)
    ):
        raise ContractError(f"{where}: must be a non-empty list of strings")
    return tuple(v.strip() for v in values)


def load(path: Path = CONTRACT) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _keys("coding_lane", raw, _TOP)

    platforms = {}
    for key, p in raw["platforms"].items():
        _keys(f"platforms.{key}", p, _PLATFORM, _PLATFORM_OPTIONAL)
        if p["group"] not in _GROUPS:
            raise ContractError(f"platforms.{key}.group: {p['group']!r} not in {sorted(_GROUPS)}")
        amb = {
            w: _words(f"platforms.{key}.ambiguous.{w}", ctx)
            for w, ctx in (p.get("ambiguous") or {}).items()
        }
        platforms[key] = Platform(
            key, p["name"], p["group"], _words(f"platforms.{key}.terms", p["terms"]), amb
        )

    topics = {}
    for key, t in raw["topics"].items():
        _keys(f"topics.{key}", t, _TOPIC)
        topics[key] = Topic(
            key,
            t["name"],
            _words(f"topics.{key}.strong", t["strong"]),
            _words(f"topics.{key}.with_platform", t["with_platform"]),
        )

    sig = raw["signals"]
    _keys("signals", sig, _SIGNALS)
    for name in _PATTERN_LISTS:
        for pat in _words(f"signals.{name}", sig[name]):
            _compiles(f"signals.{name}", pat)
    for name in _PATTERNS:
        _compiles(f"signals.{name}", sig[name])
    for name in (
        "words_floor",
        "words_long",
        "indented_code_lines",
        "inline_code_spans",
        "specifics_min",
        "structure_min",
        "emoji_heavy",
        "ai_tells_min",
    ):
        if not isinstance(sig[name], int) or isinstance(sig[name], bool) or sig[name] < 1:
            raise ContractError(f"signals.{name}: must be a positive whole number")
    if not isinstance(raw["ambiguous_window"], int) or raw["ambiguous_window"] < 1:
        raise ContractError("ambiguous_window: must be a positive whole number")

    return Config(raw["pipeline_version"], raw["ambiguous_window"], platforms, topics, sig)


def _compiles(where: str, pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as e:
        raise ContractError(f"{where}: {pattern!r} does not compile: {e}") from e
