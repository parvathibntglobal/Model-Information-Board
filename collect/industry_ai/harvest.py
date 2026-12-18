"""Stage 1, harvest: the contract's queries, per domain and platform, as Items.

EVERY PLATFORM THROUGH ITS OWN GATED ENTRY POINT (`harvester_for_source`, or
`fetcher_for_source` for feeds), so the terms rulings, robots.txt, rate limits
and RapidAPI quota recording apply exactly as they do for the model fetch. A
refused or unconfigured platform is reported and skipped; the others still run.

EVERY RAW PAGE IS STORED BEFORE ANYTHING IS READ (the adapters do this), so a
later rule change can be re-applied without a request.

THE REQUEST CAP IS CHECKED BEFORE EACH QUERY. A query that would pass its
platform's `run.max_requests` is not run, and the run log names it - "capped"
must never read as "found nothing" (rule 4).

What this module returns is every item the searches returned, before any rule.
The sieve, dedupe, filters and labels are pipeline.py's.
"""

from __future__ import annotations

import dataclasses
import html
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from collect.industry_ai import media
from collect.industry_ai.config import PLATFORMS, WATCH_PLATFORMS, Config
from collect.industry_ai.rules import Item, first_link

_TAG = re.compile(r"<[^>]+>")
BODY_MAX = 8000



def _skip_reason(e: Exception) -> str:
    """Why a platform was skipped, on one line: the error's own words, folded and cut
    to 400 characters, or its type when it has none."""
    return " ".join(str(e).split())[:400] if str(e) else type(e).__name__

def plain(text: str | None) -> str:
    if not text:
        return ""
    t = html.unescape(_TAG.sub(" ", text))
    return re.sub(r"\s+", " ", t).strip()[:BODY_MAX]


def when(value: Any) -> datetime | None:
    """A real timestamp or None - never the fetch time (rule 6)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value, tz=UTC)
    s = str(value).strip()
    for fmt in ("%a %b %d %H:%M:%S %z %Y",):  # X's created_at
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except ValueError:
        return None


@dataclass
class QueryStat:
    """One query's yield, for the run log and the "prune?" flag."""

    key: str  # "iai:<domain>:<platform>:<query>"
    domain: str
    platform: str
    query: str
    requests: int = 0
    items: int = 0
    status: str = "ok"  # ok | capped | error | skipped
    detail: str = ""


@dataclass
class Harvest:
    items: dict[str, Item] = field(default_factory=dict)
    queries: list[QueryStat] = field(default_factory=list)
    # Every platform a run can spend on, watch-only ones (Instagram) included.
    requests: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys((*PLATFORMS, *WATCH_PLATFORMS), 0))
    notes: list[str] = field(default_factory=list)
    quota: dict[str, Any] = field(default_factory=dict)
    #: Per arm and platform, an adapter's schema-move detectors summed over its
    #: queries ("x", "watch x"), only where one fired. Written to `iai_run.counts`
    #: by scripts/run_industry_ai.py, which also prints the matching note (#717).
    adapter_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    #: X user ids this run looked up (#768, `watch.x_read: timeline`): handle,
    #: lower-cased -> (user id, screen name as X answered). Saved by
    #: scripts/run_industry_ai.py (`store.save_x_accounts`), so each is looked up once.
    x_ids_found: dict[str, tuple[str, str | None]] = field(default_factory=dict)

    def add(self, item: Item, *, domain: str | None, key: str) -> None:
        """One item per id, however many queries found it; every finding
        domain becomes a hint, every finding query a key. A watch source has no
        domain (`None`): its items are filed by their own terms in `label`."""
        have = self.items.get(item.id)
        if have is None:
            self.items[item.id] = item
            have = item
        if domain:
            have.domain_hints.add(domain)
        have.query_keys.add(key)


class Budget:
    """Requests left per platform this run."""

    def __init__(self, caps: dict[str, int]):
        self.left = dict(caps)

    def allows(self, platform: str, cost: int) -> bool:
        return self.left.get(platform, 0) >= cost

    def spend(self, platform: str, n: int) -> None:
        self.left[platform] = self.left.get(platform, 0) - n


def plan(cfg: Config, *, domains: list[str], platforms: list[str]) -> list[tuple[str, str, str]]:
    """Every (scope, platform, query) a run would ask, in file order. `scope` is
    the domain, or "<domain>/<group>" for a group's own queries. No network."""
    out = []
    for d in domains:
        dom = cfg.domains[d]
        scopes = [(d, dom.terms.queries)] + [
            (f"{d}/{g}", grp.terms.queries) for g, grp in dom.groups.items()
        ]
        for scope, q in scopes:
            for p in platforms:
                if p == "reddit":
                    out += [(scope, p, f"r/{s}") for s in q["reddit"]["subreddits"]]
                    out += [(scope, p, s) for s in q["reddit"]["search"]]
                elif p == "feeds":
                    out += [(scope, p, f) for f in q["feeds"]]
                else:
                    out += [(scope, p, s) for s in q[p]["search"]]
    return out


def round_robin(wanted: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """One platform's (scope, query) list, taken a domain at a time in turn.

    FAIR UNDER THE CAP (#644 review, point 7): walked in file order, one budget
    per platform starved whichever domains were listed last, and the log read as
    "those domains had nothing". In turn, every domain gets its first query
    before any gets its second."""
    by_domain: dict[str, list[tuple[str, str]]] = {}
    for scope, q in wanted:
        by_domain.setdefault(scope.split("/", 1)[0], []).append((scope, q))
    lists = list(by_domain.values())
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x)]
    return out


# ── item builders, one per platform ──────────────────────────────────────────


def _with_media_text(found: tuple[str | None, list[str]]) -> dict:
    """`Item` fields for the text that came with a post's media (#679 step 1)."""
    text, kinds = found
    return {"media_text": plain(text) if text else None, "media_text_from": tuple(kinds)}


def _reddit_item(post) -> Item:
    raw = post.raw or {}
    body = plain(post.selftext)
    # REMOVED BY ITS MODERATORS, ITS AUTHOR OR REDDIT (iai-17): `removed_by_category`
    # says so even where the text still came back. Recorded as `removed_by`, never
    # written over the text (#747 review): the filter drops on it (rules.filter_reason),
    # and a post Reddit restores is kept again.
    # THREE STATES (#747 re-review): '' = the payload carries the field and it is
    # empty (not removed); None = the payload does not carry it at all, so the stored
    # answer stands (store._UPSERT). The AI Watch runs' pages carry it on every post
    # (search and subreddit listings, 2026-12-09/11/13, 129 pages); 346 slimmer pages
    # stored up to 2026-11-09 do not, and a field left out must not undo a removal.
    removed_by = (str(raw["removed_by_category"] or "").strip()
                  if "removed_by_category" in raw else None)
    # THREE STATES, like `removed_by` (2026-12-14 review): '' = the payload carries the
    # field and it is empty (a moderator took the flair off, so the stored one is
    # cleared); None = no such field, so the stored flair stands.
    # STORED READABLE (iai-21, the 2026-12-15 relabel): Reddit sends flair text
    # HTML-escaped ("Tips &amp; Tricks"). Matching already read entities (config.flair_key,
    # iai-18), but the stored text reached the run log and the page escaped.
    flair = (html.unescape(str(raw["link_flair_text"] or "")).strip()
             if "link_flair_text" in raw else None)
    permalink = raw.get("permalink")
    url = f"https://www.reddit.com{permalink}" if permalink else post.url
    dest = raw.get("url_overridden_by_dest") or (post.url if post.url != url else None)
    return Item(
        id=f"reddit:{post.external_id}",
        platform="reddit",
        external_id=post.external_id,
        url=url,
        title=plain(post.title),
        body=body,
        created_at=post.created_at,
        author_id=post.author_fullname,
        flair=flair,
        removed_by=removed_by,
        engagement=post.engagement,
        link=dest,
        media_kind=media.reddit(raw),
        **_with_media_text(media.reddit_text(raw)),
        picture_url=media.reddit_picture(raw),
    )


