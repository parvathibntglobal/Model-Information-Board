"""Posts out of a feed page, and the small copy of them that is kept.

`Feed` folds a session's page snapshots into one ranked list: a post's position
is the order in which the feed FIRST showed it. Feeds drop posts from the page
as they scroll away, so a post is read from the snapshot that first held it.

WHAT IS KEPT IS SMALL (anooj, 2026-12-09). Not the page: each post's own
element, once, from the snapshot that first showed it, with its inline icon
graphics (<svg>) removed, gzipped. Measured on the first X session: 24 full
pages were 28.69 MB; the kept copy of its 41 posts is 0.052 MB, and re-reading
it gives the same 41 posts. `Feed.compact()` writes it, `Feed.from_compact()`
re-reads it, so a parser or labelling change is re-run over kept posts
(`scripts/browser_feeds.py reparse`), never re-fetched.

`promoted` is True, False or None. None means the page did not say either way
- never read as "not an ad" (rule 6). `text` is the post's own words as the
feed showed them; X cuts a long post at "Show more", so a long post's text is
its visible part, and `truncated` says so (12 of the first session's 40).

`media` is what the post carries besides words, read from X's own markers
(checked on all 40 posts of the first session, 2026-12-09): a video is a
`tweetPhoto` holding a `videoComponent` (or a `videoComponent` inside a link
card); a photo is a `tweetPhoto` without one, counted once per picture; `card`
is a link preview; `x_article` an X Article's cover. The counts include a
QUOTED post's media - `quoted` says when one is there - because the page
does not mark which media belongs to which. On Reddit `media`, `truncated`
and `quoted` are None: not read yet (rule 6), never "none".

Selectors checked on a live X home timeline on 2026-12-09 (session
x-20261209T110945: every post element on all 24 snapshots read). Reddit's are
not yet checked live. `PARSER_VERSION` goes in every session record.

X'S SECOND MARKUP (first seen 2026-12-10, session x-20261210T144936, which
read 0 posts with the selectors above). X rebuilt its web page: posts are plain
`<article>` elements with no `data-testid`, and the page gives no machine time.
Both markups are read, so the kept copies of earlier sessions re-read
unchanged; an article with `data-testid="tweet"` is the first markup, any other
the second. What the second markup gives and what it does not, read on all 24
articles of that session (16 top-level; 8 nested inside another):

- A repost is an outer article ("<name> reposted") holding the post's own
  article; a quoted post is an article inside the post's. Only top-level
  articles are read, and a repost is read from the article it holds
  (`social_context` True). The quoted post's media is counted with the post's,
  as in the first markup, so `media` means the same thing in both.
- The time is TEXT ("7h", "Dec 9"), kept in `time_text`; `created_at` is None
  (rule 6: an hour-rounded guess is not a time the page gave).
- An ad carries no status link at all, only an "Ad from <domain>" line (2 of
  the 16). It is kept as promoted, under `post_id` "ad-" plus a hash of its
  author and text, with the advertiser's profile as `url`, since there is no
  post address to give.
- Counts come from the action bar's label as before; the label never names
  views (0 of 15 labels, up to 3,608 likes), so `views` is None, never 0.
  `x_article` is None: no X Article was among the 16, so its marker is unknown.
- A post X translated (2026-12-11, 5 in x-20261211T083428: German, French,
  Chinese, Japanese) has its English words in a `div[dir=auto]` WITHOUT `lang`,
  after a "Translated from <language>" line. Read only by `div[lang]`, four of
  them came out as '' and were taken for wordless videos. They are read now,
  with `lang` None and X's line kept in `platform_labels`.
- A quoting post keeps the quoted post's author, link and words in
  `quoted_post` (both markups), so it is judged with what it comments on.

REDDIT'S OLD LAYOUT (first seen 2026-12-10, session reddit-20261210T161301,
the joined feed, which read 0 posts with the new layout's selector and halted
Reddit). For a combined address, r/a+b+c, Reddit serves its old page while
signed in: each post is a `div.thing` whose attributes carry its id, author,
subreddit, permalink, time, score, comment count and an ad flag (read on all
25 posts of that page). Its listing shows a self post's TITLE only - the body
sits behind a collapsed "expando" - so such a post is `truncated` True, never
a short post. The page has 25 posts and a "next" link; scrolling loads none.

DAILY.DEV (written 2026-12-10 from the one signed-in page kept by
dailydev-20261210T162514: 16 `article`s, all read). A post is an `article`
marked `data-feed-item`: a link to the post with its title, the source
(daily.dev/sources/<name>) or the person (daily.dev/<username>) who shared it,
its topics, a machine time, and counts tied to its buttons by the post's own
id (`post-<id>-upvote-btn`). A post is a CARD for an article or a video
elsewhere, so its text is the title and, on the larger cards, a summary: the
words are a lower bound, and `truncated` is True. Impressions are printed
rounded ("68K"): kept as the page printed them in `impressions_shown`, never
turned into a count (rule 3). A count whose label is absent is None (the page
may hide a zero, unchecked). An ad (3 of 16) has no `data-feed-item`, carries
"Advertise here" and a "Promoted by" line broken up with zero-width spaces;
it is kept as promoted under "ad-" plus a hash of its words. The "Happening
Now" box is an `article` too, and neither: it is skipped. Its topics are kept
since 2026-12-11 (parse/12): `tags` as printed, `tags_more` the "+N" the card
shows for those that did not fit; 30 of 34 organic cards that day were a
title alone, so the tags were most of the rest. A "Must-read" chip (3 of 34)
goes in `platform_labels`.

SUBSTACK (written 2026-12-11 from the one signed-in page kept by
substack-20261211T083937: 7 `[role=article]` items, each checked against the
feed data Substack's own app loaded for the same page, `reader/feed`). An item
says what it is in `aria-label`: "Note" (5), "Post" (1) or "Chat" (1); the
"People to follow" box has none and is skipped. A note's id and address come
from its own link (`/@<handle>/note/c-<id>`). A post's address is its
publication's (`<host>/p/<slug>`), and that host is what the seed list names, so
it is the post's `community`. A chat item has no address of its own: it is kept
under "chat-" plus a hash of its author and words, with the chat's link as `url`.
Counts are the Like, Comment and Restack buttons' numbers as printed; "10K" and
"2K" are rounded (10,011 and 2,073 in the feed data), so a rounded count is kept
as text in `<count>_shown` and is None as a number (rule 3). The Comment number
is every reply at any depth (the feed data's `descendants_count`, 4 of 4: 362,
1, 72, 99), not direct replies only. A button with no number is None: the feed
data said 0 for the one such button, unchecked beyond it. A note cut at "See
more" is `truncated`. The time is a title such as "25 Nov 2026, 9:43 am", in
the browser's time zone (the record's `browser.timezone_id`), kept in
`time_text`; `created_at` is None, since the page gives no offset. A content
picture is served `c_limit` and an avatar or a cover `c_fill`: counting
`c_limit` gave 7 of the feed data's 7 pictures and 1 of 1. "Fully AI-assisted
text", Substack's own label on a post, is kept in `platform_labels`.

GITHUB (written 2026-12-11 from github-20261211T084114, the signed-in /feed:
6 `article` cards, the same on all 11 snapshots, since scrolling loaded none).
Each card carries GitHub's own description of itself in `data-hydro-view`:
its type (MERGED_PULL_REQUEST 4, TRENDING_REPOSITORY 2), the resource's type
and id, and its position. The id is built from those, because the element ids
repeat ("feed-item-0" twice). A trending card holds the next one inside it; each
is read on its own, the outer without the inner's words. The time is the card's
`relative-time` (an ISO time); a trending card has none and keeps None. Stars
are read from the star link's label ("3935 stargazers"), exact; comments from a
"4 comments" link, None where there is none. A pull request's body cut at "Read
more" is `truncated`; a repository's description cut with "…" too.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import re
from dataclasses import asdict, dataclass

from bs4 import BeautifulSoup, Tag

# 10: Substack and GitHub. 11: X's translated posts and quoted posts' words.
# 12: daily.dev's tags and its "Must-read" label.
PARSER_VERSION = "browser_feeds.parse/12"

#: X's action bar names its counts: "13 replies, 40 reposts, 315 likes, 203
#: bookmarks, 41501 views". A count of 0 is left out of the label (checked on all
#: 120 kept posts of 2026-12-09/10: the reply button then reads "0 Replies"), so
#: inside a label that exists a missing metric is 0; no label at all is None.
_X_COUNT = re.compile(r"(\d[\d,]*)\s+(repl(?:y|ies)|reposts?|likes?|bookmarks?|views?)\b")
_X_METRIC = {
    "repl": "replies",
    "repo": "reposts",
    "like": "likes",
    "book": "bookmarks",
    "view": "views",
}

_X_STATUS = re.compile(r"^/([A-Za-z0-9_]{1,15})/status/(\d+)")

#: X's codes for "no language": media only, emoji only, hashtags only, cashtags
#: only, undetermined. Read as UNKNOWN, so the English check judges the words
#: itself, never as a language that is not English.
_X_NO_LANGUAGE = frozenset({"zxx", "qme", "qam", "qht", "qct", "und", "art"})

#: Every article; `_posts` reads the top-level ones only (see the module note).
SELECTORS = {
    "x": "article",
    # New layout, then the old layout's posts (see the module note).
    "reddit": 'shreddit-post, shreddit-ad-post, div.thing[data-type="link"]',
    "dailydev": "article",
    "substack": '[role="article"]',
    "github": "article.js-feed-item-component",
}

#: Read only at the top level; a nested one is read with the item holding it.
#: GitHub is not here: its trending card holds the next card, read on its own.
_TOP_LEVEL_ONLY = {"x": {"name": "article"}, "substack": {"attrs": {"role": "article"}}}

_SS_NOTE = re.compile(r"/@([A-Za-z0-9_.-]+)/note/(c-\d+)")
_SS_PERSON = re.compile(r"^https://substack\.com/@([A-Za-z0-9_.-]+)$")
_SS_POST = re.compile(r"^https://([A-Za-z0-9.-]+)/p/[^/?#]+")
_SS_TIME = re.compile(r"^\d{1,2} [A-Z][a-z]{2} \d{4}, \d{1,2}:\d{2} [ap]m$")
_SS_KINDS = {"Note": "note", "Post": "post", "Chat": "chat"}
_GH_STARS = re.compile(r"^(\d+) stargazers?$")
_GH_COMMENTS = re.compile(r"^(\d+) comments?$")

_DD_ID = re.compile(r"^post-(.+)-upvote-btn$")
_DD_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_DD_PERSON = re.compile(r"^https://daily\.dev/([A-Za-z0-9_-]+)$")
_DD_SOURCE = re.compile(r"^https://daily\.dev/(sources|squads)/([A-Za-z0-9_.-]+)$")
# A tag is a div whose own text is "#word" (2026-12-11: 1 to 4 on each of 34
# cards); a card with more than fit shows "+N" for the rest.
_DD_TAG = re.compile(r"^#[^\s#]+$")
_DD_MORE_TAGS = re.compile(r"^\+\d+$")

#: X's "Show more" on a long post: a <button>, no link, so clicking it expands
#: the post in place (read on all 12 cut posts of the first session). In the
#: second markup it is an unmarked <button> reading "Show more" at the end of
#: the text (3 of the 24 articles of 2026-12-10). The second form is
#: Playwright's text selector, for the session's click only.
SHOW_MORE = {"x": '[data-testid="tweet-text-show-more-link"], button:text-is("Show more")'}

_X_HANDLE = re.compile(r"^/([A-Za-z0-9_]{1,15})$")
_X_AT_HANDLE = re.compile(r"@([A-Za-z0-9_]{1,15})\b")
_X_TRANSLATED = re.compile(r"^Translated from \S.*$")
_X_AD_FROM = re.compile(r"^\s*Ad(?:\s+from\s+\S+)?\s*$")

#: Marks a kept element whose text the session expanded.
EXPANDED_ATTR = "data-mib-expanded"


@dataclass(frozen=True)
class Post:
    platform: str
    post_id: str
    url: str
    author: str | None
    community: str | None  # subreddit for Reddit; None elsewhere
    promoted: bool | None
    social_context: bool  # X: "reposted" / "liked" line above the post
    kind: str | None  # Reddit post-type; None elsewhere
    text: str | None
    created_at: str | None
    lang: str | None
    truncated: bool | None  # the feed cut the text at "Show more" and it was not expanded
    expanded: bool | None  # the session clicked "Show more", so `text` is the whole post
    quoted: bool | None  # it quotes another post (whose media `media` includes)
    media: dict | None  # {"photos", "photo_links", "videos", "card", "x_article"}
    # X: {"replies", "reposts", "likes", "bookmarks", "views"}; Reddit: {"score",
    # "comments"}; a count the page did not give is None, never 0.
    engagement: dict | None = None
    # X's second markup: the time as the page printed it ("7h", "Dec 9"),
    # relative to when the snapshot was taken. None where not read.
    time_text: str | None = None
    # Labels the platform itself printed on the post (Substack: "Fully
    # AI-assisted text"). None where not read; [] where read and none shown.
    platform_labels: list[str] | None = None
    # X: the post it quotes, {"author", "url", "text", "translated_from"}, each
    # None where the page did not give it and `text` '' where it showed no
    # words. None where `quoted` is not True.
    quoted_post: dict | None = None
    # daily.dev: the topic tags the card shows, as printed ("#local-ai"), and
    # how many more it says it hides ("+2"). None where not read.
    tags: list[str] | None = None
    tags_more: int | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _x_media(art: Tag) -> dict:
    photos: dict[str, None] = {}  # insertion-ordered: the page's own order
    videos = 0
    for ph in art.select('[data-testid="tweetPhoto"]'):
        if ph.select_one('[data-testid="videoComponent"]') is not None:
            continue  # a video's poster frame, counted below
        img = ph.select_one("img")
        photos[img.get("src") if img is not None and img.get("src") else f"#{len(photos)}"] = None
    videos = len(art.select('[data-testid="videoComponent"]'))
    return {
        "photos": len(photos),
        # The picture links exactly as the page gave them (pictures.py reads
        # the first); never rewritten to ask for a larger size.
        "photo_links": [s for s in photos if s.startswith("https://")],
        "videos": videos,
        "card": art.select_one('[data-testid="card.wrapper"]') is not None,
        "x_article": art.select_one('[data-testid="article-cover-image"]') is not None,
    }


def _x_engagement(art: Tag) -> dict | None:
    groups = art.select('[role="group"][aria-label]')
    if not groups:
        return None
    out = dict.fromkeys(_X_METRIC.values(), 0)
    for n, word in _X_COUNT.findall(groups[-1]["aria-label"]):
        out[_X_METRIC[word[:4]]] = int(n.replace(",", ""))
    return out


def _reddit_count(el: Tag, attr: str) -> int | None:
    v = (el.get(attr) or "").strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else None


def _own(el: Tag, art: Tag) -> bool:
    """`el` belongs to `art` itself, not to an article nested inside it."""
    return el.find_parent("article") is art


def _x2_status(art: Tag) -> tuple[Tag | None, Tag | None]:
    """The post's own status link, and the one printing its time (often the
    same link; a media link to the same post has no text)."""
    links = [a for a in art.find_all("a", href=True) if _X_STATUS.match(a["href"]) and _own(a, art)]
    timed = next((a for a in links if a.get_text(strip=True)), None)
    return (timed or (links[0] if links else None)), timed


def _x2_media(art: Tag) -> dict:
    photos: dict[str, None] = {}
    card = False
    for img in art.find_all("img"):
        src = img.get("src") or ""
        outer = img.find_parent("a", href=True)
        external = outer is not None and outer["href"].startswith("http")
        if "/card_img/" in src or (external and "/media/" in src):
            card = True  # a link preview, the ad's product card included
        elif src.startswith("https://pbs.twimg.com/media/"):
            photos[src] = None
    return {
        "photos": len(photos),
        "photo_links": list(photos),
        "videos": len(art.find_all("video")),
        "card": card,
        "x_article": None,
    }


def _x2_engagement(art: Tag) -> dict | None:
    labels = [
        g["aria-label"]
        for g in art.select('[role="group"][aria-label]')
        if _own(g, art) and g["aria-label"] != "Seek slider"
    ]
    if not labels:
        return None
    out = {"replies": 0, "reposts": 0, "likes": 0, "bookmarks": 0, "views": None}
    for n, word in _X_COUNT.findall(labels[-1]):
        out[_X_METRIC[word[:4]]] = int(n.replace(",", ""))
    return out


def _x2_body(art: Tag) -> tuple[Tag | None, str | None]:
    """The article's own text element, and X's "Translated from <language>" line
    when the page shows a translation. A post in its own language has its words
    in a `div[lang]`; a translated one in the first `div[dir=auto]` after that
    line holding a `span`, with no `lang` (2026-12-11: 5 of 5 translated posts,
    the name lines being `div[dir=auto]` with no element inside)."""
    body = next((d for d in art.select("div[lang]") if _own(d, art)), None)
    if body is not None:
        return body, None
    line = next(
        (s for s in art.find_all(string=True) if _X_TRANSLATED.match(s.strip()) and _own(s, art)),
        None,
    )
    if line is None:
        return None, None
    body = next(
        (
            d
            for d in line.parent.find_all_next("div", attrs={"dir": "auto"})
            if _own(d, art) and d.find("span") is not None
        ),
        None,
    )
    return body, line.strip()


def _x2_words(body: Tag | None) -> str:
    if body is None:
        return ""
    words = copy.copy(body)
    for b in words.find_all("button"):
        b.decompose()  # "Show more" is a button inside the text
    return words.get_text("")


def _x2_quoted(art: Tag) -> dict | None:
    """The post `art` quotes: an article nested inside it."""
    q = next((a for a in art.find_all("article") if a.find_parent("article") is art), None)
    if q is None:
        return None
    link, _ = _x2_status(q)
    m = _X_STATUS.match(link["href"]) if link is not None else None
    if m is not None:
        author: str | None = m.group(1)
    else:
        handle = next(
            (_X_HANDLE.match(a["href"]) for a in q.find_all("a", href=True) if _own(a, q)),
            None,
        )
        author = handle.group(1) if handle else None
    body, translated = _x2_body(q)
    return {
        "author": author,
        "url": f"https://x.com/{m.group(1)}/status/{m.group(2)}" if m else None,
        "text": _x2_words(body),
        "translated_from": translated,
    }


def _x2_post(top: Tag) -> Post | None:
    """A top-level article in X's second markup (see the module note)."""
    art, reposted = top, False
    link, timed = _x2_status(top)
    if link is None:
        inner = next((a for a in top.find_all("article") if a.find_parent("article") is top), None)
        if inner is not None:
            art, reposted = inner, True
            link, timed = _x2_status(inner)
    is_ad = any(
        _X_AD_FROM.match(s) and s.find_parent("article") is art for s in art.find_all(string=True)
    )
    body, translated = _x2_body(art)
    text = _x2_words(body)
    lang = body.get("lang") if body is not None else None
    if link is not None:
        m = _X_STATUS.match(link["href"])
        author, pid = m.group(1), m.group(2)
        url = f"https://x.com/{author}/status/{pid}"
    elif is_ad:
        handle = next(
            (
                _X_HANDLE.match(a["href"])
                for a in art.find_all("a", href=True)
                if _X_HANDLE.match(a["href"])
            ),
            None,
        )
        if handle is None:
            return None
        author = handle.group(1)
        pid = "ad-" + hashlib.sha1(f"{author}\n{text}".encode()).hexdigest()[:16]
        url = f"https://x.com/{author}"
    else:
        return None
    expanded = top.get(EXPANDED_ATTR) == "1"
    show_more = any(
        b.get_text(strip=True) == "Show more" and _own(b, art) for b in art.find_all("button")
    )
    return Post(
        platform="x",
        post_id=pid,
        url=url,
        author=author,
        community=None,
        # An ad prints "Ad from <domain>"; an organic post prints its time.
        promoted=True if is_ad else (False if timed is not None else None),
        social_context=reposted,
        kind=None,
        text=text,
        created_at=None,
        lang=None if (lang or "").lower() in _X_NO_LANGUAGE else lang,
        truncated=not expanded and show_more,
        expanded=expanded,
        quoted=any(a.find_parent("article") is art for a in art.find_all("article")),
        media=_x2_media(art),
        engagement=_x2_engagement(art),
        time_text=timed.get_text(strip=True) if timed is not None else None,
        platform_labels=[translated] if translated else [],
        quoted_post=_x2_quoted(art),
    )


