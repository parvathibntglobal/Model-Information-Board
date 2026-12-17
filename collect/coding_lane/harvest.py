"""The coding lane's fetch: one search per contract query, through the shared adapters.

Every request goes through the platform's adapter, built by its `harvester_for_source`
from the platform's contract/sources.yaml row (`_gated`), as Industry AI's harvest does,
so the terms rulings and the raw store apply unchanged. What differs is the ITEM:

- TEXT KEEPS ITS LINE BREAKS (`clean`). Industry AI's `plain()` collapses all whitespace
  and cuts at 8,000 characters; on that text no heading, step or indented code can be
  seen (2026-12-11, 0 of 110 pool bodies held a newline). Here only runs of 3+ blank
  lines fold, and the cut is the contract's `run.body_max_chars`, flagged `body_cut`.
- A dev.to post is its ARTICLE (`body_markdown`), fetched only for a hit the topic
  matcher files on its title, description and tags.

A post the matcher does not file, or one outside the window, is COUNTED in the run's
query records and not kept (contract `run:`). No language model takes part (rule 2).
"""

from __future__ import annotations

import html
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from collect.coding_lane.config import FETCH_PLATFORMS, Config, window_of
from collect.coding_lane.rules import platforms_found, topic_match
from collect.industry_ai.harvest import failure_of, when

_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"<\s*(br|/p|p|/li|/pre|pre|/h\d|/div)\b[^>]*>", re.I)
_BLANKS = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)+")
_TRAILING = re.compile(r"[ \t]+\n")


def clean(text: str | None, *, max_chars: int, is_html: bool = False) -> tuple[str, bool]:
    """(text with its line breaks, whether it was cut). HTML is turned into lines first
    (`<p>`, `<br>`, list items, headings), then tags dropped and entities decoded.
    Leading spaces are kept (indented code is a signal); only trailing spaces and runs
    of 3+ blank lines are folded. NUL bytes are dropped: Postgres text refuses them, and
    one GitHub issue body carrying one rolled back a whole 13,991-post write (2026-12-11)."""
    if not text:
        return "", False
    t = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    if is_html:
        t = _TAG.sub("", _BREAK.sub("\n", t))
    t = html.unescape(t)
    t = _BLANKS.sub("\n\n", _TRAILING.sub("\n", t)).strip()
    if len(t) > max_chars:
        return t[:max_chars], True
    return t, False


@dataclass
class Item:
    id: str  # "<platform>:<external_id>"
    platform: str
    external_id: str
    url: str
    title: str
    body: str
    created_at: datetime | None
    author_id: str | None
    engagement: dict
    #: what the body is: post | article (dev.to body_markdown)
    body_source: str
    flags: set[str] = field(default_factory=set)
    #: the article or page a post links to (a Hacker News story's URL)
    link: str | None = None
    query_keys: set[str] = field(default_factory=set)


@dataclass
class QueryStat:
    key: str
    platform: str
    query: str
    requests: int = 0
    got: int = 0
    outside_window: int = 0
    not_filed: int = 0
    kept: int = 0
    #: ok | capped | rate_limited | error | skipped. `rate_limited`: the platform
    #: throttled the query past its retries, so what it returned is TRUNCATED, never
    #: "nothing matched" (rule 6).
    status: str = "ok"
    detail: str = ""


@dataclass
class Harvest:
    items: dict[str, Item] = field(default_factory=dict)
    queries: list[QueryStat] = field(default_factory=list)
    requests: dict[str, int] = field(default_factory=dict)
    quota: dict[str, dict] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: wall-clock seconds each platform took, from building its runner to its last
    #: query, in run order. Read by scripts/run_coding_lane.py (`timing`), which prints
    #: it at the end of the log, inside the workflow summary's last 80 lines (#755).
    seconds: dict[str, float] = field(default_factory=dict)
    #: feeds marked `harvest: manual` that a scheduled run left out before any request
    #: (`by_hand`). Named in the run's detail (`outcome`), never counted as refused.
    left_out: list[str] = field(default_factory=list)


