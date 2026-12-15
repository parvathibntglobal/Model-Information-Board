"""The Industry AI agent's rules, as pure functions over one item's text.

No network, no database, no language model. Everything tunable comes from
contract/industry_ai.yaml (`config.Config`); this module only applies it. The
same functions run on a fresh harvest (its new posts only, since 2026-12-14) and on
`--relabel` over stored items, which is how a rule change reaches the whole
collection without a request.

STAGE ORDER, as the pipeline calls them (docs/industry-ai-agent.md §3): window, sieve, [dedupe, in
pipeline.py, across items], filter, label. Every drop names its reason.
"""

from __future__ import annotations

import functools
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache, lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from collect.industry_ai.config import DEFAULT_TYPE, Config, Domain, Terms

#: The key browser feeds give their posts (collect/browser_feeds/tiers.py
#: FEED_QUERY_KEY, "watch:feed:{platform}"): AI Watch's own filing rules leave them be.
FEED_KEY_PREFIX = "watch:feed:"
#: What Reddit puts in place of a post its author or a moderator took away.
REDDIT_GONE = ("[removed]", "[deleted]")

# ── the item ─────────────────────────────────────────────────────────────────


@dataclass
class Item:
    """One harvested post or article: only the ROOT's title and body are read."""

    id: str  # "<platform>:<external_id>"
    platform: str
    external_id: str
    url: str
    title: str
    body: str
    created_at: datetime | None
    author_id: str | None = None
    lang: str | None = None
    engagement: dict = field(default_factory=dict)
    #: The article a post links to, when it links to one (a Reddit link post,
    #: a Hacker News story, a URL in a tweet). Used for cross-platform dedupe.
    link: str | None = None
    #: THE POST THIS ONE REPLIES TO, as an item id ('<platform>:<external_id>'), from
    #: the provider's own field (iai-17): X `replied_to_id`, a Bluesky record's
    #: `reply.parent`, a Hacker News comment's `parent_id`. None = not a reply, or not
    #: recorded (a row stored before iai-17); never read as "not a reply" (rule 6).
    reply_to: str | None = None
    #: A REDDIT POST'S FLAIR as its subreddit set it (`link_flair_text`, iai-17). None
    #: = no flair, or not recorded (stored before iai-17, or not Reddit).
    flair: str | None = None
    #: WHAT REDDIT SAID ABOUT A REMOVED POST (`removed_by_category`, 20261214T1000):
    #: "moderator", "deleted", "reddit"...; '' = Reddit reported it and it is empty
    #: (not removed); None = not reported (the payload has no such field), or not
    #: Reddit. The post's text is kept; `filter_reason` drops on a non-empty value.
    removed_by: str | None = None
    discovery_ref: str | None = None
    domain_hints: set[str] = field(default_factory=set)
    query_keys: set[str] = field(default_factory=set)
    #: When this lane first stored it (`iai_item.first_seen_at`); None for an item
    #: from this run's harvest, not yet stored. The watch window is measured from it.
    first_seen_at: datetime | None = None
    #: What media the post carries (collect/industry_ai/media.py MEDIA_KINDS), from
    #: the provider's own fields; None = not recorded, never "none" (rule 6).
    media_kind: str | None = None
    #: Words the provider sent WITH the post that are not the author's own - alt
    #: text, a quoted post, a crosspost's original (media.MEDIA_TEXT_KINDS, #679
    #: step 1) - and which kinds they are. None / () = none found or not read.
    media_text: str | None = None
    media_text_from: tuple[str, ...] = ()
    #: THE FIRST PICTURE'S LINK, from the provider's own response (media.*_picture,
    #: #679 step 3). For this run's picture-text reader only; NEVER STORED.
    picture_url: str | None = None
    #: TEXT READ FROM THE FIRST PICTURE (collect/industry_ai/ocr.py), in SHADOW MODE:
    #: it decides no label (`ocr.affects_labels: false`), it only sets the flags of
    #: `picture_text_flags`. `ocr_text` is every word Tesseract returned, space
    #: separated, and `ocr_confidence` each word's confidence (0-100) in the same
    #: order, so `ocr.min_confidence` can be set from the shadow week's hand-check
    #: without fetching a picture again. `ocr_status`: None = not tried (rule 6).
    ocr_text: str | None = None
    ocr_confidence: tuple[int, ...] = ()
    ocr_status: str | None = None
    #: How many X posts this one joins (iai-22): the thread's first post and the
    #: author's own replies under it, read from the timeline. 1 for a post on its own;
    #: None where it was not read from a timeline (search, other platforms; rule 6).
    thread_parts: int | None = None

    @property
    def text(self) -> str:
        """The AUTHOR'S words only: what the filters, the type label, the duplicate
        keys and the pages use. See `judged_text` for what the term matching reads."""
        return f"{self.title}\n{self.body}".strip()


def judged_text(item: Item) -> str:
    """The author's words plus the text that came with the media (#679 step 1).

    Read by the AI-term and industry-term matching (`sieve`) and by
    `too_little_to_read`, and by nothing else: a spam or promo filter judges what
    the author wrote, and two people quoting one viral post must not look like
    copies of each other to the duplicate check."""
    return f"{item.text}\n{item.media_text}".strip() if item.media_text else item.text


#: On a post whose outcome the text that came with its media changed, so it can be
#: counted and read before anyone relies on it (rule 8). Two cases, one flag:
#:   LET THROUGH  its AI term, or every industry term it needed, was found only in
#:                `media_text` (`needed_media_text`, set at the sieve);
#:   FILED ELSEWHERE  it passes on its own words, but `media_text` changed its
#:                domains or groups (`media_text_changed_filing`, set at the label;
#:                #680 review, 2026-11-26).
#: AI Watch shows a flagged post's `media_text_from`, so a kept post whose own words
#: show no AI term is not left unexplained.
MEDIA_TEXT_FLAG = "terms_from_media_text"


@dataclass
class Verdict:
    """What the rules made of one item. `reason` is set exactly when dropped."""

    kept: bool
    reason: str | None = None
    flags: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    content_type: str | None = None
    matched_pattern: str | None = None
    stage_guess: str | None = None


# ── text helpers ─────────────────────────────────────────────────────────────

_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z']+")