def _x_post(art: Tag) -> Post | None:
    if art.get("data-testid") != "tweet":
        return _x2_post(art)
    # The post's own link is the one wrapping its timestamp. A promoted post
    # carries no timestamp, so fall back to the first status link.
    link = None
    t = art.find("time")
    if t is not None and t.find_parent("a") is not None:
        link = t.find_parent("a")
    if link is None:
        link = next((a for a in art.find_all("a", href=True) if _X_STATUS.match(a["href"])), None)
    if link is None:
        return None
    m = _X_STATUS.match(link["href"])
    if m is None:
        return None
    author, pid = m.group(1), m.group(2)
    ad_label = any(s.get_text(strip=True) == "Ad" for s in art.find_all("span"))
    # Set by Feed.replace on the element a session expanded, so a re-read of
    # the kept copy knows the text is whole even if X left its button there.
    expanded = art.get(EXPANDED_ATTR) == "1"
    # A quoted post is a second name line followed by its own text, if any:
    # text after that line is the quoted post's, never the post's own. Re-read
    # 2026-12-11 over both 2026-12-09 sessions: all 80 posts kept the text they
    # were recorded with, and 11 of the 13 quotes gave words (2 show none).
    names = art.select('[data-testid="User-Name"]')
    texts = art.select('[data-testid="tweetText"]')
    quoted_post = None
    if len(names) > 1:
        order = {id(el): i for i, el in enumerate(art.descendants)}
        split = order[id(names[1])]
        own = [t for t in texts if order[id(t)] < split]
        after = [t for t in texts if order[id(t)] > split]
        body = own[0] if own else None
        at = _X_AT_HANDLE.search(names[1].get_text(" "))
        quoted_post = {
            "author": at.group(1) if at else None,
            "url": None,  # the first markup gives the quoted post no link
            "text": after[0].get_text("") if after else "",
            "translated_from": None,
        }
    else:
        body = texts[0] if texts else None
        if len(texts) > 1:
            quoted_post = {
                "author": None,
                "url": None,
                "text": texts[1].get_text(""),
                "translated_from": None,
            }
    lang = body.get("lang") if body is not None else None
    return Post(
        platform="x",
        post_id=pid,
        url=f"https://x.com/{author}/status/{pid}",
        author=author,
        community=None,
        promoted=True if ad_label else (False if t is not None else None),
        social_context=art.select_one('[data-testid="socialContext"]') is not None,
        kind=None,
        # A post with no text element (a bare picture) has no words: '' is
        # "the page showed none", None is reserved for "not read".
        text=body.get_text("") if body is not None else "",
        created_at=t.get("datetime") if t is not None else None,
        lang=None if (lang or "").lower() in _X_NO_LANGUAGE else lang,
        truncated=not expanded
        and art.select_one('[data-testid="tweet-text-show-more-link"]') is not None,
        expanded=expanded,
        # A quoted post has its own name line, and its own text when it has words.
        quoted=len(names) > 1 or len(texts) > 1,
        media=_x_media(art),
        engagement=_x_engagement(art),
        quoted_post=quoted_post,
    )