def _feed_rows(cfg: Config) -> list[dict]:
    """The feed rows the contract names: every reviewed feed for `all`, else the
    listed ids. An unknown `harvest:` value is refused rather than read as "scheduled",
    as scripts/harvest_blogs.py does: a typo would put a manual feed back on the runner,
    where it is refused every night (rule 12)."""
    from collect.registry.sources import load_sources

    rows = load_sources().feeds
    ids = cfg.run["feeds"]["ids"]
    if ids != "all":
        by_id = {f["id"]: f for f in rows}
        rows = [by_id.get(i, {"id": i}) for i in ids]
    unknown = sorted({str(f["harvest"]) for f in rows if f.get("harvest") not in (None, "manual")})
    if unknown:
        raise ValueError(f"contract/sources.yaml: unknown `harvest:` value(s) {unknown}; "
                         "the only one is `manual`")
    return rows


def by_hand(cfg: Config, *, scheduled: bool) -> list[str]:
    """The feeds a SCHEDULED run leaves out: those marked `harvest: manual`.

    Substack refuses robots.txt to GitHub's runners at *.substack.com addresses and
    answers a developer machine (contract/sources.yaml, the note above the sixteen
    rows), so those feeds are read by hand. On the runner each one was refused every
    run, as an error (dry run 2026-12-15: 16 of 46 feeds). A run started by hand on a
    developer machine (`scheduled=False`) reads them."""
    if not scheduled:
        return []
    return [f["id"] for f in _feed_rows(cfg) if f.get("harvest") == "manual"]


def feed_ids(cfg: Config, *, scheduled: bool) -> list[str]:
    """The feeds a run reads: the contract's feeds less, on a scheduled run, `by_hand`."""
    left = set(by_hand(cfg, scheduled=scheduled))
    return [f["id"] for f in _feed_rows(cfg) if f["id"] not in left]


def plan(cfg: Config, platforms: list[str], *, scheduled: bool,
         topic: str) -> list[tuple[str, str]]:
    """(platform, query) in run order. A subreddit listing is `r/<name>`, a GitHub
    discussion search `discussions:<terms>`, a feed its source id, the forum its id.
    `scheduled`: the workflow's run, which leaves the hand-harvested feeds out.

    A topic with its own searches (contract `topics.<key>.search`) gets exactly those
    queries, and a platform it gives none for is refused, never run with the queries
    under `run:` (rule 12)."""
    own = cfg.topics[topic].search
    if own is not None:
        missing = [p for p in platforms if p not in own]
        if missing:
            raise ValueError(f"topic {topic!r} has no searches for {missing}; "
                             f"it fetches {list(cfg.topics[topic].platforms())}")
        return [(p, q) for p in platforms for q in own[p]]
    out = []
    for p in platforms:
        if p == "feeds":
            out += [("feeds", f) for f in feed_ids(cfg, scheduled=scheduled)]
            continue
        if p == "forum":
            out.append(("forum", cfg.run["forum"]["id"]))
            continue
        out += [(p, q) for q in cfg.run[p]["search"]]
        if p == "reddit":
            out += [("reddit", f"r/{s}") for s in cfg.run["reddit"]["subreddits"]]
        if p == "github":
            out += [("github", f"discussions:{q}") for q in cfg.run["github"]["discussions"]]
    return out


def _cost(cfg: Config, platform: str, query: str) -> int:
    """The most requests a query can make (the cap is checked against this)."""
    if platform in ("reddit", "x", "arxiv"):
        return int(cfg.run[platform]["pages"])
    if platform == "github":
        return int(cfg.run["github"]["max_requests_per_query"])
    if platform == "forum":
        return int(cfg.run["forum"]["pages"]) + 2 * int(cfg.run["forum"]["max_fetch"])
    return 1


def _files(text: str, cfg: Config, topic: str) -> bool:
    return topic_match(
        text, cfg.topics[topic], platforms_found(text, cfg), cfg.beside_ai
    )["matched"]


