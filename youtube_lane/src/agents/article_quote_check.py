"""Quote check for lane articles (LANE RULE, anooj 2026-12-14; OURS).

Every passage an article presents as a quote must be the video's own caption
text. The writer (a model, or Claude Code by hand) proposes the article; this
code checks it and refuses the article if any quote is not in the captions it
was given. Nothing is corrected: a refused article is not stored.

What counts as a quote:
  - a blockquote line that opens with a quotation mark:  > "..."
  - any "..." or curly-quoted span of 6 or more words, anywhere in the body.
Shorter quoted spans (a term, a product name) are not checked.

The comparison ignores letter case, repeated whitespace, curly versus straight
quotes and apostrophes, and the caption files' speaker-change markers
(">>", and ">> Yeah." style interjections). Anything else must match exactly.

What is NOT checked: whether a quote is attributed to the right person, and
whether the prose around it is faithful. The approver reads for that.
"""

from __future__ import annotations

import re

MIN_WORDS = 6

_INTERJECTION = re.compile(r">>\s*(Yeah|Yes|Okay|Hm+|Correct|Right)\.?\s*(>>)?", re.I)
_QUOTE_CHARS = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
_BLOCKQUOTE = re.compile(r'^\s*>\s*"(.+?)"')
_SPAN = re.compile(r'"([^"\n]+)"')


def norm(text: str) -> str:
    text = _INTERJECTION.sub(" ", text or "")
    text = text.replace(">>", " ").translate(_QUOTE_CHARS)
    return re.sub(r"\s+", " ", text).strip().lower()


def find_quotes(body: str) -> list[str]:
    body = (body or "").translate(_QUOTE_CHARS)
    quotes: list[str] = []
    for line in body.splitlines():
        m = _BLOCKQUOTE.match(line)
        if m and m.group(1) not in quotes:
            quotes.append(m.group(1))
    for m in _SPAN.finditer(body):
        q = m.group(1)
        if len(q.split()) >= MIN_WORDS and q not in quotes:
            quotes.append(q)
    return quotes


def check_quotes(body: str, transcript: str) -> dict[str, object]:
    """Return {"quotes": n, "misses": [quote, ...]}; misses empty means it passed."""
    haystack = norm(transcript)
    quotes = find_quotes(body)
    misses = [q for q in quotes if norm(q) not in haystack]
    return {"quotes": len(quotes), "misses": misses}


__all__ = ["check_quotes", "find_quotes", "norm", "MIN_WORDS"]