def _dd_count(art: Tag, pid: str, what: str) -> str | None:
    label = art.select_one(f'label[for="post-{pid}-{what}-btn"]')
    return label.get_text(strip=True) if label is not None else None


def _dd_int(shown: str | None) -> int | None:
    return int(shown) if shown is not None and shown.isdigit() else None


def _dailydev_ad(art: Tag) -> Post | None:
    # The label is split into single letters across elements, so it is read
    # with every space and zero-width character taken out.
    pieces = [_DD_ZERO_WIDTH.sub("", s).strip() for s in art.find_all(string=True)]
    pieces = [s for s in pieces if s]
    squashed = re.sub(r"\s+", "", "".join(pieces))
    if "Advertisehere" not in squashed or "Promotedby" not in squashed:
        return None  # the "Happening Now" box, or anything else that is not a post
    title = pieces[0]
    advertiser = squashed.split("Promotedby", 1)[1].split("Advertisehere", 1)[0]
    return Post(
        platform="dailydev",
        post_id="ad-" + hashlib.sha1(f"{advertiser}\n{title}".encode()).hexdigest()[:16],
        # Not the ad's own link: that is daily.dev's click-tracking address
        # (api.daily.dev/v2/c?id=...), and opening it from a review page would
        # count as a click on the ad.
        url="https://daily.dev/",
        author=advertiser or None,
        community=None,
        promoted=True,
        social_context=False,
        kind="ad",
        text=title,
        created_at=None,
        lang=None,
        truncated=None,
        expanded=None,
        quoted=None,
        media=None,
    )


