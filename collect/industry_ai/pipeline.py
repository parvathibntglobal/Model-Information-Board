"""Stages 2-5 over a set of items: sieve (window and terms), dedupe, filter, label.

PURE, apart from the near-duplicate clustering it reuses: items in, one
`Result` per item out, plus the counts the run log and the page read. The same
function runs on a fresh harvest, which labels only its new posts and reads the rest
to compare against (`fresh`, 2026-12-14), and on `--relabel` over every stored item,
which is how a contract change reaches the whole collection without a request.

RUN ORDER IS THE NUMBERED ORDER (docs/industry-ai-agent.md §2): an item dropped
at one stage is never looked at by a later one, and every drop names its stage
and reason.
"""

from __future__ import annotations

import html
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from collect.industry_ai.config import (
    CLUSTER_OF_PREFIX,
    FLAG_NAMES,
    LABEL_FLAGS,
    Config,
    flair_key,
)
from collect.industry_ai.rules import (
    MEDIA_TEXT_FLAG,
    PERSON_FLAG,
    UNREAD_INSTEAD_OF,
    UNREAD_REASON,
    UNREAD_STAGE,
    WATCH_KEY_PREFIX,
    Item,
    ai_only_in_hashtags,
    ai_terms_found,
    canonical_url,
    copy_text,
    cross_post_text,
    drop_pattern,
    filter_reason,
    is_article_link,
    is_watched,
    is_watched_account,
    label,
    link_only,
    made_with_only,
    match_text,
    media_text_changed_filing,
    needed_media_text,
    normalized_text,
    outside_window,
    person_of,
    picture_text_flags,
    sieve,
    term_places,
    too_little_to_read,
)
from collect.industry_ai.score import below_bar, order_signals_of, reader_text, signals_of


@dataclass
class Result:
    """What the rules made of one item: the row `iai_item`'s label columns hold."""

    verdict: str  # kept | dropped
    stage: str | None = None  # where it was dropped: window|sieve|dedupe|filter
    reason: str | None = None
    flags: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)  # "<domain>/<group>"
    #: What matched, KEPT (#644 review, point 2): domain -> {"terms", "groups",
    #: "where"}, and "_ai_terms" -> {"where"} for the AI terms (iai-17, `_with_places`).
    matched_terms: dict = field(default_factory=dict)
    ai_terms: list[str] = field(default_factory=list)
    content_type: str | None = None
    matched_pattern: str | None = None
    stage_guess: str | None = None
    canonical_of: str | None = None  # the item this one duplicates
    share_count: int = 0  # copies and shares deduped onto this one
    canonical_url: str | None = None
    #: The show bar's and the "most useful first" order's signals (iai-16), names only;
    #: None for a post that is not kept (rule 6: not scored, never "no signal").
    score_signals: list[str] | None = None


#: The key `matched_terms` keeps the AI terms' places under (iai-17). Not a domain:
#: domain keys are the contract's snake_case names, never starting with "_".
AI_TERMS_KEY = "_ai_terms"


def _with_places(item: Item, terms: dict[str, dict], ai: list[str], cfg: Config) -> dict:
    """`matched_terms` as stored: the sieve's domain -> {"terms", "groups"}, each with
    a "where" (term -> places, rules.term_places), plus the AI terms' places under
    `AI_TERMS_KEY` (iai-17: "why the domain matched", for the blog side). A COPY: the
    sieve's own dict goes on to `label`, which reads its keys as domains."""
    names = [*ai] + [t for m in terms.values()
                     for t in (*m["terms"], *(x for g in m["groups"].values() for x in g))]
    where = term_places(item, names, cfg)
    out = {d: {**m, "where": {t: where[t] for t in dict.fromkeys(
        (*m["terms"], *(x for g in m["groups"].values() for x in g)))}}
        for d, m in terms.items()}
    if ai:
        out[AI_TERMS_KEY] = {"where": {t: where[t] for t in dict.fromkeys(ai)}}
    return out


def _cluster_key(link: str | None, cluster: dict) -> str | None:
    """Where a post's link leads, for `run.author_cluster` (iai-17): the host, or for a
    `path_hosts` host the host and its first two path parts. None for no link, a social
    host, a `skip_hosts` host, or a code host's link that names no repository."""
    if not is_article_link(link):
        return None
    c = canonical_url(link)
    parts = urlsplit(c)
    host = parts.netloc

    def on(hosts) -> bool:
        return any(host == h or host.endswith("." + h) for h in hosts)

    if on(cluster["skip_hosts"]):
        return None
    if on(cluster["path_hosts"]):
        path = [p for p in parts.path.split("/") if p][:2]
        return f"{host}/{'/'.join(path)}" if len(path) == 2 else None
    return host