#: X's id epoch (2010-11-04T01:42:54.657Z, in ms): a post id is a "snowflake" whose
#: top bits are its creation time in ms since this epoch.
_X_EPOCH_MS = 1288834974657


def x_id_time(post_id: str | None) -> datetime | None:
    """WHEN AN X POST WAS CREATED, read from its id (iai-17; the blog review of
    2026-12-09 found 129 posts with no date). X's ids carry the creation time in ms in
    their top bits, so this is the post's own timestamp, not a guess (rule 6). Used
    ONLY when the payload carries no date. None for an id that is not a number, or one
    from before snowflake ids (2010), whose bits say nothing."""
    try:
        n = int(str(post_id))
    except (TypeError, ValueError):
        return None
    ms = (n >> 22) + _X_EPOCH_MS
    if n < (1 << 22) or ms <= _X_EPOCH_MS:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _json(value) -> dict:
    if isinstance(value, dict):
        return value
    try:
        import json

        got = json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def x_link(payload) -> str | None:
    """THE FULL URL an X post links to, from the payload's entities (iai-17). The text
    holds only a t.co short link, which differs on every post and is a social host, so
    two accounts linking one product page were never folded as one shared link. The
    same field the model fetch reads (scripts/fetch_model.py `payload_links`). The
    first URL that is not X's own (a quoted post's status link). The flat page of
    2026-12-16 sends the full URLs as strings under `tags.links` (collect/adapters/
    x.py, module docstring); the legacy entities are read where they are sent."""
    post = _json(payload)
    legacy = post.get("legacy") or {}
    urls = [(u or {}).get("expanded_url") for u in (legacy.get("entities") or {}).get("urls") or []]
    urls += [u for u in (post.get("tags") or {}).get("links") or [] if isinstance(u, str)]
    for url in urls:
        if url and not re.match(r"https?://(www\.)?(x|twitter)\.com/", url):
            return url
    return None


def bluesky_link(raw: dict | None) -> str | None:
    """THE FULL URL a Bluesky post links to (iai-17): a link facet's `uri`, else the
    external embed's. The text shows only a shortened display form."""
    record = (raw or {}).get("record") or {}
    for facet in record.get("facets") or []:
        for f in facet.get("features") or []:
            if str(f.get("$type", "")).endswith("#link") and f.get("uri"):
                return f["uri"]
    for embed in (record.get("embed"), (raw or {}).get("embed")):
        uri = ((embed or {}).get("external") or {}).get("uri")
        if uri:
            return uri
    return None


def _x_item(post, thread_parts: int | None = None) -> Item:
    created = when(post.created_at) or x_id_time(post.post_id)
    replied = getattr(post, "replied_to_id", None)
    return Item(
        id=f"x:{post.post_id}",
        platform="x",
        external_id=post.post_id,
        url=post.url,
        title="",
        body=plain(post.text),
        created_at=created,
        author_id=post.author_external_id,
        lang=post.lang,
        engagement=post.engagement,
        link=x_link(getattr(post, "payload", None)) or first_link(post.text),
        reply_to=f"x:{replied}" if replied else None,
        media_kind=media.x(getattr(post, "payload", None)),
        **_with_media_text(media.x_text(getattr(post, "payload", None))),
        picture_url=media.x_picture(getattr(post, "payload", None)),
        thread_parts=thread_parts,
    )


def fold_threads(posts: list, user_id: str, max_chars: int) -> tuple[list[tuple[Any, int]], dict]:
    """ONE POST PER THREAD (#768, Parvathi 2026-12-15): the account's own replies
    under its own post are joined onto the thread's first post, in time order.

    Returns ([(post, parts)], tally). The first post keeps its id, link, date,
    engagement and media; only its text grows, by each part's text after a blank line,
    and stops at `max_chars` (`tally["cut_threads"]`). `parts` counts the posts joined,
    1 for a post on its own. A PART WHOSE CHAIN LEADS TO A POST NOT ON THE PAGES READ
    (older than the window, or past the page cap) IS KEPT, NOT DROPPED (2026-12-17,
    Parvathi): the earliest part read starts a thread of its own, and the parts after
    it are joined onto it (`tally["parent_not_read"]` counts those starts). On 16 Dec
    2026 dropping them lost 81 and 79 of the accounts' own posts in the two runs.
    Labelling then flags it `reply_parent_missing` when the first post is not stored
    either (collect/industry_ai/pipeline.py): a flag, never a drop (rule 8).
    Engagement is the first post's own; the parts' counts are not added (each part is
    a separate post on X, with its own readers)."""
    from collect.adapters.x import post_time, replied_user_id

    by_id = {p.post_id: p for p in posts}

    def parent(p):
        if p.replied_to_id and replied_user_id(p) == user_id:
            return by_id.get(p.replied_to_id, False)  # False: a parent not read
        return None

    def first_of(p):
        """(the earliest post of `p`'s chain that was read, whether its parent was
        not read)."""
        seen = {p.post_id}
        while True:
            up = parent(p)
            if up is None:
                return p, False
            if up is False:
                return p, True
            if up.post_id in seen:  # a loop: never on X, but never an endless walk
                return p, False
            seen.add(up.post_id)
            p = up

    roots: dict[str, list] = {}
    tally = {"threads": 0, "joined_parts": 0, "parent_not_read": 0, "cut_threads": 0}
    for p in posts:
        top, cut = first_of(p)
        if top is p:
            roots.setdefault(p.post_id, [])
            tally["parent_not_read"] += cut
        else:
            roots.setdefault(top.post_id, []).append(p)

    def order(p):
        t = post_time(p)
        return (t.timestamp() if t else 0.0, int(p.post_id) if p.post_id.isdigit() else 0)

    out = []
    for rid, parts in roots.items():
        root = by_id[rid]
        if not parts:
            out.append((root, 1))
            continue
        parts.sort(key=order)
        text = "\n\n".join([root.text, *(p.text for p in parts)])
        if len(text) > max_chars:
            text = text[:max_chars].rstrip()
            tally["cut_threads"] += 1
        tally["threads"] += 1
        tally["joined_parts"] += len(parts)
        out.append((dataclasses.replace(root, text=text), 1 + len(parts)))
    return out, tally