def _dailydev_post(art: Tag) -> Post | None:
    """An `article` of daily.dev's feed (see the module note)."""
    if art.get("data-feed-item") != "true":
        return _dailydev_ad(art)
    button = next((b for b in art.select("button[id]") if _DD_ID.match(b["id"])), None)
    link = art.select_one('a[href^="/posts/"]')
    if button is None or link is None:
        return None
    pid = _DD_ID.match(button["id"]).group(1)
    h3 = art.select_one("h3")
    title = h3.get_text(" ", strip=True) if h3 is not None else (link.get("aria-label") or "")
    summary = art.select_one("p")
    summary_text = summary.get_text(" ", strip=True) if summary is not None else ""
    hrefs = [a["href"] for a in art.select("a[href]")]
    person = next((m.group(1) for h in hrefs if (m := _DD_PERSON.match(h))), None)
    place = next((f"{m.group(1)}/{m.group(2)}" for h in hrefs if (m := _DD_SOURCE.match(h))), None)
    action = next(
        (s.get_text(strip=True) for s in art.select("a[href] span") if s.get_text(strip=True)),
        "",
    )
    kind = {"Watch video": "video", "Read post": "article"}.get(action, "post")
    when = art.select_one("time[datetime]")
    shown = {w: _dd_count(art, pid, w) for w in ("upvote", "comment", "impressions")}
    strings = [s.strip() for s in art.find_all(string=True)]
    tags = [
        s.strip()
        for s in art.find_all(string=True)
        if _DD_TAG.match(s.strip()) and s.parent is not None and s.parent.name == "div"
    ]
    more = sum(int(s[1:]) for s in strings if _DD_MORE_TAGS.match(s))
    labels = [t for c in art.select('span[class*="chip"]') if (t := c.get_text(" ", strip=True))]
    return Post(
        platform="dailydev",
        post_id=pid,
        url=f"https://daily.dev{link['href']}",
        author=person,
        # Where it was shared: a source (a publication daily.dev reads) or a squad.
        community=place,
        promoted=False,
        social_context=False,
        kind=kind,
        text="\n".join(x for x in (title, summary_text) if x),
        created_at=when["datetime"] if when is not None else None,
        lang=None,
        truncated=True,  # a card: the article or video itself is elsewhere
        expanded=False,
        quoted=False,
        media={
            "photos": 0,  # the card's cover image is not the post's own picture
            "photo_links": [],
            "videos": 1 if kind == "video" else 0,
            "card": kind == "article",
            "x_article": None,
        },
        engagement={
            "upvotes": _dd_int(shown["upvote"]),
            "comments": _dd_int(shown["comment"]),
            "impressions_shown": shown["impressions"],
        },
        platform_labels=list(dict.fromkeys(labels)),
        tags=tags,
        tags_more=more,
    )


