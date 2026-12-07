"""THE SHOW BAR (iai-15, anooj 2026-12-04): a kept post's points, from code only.

A kept post scores points for what code can see in it: its type, its length, whether
it carries figures, whether it opens with a question, its platform. The points live in
`contract/industry_ai.yaml` (`score.points`, rule 5) and none has a default here (rule
12). A post whose points are below `score.bar` carries the flag `below_score_bar`. It
stays kept and counted (rule 4); the AI in industries pages do not list it, and say how
many they leave out (no tab of its own since 2026-12-07, anooj). NO PUBLIC PAGE IS
GATED BY IT YET (anooj, 2026-12-07, #719 review): community trends and the News page
read the flag only once a fresh labelled pool has checked
the shipped points, which so far are measured in sample only (below).

THE SCORE IS NEVER STORED AND REACHES NO PAGE (rule 3): it is computed here, compared
with the bar and discarded. Only the flag is kept, and the pages say in words what the
bar rewards.

WHY THESE SIGNALS. Each was measured against anooj's hand labels ("would a reader want
it?") on the 446 kept posts among 499 labelled in three pools (2026-11-29, 12-01,
12-04), not against a guess. The
points are a logistic fit rounded to half log-odds units, on all 446: so their own
effect is measured IN SAMPLE only (bar 0: 80 of the 12-04 pool's 149 kept posts pass,
50 of them wanted). The METHOD was checked out of sample with a different pair, points
fitted on the 11-29 and 12-01 pools at bar +1, on the 12-04 pool: 79 pass, 46 wanted
(58%), catching 46 of the 64 wanted posts, against the type rule's 43 and 26 (60%). So
the method shows more wanted posts at about the same share, and it is no cleaner.
docs/measurements/iai-score-bar-2026-12-04.md.

No language model takes part (rule 2): every signal below is a pattern or a count.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Every signal the code can compute. The contract gives each one it uses a point
#: value; a name the code does not compute is refused (config.py `_score`).
SIGNALS = (
    "type_news", "type_tool_or_product", "type_research", "type_how_to", "type_use_case",
    "words_under_60", "words_200_plus", "two_numbers", "generic_ai_only",
    "opens_with_a_question", "link_post", "three_emoji",
    "platform_hackernews", "platform_bluesky", "platform_github", "platform_instagram",
)

#: A figure: a number, with an optional unit or sign. "2 hours", "40%", "$12M", "1.5x".
#: ⚠ NOT A QUANTITY CHECK (rule 12's `_HAS_QUANTITY` lesson): a model's version counts
#: too ("GPT-5.6 and Claude 4" is two numbers). Its point was fitted with it counting
#: that way, so it is a weight measured as it behaves, never read as "has a figure".
_NUMBER = re.compile(r"\b\d[\d,.]*\s*(%|x|ms|s|hours?|days?|weeks?|minutes?|k|m|\$)?", re.I)
#: A question in the opening: a question word and a "?" within its first 300 characters.
_QUESTION_OPEN = re.compile(
    r"^\s*(how|what|why|which|does|do|is|are|can|could|should|would|has|have|anyone|any|"
    r"is there|has anyone|did|where|who)\b[^\n]{0,200}\?", re.I)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def signals_of(text: str, *, platform: str, content_type: str | None,
               flags: Iterable[str], media_kind: str | None,
               words_under_60_skip: Iterable[str]) -> set[str]:
    """The signals a kept post shows. `text` is the author's own words (`Item.text`).

    `words_under_60_skip` (contract `score.words_under_60_skip`, no default): platforms
    whose stored text is not the post's length - a Dev.to article is stored as its
    title and description only - so the short-post signal is not counted for them."""
    words = len(text.split())
    first_line = text.split("\n", 1)[0].rstrip()
    out = set()
    if content_type and f"type_{content_type}" in SIGNALS:
        out.add(f"type_{content_type}")
    if words < 60 and platform not in set(words_under_60_skip):
        out.add("words_under_60")
    if words >= 200:
        out.add("words_200_plus")
    if len(_NUMBER.findall(text)) >= 2:
        out.add("two_numbers")
    if "generic_ai_only" in set(flags):
        out.add("generic_ai_only")
    if first_line.endswith("?") or _QUESTION_OPEN.search(text[:300]):
        out.add("opens_with_a_question")
    if media_kind == "link":
        out.add("link_post")
    if len(_EMOJI.findall(text)) >= 3:
        out.add("three_emoji")
    if f"platform_{platform}" in SIGNALS:
        out.add(f"platform_{platform}")
    return out


def below_bar(signals: set[str], score: dict) -> bool:
    """True when the points of `signals` are under `score["bar"]`. The sum is not
    returned: nothing outside this function may hold it (rule 3)."""
    return sum(score["points"].get(s, 0) for s in signals) < score["bar"]