#: Query parameters that track a click and never change what a page is.
TRACKING_PARAMS = re.compile(
    r"^(utm_\w+|ref|ref_src|ref_url|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|"
    r"si|s|t|cmpid|_hsenc|_hsmi|source|share)$",
    re.IGNORECASE,
)

#: Hosts whose pages are posts, not articles: a link to one is not an article
#: share, so it is not used for cross-platform dedupe.
SOCIAL_HOSTS = (
    "reddit.com",
    "redd.it",
    "x.com",
    "twitter.com",
    "t.co",
    "bsky.app",
    "news.ycombinator.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "tiktok.com",
)

#: A small set of English function words for the language check. Measured
#: nothing yet: a weight-like heuristic, applied only where the platform did
#: not declare a language (docs/industry-ai-agent.md §3 stage 4, rule 8 - checked in the §7 sample).
_EN_STOPWORDS = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "but",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "it",
        "this",
        "that",
        "we",
        "our",
        "you",
        "your",
        "they",
        "their",
        "i",
        "my",
        "as",
        "at",
        "by",
        "from",
        "not",
        "have",
        "has",
        "had",
        "will",
        "can",
        "do",
        "does",
        "about",
        "how",
        "what",
        "which",
        "who",
        "when",
    ]
)


def strip_links(text: str) -> str:
    return _URL.sub(" ", text or "")


def first_link(text: str) -> str | None:
    m = _URL.search(text or "")
    return m.group(0).rstrip(").,;'\"]") if m else None


def canonical_url(url: str | None) -> str | None:
    """The same page, however it was linked: no tracking parameters, lower-case
    host without `www.`, no fragment, no trailing slash. None for no URL."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not TRACKING_PARAMS.match(k)
        ]
    )
    path = parts.path.rstrip("/") or ""
    return urlunsplit(("https", host, path, query, ""))


def is_article_link(url: str | None) -> bool:
    c = canonical_url(url)
    if not c:
        return False
    host = urlsplit(c).netloc
    return not any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def normalized_text(text: str) -> str:
    """For exact-repeat detection: links and punctuation out, case folded."""
    return " ".join(_WORD.findall(strip_links(text).lower()))


# ── term matching ────────────────────────────────────────────────────────────


#: UNBOUNDED (2026-11-27): the terms are a finite list from the contract and the
#: registry. At 4,096 the AI terms (768 since the expansion), every domain's terms
#: and the registry's names could outgrow it, and an evicted pattern is recompiled
#: on every post - a slowdown nothing would report.
@cache
def term_pattern(term: str) -> re.Pattern:
    """A term as whole words; a space, hyphen or underscore inside it matches any
    of the three. Case-insensitive."""
    words = [re.escape(w) for w in re.split(r"[\s\-_]+", term.strip()) if w]
    return re.compile(r"(?<![\w])" + r"[\s\-_]+".join(words) + r"(?![\w])", re.IGNORECASE)


def has_term(text: str, term: str) -> bool:
    return term_pattern(term).search(text) is not None


def remove(text: str, patterns) -> str:
    for p in patterns:
        text = p.sub(" ", text)
    return text


#: What `run.match_strip` can take out before terms are matched (iai-7). An @handle
#: needs no word character before it, so an email address ("a@b.com") is not one.
_HANDLE = re.compile(r"(?<![\w@])@\w[\w.]*")
_HASHTAG = re.compile(r"(?<![\w#])#\w[\w.]*")
_STRIP = {"links": _URL, "handles": _HANDLE, "hashtags": _HASHTAG}


def match_text(text: str, cfg: Config) -> str:
    """The text a post's AI and industry words are matched in: its title and body with
    `run.match_strip` taken out (iai-7, the 2026-11-26 kept-post review). A word inside
    a link or an @handle is not the author writing about it; hashtags stay unless the
    contract lists them, being the author's own topic label."""
    return remove(text, [_STRIP[k] for k in cfg.run["match_strip"]])


@lru_cache(maxsize=8)
def _any_ai_pattern(terms: tuple[str, ...]) -> re.Pattern:
    """Every AI term as one alternation: "names ANY of them" in one search, the same
    answer as asking each `term_pattern` in turn."""
    return re.compile("|".join(term_pattern(t).pattern for t in terms), re.IGNORECASE)


def _filed_by_terms(text: str, m: dict, cfg: Config) -> bool:
    """A watch-only post names an industry WELL ENOUGH to be filed under it (iai-18):
    at least `run.term_filing_min_terms` different terms of it (its own and its
    groups'), and one of them near an AI term (`ai_distance`). A DISTANCE THAT CANNOT
    BE MEASURED DOES NOT FILE (2026-12-14 review): `ai_near_industry` reads it as
    "near" because it only adds a flag; here that default would file the posts this
    rule exists to hold back (rule 12), so such a post stays General AI."""
    terms = sorted({t.lower() for t in [*m["terms"],
                                        *(x for g in m["groups"].values() for x in g)]})
    return (len(terms) >= int(cfg.run["term_filing_min_terms"])
            and ai_distance(text, terms, cfg) is True)


@functools.lru_cache(maxsize=8)
def _credits(patterns: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p, re.I | re.M) for p in patterns)


def made_with_only(item: Item, cfg: Config, *, own: str | None = None,
                   own_terms: list[str] | None = None) -> bool:
    """AI NAMED ONLY AS THE TOOL THAT MADE IT (iai-18, 2026-12-11): the post's own
    words name an AI term, and none is left once its "made with" credits
    (`run.made_with_credit`) are taken out - "A vending machine that sells weather.
    Made with ChatGPT". Read on the author's own words; a flag, never a drop.
    `own` / `own_terms`: the post's own match text and its AI terms, when the caller
    already has them (pipeline.evaluate reads them once for both flags)."""
    text = match_text(item.text, cfg) if own is None else own
    if not (ai_terms_found(text, cfg) if own_terms is None else own_terms):
        return False
    rest = remove(text, list(_credits(tuple(cfg.run["made_with_credit"]))))
    return not ai_terms_found(rest, cfg)


def ai_near_industry(text: str, terms: list[str], cfg: Config) -> bool:
    """`ai_distance`, with "cannot be measured" read as near (see below)."""
    return ai_distance(text, terms, cfg) is not False