def _ss_count(art: Tag, label: str) -> tuple[int | None, str | None]:
    """A button's number: exact when printed in full, else None; and as shown."""
    button = art.select_one(f'button[aria-label="{label}"]')
    shown = button.get_text(strip=True) if button is not None else ""
    digits = shown.replace(",", "")
    return (int(digits) if digits.isdigit() else None), (shown or None)


def _ss_body(body: Tag | None) -> tuple[str | None, bool]:
    """A note's or chat's own words, and whether the feed cut them at "See more"."""
    if body is None:
        return None, False
    b = copy.copy(body)
    cut = False
    for s in b.find_all(string=True):
        if s.strip() == "See more":
            cut = True
            s.extract()
    for card in b.select('[data-testid="feed-attachment-link"]'):
        card.decompose()  # a link card: counted in `media`, not the note's words
    paras = [p.get_text(" ", strip=True) for p in b.select("p")]
    paras = [p for p in paras if p]
    text = "\n".join(paras) if paras else b.get_text(" ", strip=True)
    return text or None, cut


def _substack_post(art: Tag) -> Post | None:
    """A `[role=article]` item of Substack's feed (see the module note)."""
    kind = _SS_KINDS.get(art.get("aria-label") or "")
    if kind is None:
        return None  # "People to follow", or anything else that is not a post
    hrefs = [a.get("href", "") for a in art.select("a[href]")]
    author = next((m.group(1) for h in hrefs if (m := _SS_PERSON.match(h))), None)
    when = next((a["title"] for a in art.select("a[title]") if _SS_TIME.match(a["title"])), None)
    community = None
    if kind == "note":
        m = next((m for h in hrefs if (m := _SS_NOTE.search(h))), None)
        if m is None:
            return None
        pid, url = m.group(2), f"https://substack.com/@{m.group(1)}/note/{m.group(2)}"
        text, cut = _ss_body(art.select_one('[class*="feedCommentBody-"]'))
    elif kind == "post":
        link = next((a for a in art.select("a[href]") if _SS_POST.match(a["href"])), None)
        if link is None:
            return None
        url = pid = link["href"].split("?", 1)[0]
        community = _SS_POST.match(url).group(1)  # the publication, as the seed list names it
        # The link holds the publication's name, then the title, subtitle and
        # the post's first lines: a preview, so the words are a lower bound.
        text, cut = "\n".join(list(link.stripped_strings)[1:]) or None, True
    else:
        body = next(
            (
                e
                for e in art.find_all(True)
                if any(c.startswith("body-") for c in e.get("class") or [])
            ),
            None,
        )
        text, cut = _ss_body(body)
        chat = art.select_one('a[href^="/chat/"]')
        url = f"https://substack.com{chat['href']}" if chat is not None else "https://substack.com/"
        pid = "chat-" + hashlib.sha1(f"{author}\n{text}".encode()).hexdigest()[:16]
    photos = list(
        dict.fromkeys(im["src"] for im in art.select("img[src]") if ",c_limit," in im["src"])
    )
    counts = {w: _ss_count(art, w.capitalize()) for w in ("like", "comment", "restack")}
    labels = list(
        dict.fromkeys(s for s in art.stripped_strings if "AI-assisted" in s or "AI-generated" in s)
    )
    return Post(
        platform="substack",
        post_id=pid,
        url=url,
        author=author,
        community=community,
        promoted=False,  # the page names every item's kind: note, post or chat
        social_context=False,
        kind=kind,
        text=text,
        created_at=None,
        lang=None,
        truncated=cut,
        expanded=False,
        quoted=None,
        media={
            "photos": len(photos),
            "photo_links": photos,
            "videos": len(art.select("video")),
            "card": kind == "post"
            or art.select_one('[data-testid="feed-attachment-link"]') is not None,
            "x_article": None,
        },
        engagement={
            "likes": counts["like"][0],
            "comments": counts["comment"][0],
            "restacks": counts["restack"][0],
            "likes_shown": counts["like"][1],
            "comments_shown": counts["comment"][1],
            "restacks_shown": counts["restack"][1],
        },
        time_text=when,
        platform_labels=labels,
    )