def _github_item(hit) -> Item:
    return Item(
        id=f"github:{hit.external_id}",
        platform="github",
        external_id=hit.external_id,
        url=hit.html_url,
        title=plain(hit.title),
        body=plain(hit.body),
        created_at=when(hit.created_at),
        author_id=hit.author_external_id,
        engagement={"reactions": hit.reactions, "comments": hit.comment_count},
    )


def _hn_item(h: dict) -> Item:
    oid = str(h["objectID"])
    # A COMMENT (a watched author's) answers its parent (iai-17); a story answers none.
    parent = h.get("parent_id") if h.get("comment_text") else None
    return Item(
        id=f"hackernews:{oid}",
        platform="hackernews",
        external_id=oid,
        url=f"https://news.ycombinator.com/item?id={oid}",
        # A comment (a watched author's) has no title: its text is the body, and
        # the story it sits under is not this item's title - never borrowed.
        title=plain(h.get("title")),
        body=plain(h.get("story_text") or h.get("comment_text")),
        created_at=when(h.get("created_at")),
        author_id=h.get("author"),
        engagement={"points": h.get("points"), "comments": h.get("num_comments")},
        link=h.get("url"),
        reply_to=f"hackernews:{parent}" if parent else None,
        media_kind=media.hackernews(h),
    )


def _devto_item(hit) -> Item:
    body = " ".join([plain(hit.description), " ".join(f"#{t}" for t in hit.tags)]).strip()
    return Item(
        id=f"devto:{hit.article_id}",
        platform="devto",
        external_id=str(hit.article_id),
        url=hit.url,
        title=plain(hit.title),
        body=body,
        created_at=when(hit.published_at),
        author_id=hit.author_external_id,
        lang=hit.language,
        engagement={"reactions": hit.reactions, "comments": hit.comments},
    )


def _bluesky_item(hit) -> Item:
    raw = getattr(hit, "raw", None) or {}
    parent = (((raw.get("record") or {}).get("reply") or {}).get("parent") or {}).get("uri")
    return Item(
        id=f"bluesky:{hit.uri}",
        platform="bluesky",
        external_id=hit.uri,
        url=hit.url,
        title="",
        body=plain(hit.text),
        created_at=when(hit.created_at),
        author_id=hit.did,
        lang=hit.lang,
        engagement={"likes": hit.likes, "comments": hit.replies},
        link=bluesky_link(raw) or first_link(hit.text),
        reply_to=f"bluesky:{parent}" if parent else None,
        media_kind=media.bluesky(getattr(hit, "raw", None) or {}),
        **_with_media_text(media.bluesky_text(getattr(hit, "raw", None) or {})),
        picture_url=media.bluesky_picture(getattr(hit, "raw", None) or {}),
    )


def _instagram_item(node: dict) -> Item:
    """One post node of an Instagram account feed (collect/adapters/instagram.py).
    `taken_at_timestamp` is epoch seconds; absent stays absent (rule 6)."""
    from collect.adapters.instagram import caption_of

    code = str(node.get("shortcode") or node.get("id") or "")
    ts = node.get("taken_at_timestamp")
    owner = node.get("owner") or {}
    text = caption_of(node)
    likes = (node.get("edge_media_preview_like") or {}).get("count")
    comments = (node.get("edge_media_to_comment") or {}).get("count")
    return Item(
        id=f"instagram:{code}",
        platform="instagram",
        external_id=code,
        url=f"https://www.instagram.com/p/{code}/",
        title="",
        body=plain(text),
        created_at=datetime.fromtimestamp(ts, UTC) if isinstance(ts, int) else None,
        author_id=str(owner["id"]) if owner.get("id") else None,
        engagement={"likes": likes, "comments": comments},
        link=first_link(text),
        media_kind=media.instagram(node),
        picture_url=media.instagram_picture(node),
    )


def _feed_item(fid: str, e) -> Item:
    return Item(
        id=f"feeds:{fid}|{e.entry_id}",
        platform="feeds",
        external_id=f"{fid}|{e.entry_id}",
        url=e.url,
        title=plain(e.title),
        body=plain(e.summary_html or e.content_html),
        created_at=when(e.published_at),
        author_id=e.author,
        link=e.url,
    )


# ── the harvest ──────────────────────────────────────────────────────────────


def harvest(
    cfg: Config,
    *,
    domains: list[str],
    platforms: list[str],
    contract,
    store,
    client_factory: Callable[..., Any],
    since: datetime,
    log: Callable[[str], None] = print,
    watch_since: datetime | None = None,
    x_ids: dict[str, str] | None = None,
) -> Harvest:
    """Run every planned query within its platform's cap. Returns all items.

    With `watch_since`, the observer's watch lists run too, after the keyword
    queries, under their OWN caps (`watch.max_requests`), reading back to
    `watch_since`. `x_ids` (#768): the stored X user ids, handle lower-cased -> id,
    so an X timeline is read with no lookup (`store.x_accounts`)."""
    out = Harvest()
    # KEYWORD QUERIES RUN ONLY ON THE KEYWORD PLATFORMS. A watch-only platform
    # (Instagram, 2026-11-25) has no keyword queries and no `run.max_requests`;
    # it is passed through to the watch lists below.
    kw_platforms = [p for p in platforms if p in PLATFORMS]
    budget = Budget({p: int(cfg.run["max_requests"][p]) for p in kw_platforms})
    rows = {p.get("id"): p for p in contract.platforms}
    by_platform: dict[str, list[tuple[str, str]]] = {}
    for scope, p, q in plan(cfg, domains=domains, platforms=kw_platforms):
        by_platform.setdefault(p, []).append((scope, q))

    for platform in kw_platforms:
        wanted = round_robin(by_platform.get(platform, []))
        if not wanted:
            continue
        try:
            runner = _RUNNERS[platform](cfg, rows, contract, store, client_factory, since)
        except Exception as e:  # noqa: BLE001 - one refused platform must not stop the rest
            # THE WHOLE REASON, folded to one line (2026-12-09): the terms gate
            # puts its "why" after its first line, which alone ended in a colon.
            reason = _skip_reason(e)
            out.notes.append(f"{platform}: skipped - {reason}")
            for d, q in wanted:
                out.queries.append(
                    QueryStat(
                        f"iai:{d}:{platform}:{q}", d, platform, q, status="skipped", detail=reason
                    )
                )
            continue
        seen_feed: dict[str, list[Item]] = {}
        for d, q in wanted:
            stat = QueryStat(f"iai:{d}:{platform}:{q}", d, platform, q)
            out.queries.append(stat)
            if platform == "feeds" and q in seen_feed:
                # ONE FEED, ONE REQUEST, whichever domains list it.
                for it in seen_feed[q]:
                    out.add(it, domain=d.split("/", 1)[0], key=stat.key)
                stat.items, stat.detail = len(seen_feed[q]), "same feed as another domain"
                continue
            items, _ = _run_query(
                runner, q, stat, budget, out, platform,
                cap_note=f"{platform} request cap reached ({cfg.run['max_requests'][platform]})",
            )
            if items is None:
                continue
            if platform == "feeds":
                seen_feed[q] = items
            for it in items:
                out.add(it, domain=d.split("/", 1)[0], key=stat.key)
        _shape_note(runner, platform, out)
        quota = getattr(runner, "quota", None)
        if quota:
            out.quota[platform] = quota
        close = getattr(runner, "close", None)
        if close:
            close()
        log(
            f"  {platform}: {out.requests[platform]} request(s), "
            f"{sum(s.items for s in out.queries if s.platform == platform)} item(s)"
        )
    if watch_since is not None:
        _harvest_watch(cfg, out, platforms, rows, contract, store, client_factory, watch_since, log,
                       x_ids=x_ids or {})
    return out