def _order(item: Item):
    """Earliest first; undated after dated; id breaks ties (stable, rule 6)."""
    return (item.created_at is None, item.created_at or datetime.max, item.id)


def _dedupe(items: list[Item], results: dict[str, Result],
            persons: dict[str, str] | None = None, *, cross_post_hours: int,
            fresh: frozenset[str] = frozenset()) -> None:
    """Stage 4 over the items the sieve kept. Five passes, each over what the
    previous left canonical: a shared article link, an author repeating
    themselves, other accounts posting the same text on one platform (iai-7), the
    same text on two platforms - by a mapped person (`persons`: item id -> person,
    from `watch.people`) or by anyone (iai-7), within `cross_post_hours`, the
    contract's `watch.cross_post_hours`, required - and near-duplicate text."""
    persons = persons or {}
    live = sorted(items, key=_order)

    def fold(groups: dict, reason: str, flag: str | None = None, order=_order) -> None:
        for members in groups.values():
            if len(members) < 2:
                continue
            # A STORED POST STAYS THE KEPT COPY (2026-12-14): a run labels only its
            # `fresh` posts, so a stored post folded into a new one would keep its own
            # stored "kept" label and the pair would show twice. Before every other order.
            head, *rest = sorted(members, key=lambda m: (m.id in fresh, *order(m)))
            for m in rest:
                r = results[m.id]
                r.verdict, r.stage, r.reason, r.canonical_of = "dropped", "dedupe", reason, head.id
                results[head.id].share_count += 1 + r.share_count
            if flag and flag not in results[head.id].flags:
                results[head.id].flags.append(flag)

    # 1. THE SAME ARTICLE, SHARED ON SEVERAL PLATFORMS, IS ONE ITEM.
    by_link: dict[str, list[Item]] = {}
    for it in live:
        link = it.link if is_article_link(it.link) else None
        if it.platform == "feeds":
            link = it.url
        key = canonical_url(link) if link else None
        results[it.id].canonical_url = key
        if key:
            by_link.setdefault(key, []).append(it)
    fold(by_link, "shared_link")

    # 2. ONE AUTHOR POSTING THE SAME TEXT AGAIN: keep one, flag the author.
    by_author: dict[tuple, list[Item]] = {}
    for it in live:
        if results[it.id].verdict == "kept" and it.author_id and normalized_text(it.text):
            by_author.setdefault((it.platform, it.author_id, normalized_text(it.text)), []).append(
                it
            )
    fold(by_author, "repeat_post", flag="repeat_author")

    # 2b. OTHER ACCOUNTS POSTING THE SAME TEXT ON ONE PLATFORM (iai-7, the 2026-11-26
    #     kept-post review): 25 texts were kept 2-3 times that day. Pass 2 compares one
    #     account at a time, and pass 4 gives no signature below 200 tokens - nearly
    #     every X and Bluesky post. Compared with links and @handles out (`copy_text`):
    #     each copy carries its own t.co link. One post plus shares; a copy whose text
    #     differs further on (a template opening) is NOT folded - only identical text.
    by_text: dict[tuple, list[Item]] = {}
    for it in live:
        key = copy_text(it.text) if results[it.id].verdict == "kept" else None
        if key:
            by_text.setdefault((it.platform, key), []).append(it)
    # A WATCHED POST WINS THE FOLD (#685 review, point 3): the copy kept is one a watch
    # list found, when there is one, so an observer's own post stays on AI Watch rather
    # than becoming a keyword copy's share - the way `heavy_poster` leaves watched posts
    # alone. Otherwise the earliest, as everywhere else.
    fold(by_text, "copied_post", order=lambda it: (not is_watched(it), *_order(it)))

    # 3. THE SAME TEXT ON TWO PLATFORMS: a cross-post is one item and the copy a share.
    #    Pass 2 cannot see it - the two handles are two `author_id`s - and on 2026-11-20
    #    pass 4 caught 1 of 3. Mentions and tags are left out of the comparison, being
    #    spelt per platform. NARROWER THAN "SAME TEXT" (#653 review): the copy must be on
    #    ANOTHER platform, within `cross_post_hours` of the earlier post, and - when both
    #    carry an article link - share it. Undated posts are never folded (rule 6). So a
    #    template intro reused days later for another paper stays two posts, and a
    #    same-platform repeat is left to passes 2 and 2b.
    #    FOR EVERYONE SINCE iai-7 (2026-11-26, the team's finding): it read only people
    #    in `watch.people`, so a keyword-found cross-post by anyone else was kept twice.
    #    A mapped person's posts are still grouped by the person; anyone else's by the
    #    text alone (key person None).
    by_person: dict[tuple, list[Item]] = {}
    for it in live:
        key = cross_post_text(it.text)
        if results[it.id].verdict == "kept" and key and it.created_at is not None:
            by_person.setdefault((persons.get(it.id), key), []).append(it)
    window = timedelta(hours=cross_post_hours)
    copies: dict[tuple, list[Item]] = {}
    for key, members in by_person.items():
        free = sorted(members, key=_order)
        while free:
            head, *rest = free
            link = results[head.id].canonical_url
            taken, platforms = [], {head.platform}
            for m in rest:
                other = results[m.id].canonical_url
                if (m.platform not in platforms
                        and m.created_at - head.created_at <= window
                        and (link is None or other is None or link == other)):
                    taken.append(m)
                    platforms.add(m.platform)
            if taken:
                copies[(key, head.id)] = [head, *taken]
            free = [m for m in rest if m not in taken]
    # A WATCHED POST WINS THIS FOLD TOO (#685 review, Anooj's follow-up to point 3): a
    # watched account not in `watch.people` is grouped with everyone else (person None),
    # so its post could become the share of an earlier keyword-found copy on another
    # platform. Only which member is kept changes: the groups and the window above are
    # still measured from the earliest post.
    fold(copies, "cross_post", flag="cross_post",
         order=lambda it: (not is_watched(it), *_order(it)))

    # 4. NEAR-DUPLICATE TEXT, by the corpus's own MinHash clustering. Below its
    #    token floor a text gets no signature and is never merged by this pass
    #    (over-merging is the worse failure: collect/CLAUDE.md rule 3).
    rest = [it for it in live if results[it.id].verdict == "kept"]
    if len(rest) > 1:
        from collect.assemble.dedupe import DedupeInput, cluster

        found = cluster(
            [DedupeInput(external_id=it.id, text=it.text, created_at=it.created_at) for it in rest]
        )
        by_id = {it.id: it for it in rest}
        groups = {c.canonical_id: [by_id[m] for m in c.member_ids] for c in found.merged_clusters}
        fold(groups, "near_duplicate")