def _gh_payload(raw: str | None, *keys: str):
    try:
        out = json.loads(raw or "")
        for k in keys:
            out = out[k]
        return out
    except (ValueError, KeyError, TypeError):
        return None


def _github_post(art: Tag) -> Post | None:
    """An `article` card of GitHub's feed (see the module note)."""
    card = _gh_payload(art.get("data-hydro-view"), "payload", "feed_card")
    if not isinstance(card, dict) or not card.get("card_type") or card.get("resource_id") is None:
        return None
    own = copy.copy(art)
    for inner in own.select("article"):
        inner.decompose()  # a trending card holds the next card: read on its own
    links: dict[str, Tag] = {}
    for a in own.select("a[href][data-hydro-click]"):
        target = _gh_payload(a["data-hydro-click"], "payload", "click_target")
        if isinstance(target, str):
            links.setdefault(target, a)
    repo_link = links.get("repository_link")
    repo = repo_link["href"].strip("/") if repo_link is not None else None
    user_link = links.get("feed_user_link")
    author = user_link.get_text(strip=True) if user_link is not None else None
    if author is None and repo:
        author = repo.split("/", 1)[0]  # a repository card: its owner
    main = None
    if repo:
        main = next(
            (
                a
                for a in own.select("a[href]")
                if re.match(
                    rf"^/{re.escape(repo)}/(pull|issues|releases|discussions|commit)/", a["href"]
                )
            ),
            None,
        )
    body = own.select_one(".comment-body")
    if main is not None:
        url = f"https://github.com{main['href']}"
        words = [main.get_text(" ", strip=True), body.get_text(" ", strip=True) if body else ""]
        cut = any(a.get_text(strip=True) == "Read more" for a in own.select("a"))
    else:
        url = f"https://github.com/{repo}" if repo else "https://github.com/feed"
        # The repository's description: a plain-text block, no link or button in it.
        desc = next(
            (
                d
                for d in own.select("div.pt-2 > div")
                if d.get_text(strip=True) and d.find(["a", "button", "div", "section"]) is None
            ),
            None,
        )
        words = [repo or "", desc.get_text(" ", strip=True) if desc is not None else ""]
        cut = words[1].endswith("…")
    when = own.select_one("relative-time[datetime]")
    stars = next(
        (
            int(m.group(1))
            for a in own.select("a[aria-label]")
            if (m := _GH_STARS.match(a["aria-label"]))
        ),
        None,
    )
    comments = next(
        (
            int(m.group(1))
            for a in own.select("a")
            if (m := _GH_COMMENTS.match(a.get_text(strip=True)))
        ),
        None,
    )
    kind = card["card_type"].lower()
    return Post(
        platform="github",
        post_id=f"{kind}-{str(card.get('resource_type') or '').lower()}-{card['resource_id']}",
        url=url,
        author=author,
        community=repo,
        promoted=False,  # every card names its type in GitHub's own data
        social_context=False,
        kind=kind,
        text="\n".join(w for w in words if w) or None,
        created_at=when["datetime"] if when is not None else None,
        lang=None,
        truncated=cut,
        expanded=False,
        quoted=None,
        media=None,
        engagement={"stars": stars, "comments": comments},
    )