def _shape_note(runner, arm: str, out: Harvest) -> None:
    """A runner's schema-move detectors, when any fired, into the run's notes and
    `out.adapter_counts` (#717 review, point 1: they reached only `counts()`, which no
    run reads, so 4 Dec's undated posts said nothing). A runner without them (every
    platform but X today) adds nothing."""
    shape = getattr(runner, "shape", None)
    if not shape or not any(shape.values()):
        return
    from collect.adapters.x import shape_warnings

    out.adapter_counts[arm] = dict(shape)
    out.notes += [f"{arm}: {w}" for w in shape_warnings(shape)]


def _run_query(runner, q, stat, budget, out, platform, *,
               cap_note) -> tuple[list[Item] | None, bool | None]:
    """One query, under its budget: the steps BOTH the keyword loop and the watch loop
    take, in one place so they cannot drift apart (#650 review, point 2). Returns
    (items, provider_failed): items, or None when the query was not run (capped) or
    raised; provider_failed as the runner said (`provider_failed`), False when nothing
    failed, None when the query was not run or its runner does not tell.

    The runner returns (items, used, detail, failure, provider_failed), unpacked
    strictly, so a runner that leaves a value out raises and its query is marked
    `error`, never read as "nothing failed" (rule 12; #648). A FAILED SEARCH MUST NOT
    READ AS "FOUND NOTHING" (rule 4; the first dry run, #646: GitHub's 401s and
    dev.to's 429s showed as ok, 0 items): its query is `error`, and items from the
    pages that did answer are still kept. A runner that RAISED is counted as the
    provider failing (True): a timeout raised out of an adapter looks exactly so, and
    nothing in an exception says the provider answered."""
    cost = runner.cost(q)
    if not budget.allows(platform, cost):
        stat.status = "capped"
        stat.detail = f"not run: {cap_note}"
        return None, None
    try:
        items, used, detail, failure, provider = runner.run(q)
    except Exception as e:  # noqa: BLE001 - one failed query must not stop the platform
        stat.status, stat.detail = "error", f"{type(e).__name__}: {str(e)[:160]}"
        budget.spend(platform, cost)
        out.requests[platform] += cost
        return None, True
    budget.spend(platform, used)
    out.requests[platform] += used
    stat.requests, stat.items, stat.detail = used, len(items), detail
    if not failure:
        return items, False
    stat.status = "error"
    if provider is False:
        detail = "; ".join(x for x in (detail, "the provider answered (not counted as "
                                       "the provider failing)") if x)
    stat.detail = "; ".join(x for x in (failure, detail) if x)
    return items, provider


#: How far Instagram's starting account moves each UTC day (`_harvest_watch`): a prime
#: larger than any day's unread tail, so successive run days start far apart.
INSTAGRAM_ROTATION_STEP = 37


def rotated(sources: list[str], day) -> tuple[list[str], int]:
    """`sources` started at a place that moves `INSTAGRAM_ROTATION_STEP` each day
    (`_harvest_watch`), wrapping round: every source still asked once, in list order
    from there. Returns (the order, the index it starts at).

    THE STEP SHARES NO FACTOR WITH THE LIST'S LENGTH (#766 review, point 6): with 74
    accounts a step of 37 would start at 0 or 37 only, and at a multiple of 37 at 0
    every day - the same tail unread, silently (rule 12). So a step that does is moved
    up to the next one that does not, and every start is reached."""
    if not sources:
        return sources, 0
    n, step = len(sources), INSTAGRAM_ROTATION_STEP
    while math.gcd(step, n) != 1:
        step += 1
    start = (day.toordinal() * step) % n
    return sources[start:] + sources[:start], start