def harvest(cfg: Config, *, topic: str, platforms: list[str], contract, store,
            client_factory: Callable[..., Any], scheduled: bool,
            now: datetime | None = None, log: Callable[[str], None] = print,
            clock: Callable[[], float] = time.monotonic) -> Harvest:
    """Run every planned query within its platform's cap; keep what the matcher files.
    `scheduled`: the workflow's run (`--shared`); it leaves `by_hand` feeds out."""
    unknown = set(platforms) - set(FETCH_PLATFORMS)
    if unknown:
        raise ValueError(f"no fetch for platform(s) {sorted(unknown)}")
    # Before any request: a topic with its own searches runs on those platforms only.
    if cfg.topics[topic].search is not None:
        plan(cfg, platforms, scheduled=scheduled, topic=topic)
    now = now or datetime.now(UTC)
    out = Harvest()
    # Platform rows and feed rows by id ("blog:<host>" never collides with a platform id).
    sources = {p.get("id"): p for p in contract.platforms}
    sources.update({f["id"]: f for f in contract.feeds})
    rulings = contract.rulings
    for platform in platforms:
        started = clock()
        try:
            _platform(cfg, platform, topic, sources, rulings, store, client_factory,
                      now, scheduled, out)
        finally:
            out.seconds[platform] = round(clock() - started, 1)
        mine = [s for s in out.queries if s.platform == platform]
        log(f"  {platform}: {out.requests[platform]} request(s), "
            f"{sum(s.got for s in mine)} post(s) read, {sum(s.kept for s in mine)} kept, "
            f"{duration(out.seconds[platform])}")
    return out


def duration(seconds: float) -> str:
    """`12m 05s`, or `41.3s` under a minute."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}m {s:02d}s"


def _platform(cfg, platform, topic, sources, rulings, store, client_factory, now,
              scheduled, out: Harvest) -> None:
    """One platform's queries, into `out`."""
    if platform == "feeds":
        left = by_hand(cfg, scheduled=scheduled)
        if left:
            out.left_out += left
            out.notes.append(f"feeds: {len(left)} feed(s) harvested by hand, left out of this "
                             "scheduled run before any request: " + ", ".join(left))
    since = now - timedelta(days=window_of(cfg.run, platform))
    cap = int(cfg.run["max_requests"][platform])
    out.requests[platform] = 0
    try:
        runner = _RUNNERS[platform](cfg, sources, rulings, store, client_factory, since)
    except Exception as e:  # noqa: BLE001 - one refused platform must not stop the rest
        reason = (str(e).splitlines() or [type(e).__name__])[0][:180]
        out.notes.append(f"{platform}: skipped - {reason}")
        for _, q in plan(cfg, [platform], scheduled=scheduled, topic=topic):
            out.queries.append(QueryStat(f"{platform}:{q}", platform, q, status="skipped",
                                         detail=reason))
        return
    try:
        for _, q in plan(cfg, [platform], scheduled=scheduled, topic=topic):
            stat = QueryStat(f"{platform}:{q}", platform, q)
            out.queries.append(stat)
            if out.requests[platform] + _cost(cfg, platform, q) > cap:
                stat.status, stat.detail = "capped", f"{platform} request cap ({cap}) reached"
                continue
            try:
                items, used, detail, failure = runner.run(q, cfg, topic)
            except Exception as e:  # noqa: BLE001 - recorded on the query, run goes on
                stat.status, stat.detail = "error", f"{type(e).__name__}: {e}"[:200]
                continue
            stat.requests, stat.detail = used, detail
            out.requests[platform] += used
            if failure:
                stat.status = "rate_limited" if "rate-limited" in failure else "error"
                stat.detail = "; ".join(x for x in (detail, failure) if x)
            for it in items:
                stat.got += 1
                if it.created_at is not None and it.created_at < since:
                    stat.outside_window += 1
                    continue
                if not _files(f"{it.title}\n{it.body}", cfg, topic):
                    stat.not_filed += 1
                    continue
                stat.kept += 1
                it.query_keys.add(stat.key)
                if it.id in out.items:
                    out.items[it.id].query_keys |= it.query_keys
                else:
                    out.items[it.id] = it
        if getattr(runner, "quota", None):
            out.quota[platform] = runner.quota
    finally:
        runner.close()