def evaluate(
    items: list[Item],
    cfg: Config,
    *,
    since: datetime,
    is_bot=lambda item: False,
    now: datetime | None = None,
    fresh: set[str] | None = None,
    stored: dict[str, tuple[str, list[str]]] | None = None,
    ai_term_suffices: bool = False,
) -> tuple[dict[str, Result], dict]:
    """Every item's Result, and the counts by stage. Nothing is deleted.

    `fresh` (2026-12-14, Parvathi: no filter reads the backlog): the ids a harvest run
    LABELS - the posts it stored first, any a failed run left pending, and older rows
    this run's own read changed (store.changed_by_read). Every other item is NEVER
    RE-JUDGED: it takes part AS STORED (`stored`: its verdict and flags, required with
    `fresh`), only to compare against - a duplicate, an account's count, a reply's
    parent - so a rule change not yet applied by `--relabel` cannot make an older post
    count as kept when the page does not show it, or the reverse (#747 re-review,
    point 2). Only `fresh` ids come back, and the counts are theirs. A stored post
    stays the kept copy of a fold, the cluster lead and the first under the busy-day
    cap. None (`--relabel`, the dry runs): every item is labelled, as before.

    THE WATCH WINDOW (#650 review, point 1; iai-17): a post found ONLY by watch lists
    is kept when it was under `watch.max_age_days` old WHEN FIRST SEEN (`first_seen_at`,
    else `now` for a post seen in this run). Reddit's newest page and Bluesky's `from:`
    feed return posts of any age, so without this "the observer reads the last 30
    days" would really mean "the newest page, up to a year back". COUNTED FROM FIRST
    SIGHT, NOT FROM TODAY (team review of iai-17, 2026-12-09): a stored fact, so a re-run
    of the raw store gives the same answer on any later day. A post does not age out
    here; a page that shows "the last 30 days" filters on the post's own date when it
    reads. `max_age_days` replaced `watch.lookback_days` in this test (iai-17,
    Parvathi): with 2 days, a one-off 30-day backfill was dropped on its first run. A
    post a keyword query also found keeps the run window (`since`).

    `ai_term_suffices` (OFF by default; only account discovery's LOOKUPS turn it on,
    Parvathi 2026-12-11): a post with an AI term and no industry term is filed under
    the industries its finding query hinted (`domain_hints`) instead of dropped as
    `no_domain_term`, flagged `on_topic_by_account`. A practitioner's own post rarely
    names its industry ("I tried an AI tool for reading scans"), and the account was
    already found in that industry. AI Watch and the keyword agent never pass it."""
    now = now or datetime.now(UTC)
    max_age = timedelta(days=int(cfg.watch["max_age_days"]))
    results: dict[str, Result] = {it.id: Result(verdict="kept") for it in items}
    matched: dict[str, dict] = {}
    passed: list[Item] = []
    by_account_ids: set[str] = set()

    if fresh is not None and stored is None:
        raise ValueError("evaluate: `fresh` needs `stored`, the older posts' labels")
    fresh_ids = frozenset() if fresh is None else frozenset(fresh)

    def judged(it: Item) -> bool:
        return fresh is None or it.id in fresh_ids

    for it in items:  # stages 1-2
        if not judged(it):
            # AS STORED, NEVER RE-JUDGED: a stored kept post is compared against; a
            # stored dropped one (or one with no stored label) takes no part.
            verdict, flags = stored.get(it.id, ("dropped", []))
            results[it.id] = Result(verdict=verdict, flags=list(flags))
            if verdict == "kept":
                matched[it.id] = {}
                passed.append(it)
            continue
        r = results[it.id]
        # THE WATCH WINDOW IS ASKED FIRST for a watch-only post (2026-12-09): asked
        # second, the first local run's 353 Bluesky posts older than the run window
        # were all filed under `outside_window`, the keyword agent's reason. Both are
        # still asked, so what is dropped is unchanged; only the reason is. Since
        # iai-20 a post a keyword query also found takes it too (`rules.is_watched`).
        if (is_watched(it) and it.created_at is not None
                and it.created_at < (it.first_seen_at or now) - max_age):
            # Its own reason, so the log says WHICH window dropped it.
            r.verdict, r.stage, r.reason = "dropped", "window", "outside_watch_window"
            continue
        if outside_window(it, since):
            r.verdict, r.stage, r.reason = "dropped", "window", "outside_window"
            continue
        why, terms, ai = sieve(it, cfg)
        by_account = False
        if why == "no_domain_term" and ai_term_suffices:
            hinted = {d: {"terms": [], "groups": {}} for d in sorted(it.domain_hints)
                      if d in cfg.domains}
            if hinted:
                why, terms, by_account = None, hinted, True
        r.ai_terms, r.matched_terms = ai, terms
        if why is None:
            # WHERE EACH TERM STOOD (iai-17), only for a post the sieve passes: the
            # rest are dropped on "which terms", never on "where".
            r.matched_terms = _with_places(it, terms, ai, cfg)
        if why in UNREAD_INSTEAD_OF and too_little_to_read(it, cfg):
            # NOT READABLE, NOT FILTERED OUT (2026-11-25): its content is a picture or
            # a video and its few words cannot say what it is about (rules 4, 6).
            r.verdict, r.stage, r.reason = "dropped", UNREAD_STAGE, UNREAD_REASON
            continue
        if why == "no_ai_term" and any(
                k.startswith(cfg.watch["no_ai_term_flag_sources"]) for k in it.query_keys):
            # A FLAG, NOT A DROP, FOR THESE SOURCES (iai-21, #760; anooj: "the drop is a
            # gate measured to be wrong (rule 8)"). In run #40, about 50 of 67 posts the
            # gate dropped from watched subreddits were about AI in words the term list
            # lacks (new model names, "agent", "prompt", "VRAM"). Instagram has no such
            # count yet, so it is flagged too until one exists; Hacker News keeps the
            # drop (its 30 were all right). The post goes on through every later step.
            r.flags = sorted(set(r.flags) | {"no_ai_term"})
            why = None
        if why:
            r.verdict, r.stage, r.reason = "dropped", "sieve", why
            continue
        if by_account:
            r.flags = sorted(set(r.flags) | {"on_topic_by_account"})
            by_account_ids.add(it.id)
        elif needed_media_text(it, cfg):
            # Through on the text that came with its media, not its own words (#679).
            r.flags = sorted(set(r.flags) | {MEDIA_TEXT_FLAG})
        matched[it.id] = terms
        passed.append(it)

    # ONE PERSON, ONE AUTHOR (watch.people): the person rides as a flag, which is
    # stored, so the page counts authors the way `counts` does.
    # Both maps built once per run, not per item (#653 review).
    people, dids = cfg.person_by_handle(), cfg.person_by_did()
    persons = {it.id: p for it in passed if (p := person_of(it, cfg, people, dids))}
    for item_id, p in persons.items():
        if fresh is not None and item_id not in fresh_ids:
            continue  # an older post keeps its stored flags
        results[item_id].flags = sorted(set(results[item_id].flags) | {f"{PERSON_FLAG}{p}"})

    _dedupe(passed, results, persons,
            cross_post_hours=int(cfg.watch["cross_post_hours"]),
            fresh=fresh_ids)  # stage 4

    all_ids = {it.id for it in items}
    weak_ai = set(cfg.run["weak_ai_terms"])
    generic_ai = {t.lower() for t in cfg.run["generic_ai_terms"]}
    long_post = int(cfg.run["long_post_words"])
    for it in passed:  # stages 5-6
        r = results[it.id]
        if r.verdict != "kept" or not judged(it):
            continue
        why, flags = filter_reason(it, cfg, is_bot=is_bot)
        r.flags = sorted(set(r.flags) | set(flags))
        if why in UNREAD_INSTEAD_OF and too_little_to_read(it, cfg):
            r.verdict, r.stage, r.reason = "dropped", UNREAD_STAGE, UNREAD_REASON
            continue
        if why:
            r.verdict, r.stage, r.reason = "dropped", "filter", why
            # Which contract pattern dropped it (iai-20), in the column that holds the
            # pattern that decided a kept post's type: a dropped post has no type.
            r.matched_pattern = drop_pattern(it, cfg, why)
            continue
        v = label(it, matched[it.id], cfg)
        r.domains, r.groups, r.content_type = v.domains, v.groups, v.content_type
        r.matched_pattern, r.stage_guess = v.matched_pattern, v.stage_guess
        r.flags = sorted(set(r.flags) | set(v.flags))
        if it.id not in by_account_ids and media_text_changed_filing(it, matched[it.id], cfg):
            # FILED ELSEWHERE on the text that came with its media (#680 review): the
            # same flag as "let through", so one count covers every post whose outcome
            # the media text changed (rule 8: counted before anyone relies on it).
            r.flags = sorted(set(r.flags) | {MEDIA_TEXT_FLAG})
        # A LONG POST KEPT ON A WEAK AI WORD ALONE (iai-7, Parvathi 2026-11-26): a flag,
        # never a drop until its hits are hand-checked (rule 8).
        if (r.ai_terms and set(r.ai_terms) <= weak_ai
                and len(match_text(it.text, cfg).split()) >= long_post):
            r.flags = sorted(set(r.flags) | {"weak_ai_long_post"})
        # ONLY GENERIC AI WORDS, AND NO INDUSTRY NEAR THEM (iai-14, anooj 2026-12-04):
        # every AI term the post names is in `run.generic_ai_terms` ("AI", "machine
        # learning", "chatbot"...), and it files under no industry or names that
        # industry far from any AI term. A FLAG, NEVER A DROP (rule 8). Measured on
        # anooj's 2026-12-04 labelling pool: of 149 kept posts it flagged 24, and a
        # reader wanted 8 of those 24 against 56 of the 125 it did not flag - too
        # weak to drop on. docs/measurements/iai-collection-pool-2026-12-04.md.
        if (r.ai_terms and {t.lower() for t in r.ai_terms} <= generic_ai
                and (not r.domains or "ai_far_from_industry" in r.flags)):
            r.flags = sorted(set(r.flags) | {"generic_ai_only"})
        # AI NAMED ONLY AS THE TOOL THAT MADE IT (iai-18, 2026-12-11): "Made with
        # ChatGPT" under a picture. A FLAG, NEVER A DROP (rule 8); 18 posts the decision
        # model called "not about AI" in the 11 Dec AI Watch run were mostly these.
        # The post's OWN words and their AI terms, read once for the two flags below
        # (2026-12-13: each read them twice, doubling the sieve's cost per kept post).
        own = match_text(it.text, cfg) if r.ai_terms else ""
        own_terms = ai_terms_found(own, cfg) if r.ai_terms else []
        if r.ai_terms and made_with_only(it, cfg, own=own, own_terms=own_terms):
            r.flags = sorted(set(r.flags) | {"made_with_only"})
        # AI ONLY IN ITS HASHTAGS (iai-17, Parvathi 2026-12-09): "#AI" tagged onto a post
        # about something else. A FLAG, NEVER A DROP (rule 8) until a blind pool says how
        # many flagged posts a reader wants.
        if r.ai_terms and ai_only_in_hashtags(it.text, cfg, own=own, own_terms=own_terms):
            r.flags = sorted(set(r.flags) | {"ai_only_in_hashtags"})
        # NO DATE (iai-17): said as a flag, so the blog side can never read the absence
        # as "too old" or "new" (rule 6). The window keeps an undated post.
        if it.created_at is None:
            r.flags = sorted(set(r.flags) | {"undated"})
        # A REPLY WHOSE PARENT IS NOT STORED (iai-17): it may make no sense alone
        # ("@someone sound & graphic design mainly..."). "Stored" = among the posts this
        # labelling read (`items`): a parent whose text retention cleared cannot be read
        # beside it either. A row stored before iai-17 has no `reply_to` and is not
        # flagged; a short X reply is still `reply_fragment`.
        if it.reply_to and it.reply_to not in all_ids:
            r.flags = sorted(set(r.flags) | {"reply_parent_missing"})
        # A LINK AND ALMOST NOTHING ELSE (iai-17, `run.link_only`): a share with the
        # author saying nothing. A FLAG, NEVER A DROP (rule 8).
        if link_only(it, cfg):
            r.flags = sorted(set(r.flags) | {"link_only"})
        # THE SUBREDDIT'S OWN FLAIR, AS A LABEL (iai-17, contract `flair_labels`). An
        # unlisted flair gives none (rule 6); `counts` lists them so the list can grow.
        if it.flair and (flag := cfg.flair_labels.get(flair_key(it.flair))):
            r.flags = sorted(set(r.flags) | {flag})
        # THE SHOW BAR (iai-15, anooj 2026-12-04): below `score.bar`, the post stays
        # kept and counted and the pages that represent the collection leave it out.
        # The points are never stored (collect/industry_ai/score.py, rule 3).
        sig = signals_of(it.text, platform=it.platform, content_type=r.content_type,
                         flags=r.flags, media_kind=it.media_kind,
                         words_under_60_skip=cfg.score["words_under_60_skip"])
        # NOT FOR A WATCH-ONLY POST (iai-19; Parvathi, 2026-12-14): the bar was fitted
        # to sift keyword search results, and posts now come only from sources a person
        # chose; its minus points repeat the flags and its type points repeat the
        # decision model's kind. So a watch-only post carries no `below_score_bar`,
        # and `busy_account_day` below then leaves the earliest posts unflagged. Its
        # signals are still stored by name. Since iai-20 this is every post a watch
        # list found, a keyword query or not (`rules.is_watched`).
        if not is_watched(it) and below_bar(sig, cfg.score):
            r.flags = sorted(set(r.flags) | {"below_score_bar"})
        # MOST USEFUL FIRST (iai-16, anooj 2026-12-07): the bar's signals and the
        # order's own, STORED BY NAME so judge/ can order a Kept tab without importing
        # this code. The points stay in the contract and are summed only where a list
        # is sorted (rule 3). The order's patterns read what a reader sees: the words,
        # and the video and picture text (`reader_text`).
        osig = order_signals_of(reader_text(it.text, it.media_text, it.ocr_text),
                                platform=it.platform, content_type=r.content_type)
        r.score_signals = sorted(sig | osig)

    # HEAVY POSTERS (iai-7, the 2026-11-26 kept-post review): every kept post of an
    # account with at least `run.heavy_poster_min_posts` kept posts here. A flag, never
    # a drop: a news or company account is prolific without promoting, so the review
    # counts how many flagged accounts are promotions first (rule 8). A post a watch
    # list of chosen ACCOUNTS found is neither counted nor flagged: those accounts were
    # chosen. A post a watched COMMUNITY found (a subreddit, an HN list) is counted
    # since iai-17 (Parvathi, 2026-12-09) - anyone posts there - but flagged under ITS
    # OWN NAME, `heavy_poster_community`: Community trends (`show.hide_flags`) and the
    # News page's community posts (`exclude_flags`) hide `heavy_poster`, and a prolific
    # subreddit regular is not yet shown to be a promoter (rule 8). A page may add the
    # new name once a hand check of its hits says so.
    # THE TWO ARE COUNTED APART (#747 review, point 2): an account's posts from watched
    # communities must not push its keyword-found posts over the floor, since the News
    # page hides `heavy_poster` (10 accounts, 25 posts on the shared database,
    # 2026-12-14). Each name counts only its own posts.
    floor = int(cfg.run["heavy_poster_min_posts"])
    by_account: dict[tuple, list[Item]] = {}
    for it in passed:
        if results[it.id].verdict == "kept" and it.author_id and not is_watched_account(it):
            name = "heavy_poster_community" if is_watched(it) else "heavy_poster"
            by_account.setdefault((name, it.platform, it.author_id), []).append(it)
    for (name, _, _), members in by_account.items():
        if len(members) >= floor:
            for m in members:
                results[m.id].flags = sorted(set(results[m.id].flags) | {name})

    # A WATCHED ACCOUNT'S BUSY DAY (iai-17, `run.busy_account_day_max`): the chosen
    # accounts are exempt from `heavy_poster`, so one of them posting 20-63 kept posts a
    # day (one X account, 2026-11-25 to 12-02, shared database) filled AI Watch. Past
    # the cap, its other posts that day (UTC) carry `busy_account_day`: the ones over
    # the show bar first, then the earliest, stay unflagged. A FLAG, NEVER A DROP (rule
    # 8): a busy day can be a real news day. Undated posts are never counted (rule 6).
    day_max = int(cfg.run["busy_account_day_max"])
    by_day: dict[tuple, list[Item]] = {}
    for it in passed:
        if (results[it.id].verdict == "kept" and it.author_id and it.created_at is not None
                and is_watched_account(it)):
            day = it.created_at.astimezone(UTC).date()
            by_day.setdefault((it.platform, it.author_id, day), []).append(it)
    for members in by_day.values():
        if len(members) > day_max:
            ranked = sorted(members, key=lambda m: (
                m.id in fresh_ids, "below_score_bar" in results[m.id].flags, *_order(m)))
            for m in ranked[day_max:]:
                results[m.id].flags = sorted(set(results[m.id].flags) | {"busy_account_day"})

    # ONE AUTHOR, ONE PRODUCT, MANY POSTS (iai-17, `run.author_cluster`): kept posts of
    # one account whose links lead to one place form a cluster; the earliest is the
    # lead, the rest point at it. FLAGS, NEVER A FOLD: two posts about one product
    # by its maker can still say different things (collect/CLAUDE.md rule 3). A
    # WATCHED ACCOUNT IS NEVER CLUSTERED: a chosen expert linking their own blog or
    # project again and again is the reason they are watched, not a promotion.
    cluster = cfg.run["author_cluster"]
    by_product: dict[tuple, list[Item]] = {}
    for it in passed:
        if results[it.id].verdict == "kept" and it.author_id and not is_watched_account(it):
            key = _cluster_key(it.link if it.platform != "feeds" else it.url, cluster)
            if key:
                by_product.setdefault((it.platform, it.author_id, key), []).append(it)
    for members in by_product.values():
        if len(members) >= int(cluster["min_posts"]):
            head, *rest = sorted(members, key=lambda m: (m.id in fresh_ids, *_order(m)))
            results[head.id].flags = sorted(set(results[head.id].flags) | {"cluster_lead"})
            for m in rest:
                results[m.id].flags = sorted(set(results[m.id].flags)
                                             | {f"{CLUSTER_OF_PREFIX}{head.id}"})

    # TEXT IN THE PICTURE, SHADOW MODE (#679 step 3): a "not readable" post keeps its
    # label; what its stored picture text would have decided rides as flags, set here
    # on every run so a relabel keeps them (store.write_labels rewrites `flags`).
    for it in items:
        r = results[it.id]
        if r.stage == UNREAD_STAGE and it.ocr_text:
            r.flags = sorted(set(r.flags) | set(picture_text_flags(it, cfg)))

    if fresh is not None:
        items = [it for it in items if it.id in fresh_ids]
        results = {it.id: results[it.id] for it in items}
    out = counts(items, results)
    out["flairs_unlisted"] = unlisted_flairs(items, results, cfg)
    return results, out


