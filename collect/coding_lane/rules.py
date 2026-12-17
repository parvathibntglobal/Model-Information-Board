"""The coding lane's rules, as pure functions over one post's text.

No network, no database, no language model (rule 2). Everything tunable comes
from contract/coding_lane.yaml through `config.Config`.

PHASE 0 COMPUTES SIGNALS AND WEIGHS NOTHING. `signals_of` names what code can
see in a post; no signal has a point value yet, and nothing here drops a post.
Points are fitted to anooj's blind labels afterwards (rule 8).
"""

from __future__ import annotations

import re
from bisect import bisect_right
from functools import cache

from collect.coding_lane.config import BesideAI, Config, Platform, Topic

# ── term matching ────────────────────────────────────────────────────────────


def _is_file_term(term: str) -> bool:
    return term.startswith(".") or "/" in term or term.lower().endswith(".md")


@cache
def term_pattern(term: str) -> re.Pattern:
    """A whole-phrase, case-insensitive pattern for one contract term.

    A file term (".cursorrules", "CLAUDE.md", ".cursor/rules") is a literal that may
    follow a path ("~/.claude/CLAUDE.md") but never continues a word ("MYCLAUDE.md")
    and is never followed by a word character ("CLAUDE.mdx"). A phrase term matches
    its words with any run of spaces or hyphens between them."""
    if _is_file_term(term):
        return re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w-])", re.I)
    words = [re.escape(w) for w in term.split()]
    return re.compile(r"(?<![\w-])" + r"[\s-]+".join(words) + r"(?![\w-])", re.I)


#: Dot look-alikes people type so a platform will not turn "CLAUDE.md" into a link:
#: ONE DOT LEADER, FULLWIDTH FULL STOP, HYPHENATION POINT. Seen 2026-12-11 on an X
#: post that wrote "CLAUDE․md" (U+2024). One character for one, so offsets hold.
_DOTS = str.maketrans({"․": ".", "．": ".", "‧": "."})


def has_term(text: str, term: str) -> bool:
    return term_pattern(term).search(text.translate(_DOTS)) is not None


_WORD = re.compile(r"\S+")


def _ambiguous_hit(text: str, word: str, context: tuple[str, ...], window: int) -> bool:
    """True when `word` occurs with one of `context` within `window` words of it.

    `word` may be a phrase: the window counts from its first word backwards and
    from its last word forwards, and the phrase's own words are not searched."""
    text = text.translate(_DOTS)
    spans = [m.span() for m in _WORD.finditer(text)]
    starts = [s for s, _ in spans]
    for m in term_pattern(word).finditer(text):
        # the indexes of the whitespace words holding this occurrence's first and
        # last characters (the same word for a one-word term)
        i = max(0, bisect_right(starts, m.start()) - 1)
        j = max(0, bisect_right(starts, m.end() - 1) - 1)
        lo, hi = max(0, i - window), min(len(spans) - 1, j + window)
        around = text[spans[lo][0] : m.start()] + " " + text[m.end() : spans[hi][1]]
        if any(has_term(around, c) for c in context):
            return True
    return False


def platforms_found(text: str, cfg: Config) -> list[str]:
    """The platform keys a post names, in contract order."""
    return [
        key for key, p in cfg.platforms.items() if _names_platform(text, p, cfg.ambiguous_window)
    ]


def _names_platform(text: str, p: Platform, window: int) -> bool:
    if any(has_term(text, t) for t in p.terms):
        return True
    return any(_ambiguous_hit(text, w, ctx, window) for w, ctx in p.ambiguous.items())


def topic_match(text: str, topic: Topic, platforms: list[str], beside: BesideAI) -> dict:
    """Which of the topic's terms the post carries, and whether that files it.

    `strong` terms file a post alone; `with_platform` terms only in a post that
    names a platform (`platforms` from `platforms_found`), and the topic's
    `beside_ai` terms also in a post where one of `beside.words` is within
    `beside.window` words of the term. Which tier filed a post is not stored: a
    general-word filing shows its terms in `general_terms` either way."""
    strong = [t for t in topic.strong if has_term(text, t)]
    weak = [t for t in topic.with_platform if has_term(text, t)]
    near_ai = any(
        t in weak and _ambiguous_hit(text, t, beside.words, beside.window)
        for t in topic.beside_ai
    )
    return {
        "strong": strong,
        "with_platform": weak,
        "matched": bool(strong) or (bool(weak) and bool(platforms)) or near_ai,
    }