# ── runners: one per platform, each through its sources.yaml gate ───────────────


def _gated(sources: dict, rulings, platform_id: str, factory, **kwargs):
    source = sources.get(platform_id)
    if source is None:
        raise RuntimeError(f"no `{platform_id}` source row in contract/sources.yaml")
    return factory(source, rulings=rulings, **kwargs)


class _Reddit:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import reddit

        self.client = reddit.build_client()
        self.pages = int(cfg.run["reddit"]["pages"])
        self.sort = cfg.run["reddit"]["sort"]
        self.h = _gated(sources, rulings, "reddit", reddit.harvester_for_source,
                        client=self.client, store=store, max_pages=self.pages)

    def run(self, query, cfg, topic):
        if query.startswith("r/"):
            run = self.h.list_subreddit(query[2:], pages=self.pages)
        else:
            run = self.h.search(query, sort=self.sort, pages=self.pages)
        q = {k: getattr(run, k, None) for k in ("quota_limit", "quota_remaining")}
        if any(v is not None for v in q.values()):
            self.quota = q
        mx = int(cfg.run["body_max_chars"])
        items = [_reddit_item(p, mx) for p in run.posts]
        detail = f"truncated: {run.truncated_by}" if run.truncated_by else ""
        return items, max(run.pages_fetched, 1), detail, failure_of(run)

    def close(self):
        self.client.close()


def _reddit_item(post, max_chars: int) -> Item:
    raw = post.raw or {}
    permalink = raw.get("permalink")
    url = f"https://www.reddit.com{permalink}" if permalink else post.url
    title, _ = clean(post.title, max_chars=max_chars)
    body, cut = clean(post.selftext, max_chars=max_chars)
    dest = raw.get("url_overridden_by_dest") or (post.url if post.url != url else None)
    return Item(id=f"reddit:{post.external_id}", platform="reddit", external_id=post.external_id,
                url=url, title=title, body=body, created_at=post.created_at,
                author_id=post.author_fullname, engagement=post.engagement, body_source="post",
                flags={"body_cut"} if cut else set(), link=dest)


class _X:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import x

        self.client = client_factory(timeout=30.0)
        self.suffix = cfg.run["x"]["suffix"]
        self.since = since
        self.h = _gated(sources, rulings, "x", x.harvester_for_source, client=self.client,
                        store=store, max_pages=int(cfg.run["x"]["pages"]))

    def run(self, query, cfg, topic):
        full = " ".join(p for p in (query, f"since:{self.since:%Y-%m-%d}", self.suffix) if p)
        run = self.h.search(full, search_type="Latest")
        if run.quota_limit is not None:
            self.quota = {"quota_limit": run.quota_limit, "quota_remaining": run.quota_remaining}
        mx = int(cfg.run["body_max_chars"])
        detail = "quota exhausted" if run.quota_exhausted else ""
        items = [_x_item(p, mx) for p in run.posts]
        return items, max(run.search_calls, 1), detail, failure_of(run)

    def close(self):
        self.client.close()


def _x_item(post, max_chars: int) -> Item:
    body, cut = clean(post.text, max_chars=max_chars)
    return Item(id=f"x:{post.post_id}", platform="x", external_id=post.post_id, url=post.url,
                title="", body=body, created_at=when(post.created_at),
                author_id=post.author_external_id, engagement=post.engagement,
                body_source="post", flags={"body_cut"} if cut else set())


class _HackerNews:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import hackernews

        self.client = client_factory()
        self.since = int(since.timestamp())
        self.h = _gated(sources, rulings, "hackernews", hackernews.harvester_for_source,
                        client=self.client, store=store)

    def run(self, query, cfg, topic):
        from collect.adapters.hackernews import HnRun

        run = HnRun(query=query, started_at=datetime.now(UTC))
        hits = self.h.search_stories(query, since_ts=self.since,
                                     per_page=int(cfg.run["hackernews"]["per_page"]), run=run)
        mx = int(cfg.run["body_max_chars"])
        items = [_hn_item(h, mx) for h in hits if h.get("objectID") and h.get("title")]
        return items, 1, "", failure_of(run)

    def close(self):
        self.client.close()


