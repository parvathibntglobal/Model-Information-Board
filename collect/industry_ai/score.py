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
bar rewards. Since iai-16 the signals' NAMES are stored too (`score_signals`), for the
"most useful first" order below; their points are not.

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


def below_bar(signals: set[str], score: dict, *, watch_only: bool) -> bool:
    """True when the points of `signals` are under `score["bar"]`. The sum is not
    returned: nothing outside this function may hold it (rule 3).

    `watch_only` (iai-19, no default): a post only the watch lists found does not
    get the points in `score["watch_leaves_out"]` (the platform points: a person
    chose its source). The signals themselves are still stored by name."""
    out = score["watch_leaves_out"] if watch_only else frozenset()
    return sum(score["points"].get(s, 0) for s in signals if s not in out) < score["bar"]


# ── MOST USEFUL FIRST (anooj, 2026-12-07): an ORDER, never a filter ──────────────
#
# anooj's idea for scoring: applied use cases count most; a discussion counts when it
# is a genuine view; a post that only pushes a product, with nothing behind it, counts
# against. Three more signals, read by patterns (rule 2: no model), add to the bar's
# points to ORDER the kept posts a page lists. They hide nothing and change no stored
# label (rule 8: a weight), so no pipeline_version moves with them.
#
# MEASURED ON A BLIND POOL (docs/measurements/iai-score-bar-2026-12-04.md, section 4):
# 150 kept posts from a local harvest of 2026-12-06/07 (Bluesky 71, Reddit 41,
# Hacker News 27, Dev.to 11), labelled by anooj with these patterns frozen first.
# They found 4 of the 11 use cases and 4 of the 15 promotions; of the 21 posts they
# marked as a reasoned view, anooj called 19 a real opinion, experience or evidence.
# As an order over the 83 posts the bar shows there, about 6 use cases reached the
# first 25, against 2 under the bar's points alone, and about 20 wanted posts did,
# against 22. These are pattern reads: they find some use cases and pitches, not all.
#
# THE ORDER IS THE FIRST EXCEPTION TO RULE 3. The pipeline stores the signals' NAMES
# (`iai_item.score_signals`, iai-16); judge/industry_ai/view.py sums the contract's
# points inside the ORDER BY of the Kept tab and selects nothing of it; no payload
# carries a sum, and the page says in words what the order rewards.

#: The signals only the order reads. The contract's `score.order_points` gives each one
#: a whole number; config.py refuses a name outside this tuple.
ORDER_SIGNALS = ("use_case_story", "reasoned_view", "selling_pitch")

_AI_NAMES = (
    r"AI|LLMs?|GPT[-\w.]*|ChatGPT|Claude(?: Code)?|Gemini|Copilot|Grok(?: Bot)?|Cursor|Codex|"
    r"Llama|Mistral|DeepSeek|Qwen|Opus|Sonnet|Lovable|Replit|v0|Perplexity|NotebookLM|n8n|"
    r"Midjourney|Seedance|MiniMax|ElevenLabs|Whisper|agents?|an? (?:AI|LLM) \w+|the agent|my agent")
#: A first-person subject and, within a few words, something done.
_FIRST = re.compile(
    r"\b(I|I'?ve|I'?m|I'?d|we|we'?ve|we'?re|my team|our team|our company|our firm|"
    r"my wife|my husband|"
    r"my (?:boss|client|customer|partner|kid|son|daughter))\b(\W+\w+){0,4}?\W+"
    r"(built|build|building|use[ds]?|using|made|make|making|tried|trying|deployed|automated|automate|"
    r"switched|replaced|cut|saved|shipped|set up|moved|ran|run|running|developed|developing|"
    r"went through|"
    r"started|put|turned|gave|asked|let|had|wrote|created|tested|testing|integrated|migrated|fine-tuned|"
    r"trained|rolled out|handed|spent|steer|check(?:ed)?|feed|fed)\b",
    re.I)
#: AI as the instrument: "with Claude", "asked ChatGPT to", "the agent drafted".
_INSTR = re.compile(
    rf"\b(?:with|using|via|through|in|into|on|from) (?:the help of )?(?:{_AI_NAMES})\b|"
    rf"\b(?:asked|had|got|let|told|gave|use[ds]?|using|feed|fed) (?:{_AI_NAMES}|it)\b"
    rf"\W+(?:\w+\W+){{0,3}}?"
    rf"(?:to|for|as|do|write|build|make|check|draft|turn|review|run|handle|read)\b|"
    rf"\b(?:{_AI_NAMES}) (?:wrote|writes|built|builds|made|makes|did|does|handles|drafted|"
    rf"checks|checked|"
    rf"generated|turned|caught|found|fixed)\b",
    re.I)
#: Someone else's account: "three engineers used Grok to", "the hospital deployed it as".
_THIRD = re.compile(
    rf"\b(?:used|uses|is using|are using|deployed|rolled out) (?:{_AI_NAMES}|it)\b"
    rf"\W+(?:\w+\W+){{0,3}}?"
    r"(?:to|as|for)\b", re.I)
_HOW_I = re.compile(
    r"\bhow (I|we|my team|our team) (use|used|built|automate[ds]?|run|ran|cut|replaced)\b|"
    r"\bwhat (worked|broke|I learned|we learned)\b|"
    r"\b(case study|in production|lessons learned|post-?mortem|months? (of|with)|"
    r"weeks? (of|building|with))\b",
    re.I)