def unlisted_flairs(items: list[Item], results: dict[str, Result], cfg: Config,
                    top: int = 25) -> dict[str, int]:
    """The flairs on kept posts that `flair_labels` does not list, most frequent first
    (iai-17): what the next edit to that list should read. Flair texts only - a
    subreddit's labels, not anyone's words."""
    # Read entities, as matching does: rows stored before iai-21 keep Reddit's escaped
    # text ("Tips &amp; Tricks"), and the log names a flair as a reader would.
    c = Counter(html.unescape(it.flair) for it in items
                if it.flair and results[it.id].verdict == "kept"
                and flair_key(it.flair) not in cfg.flair_labels)
    return dict(c.most_common(top))


def watch_sources(kept: list[str], by_id: dict[str, Item],
                  results: dict[str, Result]) -> dict[str, dict]:
    """EVERY WATCH SOURCE'S KEPT POSTS AND HOW MANY CARRY A REVIEW FLAG (2026-11-27, the
    AI Watch review, item 8): which busy sources are also noisy, so the team can cut a
    source's pages or take it off the watch list from counts, not a guess. Keyed by the
    watch query key ("watch:reddit:r/ClaudeAI"); a post two sources found counts for
    both. `flagged`: kept posts with at least one of `FLAG_NAMES`; `flags`: each flag's
    count. Ordering and budget are not changed here: this only counts."""
    out: dict[str, dict] = {}
    for i in kept:
        it, r = by_id[i], results[i]
        own = sorted(f for f in r.flags if f in FLAG_NAMES and f not in LABEL_FLAGS)
        for k in sorted(k for k in it.query_keys if k.startswith(WATCH_KEY_PREFIX)):
            c = out.setdefault(k, {"kept": 0, "flagged": 0, "flags": Counter()})
            c["kept"] += 1
            c["flagged"] += bool(own)
            c["flags"].update(own)
    return {k: {**c, "flags": dict(c["flags"])}
            for k, c in sorted(out.items(), key=lambda x: (-x[1]["kept"], x[0]))}