def ai_distance(text: str, terms: list[str], cfg: Config) -> bool | None:
    """Whether any of `terms` (a kept post's filed industry words) has an AI term within
    `run.ai_near_industry_words` words of it: True near, False far, None when the
    distance cannot be measured (iai-7: flag `ai_far_from_industry` when False). Read on
    the author's own words (`text`).

    NO EVIDENCE OF FAR IS NOT EVIDENCE OF FAR (rule 6): None, not False, when the
    distance cannot be measured; the flag reads None as near, filing as not filed:
      * a term that cannot be found again (an ambiguous term's spelling);
      * NO AI TERM IN THE AUTHOR'S OWN WORDS (#685 review, point 1): the post's AI term
        was in the text that came with its media (#680: alt text, a quoted post), which
        the sieve reads and this does not. Such a post is already flagged
        `terms_from_media_text`."""
    clean = remove(match_text(text, cfg), cfg.global_exclude)
    any_ai = _any_ai_pattern(cfg.all_ai_terms)
    if not any_ai.search(clean):
        return None
    words = clean.split()
    window = int(cfg.run["ai_near_industry_words"])
    located = False
    for term in terms:
        for m in term_pattern(term).finditer(clean):
            located = True
            i = len(clean[: m.start()].split())
            span = " ".join(words[max(0, i - window): i + len(term.split()) + window])
            if any_ai.search(span):
                return True
    return False if located else None


#: Where in a post a term can be found (iai-17, `term_places`).
TERM_PLACES = ("title", "body", "hashtag", "media")


def term_places(item: Item, terms, cfg: Config) -> dict[str, list[str]]:
    """WHERE EACH MATCHED TERM STANDS (iai-17; the blog review of 2026-12-09 found 13
    of 140 posts filed by an accidental match): in the title, the body, a hashtag, or
    the text that came with the post's media - in `TERM_PLACES` order. Read on the same
    text the sieve read (`match_text`, the global exclusions out), cleaned once per post.

    A TERM THAT CANNOT BE FOUND AGAIN - an ambiguous term matched by a spelling of its
    own - gets an empty list, never a guessed place (rule 6)."""

    def clean(s: str | None) -> str:
        return remove(match_text(s or "", cfg), cfg.global_exclude)

    title, body = clean(item.title), clean(item.body)
    parts = {
        "title": _HASHTAG.sub(" ", title),
        "body": _HASHTAG.sub(" ", body),
        "hashtag": " ".join(_HASHTAG.findall(f"{title} {body}")),
        "media": clean(item.media_text),
    }
    return {t: [p for p in TERM_PLACES if parts[p] and term_pattern(t).search(parts[p])]
            for t in dict.fromkeys(terms)}


def ai_only_in_hashtags(text: str, cfg: Config, *, own: str | None = None,
                        own_terms: list[str] | None = None) -> bool:
    """Whether a post's OWN words name an AI term only inside hashtags (iai-17, flag
    `ai_only_in_hashtags`): "#AI #ChatGPT" tagged onto a post about something else.
    A flag, never a drop (rule 8): the 2026-12-04 pool's 20 kept posts "not about AI"
    are what it is checked against.

    False when the own words name no AI term at all (the term came with the post's
    media, `terms_from_media_text`), when they have no hashtag, and when the contract
    already strips hashtags before matching (`run.match_strip`). `own` / `own_terms`:
    as for `made_with_only`, read once by the caller."""
    own = match_text(text, cfg) if own is None else own
    if not _HASHTAG.search(own):
        return False
    if not (ai_terms_found(own, cfg) if own_terms is None else own_terms):
        return False
    return not ai_terms_found(_HASHTAG.sub(" ", own), cfg)


#: A word for `link_only`: letters, digits and apostrophes ("GPT 5", "it's").
_OWN_WORD = re.compile(r"[A-Za-z0-9']+")


def link_only(item: Item, cfg: Config) -> bool:
    """A link and almost nothing else (iai-17, flag `link_only`, `run.link_only`): on a
    listed platform, the post links to an article (not a social host, so not its own
    picture or video) and has at most `max_words` words of its own
    once links, @handles and #hashtags are out. "Neuralink and #AI Help ALS Patient
    Speak Again by @esherifftv #MedTech https://..." is a share of someone else's
    article with the author saying nothing. A flag, never a drop (rule 8).

    Reddit and Hacker News are left out by the contract, not here: a link post there is
    a title plus a link, which is how a headline is shared (measured on the shared
    database, 2026-12-09: 78 of 6,423 kept Reddit watch posts and 27 of 420 HN ones had
    a link and 8 words or fewer, and the ones read were headlines)."""
    rule = cfg.run["link_only"]
    if item.platform not in rule["platforms"]:
        return False
    text = item.text or ""
    # NO TEXT IS NOT "NO WORDS" (rule 6): a row whose text retention cleared, or that
    # never had any, says nothing about what its author wrote.
    if not text.strip():
        return False
    # A LINK TO AN ARTICLE, NOT ANY LINK (2026-12-10): an X post's picture or video is
    # a t.co link in its text too, and on the shared database 50 of the first 55 X
    # posts this flagged were media posts with a caption. `item.link` holds the full
    # URL the post links to (harvest.py `x_link`, `bluesky_link`); a social host - X's
    # own t.co among them - is not an article, as for `link_share`.
    if not is_article_link(item.link or first_link(text)):
        return False
    own = remove(text, [_URL, _HANDLE, _HASHTAG])
    return len(_OWN_WORD.findall(own)) <= int(rule["max_words"])


def ai_terms_found(text: str, cfg: Config) -> list[str]:
    """The AI terms an item names, after the global exclusions are removed. Every
    term matches as a whole word in any case (`has_term`), so the bare word counts
    only because the contract lists `ai`, which matches "AI" and "ai" alike. ".ai"
    (a file type or a web domain) never counts: `global_exclude_phrases` removes it
    before any term is matched. Until 2026-11-24 (#660) a capitals-only "AI" was
    added here when nothing else matched; with `ai` in the list that could never
    add anything, so it is gone.

    ONLY TERMS WHOSE FIRST WORD IS IN THE TEXT ARE ASKED (2026-11-27): with 768 AI
    terms, asking every one of every post took 2.7x as long (24.3 s against 9.1 s for
    2,000 stored posts). A term can only match where its first word stands as a word,
    so the others cannot match and are skipped. Same answer, same order - pinned
    against the full loop by tests/test_industry_ai_ai_terms.py. The words are folded
    as the regex folds case (`_fold`, #699 review), or "İnsurance" would skip a term
    the regex matches."""
    clean = remove(text, cfg.global_exclude)
    by_first, always = _ai_terms_by_first_word(cfg.all_ai_terms)
    present = _words_of(clean)
    asked = set(always).union(*(by_first[w] for w in present if w in by_first))
    return [t for t in cfg.all_ai_terms if t in asked and has_term(clean, t)]