def _harvest_watch(cfg, out, platforms, rows, contract, store, client_factory, since, log,
                   *, x_ids: dict[str, str]) -> None:
    """The observer's watch lists: one query key per source, `watch:<platform>:<source>`,
    each with its own yield; no domain hint. Own caps, so watching never spends the
    keyword queries' budget (anooj, 2026-11-20)."""
    caps = cfg.watch["max_requests"]
    budget = Budget({p: caps[p] for p in WATCH_PLATFORMS if p in platforms})
    by_platform: dict[str, list[str]] = {}
    for p, q in cfg.watch_queries():
        if p in platforms:
            by_platform.setdefault(p, []).append(q)
    for platform, wanted in by_platform.items():
        if platform == "instagram" and wanted:
            # INSTAGRAM STARTS FROM A DIFFERENT ACCOUNT EACH RUN DAY (iai-21, #760; anooj:
            # "rotate the starting account, and keep the cap at 200"). One request per
            # account, and a retry spends one more, so on a day with retries the cap is
            # reached before the list ends: in run #40, 5 retries left the last 5 accounts
            # unread, and in list order it would always be the same 5. The start moves by
            # `INSTAGRAM_ROTATION_STEP` accounts each UTC day, so no account is
            # always last. An account the cap leaves is recorded `capped` (`_run_query`),
            # never read as quiet.
            wanted, start = rotated(wanted, datetime.now(UTC).date())
            if start:
                log(f"  watch instagram: this run starts at account {start + 1} of {len(wanted)}")
        try:
            runner = _RUNNERS[platform](cfg, rows, contract, store, client_factory, since)
        except Exception as e:  # noqa: BLE001 - one refused platform must not stop the rest
            # THE WHOLE REASON, folded to one line (2026-12-09): the terms gate
            # puts its "why" after its first line, which alone ended in a colon.
            reason = _skip_reason(e)
            out.notes.append(f"watch {platform}: skipped - {reason}")
            out.queries += [QueryStat(f"watch:{platform}:{q}", "watch", platform, q,
                                      status="skipped", detail=reason) for q in wanted]
            continue
        if platform == "x":
            runner.x_ids, runner.found = x_ids, out.x_ids_found
        before = out.requests[platform]
        # A PROVIDER THAT IS DOWN STOPS COSTING THE RUN (2026-11-27): on 26 Nov
        # Instagram's provider failed for 64 accounts (49 timeouts, 15 HTTP 500s),
        # ~95 s each (two attempts), the last 62 one after another. The observer
        # spent 2 h 7 min on it and was cancelled at the job's 180-minute limit
        # before labelling. After
        # `watch.stop_after_failures` queries IN A ROW fail on one platform, the rest
        # of its list is not asked this run: each is `skipped`, with why, so the run
        # log and the summary say "not asked", never "found nothing" (rule 4). One
        # answered query resets the count, so a few scattered failures stop nothing.
        # ONLY THE PROVIDER FAILING COUNTS (#688 review, point 1): a query the provider
        # answered with "that account or subreddit is wrong or gone"
        # (`collect.http.ANSWERED_STATUSES`) is an answer and resets the count, so five
        # gone accounts side by side cannot stop a platform whose provider is fine.
        stop_after = int(cfg.watch["stop_after_failures"])
        failed_in_a_row = 0
        for i, q in enumerate(wanted):
            stat = QueryStat(f"watch:{platform}:{q}", "watch", platform, q)
            out.queries.append(stat)
            if failed_in_a_row >= stop_after:
                stat.status = "skipped"
                stat.detail = (f"not asked: the provider failed the {stop_after} "
                               f"{platform} queries before it in a row")
                continue
            items, provider = _run_query(
                runner, q, stat, budget, out, platform,
                cap_note=f"watch {platform} request cap reached ({caps[platform]})",
            )
            provider_down = stat.status == "error" and provider is not False
            failed_in_a_row = failed_in_a_row + 1 if provider_down else 0
            if failed_in_a_row == stop_after and i + 1 < len(wanted):
                out.notes.append(
                    f"watch {platform}: stopped after the provider failed {stop_after} "
                    "queries in a row; "
                    f"{len(wanted) - i - 1} not asked this run (watch.stop_after_failures)")
            for it in items or []:
                out.add(it, domain=None, key=stat.key)
        _shape_note(runner, f"watch {platform}", out)
        # THE ID LOOKUPS ARE SPENT, AND COUNTED (#768): outside the timeline's cap
        # (`watch.x_lookup_max` is theirs), but every one is a metered request.
        lookups = getattr(runner, "lookups", 0)
        if lookups:
            out.requests[platform] += lookups
        out.notes += getattr(runner, "timeline_notes", lambda: [])()
        quota = getattr(runner, "quota", None)
        if quota:
            out.quota[platform] = quota
        close = getattr(runner, "close", None)
        if close:
            close()
        log(
            f"  watch {platform}: {out.requests[platform] - before} request(s), "
            f"{sum(s.items for s in out.queries if s.platform == platform and s.domain == 'watch')}"
            " item(s)"
        )
    out.notes += quiet_people(cfg, out)
    out.notes += passed_handles(cfg, out)


def quiet_people(cfg: Config, out: Harvest) -> list[str]:
    """A note for each mapped person's handle whose watch query ANSWERED and found
    nothing (#653 review). Quiet for a week is ordinary; a handle that changed is not,
    and nothing else would show it - the map and the watch list go stale together and
    the strict loader cannot see it. A note, never a gate: nothing is dropped.

    Only an `ok` query counts: a skipped, capped or failed one says nothing about the
    handle. X clubs accounts into one query, so its handles are checked against the
    posts that query returned (`handle_of`).

    "QUIET" MEANS THE ACCOUNT POSTED NOTHING, counted BEFORE the sieve (#655 review):
    every harvested post is counted, kept or not. Do not tighten it to "nothing
    passed the sieve" - a person posting about cooking all week is not a stale handle.

    ...AND NOTHING DATED INSIDE THE READ-BACK WINDOW (iai-21, #760; anooj: "on every
    platform"). Bluesky answers `from:` with the account's latest posts whatever their
    age, so counting posts returned never called a stopped account quiet: 4 of the 8
    watched Bluesky accounts posted nothing in 6 days in run #40, two of them silent
    since early November. A post with no date counts as posted, never as quiet
    (rule 6). X needs no change: its query already asks `since:` the window."""
    from collect.industry_ai.rules import handle_of

    stats = {s.key: s for s in out.queries if s.domain == "watch"}
    # The X query that names each account: `(from:a OR from:b ...)`.
    x_query = {a.lower(): s for s in stats.values() if s.platform == "x"
               for a in re.findall(r"from:([A-Za-z0-9_]+)", s.query)}
    x_seen = {handle_of(it) for it in out.items.values()
              if it.platform == "x" and any(k.startswith("watch:x:") for k in it.query_keys)}
    days = cfg.watch["lookback_days"]
    since = datetime.now(UTC) - timedelta(days=days)

    def posted_in_window(key: str) -> bool:
        return any(key in it.query_keys and (it.created_at is None or it.created_at >= since)
                   for it in out.items.values())

    notes = []
    for person, entry in cfg.watch.get("people", {}).items():
        for platform, handle in entry.items():
            if platform == "x":
                s = x_query.get(handle.lower())
                quiet = s is not None and s.status == "ok" and handle.lower() not in x_seen
            elif platform in ("bluesky", "hackernews"):
                q = f"from:{handle}" if platform == "bluesky" else f"hn:author:{handle}"
                key = f"watch:{platform}:{q}"
                s = stats.get(key)
                quiet = s is not None and s.status == "ok" and not posted_in_window(key)
            else:
                continue  # `bluesky_did` is an id, not a handle that is queried
            if quiet:
                notes.append(f"watch {platform}: {handle} ({person}) returned no posts in "
                             f"{days} days - quiet, or the handle changed; check it still "
                             "names this person")
    return notes


def passed_handles(cfg: Config, out: Harvest) -> list[str]:
    """A note for each mapped Bluesky handle whose `from:` query returned posts by
    ANOTHER account than the DID written for its person (#655 review).

    `rules.person_of` already links such posts to no one - right for the count - but
    it is the strongest sign the map can get that the handle changed hands, stronger
    than "quiet", and while it lasts the watch list harvests a stranger's posts. A
    post with no author DID says nothing either way and is not counted. A note, never
    a gate."""
    notes = []
    for person, entry in cfg.watch.get("people", {}).items():
        did = entry.get("bluesky_did")
        if not did or "bluesky" not in entry:
            continue
        key = f"watch:bluesky:from:{entry['bluesky']}"
        others = sum(1 for it in out.items.values()
                     if key in it.query_keys and it.author_id and it.author_id != did)
        if others:
            notes.append(f"watch bluesky: {entry['bluesky']} ({person}) returned {others} "
                         "post(s) by another account - the handle may have passed to "
                         "someone else; re-resolve the DID")
    return notes


class _Runner:
    """One platform's harvester, built once per run through its gate."""

    quota: dict | None = None

    def cost(self, query: str) -> int:
        return 1

    def run(self, query: str) -> tuple[list[Item], int, str, str | None, bool | None]:
        """(items, requests used, detail, failure, provider_failed). `failure` is None
        unless the adapter recorded a failed request - see `failure_of`.
        `provider_failed` says whether the PROVIDER failed (see `provider_failed`); a
        runner for a platform with no watch list returns None: not classified."""
        raise NotImplementedError