def _old_reddit_kind(el: Tag) -> str:
    """The new layout's post-type word for an old-layout post."""
    domain = el.get("data-domain") or ""
    if domain.startswith("self."):
        return "text"
    if el.get("data-is-gallery") == "true":
        return "gallery"
    if domain == "i.redd.it":
        return "image"
    if domain == "v.redd.it":
        return "video"
    return "link"


def _old_reddit_post(el: Tag) -> Post | None:
    """A `div.thing` of Reddit's old layout (see the module note)."""
    pid = el.get("data-fullname")
    permalink = el.get("data-permalink")
    if not pid or not permalink:
        return None
    title_el = el.select_one("a.title")
    title = title_el.get_text(" ", strip=True) if title_el is not None else ""
    body_el = el.select_one(".expando .md")
    body = body_el.get_text(" ", strip=True) if body_el is not None else ""
    kind = _old_reddit_kind(el)
    when = el.select_one("time[datetime]")
    return Post(
        platform="reddit",
        post_id=pid,
        url=f"https://www.reddit.com{permalink}",
        author=el.get("data-author"),
        community=el.get("data-subreddit-prefixed"),
        # The page says it either way: data-promoted, and the `promoted` class.
        promoted=el.get("data-promoted") == "true" or "promoted" in (el.get("class") or []),
        social_context=False,
        kind=kind,
        text="\n".join(x for x in (title, body) if x),
        created_at=when["datetime"] if when is not None else None,
        lang=None,
        # A self post's body is behind the collapsed expando: the title is
        # all the listing shows, so the words are a lower bound.
        truncated=True if kind == "text" and not body else None,
        expanded=None,
        quoted=None,
        media=None,
        engagement={
            "score": _reddit_count(el, "data-score"),
            "comments": _reddit_count(el, "data-comments-count"),
        },
    )