def _hn_item(h: dict, max_chars: int) -> Item:
    oid = str(h["objectID"])
    title, _ = clean(h.get("title"), max_chars=max_chars)
    body, cut = clean(h.get("story_text"), max_chars=max_chars, is_html=True)
    flags = {"body_cut"} if cut else set()
    if h.get("url") and not body:
        # A link story: what people discuss is the linked article, which this run
        # does not fetch (the article fetch needs the blog path's robots checks).
        flags.add("article_not_fetched")
    return Item(id=f"hackernews:{oid}", platform="hackernews", external_id=oid,
                url=f"https://news.ycombinator.com/item?id={oid}", title=title, body=body,
                created_at=when(h.get("created_at")), author_id=h.get("author"),
                engagement={"points": h.get("points"), "comments": h.get("num_comments")},
                body_source="post", flags=flags, link=h.get("url"))


class _Devto:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import devto

        self.client = client_factory()
        self.h = _gated(sources, rulings, "devto", devto.harvester_for_source,
                        client=self.client, store=store, max_pages=1, per_page=30)

    def run(self, query, cfg, topic):
        # dev.to answers HTTP 500 to a hyphenated query (harvest_topics.py, 2026-10-18).
        run = self.h.search(query.replace("-", " "))
        mx = int(cfg.run["body_max_chars"])
        cap = int(cfg.run["devto"]["max_fetch_per_query"])
        items, fetched = [], 0
        for hit in run.hits:
            if not (hit.url and hit.title):
                continue
            blurb = f"{hit.title}\n{hit.description or ''}\n{' '.join(hit.tags or [])}"
            if fetched >= cap or not _files(blurb, cfg, topic):
                # Not fetched: counted by the caller as read and not filed (or filed on
                # its blurb alone when over the cap - flagged so).
                items.append(_devto_item(hit, None, mx, over_cap=fetched >= cap))
                continue
            stored = self.h.fetch_article(hit, run)
            fetched += 1
            items.append(_devto_item(hit, stored.body if stored else None, mx))
        return items, 1 + fetched, f"{fetched} article(s) fetched", failure_of(run)

    def close(self):
        self.client.close()


def _devto_item(hit, markdown: str | None, max_chars: int, *, over_cap: bool = False) -> Item:
    title, _ = clean(hit.title, max_chars=max_chars)
    if markdown:
        body, cut = clean(markdown, max_chars=max_chars)
        source, flags = "article", ({"body_cut"} if cut else set())
    else:
        body, _ = clean(hit.description, max_chars=max_chars)
        source, flags = "description", {"article_not_fetched"}
        if over_cap:
            flags.add("over_fetch_cap")
    return Item(id=f"devto:{hit.article_id}", platform="devto", external_id=str(hit.article_id),
                url=hit.url, title=title, body=body, created_at=when(hit.published_at),
                author_id=hit.author_external_id,
                engagement={"reactions": hit.reactions, "comments": hit.comments},
                body_source=source, flags=flags)