def counts(items: list[Item], results: dict[str, Result]) -> dict:
    """The run log's and the page's numbers, from the Results alone."""
    by_id = {it.id: it for it in items}
    kept = [i for i, r in results.items() if r.verdict == "kept"]
    dropped = Counter(f"{r.stage}:{r.reason}" for r in results.values() if r.verdict == "dropped")
    per_domain: dict[str, dict] = {}
    for i in kept:
        r, it = results[i], by_id[i]
        # Two different absences, counted apart (rule 4): a keyword query's own
        # domain not confirmed ("unconfirmed"), and a watched post naming no
        # industry at all ("general").
        empty = "general" if "general_ai" in r.flags else "unconfirmed"
        for d in r.domains or [empty]:
            c = per_domain.setdefault(
                d,
                {
                    "kept": 0,
                    "from_watch": 0,
                    "by_type": Counter(),
                    "by_platform": Counter(),
                    "by_stage": Counter(),
                    "by_group": Counter(),
                    "reach": 0,
                    "authors": set(),
                },
            )
            if f"domain_from_terms:{d}" in r.flags:
                # A watch list filed it here by its terms (option A): counted APART,
                # never in the domain's own figures, which count what its keyword
                # queries found (anooj, 2026-11-20, option (a); the page does the same).
                c["from_watch"] += 1
                continue
            c["kept"] += 1
            c["by_type"][r.content_type] += 1
            c["by_platform"][it.platform] += 1
            if r.stage_guess:
                c["by_stage"][r.stage_guess] += 1
            for g in r.groups:
                if g.startswith(f"{d}/"):
                    c["by_group"][g.split("/", 1)[1]] += 1
            c["reach"] += r.share_count
            # A mapped person is ONE author on every platform; anyone else is one
            # per (platform, account). judge/industry_ai/view.py counts the same way
            # (`coalesce(person, platform || ':' || author_id)`): the set below holds
            # two kinds of key - a "person:<key>" string and a (platform, account)
            # tuple - which cannot collide, so the two counts are built to agree.
            person = next((f for f in r.flags if f.startswith(PERSON_FLAG)), None)
            if person:
                c["authors"].add(person)
            elif it.author_id:
                c["authors"].add((it.platform, it.author_id))
    return {
        "items": len(items),
        "kept": len(kept),
        # Kept only on the `no_ai_term` flag (iai-21; #766 review, point 4): said beside
        # General AI in the run log, so it never reads as posts about AI (rule 7).
        "kept_no_ai_term": sum(1 for i in kept if "no_ai_term" in results[i].flags),
        "dropped": dict(sorted(dropped.items())),
        "watch_sources": watch_sources(kept, by_id, results),
        "domains": {
            d: {
                **{k: v for k, v in c.items() if k != "authors"},
                "by_type": dict(c["by_type"]),
                "by_platform": dict(c["by_platform"]),
                "by_stage": dict(c["by_stage"]),
                "by_group": dict(c["by_group"]),
                "authors": len(c["authors"]),
            }
            for d, c in sorted(per_domain.items())
        },
    }