#: A run of letters or digits: the unit `term_pattern`'s words begin with.
_ALNUM = re.compile(r"[^\W_]+")

#: THE CHARACTERS `re.IGNORECASE` MATCHES TO AN ASCII LETTER WHERE `str.lower()` DOES NOT
#: GIVE THAT LETTER (#699 review, 2026-11-30): "İ" lowers to "i" plus a combining dot,
#: "ı" and "ſ" stay as they are. Without this, a post's "İnsurance" would never ask the
#: term "insurance", which the regex matches. The Kelvin sign lowers to "k" already and
#: is listed so the map is the whole set. tests/test_industry_ai_relabel_speed.py finds
#: the set by asking the regex about every code point, so a missing one fails there.
_RE_FOLD = str.maketrans({"İ": "i", "ı": "i", "ſ": "s", "K": "k"})


def _fold(word: str) -> str:
    """A word as the first-word index keys it: case folded as `term_pattern`'s
    `re.IGNORECASE` folds it, for every first word in the contract (all ASCII, pinned
    by the same test)."""
    return word.translate(_RE_FOLD).lower()


def _index_by_first_word(terms: tuple[str, ...]) -> tuple[dict[str, frozenset], tuple]:
    """Terms keyed by their first word's first letters-and-digits run, lower case, as
    `term_pattern` splits a term (on spaces, hyphens, underscores). A term with no such
    run is always asked (`always`)."""
    by: dict[str, set[str]] = {}
    always = []
    for t in terms:
        first = re.split(r"[\s\-_]+", t.strip())[0]
        m = _ALNUM.search(first)
        if m:
            by.setdefault(_fold(m.group(0)), set()).add(t)
        else:
            always.append(t)
    return {k: frozenset(v) for k, v in by.items()}, tuple(always)


@lru_cache(maxsize=8)
def _ai_terms_by_first_word(terms: tuple[str, ...]) -> tuple[dict[str, frozenset], tuple]:
    """`_index_by_first_word` for the AI terms (one list per contract)."""
    return _index_by_first_word(terms)


def _near(words: list[str], i: int, context: tuple[str, ...], window: int) -> bool:
    span = " ".join(words[max(0, i - window) : i + window + 1])
    return any(has_term(span, c) for c in context)


@cache
def _terms_by_first_word(terms: tuple[str, ...]) -> tuple[dict[str, frozenset], tuple]:
    """`_index_by_first_word` for a domain's or group's own terms. UNBOUNDED: one
    entry per domain and group in the contract, a finite list (an lru of 8 would evict
    on every post and rebuild the index each time)."""
    return _index_by_first_word(terms)


def _words_of(text: str) -> frozenset[str]:
    """Every letters-and-digits run in `text`, folded (`_fold`): the words a term's
    first word is looked up in (`_index_by_first_word`)."""
    return frozenset(_fold(w) for w in _ALNUM.findall(text))


def _words_after(clean: str, base: str, base_words: frozenset[str]) -> frozenset[str]:
    """The words of `clean`, made from `base` by taking exclusions out. Usually the
    exclusions took nothing out, and `base`'s words are reused; when they did, the cut
    can split a run in two ("fooBARbaz" without "BAR" is "foo baz"), so `clean`'s own
    words are added. A superset only asks more terms, never fewer."""
    return base_words if clean == base else base_words | _words_of(clean)


def _found(clean: str, terms: Terms, cfg: Config,
           present: frozenset[str] | None = None) -> list[str]:
    """`terms`' words in already-cleaned text. An ambiguous term counts only with
    one of its context words nearby.

    ONLY TERMS WHOSE FIRST WORD IS IN THE TEXT ARE ASKED (2026-11-30, #685 follow-up,
    relabel speed), as `ai_terms_found` does for the AI terms: a term matches only
    where its first word stands as a word, so the others cannot match. Asking every
    term of every domain and group was 64% of labelling time (1.8 million searches for
    2,000 stored posts). The same goes for an ambiguous term, which is otherwise
    compared with every word of the post. `present`: the text's words, when the
    caller has them (`_words_after`). Same answer, same order: pinned against the
    full loop by tests/test_industry_ai_relabel_speed.py."""
    if present is None:
        present = _words_of(clean)
    by_first, always = _terms_by_first_word(terms.domain_terms)
    asked = set(always).union(*(by_first[w] for w in present if w in by_first))
    found = [t for t in terms.domain_terms if t in asked and has_term(clean, t)]
    if terms.ambiguous_terms:
        amb_first, amb_always = _terms_by_first_word(tuple(terms.ambiguous_terms))
        amb_asked = set(amb_always).union(*(amb_first[w] for w in present if w in amb_first))
        words = clean.split()
        starts: list[int] | None = None
        window = int(cfg.run["context_window_words"])
        for term, context in terms.ambiguous_terms.items():
            if term not in amb_asked:
                continue
            pat = term_pattern(term)
            if _is_phrase(term):
                # A PHRASE ("AI strategy") spans several words, so it is found in the
                # text, not compared one word at a time; its context window counts from
                # the phrase's first word back and its last word on (iai-12, a #685
                # follow-up: until then the six phrases in the contract never matched).
                if starts is None:
                    starts = [m.start() for m in _TOKEN.finditer(clean)]
                for m in pat.finditer(clean):
                    i = bisect_right(starts, m.start()) - 1
                    j = bisect_right(starts, m.end() - 1) - 1
                    span = " ".join(words[max(0, i - window): j + window + 1])
                    if any(has_term(span, c) for c in context):
                        found.append(term)
                        break
                continue
            for i, w in enumerate(words):
                if pat.fullmatch(w.strip(".,;:!?()[]\"'")) and _near(words, i, context, window):
                    found.append(term)
                    break
    return found