def _reddit_post(el: Tag) -> Post | None:
    if el.name == "div":
        return _old_reddit_post(el)
    is_ad = el.name == "shreddit-ad-post"
    pid = el.get("id") or el.get("post-id")
    permalink = el.get("permalink") or el.get("content-href")
    if not pid or not permalink:
        return None
    url = permalink if permalink.startswith("http") else f"https://www.reddit.com{permalink}"
    title = (el.get("post-title") or "").strip()
    body_el = el.select_one('[slot="text-body"]')
    body = body_el.get_text(" ", strip=True) if body_el is not None else ""
    return Post(
        platform="reddit",
        post_id=pid,
        url=url,
        author=el.get("author"),
        community=el.get("subreddit-prefixed-name"),
        # Reddit's page marks an ad by its element, so both answers are read
        # from the page, not inferred.
        promoted=is_ad,
        social_context=False,
        kind=el.get("post-type"),
        text="\n".join(x for x in (title, body) if x),
        created_at=el.get("created-timestamp"),
        lang=None,
        truncated=None,
        expanded=None,
        quoted=None,
        media=None,
        engagement={
            "score": _reddit_count(el, "score"),
            "comments": _reddit_count(el, "comment-count"),
        },
    )


_ELEMENT_PARSERS = {
    "x": _x_post,
    "reddit": _reddit_post,
    "dailydev": _dailydev_post,
    "substack": _substack_post,
    "github": _github_post,
}


def _posts(platform: str, html: str) -> list[tuple[Post, Tag]]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    outer = _TOP_LEVEL_ONLY.get(platform)
    for el in soup.select(SELECTORS[platform]):
        if outer is not None and el.find_parent(**outer) is not None:
            continue  # a reposted or quoted post, read with the item holding it
        p = _ELEMENT_PARSERS[platform](el)
        if p is not None:
            out.append((p, el))
    return out


def parse_x(html: str) -> list[Post]:
    return [p for p, _ in _posts("x", html)]


def parse_reddit(html: str) -> list[Post]:
    return [p for p, _ in _posts("reddit", html)]


def parse_dailydev(html: str) -> list[Post]:
    return [p for p, _ in _posts("dailydev", html)]


def parse_substack(html: str) -> list[Post]:
    return [p for p, _ in _posts("substack", html)]


def parse_github(html: str) -> list[Post]:
    return [p for p, _ in _posts("github", html)]


PARSERS = {
    "x": parse_x,
    "reddit": parse_reddit,
    "dailydev": parse_dailydev,
    "substack": parse_substack,
    "github": parse_github,
}


class Feed:
    """A session's posts in first-seen order, and the small copy that is kept.

    Stops taking posts at `limit`, so the kept copy holds exactly the posts the
    session record lists.
    """

    def __init__(self, platform: str, limit: int):
        if platform not in _ELEMENT_PARSERS:
            raise ValueError(f"no parser for {platform!r}")
        self.platform = platform
        self.limit = limit
        self.posts: list[dict] = []
        self._seen: set[str] = set()
        self._kept: list[tuple[int, str]] = []

    @property
    def full(self) -> bool:
        return len(self.posts) >= self.limit

    def add_snapshot(self, html: str, snapshot_index: int) -> int:
        """Fold one snapshot in; return how many posts it added."""
        added = 0
        for post, el in _posts(self.platform, html):
            if self.full:
                break
            if post.post_id in self._seen:
                continue
            self._seen.add(post.post_id)
            self.posts.append(
                {
                    "position": len(self.posts) + 1,
                    "first_snapshot": snapshot_index,
                    **post.as_dict(),
                }
            )
            for svg in el.find_all("svg"):
                svg.decompose()
            self._kept.append((snapshot_index, str(el)))
            added += 1
        return added

    def replace_expanded(self, post_id: str, element_html: str) -> dict | None:
        """Swap in a post's element as it reads after "Show more" was clicked.

        The element is marked expanded, re-parsed, and replaces both the post's
        fields and its kept copy; position and first snapshot stay. Returns the
        new post, or None (nothing changed) when the element is not that post.
        """
        soup = BeautifulSoup(element_html, "lxml")
        el = soup.select_one(SELECTORS[self.platform])
        if el is None:
            return None
        el[EXPANDED_ATTR] = "1"
        post = _ELEMENT_PARSERS[self.platform](el)
        if post is None or post.post_id != post_id:
            return None
        i = next((n for n, p in enumerate(self.posts) if p["post_id"] == post_id), None)
        if i is None:
            return None
        old = self.posts[i]
        self.posts[i] = {
            "position": old["position"],
            "first_snapshot": old["first_snapshot"],
            **post.as_dict(),
        }
        for svg in el.find_all("svg"):
            svg.decompose()
        self._kept[i] = (self._kept[i][0], str(el))
        return self.posts[i]

    def compact(self) -> bytes:
        """The kept copy: each post's element, grouped by the snapshot that first
        showed it, gzipped with no timestamp so equal posts give equal bytes."""
        sections: dict[int, list[str]] = {}
        for idx, frag in self._kept:
            sections.setdefault(idx, []).append(frag)
        html = "\n".join(
            f'<section data-snapshot="{i}">{"".join(frags)}</section>'
            for i, frags in sections.items()
        )
        return gzip.compress(html.encode("utf-8"), mtime=0)

    @classmethod
    def from_compact(cls, platform: str, data: bytes, limit: int) -> Feed:
        feed = cls(platform, limit)
        soup = BeautifulSoup(gzip.decompress(data).decode("utf-8"), "lxml")
        for sec in soup.select("section[data-snapshot]"):
            feed.add_snapshot(str(sec), int(sec["data-snapshot"]))
        return feed