def failure_of(run) -> str | None:
    """What an adapter's run object recorded as failed, or None.

    THE ADAPTERS RECORD FAILURES; THIS READS THEM. Each adapter swallows a failed
    request into its run record (`http_errors`, and per platform `failures`,
    `rate_limited`, `empty_response`) and hands back what it has, so an empty
    result can mean "nothing found" or "not answered". Only the record tells
    them apart (rule 4).

    `http_errors` is read directly: every adapter's run record has it, and a
    record without it raises rather than reading as "nothing failed" (rule 12).
    The other fields are per platform and read when present.

    `recovered` (X, since 2026-11-24) counts failed attempts a retry recovered
    from. Those are not failures of the query, so they are subtracted - else a
    query that answered on its second try would be marked `error`.
    """
    parts = []
    n = int(run.http_errors or 0) - int(getattr(run, "recovered", 0) or 0)
    if n:
        kinds = sorted({str(f) for f in (getattr(run, "failures", None) or [])})
        parts.append(f"{n} request(s) failed" + (f" ({', '.join(kinds)})" if kinds else ""))
    if getattr(run, "rate_limited", False):
        parts.append("rate-limited")
    empty = int(getattr(run, "empty_response", 0) or 0)
    if empty:
        parts.append(f"{empty} page(s) came back empty after retries")
    return "; ".join(parts) or None


def provider_failed(run) -> bool:
    """Whether the PROVIDER failed at least one of this run's requests, as opposed to
    answering that what was asked is wrong or gone (#688 review, point 1).

    A failed request counts unless the adapter recorded it in `answered_errors`
    (`collect.http.ANSWERED_STATUSES`, as each provider means them): no answer in
    time, a refused connection, a 5xx, a 429, a 401/403, a page that could not be
    read. Read by the observer's stop-after-failures (`_harvest_watch`).
    `answered_errors` is read directly: a watch adapter's run record without it
    raises rather than reading as "the provider answered" (rule 12)."""
    stood = int(run.http_errors or 0) - int(getattr(run, "recovered", 0) or 0)
    return (stood > int(run.answered_errors)
            or bool(getattr(run, "rate_limited", False))
            or int(getattr(run, "empty_response", 0) or 0) > 0)


def _gated(rows, contract, platform_id: str, factory, **kwargs):
    source = rows.get(platform_id)
    if source is None:
        raise RuntimeError(
            f"no `{platform_id}` source row in contract/sources.yaml: unassessed, not refused"
        )
    return factory(source, rulings=contract.rulings, **kwargs)