#: A run of non-space characters: one of `str.split()`'s words, with its position.
_TOKEN = re.compile(r"\S+")


def _is_phrase(term: str) -> bool:
    """An ambiguous term of more than one word ("AI adoption"), or joined by a hyphen
    or underscore ("self-learning"): `term_pattern` lets those match a space too, and a
    spaced form is two words, which the one-word comparison can never find (#700
    review, point 1). A plain one-word term keeps the one-word comparison."""
    return bool(re.search(r"[\s\-_]", term.strip()))


def domain_match(text: str, domain: Domain, cfg: Config) -> dict | None:
    """What of one domain the item names: `{"terms": [...], "groups": {g: [...]}}`,
    or None when nothing. The domain's exclusions apply to all of its terms; a
    group's exclusions only to that group's own (#644 review, point 4)."""
    base = remove(text, cfg.global_exclude)
    return _domain_match(base, _words_of(base), domain, cfg)


def _domain_match(base: str, base_words: frozenset[str], domain: Domain,
                  cfg: Config) -> dict | None:
    """`domain_match` on text the global exclusions are already out of (`base`), with
    its words. `sieve` asks every domain of one post, so it takes the global exclusions
    out and finds the words ONCE, not once per domain (2026-11-30, relabel speed)."""
    clean = remove(base, domain.terms.exclude_phrases)
    words = _words_after(clean, base, base_words)
    terms = _found(clean, domain.terms, cfg, words)
    groups = {}
    for gkey, g in domain.groups.items():
        g_clean = remove(clean, g.terms.exclude_phrases)
        hit = _found(g_clean, g.terms, cfg, _words_after(g_clean, clean, words))
        if hit:
            groups[gkey] = hit
    if not terms and not groups:
        return None
    return {"terms": terms, "groups": groups}


def domain_terms_found(text: str, domain: Domain, cfg: Config) -> list[str]:
    """Every term of the domain and its groups the item names (flattened)."""
    m = domain_match(text, domain, cfg)
    if m is None:
        return []
    return m["terms"] + [t for g in m["groups"].values() for t in g]


# ── the stages ───────────────────────────────────────────────────────────────


def outside_window(item: Item, since: datetime) -> bool:
    """Posted before the window. An undated item is NOT outside it (rule 6):
    it is kept and stays undated."""
    return item.created_at is not None and item.created_at < since


#: Query keys of the observer's watch lists start with this (`watch:<platform>:<source>`).
WATCH_KEY_PREFIX = "watch:"


def is_watched(item: Item) -> bool:
    """Found by a watch list (a community, an account, a list) - not only by keyword."""
    return any(k.startswith(WATCH_KEY_PREFIX) for k in item.query_keys)


#: An X post's page names its author: `https://x.com/<handle>/status/<id>`. A post whose
#: URL is the anonymous `/i/status/` form names nobody and links to no person.
_X_STATUS_URL = re.compile(r"^https://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/")
_BLUESKY_WATCH = "watch:bluesky:from:"
_INSTAGRAM_WATCH = "watch:instagram:ig:"


def handle_of(item: Item) -> str | None:
    """The watched-account handle that posted `item`, lower-cased, or None.

    Each platform says it differently, and none is guessed (rule 6):
      x           the handle in the post's URL (`author_id` is a numeric account id);
      bluesky     the `from:<handle>` watch query that found it (`author_id` is a DID;
                  `person_of` reads the DID itself where the map holds one);
      hackernews  `author_id`, which is the username;
      instagram   the `ig:<handle>` watch query that found it (`author_id` is the
                  numeric account id; Instagram is read only by watching)."""
    if item.platform == "instagram":
        found = sorted(k[len(_INSTAGRAM_WATCH):].lower() for k in item.query_keys
                       if k.startswith(_INSTAGRAM_WATCH))
        return found[0] if len(found) == 1 else None
    if item.platform == "x":
        m = _X_STATUS_URL.match(item.url or "")
        # `/i/status/` is X's anonymous form, not an account called "i".
        return m.group(1).lower() if m and m.group(1).lower() != "i" else None
    if item.platform == "bluesky":
        found = sorted(k[len(_BLUESKY_WATCH):].lower() for k in item.query_keys
                       if k.startswith(_BLUESKY_WATCH))
        return found[0] if len(found) == 1 else None
    if item.platform == "hackernews":
        return (item.author_id or "").lower() or None
    return None


#: The flag naming a mapped person (`person:simon_willison`). READ BY pipeline.counts
#: and judge/industry_ai/view.py, which count a person as one author.
PERSON_FLAG = "person:"


def person_of(item: Item, cfg: Config,
              people: dict[tuple[str, str], str] | None = None,
              dids: dict[str, str] | None = None) -> str | None:
    """The person in `watch.people` who posted `item`, or None. Only a person written
    in the contract links two handles; nothing here infers one. `people` and `dids`
    are `cfg.person_by_handle()` and `cfg.person_by_did()`, passed in by a caller that
    asks for many items.

    BLUESKY, THE DID DECIDES (2026-11-24, #653 review). A post's `author_id` is its
    author's DID, so:
      * a DID in the map links its person, however the post was found - a keyword
        query included, which the handle alone could not do;
      * a post found by `from:<handle>` whose author DID is NOT the DID written for
        that handle's person links no one: the handle has passed to another account,
        and linking it would count a stranger as the person (rule 6)."""
    people = people if people is not None else cfg.person_by_handle()
    dids = dids if dids is not None else cfg.person_by_did()
    if item.platform == "bluesky" and item.author_id in dids:
        return dids[item.author_id]
    handle = handle_of(item)
    if not handle:
        return None
    person = people.get((item.platform, handle))
    if item.platform == "bluesky" and person in dids.values():
        return None  # the person has a DID, and this post's author is not it
    return person


_MENTION_OR_TAG = re.compile(r"[@#]\w[\w.]*")
#: Below this many characters a person's two posts are not folded as one: the floor the
#: 2026-11-20 measurement used. Over-merging is the worse failure (collect/CLAUDE.md
#: rule 3), and two short posts ("thanks!") match by chance.
CROSS_POST_MIN_CHARS = 20