_AI = re.compile(rf"\b(?:{_AI_NAMES}|model|prompt|agentic)\b", re.I)
_REPLY = re.compile(r"^\s*@\w+")
#: A help request or a poll: it asks the reader for something.
_ASKS = re.compile(
    r"\b(any(one|body) (else|know|tried|have|has|using|recommend|got)|"
    r"can (anyone|someone|you guys) help|"
    r"help me|need (help|advice|suggestions)|any (suggestions|recommendations|tips|advice)|"
    r"what do you (think|guys think|all think)|curious (to know|what)|what are your|"
    r"which (one|tool) should|"
    r"should I|I'?m (planning|thinking) (to|of|about) (buy|get|switch)|"
    r"how (do|can|should) (I|we|you)\b|"
    r"why are you using|general opinions|is it (just me|worth))", re.I)
#: The blind test's question opening (the same words as `_QUESTION_OPEN` without "is
#: there" / "has anyone", which `_ASKS` covers).
_QUESTION_HEAD = re.compile(
    r"^\s*(how|what|why|which|does|do|is|are|can|could|should|would|has|have|anyone|any|did|where|who)\b"
    r"[^\n]{0,200}\?", re.I)
_CONNECT = re.compile(
    r"\b(because|but|however|which means|so that|therefore|the problem|the issue|the gap|"
    r"the catch|trade-?offs?|in my experience|I've noticed|I noticed|observations?|"
    r"the real|instead of|rather than|unless|whereas|the difference|in practice|"
    r"the cost|at scale|breaks? down|doesn't scale|the point is)\b", re.I)
_STRUCT = re.compile(r"(^|\n)\s*(-|\*|•|\d+[.)/])\s+\S", re.M)
#: Mainly there to sell: comment-bait, "get it at", discounts, "DM me", publisher plugs.
_PITCH = re.compile(
    r"\bcomment\s+[\"“']?\w+[\"”']?\s+(and|to|for|if)\b|\bcomenta\b|"
    r"\b(see|read|get|grab|download|order|buy) (it|more|yours|your copy|the full \w+)\b"
    r".{0,20}\b(here|at|link|bio)\b|"
    r"\bavailable at\b|\b\d+\s?% off\b|\buse code\b|\bDM (me|us)\b|\blink in (bio|comments)\b|"
    r"\b(sign ?up|join) (now|today|free|the waitlist)\b|\bfree (trial|plan|guide|pack)\b|"
    r"\bbook a (call|demo)\b|\bkey features\b|\btap for\b|\bfollow (me|us) for\b|"
    r"@Packt\w*|\bv/ @\w+|\bI'?ll send it\b|\bsend (it|you) (your way|over)\b",
    re.I | re.S)
#: Mathematical bold/italic letters, used as styling in promotional posts.
_FANCY = re.compile("[\U0001D400-\U0001D7FF]")


def _pitch(text: str, platform: str) -> bool:
    # A Dev.to post is stored with its tags at the end, so its hashtags say nothing.
    hashtags = 0 if platform == "devto" else text.count("#")
    return (bool(_PITCH.search(text)) or len(_FANCY.findall(text)) >= 8
            or (hashtags >= 4 and len(text.split()) < 80))


def _asks(text: str) -> bool:
    head = text[:400]
    return bool(_QUESTION_HEAD.search(head) or _ASKS.search(head)
                or text.split("\n", 1)[0].rstrip().endswith("?"))


def order_signals_of(text: str, *, platform: str, content_type: str | None) -> set[str]:
    """The ORDER's own signals for a kept post. `text` is what a reader of the post
    reads: its words plus any text read from its video or picture.

      use_case_story  someone applied AI to a task: a first-person action with AI as
                      the instrument, a named person's or company's use, or a "how we
                      use it" / "in production" account. Never a question, a short
                      @reply or a pitch.
      reasoned_view   a post the code types as a discussion that argues (connectives)
                      or brings evidence (figures, structure), 60 words or more. A help
                      request counts only when it is detailed (120 words, with figures
                      or structure).
      selling_pitch   mainly there to sell (`_PITCH`, styled bold text, or a hashtag
                      string on a short post)."""
    out = set()
    pitch = _pitch(text, platform)
    if pitch:
        out.add("selling_pitch")
    words = len(text.split())
    short_reply = bool(_REPLY.match(text)) and words < 80
    asks = _asks(text)
    head = text[:800]
    if not (pitch or asks or short_reply) and (
            (_FIRST.search(head) and _INSTR.search(head)) or _THIRD.search(head)
            or (_HOW_I.search(head) and _AI.search(text))):
        out.add("use_case_story")
    if content_type == "discussion" and not (pitch or short_reply) and words >= 60:
        evidence = len(_NUMBER.findall(text)) >= 3 or len(_STRUCT.findall(text)) >= 2
        if (evidence and words >= 120) if asks else (len(_CONNECT.findall(text)) >= 2 or evidence):
            out.add("reasoned_view")
    return out


def reader_text(text: str, media_text: str | None, ocr_text: str | None) -> str:
    """What a reader of the post reads, as the 2026-12-07 blind pool showed it to its
    labeller and its patterns read it: the author's words, then any text that came
    with the video and any read from the picture, each marked."""
    out = text
    if media_text:
        out += f"\n[video text] {media_text.strip()}"
    if ocr_text:
        out += f"\n[picture text] {ocr_text.strip()}"
    return out