class _GitHub:
    """Issues (REST search) and Discussions (GraphQL search), one token, one client.
    The terms gate is the one Industry AI and the model fetch pass for the same row."""

    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters.github_discussions import DiscussionHarvester
        from collect.config import settings
        from collect.registry.assertions import assert_terms_reviewed

        source = sources.get("github")
        if source is None:
            raise RuntimeError("no `github` source row in contract/sources.yaml")
        assert_terms_reviewed([source], rulings=rulings,
                              observations={"github": {"access_path": "api"}},
                              today=datetime.now(UTC).date())
        token = settings().github_token
        if not token:
            raise RuntimeError("GITHUB_TOKEN is not set")
        self.client = client_factory(timeout=30.0, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        self._store = store
        self._by_pages: dict[int, Any] = {}
        self.discussions = DiscussionHarvester(client=self.client, store=store)
        self.since = since

    def _issues_h(self, pages: int):
        from collect.adapters.github import GitHubHarvester

        if pages not in self._by_pages:
            self._by_pages[pages] = GitHubHarvester(client=self.client, store=self._store,
                                                    max_pages=pages, max_fetch_per_query=0)
        return self._by_pages[pages]

    def run(self, query, cfg, topic):
        """Every match in the window: split by date until each part fits (contract)."""
        mx = int(cfg.run["body_max_chars"])
        st = _GhState(budget=int(cfg.run["github"]["max_requests_per_query"]))
        lo, hi = self.since.date(), datetime.now(UTC).date()
        if query.startswith("discussions:"):
            self._discussions(query.removeprefix("discussions:"), lo, hi, st)
            kind = "discussions"
        else:
            self._issues(query, lo, hi, st)
            kind = "issues"
        notes = [kind, f"{st.parts} date part(s)"]
        if st.matched is not None:
            notes.insert(1, f"{st.matched} matched")
        notes += sorted(st.notes)
        items = [_github_item(h, mx) for h in st.hits.values()]
        return items, max(st.calls, 1), "; ".join(notes), "; ".join(sorted(st.failures)) or None

    def _issues(self, q, lo, hi, st, top=True):
        from collect.adapters.github import PER_PAGE, RESULT_CEILING, QueryRun
        from collect.adapters.queries.github import SearchRequest

        if st.calls >= st.budget:
            st.notes.add("truncated: query cap")
            return

        def ask(pages):
            req = SearchRequest(query=f"{q} is:issue created:{lo:%Y-%m-%d}..{hi:%Y-%m-%d}",
                                entry_label="coding_lane", variants=(), narrowing_token=None)
            run = QueryRun(request=req)
            hits = self._issues_h(pages).search(req, run)
            st.calls += max(run.search_calls, 1)
            if failure_of(run):
                st.failures.add(failure_of(run))
            return hits, run.total_count

        hits, total = ask(1)
        if top:
            st.matched = total
        if total is None:
            return
        if total > RESULT_CEILING and lo < hi:
            mid = lo + (hi - lo) // 2
            self._issues(q, lo, mid, st, top=False)
            self._issues(q, mid + timedelta(days=1), hi, st, top=False)
            return
        if total > RESULT_CEILING:
            st.notes.add("truncated: day-ceiling")
        st.parts += 1
        pages = -(-min(total, RESULT_CEILING) // PER_PAGE)
        if pages > 1 and st.calls + pages <= st.budget:
            hits, _ = ask(pages)  # page 1 again, then the rest
        elif pages > 1:
            st.notes.add("truncated: query cap")
        for h in hits:
            st.hits[h.external_id] = h

    def _discussions(self, terms, lo, hi, st, top=True):
        from collect.adapters.github_discussions import PER_QUERY, DiscussionRun, _hit_of

        if st.calls >= st.budget:
            st.notes.add("truncated: query cap")
            return
        run = DiscussionRun(query=f"{terms} in:title,body created:{lo:%Y-%m-%d}..{hi:%Y-%m-%d} "
                                  "sort:created-desc")
        payload = self.discussions._search(run)
        st.calls += max(run.search_calls, 1)
        if payload is None:
            st.failures.add(failure_of(run) or "no answer")
            return
        search = (payload.get("data") or {}).get("search") or {}
        count = search.get("discussionCount")
        if top:
            st.matched = count
        if count is not None and count > PER_QUERY and lo < hi:
            mid = lo + (hi - lo) // 2
            self._discussions(terms, lo, mid, st, top=False)
            self._discussions(terms, mid + timedelta(days=1), hi, st, top=False)
            return
        if count is not None and count > PER_QUERY:
            st.notes.add("truncated: day-ceiling")
        st.parts += 1
        for h in (_hit_of(n) for n in search.get("nodes") or []):
            if h is not None:
                st.hits[h.external_id] = h

    def close(self):
        self.client.close()


@dataclass
class _GhState:
    """One GitHub query across all its date parts."""

    budget: int
    calls: int = 0
    parts: int = 0
    #: What GitHub said the WHOLE window matched (the first, unsplit request).
    matched: int | None = None
    hits: dict = field(default_factory=dict)
    notes: set[str] = field(default_factory=set)
    failures: set[str] = field(default_factory=set)


def _github_item(hit, max_chars: int) -> Item:
    title, _ = clean(hit.title, max_chars=max_chars)
    body, cut = clean(hit.body, max_chars=max_chars)
    return Item(id=f"github:{hit.external_id}", platform="github", external_id=hit.external_id,
                url=hit.html_url, title=title, body=body, created_at=when(hit.created_at),
                author_id=hit.author_external_id,
                engagement={"reactions": hit.reactions, "comments": hit.comment_count},
                body_source="post", flags={"body_cut"} if cut else set())


class _Bluesky:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import bluesky

        self.mod = bluesky
        self.client = client_factory()
        self.h = _gated(sources, rulings, "bluesky", bluesky.harvester_for_source,
                        client=self.client, store=store)

    def run(self, query, cfg, topic):
        run = self.mod.BlueskyRun(query=query, started_at=datetime.now(UTC))
        payload = self.h.search(run)
        hits = []
        if payload is not None:
            hits = [h for h in (self.mod._hit_of(p) for p in payload.get("posts") or []) if h]
        failure = failure_of(run) or (None if payload is not None else "no answer")
        mx = int(cfg.run["body_max_chars"])
        return [_bluesky_item(h, mx) for h in hits], max(run.search_calls, 1), "", failure

    def close(self):
        self.client.close()


def _bluesky_item(hit, max_chars: int) -> Item:
    body, cut = clean(hit.text, max_chars=max_chars)
    return Item(id=f"bluesky:{hit.uri}", platform="bluesky", external_id=hit.uri, url=hit.url,
                title="", body=body, created_at=when(hit.created_at), author_id=hit.did,
                engagement={"likes": hit.likes, "comments": hit.replies}, body_source="post",
                flags={"body_cut"} if cut else set())


class _Arxiv:
    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters import arxiv

        self.client = client_factory()
        self.h = _gated(sources, rulings, "arxiv", arxiv.harvester_for_source,
                        client=self.client, store=store, max_pages=int(cfg.run["arxiv"]["pages"]))

    def run(self, query, cfg, topic):
        run = self.h.search(query)
        mx = int(cfg.run["body_max_chars"])
        return ([_arxiv_item(p, mx) for p in run.papers], max(run.search_calls, 1), "",
                failure_of(run))

    def close(self):
        self.client.close()


def _arxiv_item(paper, max_chars: int) -> Item:
    # The ABSTRACT, not the paper: its length is not the paper's (rule 6).
    title, _ = clean(paper.title, max_chars=max_chars)
    body, _ = clean(paper.summary, max_chars=max_chars)
    return Item(id=f"arxiv:{paper.external_id}", platform="arxiv",
                external_id=paper.external_id, url=paper.abs_url, title=title, body=body,
                created_at=when(paper.published), author_id=None, engagement={},
                body_source="description", flags={"article_not_fetched"})


class _Feeds:
    """One request per reviewed feed, through the blog fetcher (robots.txt asked)."""

    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters.blog.fetch import fetcher_for_source
        from collect.adapters.blog.robots import RobotsGate
        from collect.config import settings

        self.client = client_factory()
        self.robots = RobotsGate(self.client, user_agent=settings().user_agent)
        self.factory, self.sources, self.rulings, self.store = (
            fetcher_for_source, sources, rulings, store)

    def run(self, fid, cfg, topic):
        feed = self.sources.get(fid)
        if feed is None:
            raise RuntimeError(f"feed `{fid}` is not in contract/sources.yaml `feeds:`")
        fetcher = self.factory(feed, robots=self.robots, rulings=self.rulings,
                               client=self.client, store=self.store)
        got = fetcher.fetch_feed(feed["endpoint"])
        mx = int(cfg.run["body_max_chars"])
        items = [_feed_item(fid, e, mx) for e in got.entries if e.url and e.title]
        failure = None
        if got.outcome in ("error", "robots-blocked"):
            failure = f"feed {got.outcome}" + (f": {got.detail}" if got.detail else "")
        return items, 1, str(got.outcome), failure

    def close(self):
        self.client.close()


def _feed_item(fid: str, e, max_chars: int) -> Item:
    title, _ = clean(e.title, max_chars=max_chars)
    if e.content_html:
        body, cut = clean(e.content_html, max_chars=max_chars, is_html=True)
        source, flags = "article", ({"body_cut"} if cut else set())
    else:
        # The feed gave a summary only; the article itself is not fetched here.
        body, _ = clean(e.summary_html, max_chars=max_chars, is_html=True)
        source, flags = "description", {"article_not_fetched"}
    return Item(id=f"feeds:{fid}|{e.entry_id}", platform="feeds",
                external_id=f"{fid}|{e.entry_id}", url=e.url, title=title, body=body,
                created_at=when(e.published_at), author_id=e.author, engagement={},
                body_source=source, flags=flags, link=e.url)


class _Forum:
    """The newest topics of one Discourse forum; a topic's opening post is fetched
    only when its TITLE is filed by the matcher and it is inside the window."""

    quota: dict | None = None

    def __init__(self, cfg, sources, rulings, store, client_factory, since):
        from collect.adapters.blog.robots import RobotsGate
        from collect.adapters.discourse import forum_for_source
        from collect.config import settings

        fid = cfg.run["forum"]["id"]
        source = sources.get(fid)
        if source is None:
            raise RuntimeError(f"no `{fid}` source row in contract/sources.yaml")
        self.client = client_factory()
        robots = RobotsGate(self.client, user_agent=settings().user_agent)
        self.forum = forum_for_source(source, rulings=rulings, client=self.client, store=store,
                                      robots=robots)
        self.store, self.since = store, since

    def run(self, query, cfg, topic):
        import json

        from collect.adapters.discourse import ForumRun

        mx = int(cfg.run["body_max_chars"])
        cap = int(cfg.run["forum"]["max_fetch"])
        run = ForumRun(host=self.forum.host)
        refs = self.forum.newest(run, pages=int(cfg.run["forum"]["pages"]))
        items, fetched = [], 0
        for ref in refs:
            created = when(ref.created_at)
            title, _ = clean(ref.title, max_chars=mx)
            url = f"{self.forum.base}/t/{ref.slug}/{ref.topic_id}"
            base = Item(id=f"forum:{self.forum.host}/t/{ref.topic_id}", platform="forum",
                        external_id=f"{self.forum.host}/t/{ref.topic_id}", url=url,
                        title=title, body="", created_at=created, author_id=None,
                        engagement={"posts": ref.posts_count}, body_source="description",
                        flags={"article_not_fetched"})
            old = created is not None and created < self.since
            filed = _files(title, cfg, topic)
            if old or not filed or fetched >= cap:
                if filed and not old:
                    base.flags.add("over_fetch_cap")  # filed on its title, not fetched
                items.append(base)  # counted by the caller: old, not filed, or over the cap
                continue
            stored = self.forum.fetch(ref, run)
            fetched += 1
            if stored is None:
                items.append(base)
                continue
            data = json.loads(self.store.get_text(stored.ref))
            body, cut = clean(data.get("raw"), max_chars=mx)
            base.body, base.body_source = body, "post"
            base.flags = {"body_cut"} if cut else set()
            base.created_at = when(data.get("created_at")) or created
            base.author_id = str(stored.user_id) if stored.user_id is not None else None
            items.append(base)
        detail = f"{len(refs)} listed, {fetched} topic(s) fetched"
        if run.robots_blocked:
            detail += f", {run.robots_blocked} refused by robots.txt"
        return items, max(run.listing_calls + run.topic_calls, 1), detail, failure_of(run)

    def close(self):
        self.client.close()


_RUNNERS = {"reddit": _Reddit, "x": _X, "hackernews": _HackerNews, "devto": _Devto,
            "github": _GitHub, "bluesky": _Bluesky, "arxiv": _Arxiv, "feeds": _Feeds,
            "forum": _Forum}