#: The drop reasons a post with media and too few words is spared from: both say
#: "nothing here to judge", which of a picture or a video is not a finding.
UNREAD_INSTEAD_OF = frozenset({"no_ai_term", "too_short"})
#: The stage and reason it is stored with instead (`iai_item.drop_stage`, `drop_reason`).
UNREAD_STAGE, UNREAD_REASON = "unread", "media_unread"


def too_little_to_read(item: Item, cfg: Config) -> bool:
    """A picture, gallery or video with fewer than `run.unread_media_max_chars` of words
    once links, @handles and #tags are taken out (2026-11-25).

    Its content is in the media, which this lane does not read, so its few words cannot
    say whether it is about AI. It is counted as NOT READABLE (stage `unread`), apart
    from what the filters dropped - never as "no AI term" (rules 4 and 6). A post with
    no recorded media (`media_kind` None) is judged on its text as before: an unknown is
    not taken to be a picture either."""
    from collect.industry_ai.media import VISUAL

    if item.media_kind not in VISUAL:
        return False
    # The words that came WITH the media count too (#679 step 1): a picture with an
    # alt text, or a quote of a post, has something to read.
    words = _MENTION_OR_TAG.sub(" ", strip_links(judged_text(item)))
    return len(" ".join(words.split())) < int(cfg.run["unread_media_max_chars"])


def copy_text(text: str) -> str | None:
    """The text two accounts' posts on ONE platform are compared on (iai-7, dedupe pass
    2b): links and @handles out (each copy carries its own t.co link and tags), then
    `normalized_text`. None below `CROSS_POST_MIN_CHARS`, as for a cross-post: two short
    posts ("great thread!") match by chance."""
    key = normalized_text(remove(text, [_HANDLE]))
    return key if len(key) >= CROSS_POST_MIN_CHARS else None


def cross_post_text(text: str) -> str | None:
    """`normalized_text` without @mentions and #tags, which a person spells per
    platform (`@simonw` on X, `@simonwillison.net` on Bluesky); None when too short to
    say two posts are one."""
    key = normalized_text(_MENTION_OR_TAG.sub(" ", strip_links(text)))
    return key if len(key) >= CROSS_POST_MIN_CHARS else None


#: Watch keys that name a chosen ACCOUNT, not a community or a list (iai-17): X and
#: Instagram accounts, Bluesky `from:` handles, Hacker News authors. A subreddit or an
#: HN list is a place anyone posts in, so its posters were not chosen.
WATCH_ACCOUNT_KEYS = ("watch:x:", "watch:bluesky:", "watch:instagram:",
                      "watch:hackernews:hn:author:")


def is_watched_account(item: Item) -> bool:
    """Found by a watch list of chosen ACCOUNTS (`WATCH_ACCOUNT_KEYS`), not only by a
    watched community or list."""
    return any(k.startswith(WATCH_ACCOUNT_KEYS) for k in item.query_keys)


def sieve(item: Item, cfg: Config) -> tuple[str | None, dict[str, dict], list[str]]:
    """(drop reason or None, domain -> what matched, AI terms found). Needs an AI
    term and a term of ANY domain or group; which domain it is gets decided in
    `label`. The matched terms are KEPT (#644 review, point 2): they are what a
    keyword's count is counted from, and a post can count for several.

    A WATCHED item needs the AI term only (anooj, 2026-11-20): a post from a watched
    account or community that names no industry is general AI news or opinion, kept
    as "General AI" by `label`, not dropped as `no_domain_term`.

    The terms are matched on `judged_text`: the post's own words and the text that
    came with its media (#679 step 1). `needed_media_text` says whether that mattered.
    Links and @handles are taken out first (`match_text`, iai-7: `run.match_strip`)."""
    text = match_text(judged_text(item), cfg)
    ai = ai_terms_found(text, cfg)
    if not ai:
        return "no_ai_term", {}, []
    base = remove(text, cfg.global_exclude)
    base_words = _words_of(base)
    matched = {k: m for k, d in cfg.domains.items()
               if (m := _domain_match(base, base_words, d, cfg))}
    if not matched and not is_watched(item):
        return "no_domain_term", {}, ai
    return None, matched, ai


def needed_media_text(item: Item, cfg: Config) -> bool:
    """True when `item` passes `sieve` only because of its `media_text`: on its own
    words alone it would have been dropped. False when it has none."""
    if not item.media_text:
        return False
    import dataclasses

    own, _, _ = sieve(dataclasses.replace(item, media_text=None), cfg)
    return own is not None


# ── TEXT IN THE PICTURE, SHADOW MODE (#679 step 3, anooj, 2026-11-26) ───────────
#
#: On a "not readable" post whose picture text, at `ocr.min_confidence`, would have
#: let it through: its caption plus that text pass the sieve and are no longer too
#: little to read. Its label is unchanged (shadow mode); this is what the shadow
#: week counts and hand-checks before `ocr.affects_labels` may be set (rule 8).
PICTURE_TEXT_FLAG = "picture_text_would_pass"
#: ...and the ONLY AI term the picture text added is `ai` (Parvathi, #683 review):
#: the case most exposed to stray letters read from a photo or art.
PICTURE_TEXT_AI_ONLY_FLAG = "picture_text_only_ai"
#: Statuses of one picture read (`iai_item.ocr_status`); NULL = not tried.
OCR_STATUSES = ("ok", "no_text", "failed", "too_large", "over_cap", "refused")


def picture_words(item: Item, min_confidence: int) -> str:
    """The words of `ocr_text` whose confidence is at least `min_confidence`."""
    words = (item.ocr_text or "").split()
    if len(words) != len(item.ocr_confidence):
        # A text and its confidences that disagree are not guessed at (rule 12).
        raise ValueError(f"{item.id}: {len(words)} picture word(s) but "
                         f"{len(item.ocr_confidence)} confidence(s)")
    return " ".join(w for w, c in zip(words, item.ocr_confidence, strict=True)
                    if c >= min_confidence)


def picture_text_flags(item: Item, cfg: Config) -> list[str]:
    """The shadow flags for a "not readable" post with picture text, or []."""
    if not item.ocr_text:
        return []
    import dataclasses

    words = picture_words(item, int(cfg.ocr["min_confidence"]))
    if not words:
        return []
    seen = dataclasses.replace(
        item, media_text="\n".join(t for t in (item.media_text, words) if t))
    why, _, ai = sieve(seen, cfg)
    if why is not None or too_little_to_read(seen, cfg):
        return []
    added = set(ai) - set(ai_terms_found(judged_text(item), cfg))
    return [PICTURE_TEXT_FLAG] + ([PICTURE_TEXT_AI_ONLY_FLAG] if added == {"ai"} else [])