class _Reddit(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import reddit

        self.client = reddit.build_client()
        self.pages = int(cfg.run["pages_per_query"]["reddit"])
        # The keyword SEARCH's order (iai-14, `run.reddit_search_sort`): NEW since the
        # 2026-12-04 probe, where RELEVANCE brought 6-17 of 25 posts inside the window.
        self.sort = cfg.run["reddit_search_sort"]
        self.h = _gated(
            rows,
            contract,
            "reddit",
            reddit.harvester_for_source,
            client=self.client,
            store=store,
            max_pages=self.pages,
        )

    def cost(self, query):
        return self.pages

    def run(self, query):
        if query.startswith("r/"):
            run = self.h.list_subreddit(query[2:], pages=self.pages)
        else:
            run = self.h.search(query, sort=self.sort, pages=self.pages)
        q = {k: getattr(run, k, None) for k in ("quota_limit", "quota_remaining")}
        if any(v is not None for v in q.values()):
            self.quota = q
        return (
            [_reddit_item(p) for p in run.posts],
            max(run.pages_fetched, 1),
            (f"truncated: {run.truncated_by}" if run.truncated_by else ""),
            failure_of(run),
            provider_failed(run),
        )

    def close(self):
        self.client.close()


class _X(_Runner):
    """X, with a page count PER QUERY: a query clubbing at least
    `x_clubbed_min_keywords` keywords gets `x_clubbed` pages (Config.x_pages,
    #644 review, point 10). One harvester per page count, built on first use."""

    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import x

        self.cfg = cfg
        self.since = since
        self.client = client_factory(timeout=30.0)
        self.suffix = cfg.query_suffix.get("x", "")
        self._build = lambda pages: _gated(
            rows,
            contract,
            "x",
            x.harvester_for_source,
            client=self.client,
            store=store,
            max_pages=pages,
        )
        self._by_pages: dict[int, Any] = {}
        #: TIMELINE READS (#768): the stored ids (set by `_harvest_watch`), this
        #: run's lookups (counted apart from the timeline's cap), and what was dropped
        #: or joined, summed over the accounts for one note (`timeline_notes`).
        self.x_ids: dict[str, str] = {}
        self.found: dict[str, tuple[str, str | None]] = {}
        self.lookups = 0
        self.timeline: dict[str, int] = {
            "accounts": 0, "reposts": 0, "replies_to_others": 0, "not_by_account": 0,
            "older": 0, "threads": 0, "joined_parts": 0, "parent_not_read": 0,
            "cut_threads": 0, "cut_at_cap": 0, "subscriber_only": 0}
        self.renamed: list[str] = []
        #: The adapter's schema-move detectors, summed over this runner's queries
        #: (`x.shape_counts`). Read by `harvest` / `_harvest_watch` (`_shape_note`)
        #: into the run's notes and `Harvest.adapter_counts` (#717 review, point 1).
        self.shape: dict[str, int] = dict.fromkeys(x.SHAPE_FIELDS, 0)
        self._build(int(cfg.run["pages_per_query"]["x"]))  # the gate, before any query

    def _full(self, query: str) -> str:
        from collect.industry_ai.config import is_watch_x

        if is_watch_x(query):
            # A watch query reads the accounts' posts back to the window's start,
            # paged (`watch.x_pages`), with the watch suffix (replies excluded in
            # the first test runs). The config refuses one that would pass 480.
            parts = [query, f"since:{self.since:%Y-%m-%d}", self.suffix,
                     self.cfg.watch.get("x_suffix", "")]
            return " ".join(p for p in parts if p)
        return f"{query} {self.suffix}".strip()

    def cost(self, query):
        return self.cfg.x_pages(query)

    def run(self, query):
        from collect.industry_ai.config import is_timeline_x

        pages = self.cfg.x_pages(query)
        if pages not in self._by_pages:
            self._by_pages[pages] = self._build(pages)
        if is_timeline_x(query):
            return self._timeline(query, self._by_pages[pages], pages)
        run = self._by_pages[pages].search(self._full(query), search_type="Latest")
        if run.quota_limit is not None:
            self.quota = {"quota_limit": run.quota_limit, "quota_remaining": run.quota_remaining}
        from collect.adapters.x import shape_counts, shape_warnings

        for k, n in shape_counts(run).items():
            self.shape[k] += n
        # The query's own line says it too, so the query that met a moved shape is
        # named in the run record's `queries` (read by Admin -> AI Watch runs).
        detail = "; ".join([f"{pages} page(s)"]
                           + (["quota exhausted"] if run.quota_exhausted else [])
                           + shape_warnings(run))
        return ([_x_item(p) for p in run.posts], max(run.search_calls, 1), detail,
                failure_of(run), provider_failed(run))

    def _timeline(self, query, harvester, pages):
        """One account's timeline (`watch.x_read: timeline`, #768): its user id,
        stored or looked up once; its posts back to the window's start; only its own
        posts and its own threads kept, each thread one post (`fold_threads`)."""
        from collect.adapters.x import XRun, is_repost, post_time, replied_user_id

        handle = query.removeprefix("from:")
        run = XRun(query=query, search_type="timeline", started_at=datetime.now(UTC))
        user_id = self.x_ids.get(handle.lower())
        if user_id is None:
            if self.lookups >= int(self.cfg.watch["x_lookup_max"]):
                return ([], 0, "not read", "not read: the user-id lookups reached "
                        f"watch.x_lookup_max ({self.cfg.watch['x_lookup_max']}) this run",
                        False)
            calls = run.search_calls
            got = harvester.lookup_user(handle, run)
            self.lookups += run.search_calls - calls
            if got is None:
                return ([], 0, "user-id lookup", failure_of(run) or "no account",
                        provider_failed(run))
            user_id = got[0]
            self.found[handle.lower()] = got
            self.x_ids[handle.lower()] = user_id
        before = run.search_calls
        harvester.user_tweets(user_id, since=self.since, run=run)
        used = run.search_calls - before
        if run.quota_limit is not None:
            self.quota = {"quota_limit": run.quota_limit, "quota_remaining": run.quota_remaining}
        from collect.adapters.x import shape_counts, shape_warnings

        for k, n in shape_counts(run).items():
            self.shape[k] += n
        t = self.timeline
        t["accounts"] += 1
        t["cut_at_cap"] += run.cut_at_cap
        t["subscriber_only"] += run.subscriber_only
        kept, seen = [], set()
        for p in run.posts:
            if p.post_id in seen:
                continue  # the pinned post comes back on every page
            seen.add(p.post_id)
            when_ = post_time(p)
            if is_repost(p):
                t["reposts"] += 1
            elif p.author_external_id and p.author_external_id != user_id:
                t["not_by_account"] += 1
            elif p.replied_to_id and replied_user_id(p) != user_id:
                t["replies_to_others"] += 1
            elif when_ is not None and when_ < self.since:
                t["older"] += 1  # the pinned post when old, and the last page's tail
            else:
                kept.append(p)
        names = {p.author_handle for p in kept if p.author_handle}
        if names and handle.lower() not in {n.lower() for n in names}:
            self.renamed.append(f"{handle} -> {', '.join(sorted(names))}")
        folded, tally = fold_threads(kept, user_id, int(self.cfg.watch["x_thread_max_chars"]))
        for k, n in tally.items():
            t[k] += n
        detail = "; ".join(
            [f"{run.pages_fetched} timeline page(s)"]
            + ([f"{tally['joined_parts']} thread part(s) joined into {tally['threads']}"]
               if tally["threads"] else [])
            + ([f"cut at {pages} page(s) with posts still inside the window"]
               if run.cut_at_cap else [])
            + (["quota exhausted"] if run.quota_exhausted else [])
            + shape_warnings(run))
        return ([_x_item(p, parts) for p, parts in folded], max(used, 1), detail,
                failure_of(run), provider_failed(run))

    def timeline_notes(self) -> list[str]:
        """The run's notes for X timelines: what was joined and dropped, accounts cut
        off at the page cap, handles that now post under another name."""
        t = self.timeline
        if not t["accounts"] and not self.lookups:
            return []
        notes = [
            f"watch x: timelines of {t['accounts']} account(s), {self.lookups} user-id "
            f"lookup(s); {t['joined_parts']} thread part(s) joined into {t['threads']} "
            f"post(s) ({t['parent_not_read']} kept as the start of a thread whose first post "
            f"was not read, "
            f"{t['cut_threads']} thread(s) cut at watch.x_thread_max_chars); not kept: "
            f"{t['reposts']} repost(s), {t['replies_to_others']} reply(ies) to others, "
            f"{t['not_by_account']} by another account, {t['older']} older than the window, "
            f"{t['subscriber_only']} subscriber-only (X sends a preview only; not read)"]
        if t["cut_at_cap"]:
            notes.append(f"watch x: {t['cut_at_cap']} account(s) still posting inside the "
                         f"window at watch.x_timeline_pages ({self.cfg.watch['x_timeline_pages']})"
                         " - their older posts were not read")
        notes += [f"watch x: {r} (the stored user id reads the account; update watch.x "
                  "if the handle changed)" for r in self.renamed]
        return notes

    def close(self):
        self.client.close()


class _GitHub(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters.github import GitHubHarvester
        from collect.config import settings
        from collect.registry.assertions import assert_terms_reviewed

        source = rows.get("github")
        if source is None:
            raise RuntimeError("no `github` source row in contract/sources.yaml")
        # The observation the model fetch passes for the same ruling.
        assert_terms_reviewed(
            [source],
            rulings=contract.rulings,
            observations={"github": {"access_path": "api"}},
            today=datetime.now(UTC).date(),
        )
        token = settings().github_token
        if not token:
            raise RuntimeError("GITHUB_TOKEN is not set")
        self.client = client_factory(
            timeout=30.0,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        self.h = GitHubHarvester(
            client=self.client, store=store, max_pages=1, max_fetch_per_query=0
        )
        self.since = since

    def run(self, query):
        from collect.adapters.github import QueryRun
        from collect.adapters.queries.github import SearchRequest

        # ONLY ISSUES OPENED INSIDE THE RUN WINDOW (2026-11-25, the rotation PR).
        # GitHub's search orders by best match, so without a date a year-old issue
        # sits among this week's: 36 of the 132 GitHub posts the 2026-11-25 run
        # first stored were older than the 90-day window and were dropped after
        # being paid for in requests. `created:>=` IS APPLIED, not silently dropped
        # (the rule 6 shape GitHub search has shown before): measured 2026-11-25 on
        # "AI code review team is:issue", total_count 189,109 without it and 2,272
        # with `created:>=2026-11-22`, and 0 of 30 returned items older than that
        # date (20 of 30 without it).
        req = SearchRequest(
            query=f"{query} is:issue created:>={self.since:%Y-%m-%d}", entry_label="industry_ai",
            variants=(), narrowing_token=None,
        )
        run = QueryRun(request=req)
        hits = self.h.search(req, run)
        detail = f"truncated: {run.truncated_by}" if run.truncated_by else ""
        # No watch list on GitHub, so its failures are not classified (None).
        return ([_github_item(h) for h in hits], max(run.search_calls, 1), detail,
                failure_of(run), None)

    def close(self):
        self.client.close()


class _HackerNews(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import hackernews

        self.client = client_factory()
        self.since = int(since.timestamp())
        self.h = _gated(
            rows,
            contract,
            "hackernews",
            hackernews.harvester_for_source,
            client=self.client,
            store=store,
        )

    def run(self, query):
        from collect.adapters.hackernews import HnRun

        # ITS OWN RUN RECORD, so a failed request is recorded and read (#648).
        run = HnRun(query=query, started_at=datetime.now(UTC))
        if query.startswith("hn:list:"):
            # A watch list: Algolia's own tag (show_hn, ask_hn, front_page), newest first.
            hits = self.h.search_stories("", since_ts=self.since, per_page=30, run=run,
                                         tags=query.split(":", 2)[2])
        elif query.startswith("hn:author:"):
            # A watched author: their stories AND comments - an author's comment is
            # where much first-hand AI work is reported.
            hits = self.h.search_stories("", since_ts=self.since, per_page=30, run=run,
                                         tags=f"(story,comment),author_{query.split(':', 2)[2]}")
        else:
            hits = self.h.search_stories(query, since_ts=self.since, per_page=30, run=run)
        items = [_hn_item(h) for h in hits
                 if h.get("objectID") and (h.get("title") or h.get("comment_text"))]
        return items, 1, "", failure_of(run), provider_failed(run)

    def close(self):
        self.client.close()


class _Devto(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import devto

        self.client = client_factory()
        self.h = _gated(
            rows,
            contract,
            "devto",
            devto.harvester_for_source,
            client=self.client,
            store=store,
            max_pages=1,
            per_page=30,
        )

    def run(self, query):
        # dev.to answers HTTP 500 to a hyphenated query (harvest_topics.py, 2026-10-18).
        run = self.h.search(query.replace("-", " "))
        # No watch list on dev.to, so its failures are not classified (None).
        return ([_devto_item(h) for h in run.hits if h.url and h.title], 1, "",
                failure_of(run), None)

    def close(self):
        self.client.close()


class _Bluesky(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import bluesky

        self.mod = bluesky
        self.client = client_factory()
        self.h = _gated(
            rows, contract, "bluesky", bluesky.harvester_for_source, client=self.client, store=store
        )

    def run(self, query):
        run = self.mod.BlueskyRun(query=query, started_at=datetime.now(UTC))
        payload = self.h.search(run)
        hits = []
        if payload is not None:
            hits = [h for h in (self.mod._hit_of(p) for p in payload.get("posts") or []) if h]
        failure = failure_of(run) or (None if payload is not None else "no answer")
        return ([_bluesky_item(h) for h in hits], max(run.search_calls, 1), "", failure,
                provider_failed(run))

    def close(self):
        self.client.close()


class _Feeds(_Runner):
    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters.blog.fetch import fetcher_for_source
        from collect.adapters.blog.robots import RobotsGate
        from collect.config import settings

        self.client = client_factory()
        self.robots = RobotsGate(self.client, user_agent=settings().user_agent)
        self.factory, self.contract, self.store = fetcher_for_source, contract, store
        self.feeds = {f["id"]: f for f in contract.feeds}

    def run(self, fid):
        feed = self.feeds.get(fid)
        if feed is None:
            raise RuntimeError(f"feed `{fid}` is not in contract/sources.yaml `feeds:`")
        fetcher = self.factory(
            feed,
            robots=self.robots,
            rulings=self.contract.rulings,
            client=self.client,
            store=self.store,
        )
        got = fetcher.fetch_feed(feed["endpoint"])
        items = [_feed_item(fid, e) for e in got.entries if e.url and e.title]
        # "error" and "robots-blocked" are not "an empty feed".
        failure = None
        if got.outcome in ("error", "robots-blocked"):
            failure = f"feed {got.outcome}" + (f": {got.detail}" if got.detail else "")
        # Each feed is its own host and feeds have no watch list: not classified.
        return items, 1, str(got.outcome), failure, None

    def close(self):
        self.client.close()


class _Instagram(_Runner):
    """The observer's Instagram arm (2026-11-25): one feed request per watched
    account, by the numeric id the contract holds (`watch.instagram`), keeping the
    posts newer than the watch window's start. Watch lists only: no keyword search."""

    def __init__(self, cfg, rows, contract, store, client_factory, since):
        from collect.adapters import instagram

        self.since = since
        self.ids = cfg.instagram_ids()
        self.client = client_factory(timeout=45.0)
        self.h = _gated(
            rows, contract, "instagram", instagram.harvester_for_source,
            client=self.client, store=store,
        )

    def run(self, query):
        handle = query.removeprefix("ig:")
        uid = self.ids.get(handle)
        if uid is None:  # the loader pairs every handle with an id; this is a bug
            raise RuntimeError(f"instagram: no id for watched handle {handle!r}")
        run = self.h.user_feed(uid, query=query)
        if run.quota_limit is not None:
            self.quota = {"quota_limit": run.quota_limit, "quota_remaining": run.quota_remaining}
        # A POST WITH NO CAPTION IS LEFT OUT, NOT LABELLED: empty text would be
        # dropped as "no AI term", a judgement about text nobody received. A page
        # where EVERY post is uncaptioned is the provider fault of 9-17 Nov 2026,
        # so the query is marked failed rather than read as a quiet account (rule 4).
        from collect.adapters.instagram import caption_of

        captioned = [n for n in run.posts if caption_of(n).strip()]
        items = [_instagram_item(n) for n in captioned]
        # Undated posts are kept, never guessed into or out of the window (rule 6).
        items = [it for it in items if it.created_at is None or it.created_at >= self.since]
        notes = []
        if run.uncaptioned:
            notes.append(f"{run.uncaptioned} of {len(run.posts)} post(s) came back with "
                         "no caption and were left out")
        if run.quota_exhausted:
            notes.append("quota exhausted")
        # A FULL PAGE INSIDE THE WINDOW (#667 review, note 4): one request reads an
        # account's newest PER_PAGE posts, so when every dated one is inside the watch
        # window, older posts in the window were not read - said, as Reddit's 25-post
        # page is, never read as "that is all this account posted".
        from collect.adapters.instagram import PER_PAGE
        dated = [d for d in (_instagram_item(n).created_at for n in run.posts) if d is not None]
        if len(run.posts) >= PER_PAGE and dated and min(dated) >= self.since:
            notes.append(f"truncated: page-full ({len(run.posts)} posts, all inside the "
                         "watch window; older ones in it not read)")
        failure = failure_of(run)
        provider = provider_failed(run)
        if run.posts and not captioned:
            failure = "; ".join(x for x in (failure, "no post carried a caption (provider "
                                            "fault, seen 9-17 Nov 2026)") if x)
            provider = True
        return items, max(run.calls, 1), "; ".join(notes), failure, provider

    def close(self):
        self.client.close()


_RUNNERS = {
    "instagram": _Instagram,
    "reddit": _Reddit,
    "x": _X,
    "github": _GitHub,
    "hackernews": _HackerNews,
    "devto": _Devto,
    "bluesky": _Bluesky,
    "feeds": _Feeds,
}