# ── substance signals ────────────────────────────────────────────────────────

#: Every signal name `signals_of` can return. Points, when fitted, may only name these.
SIGNALS = (
    "length_unknown",
    "under_floor",
    "long",
    "code_block",
    "inline_code",
    "specifics",
    "structured",
    "first_hand",
    "listicle",
    "engagement_bait",
    "promo",
    "ai_tells",
    "emoji_heavy",
    "question_open",
)

_FENCE = re.compile(r"```")
_INLINE = re.compile(r"(?<!`)`[^`\n]{1,80}`(?!`)")
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_SPECIFICS = (
    re.compile(r"(?<![\w/])(?:~|\.{1,2})?/?(?:[\w.-]+/)+[\w.-]+"),  # a path
    re.compile(r"\b[\w-]+\.(?:md|mdc|json|ya?ml|toml|py|ts|tsx|js|sh|txt|env)\b", re.I),  # a file
    re.compile(r"(?<!\S)--[a-z][\w-]+"),  # a CLI flag
    re.compile(r"(?<![\w/:.])/[a-z][\w-]{2,}\b"),  # a slash command
    re.compile(r"^\s*[$>] \S", re.M),  # a shell line
)
_HEADING = re.compile(r"^\s{0,3}(#{1,6}\s+\S|\*\*[^*\n]{2,80}\*\*\s*:?\s*$|\d{1,2}[.)]\s+\S)", re.M)
_EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿]")


def word_count(text: str) -> int:
    return len(text.split())


def _indented_run(body: str, need: int) -> bool:
    run = 0
    for line in body.splitlines():
        run = run + 1 if line.startswith(("    ", "\t")) and line.strip() else 0
        if run >= need:
            return True
    return False


@cache
def _compiled(patterns: tuple[str, ...], flags: int = re.I) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p, flags) for p in patterns)


def signals_of(title: str, body: str, platform: str, cfg: Config, *,
               length_known: bool | None = None) -> set[str]:
    """The signals a post shows. `title` and `body` are the post's own words.

    `length_known`: whether `body` is the whole post. The lane's own fetch always says
    (False for a dev.to description or a Hacker News link story whose article was not
    fetched). None means the text came from Industry AI's store, where the contract's
    `stored_length_unknown` platforms hold a description, not the post."""
    s = cfg.signals
    text = f"{title}\n{body}".strip()
    out: set[str] = set()

    words = word_count(text)
    if length_known is None:
        length_known = platform not in s["stored_length_unknown"]
    if not length_known:
        out.add("length_unknown")  # rule 6: what we store is not the post's length
    elif words < s["words_floor"]:
        out.add("under_floor")
    elif words >= s["words_long"]:
        out.add("long")

    if _FENCE.search(body) or _indented_run(body, s["indented_code_lines"]):
        out.add("code_block")
    if len(_INLINE.findall(body)) >= s["inline_code_spans"]:
        out.add("inline_code")
    bare = _URL.sub(" ", text)
    specifics = {m.group(0).strip().lower() for p in _SPECIFICS for m in p.finditer(bare)}
    if len(specifics) >= s["specifics_min"]:
        out.add("specifics")
    if len(_HEADING.findall(body)) >= s["structure_min"]:
        out.add("structured")

    if re.search(s["first_hand"], text, re.I):
        out.add("first_hand")
    opening = title.strip() or body.strip().split("\n", 1)[0]
    if re.search(s["listicle"], opening, re.I):
        out.add("listicle")
    if any(p.search(text) for p in _compiled(tuple(s["engagement_bait"]))):
        out.add("engagement_bait")
    if any(p.search(text) for p in _compiled(tuple(s["promo"]))):
        out.add("promo")
    tells = sum(1 for p in _compiled(tuple(s["ai_tells"])) if p.search(text))
    if tells >= s["ai_tells_min"]:
        out.add("ai_tells")
    if len(_EMOJI.findall(text)) >= s["emoji_heavy"]:
        out.add("emoji_heavy")
    if re.search(s["question_open"], opening, re.I):
        out.add("question_open")

    assert out <= set(SIGNALS), out - set(SIGNALS)
    return out