def media_text_changed_filing(item: Item, matched: dict[str, dict], cfg: Config) -> bool:
    """True when the text that came with the media changed WHERE a kept post is filed:
    `label` on the post's own words gives other domains or groups than on its words plus
    `media_text` (#680 review, point 1). A post that would have passed on its own words
    but picks up a domain only the quoted post names is filed elsewhere, not let
    through, and `needed_media_text` cannot see it. False when it has no media text."""
    if not item.media_text:
        return False
    import dataclasses

    own_item = dataclasses.replace(item, media_text=None)
    why, own_matched, _ = sieve(own_item, cfg)
    if why is not None:
        return True  # through only on the media text: `needed_media_text`'s case
    mine, theirs = label(own_item, own_matched, cfg), label(item, matched, cfg)
    return (mine.domains, mine.groups) != (theirs.domains, theirs.groups)


def _english(item: Item) -> bool:
    if item.lang:
        return item.lang.lower().startswith("en")
    words = _WORD.findall(strip_links(item.text).lower())
    if len(words) < 8:
        return True  # too little text to judge; not a drop
    letters = [c for c in item.text if c.isalpha()]
    if letters and sum(1 for c in letters if not c.isascii()) / len(letters) > 0.3:
        return False
    return sum(1 for w in words if w in _EN_STOPWORDS) / len(words) >= 0.04


def _any(patterns, text: str) -> re.Pattern | None:
    return next((p for p in patterns if p.search(text)), None)


#: How far `sentence_of` reads either side of a match, at most (iai-7).
SENTENCE_CHARS = 120
_SENTENCE_END = ".!?\n"


def sentence_of(text: str, start: int, end: int) -> str:
    """The sentence around text[start:end]: back to the previous . ! ? or line break and
    on to the next one, at most `SENTENCE_CHARS` either side (iai-7). Found by scanning
    from the match, not by a pattern that tries 120 characters at every position - that
    form cost a full relabel minutes (measured 2026-11-26, 2,000 stored posts)."""
    a = max(start - SENTENCE_CHARS, 0)
    for c in _SENTENCE_END:
        a = max(a, text.rfind(c, a, start) + 1)
    b = min(end + SENTENCE_CHARS, len(text))
    for c in _SENTENCE_END:
        i = text.find(c, end, b)
        if i != -1:
            b = i
    return text[a:b]


def names_ai(text: str, cfg: Config) -> bool:
    """Whether `text` names any AI term: `ai_terms_found`'s answer, in one search."""
    return _any_ai_pattern(cfg.all_ai_terms).search(remove(text, cfg.global_exclude)) is not None


def _any_naming_ai(patterns, text: str, cfg: Config) -> re.Pattern | None:
    """`_any` for type patterns, where AI must be what the phrase is about (contract
    `type_patterns`). A pattern with a named group
      * `ai` counts only at a match where that group's words name an AI term (since
        2026-11-24) - "I use it for my journal" is not an AI use case, "I used Claude
        to" is;
      * `sentence` counts only at a match whose SENTENCE (`sentence_of`) names an AI
        term (iai-7) - "$120K revenue since February" is not a use case, "our AI
        agent has run in production since March" is.
    Every match is tried, not only the first. A pattern with neither counts as `_any`."""
    for p in patterns:
        if "sentence" in p.groupindex:
            if any(names_ai(sentence_of(text, m.start("sentence"), m.end("sentence")), cfg)
                   for m in p.finditer(text)):
                return p
        elif "ai" in p.groupindex:
            if any(names_ai(m.group("ai") or "", cfg) for m in p.finditer(text)):
                return p
        elif p.search(text):
            return p
    return None


def drop_pattern(item: Item, cfg: Config, reason: str | None) -> str | None:
    """THE PATTERN THAT DROPPED A POST (iai-20, the 2026-12-14 AI Watch run review): for
    a drop on a contract pattern list (spam, promo, hiring, sign-up ad), the first
    pattern of that list the post's text matches, as `filter_reason` asked them, so a
    wrong pattern can be traced to the posts it dropped. None for every other reason:
    those are not one pattern (a length, a language, a bot list, Reddit's own mark)."""
    patterns = {"spam": cfg.spam, "promo": cfg.promo, "hiring": cfg.hiring,
                "signup_ad": cfg.ads}.get(reason or "")
    hit = _any(patterns, item.text) if patterns else None
    return hit.pattern if hit else None


def filter_reason(
    item: Item, cfg: Config, *, is_bot=lambda item: False
) -> tuple[str | None, list[str]]:
    """(drop reason or None, flags). Run order: short, bot, language, spam,
    promo, hiring, sign-up ad (unless it teaches), then the pure-link case."""
    flags: list[str] = []
    text = item.text
    bare = strip_links(text).strip()
    min_chars = int(cfg.run["min_text_chars"])

    # REMOVED OR DELETED ON REDDIT (iai-17, Parvathi 2026-12-09): Reddit's own
    # `removed_by_category` (stored as `removed_by` since 20261214T1000, refreshed each
    # time the post is seen again), or its "[removed]"/"[deleted]" marker as the body.
    # A DROP, not a flag: it is the community's moderators' or the author's verdict,
    # not a check of ours. The post's TEXT IS KEPT (#747 review), so a post Reddit
    # restores is kept again on the next relabel. Rare in what is read (2 of 2,104
    # stored Reddit posts on 2026-12-09), since a newest page is read before moderators
    # act; a post removed later is caught the next time a watch list returns it.
    if item.platform == "reddit" and (item.removed_by or item.body.strip() in REDDIT_GONE):
        return "removed_or_deleted", flags

    if len(bare) < min_chars:
        # A PURE LINK POST IS NOT DROPPED OUTRIGHT when it shares an article: it
        # is kept and deduped onto the article by its link
        # (docs/industry-ai-agent.md §3 stage 4).
        if is_article_link(item.link or first_link(text)):
            flags.append("link_share")
        else:
            return "too_short", flags
    if is_bot(item):
        return "bot", flags
    if not _english(item):
        return "non_english", flags
    if _any(cfg.spam, text):
        return "spam", flags
    if _any(cfg.promo, text):
        return "promo", flags
    if _any(cfg.hiring, text):
        return "hiring", flags
    if _any(cfg.ads, text) and not _any(cfg.teach, text):
        return "signup_ad", flags

    if is_low_engagement(item.engagement, int(cfg.run["low_engagement_max"])):
        flags.append("low_engagement")
    flags.extend(review_flags(item, cfg))
    return None, flags


def is_low_engagement(engagement: dict | None, floor: int) -> bool:
    """The `low_engagement` flag's test: the post's largest score, likes, reactions or
    points is at most `floor` (`run.low_engagement_max`). No such count is not low
    (rule 6). One function, read by the filter and by store.refreshed_fields, so a
    re-seen post counts as changed exactly when this answer flips."""
    signal = [v for k, v in (engagement or {}).items()
              if k in ("score", "likes", "reactions", "points") and isinstance(v, int)]
    return bool(signal) and max(signal) <= floor


def review_flags(item: Item, cfg: Config) -> list[str]:
    """THE iai-7 FLAGS A POST CAN CARRY ON ITS OWN (the 2026-11-26 kept-post review,
    agreed with the team). Flags, never drops (rule 8): each is counted and its hits
    hand-checked before it could become one.
      * `flag_patterns`: github_tracking, market_chatter, for_sale and (iai-8)
        support_chatter, each on its platforms, and not on a post one of its `unless`
        patterns matches;
      * reply_fragment: an X reply (its text starts with an @handle) with fewer than
        `run.reply_min_own_words` words once @handles and links are out.
    `ai_far_from_industry` needs the filed industries (`label`) and `heavy_poster` the
    whole collection, read to compare against (pipeline.evaluate)."""
    text = item.text
    out = [name for name, (plats, pats, unless) in cfg.flag_patterns.items()
           if (plats is None or item.platform in plats) and _any(pats, text)
           and not _any(unless, text)]
    if item.platform == "x" and text.lstrip().startswith("@"):
        own = remove(text, [_URL, _HANDLE]).split()
        if len(own) < int(cfg.run["reply_min_own_words"]):
            out.append("reply_fragment")
    return out


def content_type_of(text: str, platform: str, cfg: Config) -> tuple[str, str | None]:
    """(content type, the pattern that set it) for a kept post's own words: the first
    type in `type_order` whose pattern matches (and names AI where the pattern asks),
    else DEFAULT_TYPE. A GitHub item is a tool unless it states a use. One function so
    the type tests and the hand-labelled measurement run exactly what `label` runs
    (docs/measurements/iai-type-labels-2026-12-01.md)."""
    content_type, why = None, None
    for t in cfg.type_order:
        hit = _any_naming_ai(cfg.type_patterns[t], text, cfg)
        if hit:
            content_type, why = t, hit.pattern
            break
    # GitHub items are tools and code by default; only a stated use overrides.
    if platform == "github" and content_type != "use_case":
        content_type, why = "tool_or_product", "platform:github"
    if content_type is None:
        content_type = DEFAULT_TYPE
    return content_type, why


def label(item: Item, matched: dict[str, dict], cfg: Config) -> Verdict:
    """Domain(s), group(s), content type and stage, for an item every filter kept.

    DOMAIN: the domains whose queries found the item, confirmed by their own
    terms. None confirmed means `domains` is empty - the "domain unconfirmed"
    bucket, never a guess; another domain whose terms matched is recorded as a
    flag only. GROUPS: within a confirmed domain, every group whose own terms
    matched, as "<domain>/<group>".
    """
    confirmed = {d for d in item.domain_hints if d in matched}
    if is_watched(item):
        # AN AI WATCH POST - since iai-20 any post a watch list found, whether or not a
        # keyword query found it too (Parvathi, 2026-12-15: AI Watch is the only post
        # pipeline; until then a post a keyword query also found took the keyword
        # agent's rule, and 376 such General AI posts reached AI Watch under it).
        # A watched post has no finding query to say its domain
        # (option A, anooj, 2026-11-20): it is filed under EVERY domain whose own
        # terms it names WELL ENOUGH (iai-18, 2026-12-11: at least
        # `run.term_filing_min_terms` different terms, one near an AI term; one word
        # filed 189 posts in a run, "a hobby visualiser" under engineering), flagged so
        # those can be counted or filtered apart. Naming none well enough: General AI.
        # BROWSER FEEDS KEEP ONE TERM (2026-12-13): `collect/browser_feeds` reuses these
        # rules with a `watch:feed:` key, and its tiers (and condition 8's steering
        # baseline) count industry filing; the two-term rule is AI Watch's, not theirs.
        feed = any(k.startswith(FEED_KEY_PREFIX) for k in item.query_keys)
        domains = sorted(d for d in matched
                         if feed or _filed_by_terms(item.text, matched[d], cfg))
        flags = [f"domain_from_terms:{d}" for d in domains]
    else:
        # ONLY keyword queries found it: the old keyword search's rule, kept for its
        # archive (a relabel still reads those posts; no run saves new ones).
        domains = sorted(confirmed)
        flags = [f"also_matches:{d}" for d in sorted(matched) if d not in item.domain_hints]
    if is_watched(item) and not domains:
        # Naming no industry well enough, it is General AI - kept only because a watch
        # list found it - a different absence from "domain unconfirmed" (rule 4).
        flags.append("general_ai")
    groups = sorted(f"{d}/{g}" for d in domains for g in matched[d]["groups"])
    text = item.text
    # FLAG, NEVER A DROP (iai-7): no filed industry word has an AI term near it, so the
    # two may be about different things in a long post.
    filed = [t for d in domains for t in
             [*matched[d]["terms"], *(x for g in matched[d]["groups"].values() for x in g)]]
    if filed and not ai_near_industry(text, filed, cfg):
        flags.append("ai_far_from_industry")

    content_type, why = content_type_of(text, item.platform, cfg)

    stage = None
    if content_type == "use_case":
        stage = next((s for s, pats in cfg.stage_patterns.items() if _any(pats, text)), None)
    return Verdict(
        kept=True,
        flags=flags,
        domains=domains,
        groups=groups,
        content_type=content_type,
        matched_pattern=why,
        stage_guess=stage,
    )
