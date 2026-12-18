"""The X adapter, via a RapidAPI scraper provider. Built to the credential.

WHAT IS FINISHED AND WHAT IS NOT
--------------------------------
Everything except the credential: the route, the host derivation, request
shaping, the document unit, thread linkage, parsing, the raw-store writes, the
`harvest_run` fields, the document drafts and the terms gate. **Nothing here
has ever made a request**, because `XHarvester` refuses to exist without a
RapidAPI key and none is configured.

    XCredentialMissing     no `RAPIDAPI_KEY`. The stop this module is built to.
    XConfigError           no `SCRAPER_PROVIDER`, so no host can be derived.
    TermsNotReviewedError  the ruling's preconditions are not satisfied.

Three refusals rather than one, and they are not redundant: a key without a
ruling must still refuse, or the first person to paste one harvests a platform
nobody has read the terms for. That is the exact sequence that produced a
1,297-post Reddit corpus with the gate never asked
(`reddit.harvester_for_source`).

⚠  THE THIRD REFUSAL CHANGED MEANING ON 2026-09-08 AND IS STILL LIVE.
   `x-via-rapidapi-scraper` now exists in `contract/sources.yaml`, so the gate
   no longer refuses for want of a ruling - it refuses when one of that
   ruling's live preconditions fails, and `credential_present: [true]` is one
   of them. So a keyless run refuses TWICE, at the gate and at the
   constructor, and the gate goes first on purpose: the answer to "why can't I
   harvest X" should never be "you need a key" when a term has not been read.

   A SWAPPED PROVIDER ALSO REFUSES THERE. `scraper_provider: [twitter241]` is
   pinned in the ruling, because a different provider is a different party's
   terms AND a different response envelope.

THE ROUTE IS A RAPIDAPI SCRAPER PROVIDER, NOT X'S OWN API
----------------------------------------------------------
`twitter241` on RapidAPI, which is the provider this project's own X sweep
already used - `articles/deepseek-v4-pro/REPORT.md` records it (deleted
2026-10-05; in history at 4eab55a), driven through the brand-visibility
agent's provider with the same credentials.

So this is the SAME SHAPE AS REDDIT and it inherits Reddit's unresolved terms
condition rather than avoiding it. `contract/sources.yaml` records, for
`reddit-via-rapidapi`:

    Data API Terms 2.8 requires credentials issued by Reddit and prohibits
    masking the OAuth identity. A reseller route does not satisfy this
    regardless of use.

X's Developer Agreement has a clause of the same shape, and a reseller route
will not satisfy it either. **That is not a reason to build the other route** -
it is a condition to record and escalate, exactly as Reddit's is, and
`x-via-rapidapi-scraper` records it as unresolved rather than cleared.

RATIFIED 2026-09-08 ON AN INTERNAL-DEVELOPMENT-ONLY BASIS, WHICH IS A
PERMISSION AND NOT A CLEARANCE. The condition it rests on is that nothing is
published externally - a quote shown with a link to somebody outside the team -
and `contract/sources.yaml` defines that trigger, lists the four conditions
this ruling does not clear, and states plainly that NOTHING IN THE PIPELINE
WOULD NOTICE IF THE CONDITION WERE BREACHED. Read that block before treating
the passing gate as an all-clear: what the gate checks is `ENVIRONMENT`, and
publication is a property of who is looking at a page.

THE HOST IS DERIVED FROM `SCRAPER_PROVIDER` AND IS NOT HARDCODED
-----------------------------------------------------------------
    SCRAPER_PROVIDER=twitter241   ->   twitter241.p.rapidapi.com

`host_for()` is the whole of it. Moving to a different RapidAPI provider is
then an environment change rather than a code change, which is the point: the
provider is an operational choice and this module should follow it.

⚠  IT FOLLOWS THE VARIABLE, AND THE PARSER DOES NOT AUTOMATICALLY FOLLOW WITH
   IT. A different provider fronts a different response envelope, so a provider
   swap is a config change PLUS a re-check of `_tweet_results`. `observe_x_use`
   reports the provider on every run so the terms gate can pin the one that was
   reviewed - a swap then refuses at the gate instead of silently parsing
   nothing and reporting zero posts. That refusal is the feature.

⚠  RAPIDAPI_KEY IS SHARED WITH THE REDDIT PATH, and that is a fact worth
   knowing before a sweep: both platforms bill the same subscription, so an X
   sweep spends Reddit's monthly quota. `contract/sources.yaml` records the
   reading - 1,000,000 requests over a 23.893-day window - and records that the
   BILLED TIER IS STILL UNVERIFIED, because a gateway header is the gateway's
   view rather than proof of what RapidAPI bills. Nothing here makes that worse
   or better; it makes it shared.

THE DOCUMENT UNIT IS THE POST
-----------------------------
`x:2047527303824236545`. A reply is a post too. In the legacy shape its thread
is carried by `legacy.conversation_id_str`, so `thread_root_id` resolved without
a second request; a reply's parent comes from `reply_to_results.rest_id` (new
shape) or `in_reply_to_status_id_str` (legacy).

⚠  SINCE 2026-12-04 THE THREAD ROOT IS NOT KNOWN. The shape the provider moved
   to that day carries no conversation id on any path we found, so a post read
   in that shape has `conversation_id = None` and its document
   `thread_root_external_id = None`: unknown, never guessed from the parent
   (rule 6). Model-fetch X documents from 4 Dec on therefore carry no thread root
   (#717 review, point 3). Where a page still carries the legacy field, it is read.
   The flat page of 16 Dec carries `conversation_id` again (14 of 20 items equal
   their own id, so a root post names itself), and it is read.

⚠  THE THREAD ROOT IS OFTEN A POST WE DO NOT HAVE. A conversation id names a
   post that may be outside the search window or from a protected account.
   `document.thread_root_id` carries no foreign key, so the row is written
   anyway and the dangling root is a **coverage fact** rather than a lost
   document - the same property `hackernews.drafts` records. What must not
   happen is the root being invented or the linkage dropped: one would fabricate
   a thread and the other would lose that this post is a reply.

TWO ARTIFACTS, AND THE PER-POST ONE IS RE-SERIALISED
-----------------------------------------------------
    search response      -> raw/   the discovery artifact, one per query page
    one tweet result      -> raw/   the per-document artifact; `document.text_ref`

`arxiv.py` spends a second request per document precisely to avoid
re-serialising, and this does the opposite, so the difference is stated: this
route is metered against a shared subscription whose real allowance nobody has
verified, and a scraper provider offers no per-post endpoint on the same terms
anyway. `github.fetch_comments` already established that a deterministic
re-serialisation of the platform's own record is acceptable for a per-document
artifact, and the invariant still holds:
`content_hash(resolve(text_ref)) == content_hash`.

WHAT THIS PROJECT ALREADY MEASURED ABOUT THE RESPONSE, AND IT IS A WARNING
---------------------------------------------------------------------------
From `articles/deepseek-v4-pro/REPORT.md`, found while running that sweep:

    X's GraphQL user object moved: `legacy` now comes back empty on search
    results, and followers, bio and verification live under
    `relationship_counts`, `profile_bio` and `verification`. `twitter241.py`
    still reads `user_legacy.followers_count`, so it records EVERY AUTHOR AS
    0 FOLLOWERS with an empty bio.

A silent zero from a moved field, in the exact shape rule 6 is about. So
`_author_of` reads the new paths first, falls back to `legacy`, and **counts
the fallbacks** on the run - `run.author_legacy_fallbacks`. A schema move then
shows up as a number rather than as a corpus of zeros.

THE POST MOVED TOO, ON 2026-12-04. The tweet result's `legacy` came back with
`lang` and little else; the text and the date moved under `details`
(`full_text`, `created_at_ms`), the like/reply/repost/quote/bookmark counts
under `counts`, the media under a top-level `media_entities`, the quoted post
under `quotedPostResults` / `quoted_tweet_results`, and the replied-to post
under `reply_to_results`. Read on 135 tweet results of 4 Dec probe pages. That
day's Industry AI run stored all 3,181 of its X posts with no date, 1,686 with
no text and none with a like count, and the model fetch stored 99 X documents
with no date - nothing failed. `_post_of` reads the new paths first and
`legacy` second, as `_author_of` does, and a post with no date or no text is
counted on the run (`run.posts_without_date`, `run.posts_without_text`) so the
next move is a warning, not a quiet day of empty rows.

THE WHOLE PAGE CHANGED ON OR BEFORE 2026-12-16, AND THE COUNTERS ABOVE COULD NOT
SEE IT. `/search-v2` (and `/search`, `/search-v3`) stopped sending GraphQL tweet
results and began sending a flat page: `{ok, count, items, next_cursor,
previous_cursor}`, each item a post with `id`, `text`, `created_at` (ISO),
`timestamp` (epoch seconds), `lang`, `conversation_id`, `reply_to.post_id`,
`author` (`id`, `username`, `followers`, ...), `stats` (`likes`, `reposts`,
`replies`, `quotes`, `bookmarks`, `views`), `media[]` (`type`, `url`, ...) and
`tags.links` (full URLs). Read on 2 pages of 20 items on 16 Dec; the longest
`text` was 835 characters, so long posts are not cut at 280 there. The walker
below found no tweet result in it, so every search returned zero posts and the
stage said `ok` - nights of E2X with nothing in them. So `_flat_items` reads that
page first and the walker second, and A 200 PAGE NEITHER CAN READ IS AN ERROR,
not an empty result (`UNRECOGNISED_PAGE`, `search`).

Three more things that sweep measured and this adapter honours:

    SEARCH RELEVANCE IS LOOSE   993 posts returned, 573 survived a literal
                                match. `candidates` is a retrieval count and
                                never a mention count (rule 7).
    ~20 POSTS PER PAGE          2 pages returned 32-40. Not a documented
                                figure; the observed one.
    VIEWS ARE ABSENT ON SOME    "X does not always expose them", so an absent
                                view count stays None and never 0.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NamedTuple

import httpx

from collect.adapters.basis import observe_use_basis
from collect.adapters.documents import DocumentDraft, SweepCounts, WriteReport
from collect.config import settings
from collect.http import ANSWERED_STATUSES
from collect.ids import stable_id
from collect.limiter import HostLimiter
from collect.rawstore import RAW, RawStore
from collect.usage import record_rapidapi_quota

log = logging.getLogger(__name__)

SOURCE_ID = "x"
DOCUMENT_SOURCE = "x"

#: The provider this project has actually used, and the default `SCRAPER_PROVIDER`
#: value in `.env.example`. A DEFAULT FOR THE DOCS, NOT A HARDCODED HOST - see
#: `host_for`, which derives the host from whatever the variable says.
DEFAULT_PROVIDER = "twitter241"

#: ⚠ UNVERIFIED, BECAUSE NO KEY EXISTS TO VERIFY IT WITH. The path is this
#: provider's search endpoint as documented on RapidAPI; nothing in this
#: repository has called it. The first real run must confirm it, and `_get`
#: counts a 404 as an http error precisely so a wrong path cannot read as a
#: query with no matches.
#:
#: The PARAMETERS are not guesses: `articles/deepseek-v4-pro/REPORT.md`'s query
#: log records 46 real queries against this provider with `type` of `Top` or
#: `Latest`, 2-3 pages each, returning 23-40 posts per query.
SEARCH_PATH = "/search-v2"

#: The cause recorded in `XRun.failures` when a 200 page is not a shape this
#: adapter reads (`search`). Read by the same readers as an HTTP failure: the E2X
#: stage line names it and marks the stage `error` when nothing came back.
UNRECOGNISED_PAGE = "response shape not recognised"

#: AN ACCOUNT'S TIMELINE, AND ITS NUMERIC ID FROM A HANDLE (#768, 2026-12-15). Called
#: once each on that day by hand, all 200: `/user?username=<handle>` answers the
#: account with its `rest_id` at `result.data.user_result.result`, and
#: `/user-tweets?user=<rest_id>&count=20` answers 20 posts newest first (21 with the
#: pinned post, which comes first on every page), paged by the same `Bottom` cursor
#: as search. Its posts are the search result's own shape, read by `_post_of`
#: unchanged. A page may also carry a "who to follow" carousel of accounts (10 on
#: the first test page), which is not a post (`_timeline_results`).
USER_PATH = "/user"
TIMELINE_PATH = "/user-tweets"

#: ONE more attempt for a failure that may pass, after this wait (`_get`).
#: In code beside `collect/http.py` DEFAULT_CONNECT_RETRIES, its sibling for
#: connection failures. Each retry is one more metered request: the failed
#: attempts of 21-23 Nov were charged to the quota all the same.
TRANSIENT_RETRIES = 1
TRANSIENT_RETRY_WAIT_SECONDS = 5.0
#: Statuses a wait may cure: the gateway's rate limit and an upstream fault.
#: Never 401/403/404 - a wrong key or a wrong endpoint does not pass.
_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
#: Timeouts retried here. Not `ConnectTimeout`: the transport retries connecting.
_RETRIED_TIMEOUTS = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)

#: `type=` values the recorded sweep used. `Latest` is reverse-chronological and
#: `Top` is the provider's relevance order; the sweep ran both for its four
#: primary keywords and `Top` alone for its 32 derived ones.
SEARCH_TYPES = ("Top", "Latest")

#: Observed, not documented: 2 pages returned 32-40 posts. Requested per page.
COUNT_PER_PAGE = 20
DEFAULT_MAX_PAGES = 1

#: How many of a model's surfaces go into one `"a" OR "b"` query.
#:
#: MEASURED BEFORE IT WAS BUILT, 2026-09-11, because an ignored operator looks
#: exactly like a working one. `docs/measurements/x-boolean-operator-probe.json`:
#: `"fable 5.1" OR "opus 5"` returned 11 of 20 posts matching ONLY the
#: right-hand surface, which nothing but a real disjunction explains - the
#: left-hand-only control shared 1 post with the right-hand-only control. The
#: nested pair alone could NOT have shown this, and that is why two pairs ran.
#:
#: WHY A CAP AT ALL. X's search takes a bounded query string and a long
#: disjunction comes back truncated rather than refused, which would silently
#: drop the surfaces at the end of the list - a narrower query reported as a
#: wider one. Six covers every alias set in `contract/seed_models.yaml` (the
#: longest is five) with room, and anything over the cap is REPORTED rather
#: than trimmed quietly. See `club_surfaces`.
MAX_CLUBBED_SURFACES = 6

#: Characters of query the disjunction may occupy. Not a documented limit -
#: X's own search has historically accepted ~512 - so this is deliberately
#: under it and the overflow is named, never silent.
MAX_QUERY_CHARS = 480


class ClubbedQuery(NamedTuple):
    """One OR query over several surfaces, and what did not fit.

    `dropped` IS THE POINT OF THE TYPE. Returning a bare string would make a
    truncated disjunction indistinguishable from a complete one, and the
    caller writes `query_key` from this - so a harvest_run row would state a
    denominator that was not the one searched (rule 7). The caller reports
    `dropped`; it is never discarded here.
    """

    query: str
    used: tuple[str, ...]
    dropped: tuple[str, ...]


def club_surfaces(
    surfaces,
    *,
    limit: int = MAX_CLUBBED_SURFACES,
    max_chars: int = MAX_QUERY_CHARS,
) -> ClubbedQuery:
    """`['opus 5', 'opus5']` -> `"opus 5" OR "opus5"`, with what was left out.

    EACH SURFACE IS QUOTED, and that is not cosmetic: unquoted, `claude opus`
    is two tokens the index may match apart, and the disjunction would widen
    to every post containing either word. Quoting is what keeps a surface a
    surface. (It is NOT a phrase guarantee - measured the same day, `"opus 5"`
    returned 18 of 20 posts containing that literal and `"claude-opus-5"`
    returned 0 of 20, so the local sieve still does the deciding. Quoting
    narrows retrieval; it does not replace the sieve.)

    A surface carrying a double quote is skipped rather than escaped: X has no
    documented escape inside a quoted phrase, and a half-escaped query is a
    different query. Skipped surfaces come back in `dropped`.
    """
    clean, dropped = [], []
    for raw in surfaces:
        surface = (str(raw) or "").strip()
        if not surface or '"' in surface:
            dropped.append(str(raw))
            continue
        clean.append(surface)

    used: list[str] = []
    for surface in clean:
        if len(used) >= limit:
            dropped.append(surface)
            continue
        candidate = used + [surface]
        if len(" OR ".join(f'"{s}"' for s in candidate)) > max_chars:
            dropped.append(surface)
            continue
        used.append(surface)

    return ClubbedQuery(
        query=" OR ".join(f'"{s}"' for s in used),
        used=tuple(used),
        dropped=tuple(dropped),
    )

#: ⚠ NOT A MEASURED LIMIT FOR THIS PROVIDER. Reddit's RapidAPI route 429s at
#: the 32nd rapid call (measured 2026-08-14, working figure 25/min); this is the
#: same gateway and a different backend, so that figure is a neighbour's
#: measurement rather than this one's. Paced below it until a real run reads the
#: headers `_get` already captures.
MIN_INTERVAL_SECONDS = 2.4

#: The quota headers the RapidAPI gateway returns. Same three the Reddit adapter
#: captures, and captured here for the same reason: a docstring constant of
#: 1,000,000 stood unchecked against a plan believed to be 500,000 for a
#: fortnight. Every value is a dated observation from a response; absent stays
#: None.
_QUOTA_HEADERS = {
    "x-ratelimit-requests-limit": "quota_limit",
    "x-ratelimit-requests-remaining": "quota_remaining",
    "x-ratelimit-requests-reset": "quota_reset_seconds",
}


class XCredentialMissing(RuntimeError):
    """No `RAPIDAPI_KEY`, so no request may be made. THE DELIBERATE STOP."""


class XConfigError(RuntimeError):
    """The adapter cannot be built from the current settings."""


def host_for(provider: str | None = None) -> str:
    """`twitter241` -> `twitter241.p.rapidapi.com`. The only place a host is made.

    RapidAPI routes on the `X-RapidAPI-Host` header, so this is the value that
    decides which service answers - and it is derived from `SCRAPER_PROVIDER`
    rather than written down, so moving provider is an environment change.

    Raises rather than defaulting when the variable is unset. A default host
    would mean an unconfigured process quietly calls one particular vendor,
    which is the kind of definite value rule 6 forbids for a missing one.
    """
    name = provider if provider is not None else settings().scraper_provider
    if not name or not str(name).strip():
        raise XConfigError(
            "SCRAPER_PROVIDER is not set, so no RapidAPI host can be derived and "
            "no X request can be made. Set it in .env (see .env.example); the "
            f"provider this project has used is {DEFAULT_PROVIDER!r}, which "
            f"resolves to {DEFAULT_PROVIDER}.p.rapidapi.com. It is not defaulted "
            "here on purpose - an unconfigured process must not quietly call one "
            "particular vendor."
        )
    cleaned = str(name).strip()
    if "." in cleaned or "/" in cleaned:
        # A full host or URL pasted into the provider slot. Refused rather than
        # tolerated: `RAPIDAPI_HOST` in this project already had one bad paste
        # (a full endpoint URL where a bare host belonged), and a host header
        # carrying a URL matches no route.
        raise XConfigError(
            f"SCRAPER_PROVIDER={cleaned!r} looks like a host or a URL. It is the "
            "RapidAPI PROVIDER NAME - the subdomain - so `twitter241`, not "
            "`twitter241.p.rapidapi.com`."
        )
    return f"{cleaned}.p.rapidapi.com"


def key_for() -> tuple[str | None, str]:
    """X's RapidAPI key, and THE NAME OF THE VARIABLE IT CAME FROM.

    `X_RAPIDAPI_KEY` first, `RAPIDAPI_KEY` second. Returns `(key, source)` where
    `source` is the variable name, or `"unset"` when neither is set.

    WHY IT RETURNS THE SOURCE AND `host_for` DOES NOT
    -------------------------------------------------
    `host_for` can refuse a wrong value: `twitter241.p.rapidapi.com` visibly is
    not Reddit's host, so `reddit.py:host_for` raises on it and names the
    collision. **A key affords no such check.** It is 50 opaque characters, and
    the wrong one comes back as a gateway 403 - which `.env.example` already
    records as "a credential problem that looks like the platform refusing us".

    So this cannot validate, and it does not pretend to. It reports which
    variable supplied the key, so a 403 can say *"X_RAPIDAPI_KEY was used"* and
    the reader can check that one rather than guessing between two. Same move as
    `record_rapidapi_quota`'s `read_on`: when a value cannot be verified, name
    where it came from.

    THE FALLBACK IS DELIBERATE AND IS NOT THE OLD ASSUMPTION. One RapidAPI
    account subscribed to both providers has one key that works for both, and
    that setup must keep working. What was wrong before was not the sharing - it
    was asserting the sharing as a fact. Measured 2026-09-10 on this project's
    own `.env`: the two keys are different subscriptions, each 403 on the
    other's provider. `docs/measurements/quota-headers.jsonl`.
    """
    config = settings()
    if config.x_rapidapi_key:
        return config.x_rapidapi_key, "X_RAPIDAPI_KEY"
    if config.rapidapi_key:
        return config.rapidapi_key, "RAPIDAPI_KEY"
    return None, "unset"


@dataclass(frozen=True)
class XPost:
    """One post from a search page."""

    post_id: str
    text: str
    author_external_id: str | None
    author_handle: str | None
    created_at: str | None
    lang: str | None
    conversation_id: str | None
    replied_to_id: str | None
    metrics: dict[str, Any] | None
    #: True where the author's fields came from `legacy` rather than the current
    #: paths. See the module docstring: reading `legacy` on a search result is
    #: how every author became 0 followers.
    author_from_legacy: bool
    #: The tweet result object, re-serialised deterministically.
    payload: str

    @property
    def external_id(self) -> str:
        return self.post_id

    @property
    def url(self) -> str:
        """A permalink built from the id and the handle.

        ⚠  IT NEEDS THE HANDLE, and the handle is mutable. X redirects
        `/i/status/<id>` correctly regardless of author, so that form is used
        when the response did not supply a username - a URL that rots is worse
        than a URL that is less pretty.
        """
        if self.author_handle:
            return f"https://x.com/{self.author_handle}/status/{self.post_id}"
        return f"https://x.com/i/status/{self.post_id}"

    @property
    def sieve_text(self) -> str:
        return self.text

    @property
    def engagement(self) -> dict[str, Any]:
        """Absent metrics stay absent.

        The recorded sweep measured that views are missing on some posts - "X
        does not always expose them" - so a 0 here would say nobody saw it,
        and E3 ranks on `specificity x log(1 + engagement)`.
        """
        metrics = self.metrics or {}
        return {
            "score": metrics.get("favorite_count"),
            "comments": metrics.get("reply_count"),
            "reposts": metrics.get("retweet_count"),
            "quotes": metrics.get("quote_count"),
            "bookmarks": metrics.get("bookmark_count"),
            "views": metrics.get("view_count"),
        }


@dataclass
class XRun:
    """One query, what it cost, and what it produced."""

    query: str
    search_type: str
    started_at: datetime
    finished_at: datetime | None = None

    pages_fetched: int = 0
    pages_stored: int = 0
    search_calls: int = 0
    http_errors: int = 0

    discovery_refs: list[str] = field(default_factory=list)
    posts: list[XPost] = field(default_factory=list)
    verdicts: list[Any] = field(default_factory=list)
    survivors: list[XPost] = field(default_factory=list)
    stored: list[tuple[XPost, str, str]] = field(default_factory=list)

    #: Posts whose author fields came from `legacy`. A SCHEMA MOVE DETECTOR, and
    #: the reason it exists is in the module docstring: the previous provider
    #: code read a field that had moved and recorded every author as 0
    #: followers, silently, for the whole sweep.
    author_legacy_fallbacks: int = 0
    #: Posts read with no date / no text on any known path. Also schema move
    #: detectors: on 2026-12-04 the provider moved both and every post of that
    #: day's run was stored undated, with nothing to say so (module docstring).
    posts_without_date: int = 0
    posts_without_text: int = 0
    #: Tweet results the walker found and could not read an id from. Counted so
    #: "few posts" cannot be confused with "the envelope changed".
    unparseable_entries: int = 0
    #: SUBSCRIBER-ONLY POSTS on a timeline page (2026-12-17): X sends them wrapped as
    #: `TweetPreviewDisplay`, with a "subscribe" button and only a preview of the text
    #: (one account's four posts of 8-15 Dec 2026: a cut-off sentence, or blank filler
    #: characters). The text is not in the page, and we do not go round a paywall, so
    #: they are counted here and left out of `posts`: read as posts, they were stored
    #: empty and dropped as "no AI term", which says the text was read when it was not.
    subscriber_only: int = 0

    #: The provider reports no grand total. None stays None rather than 0.
    result_count: int | None = None
    next_cursor: str | None = None

    #: RapidAPI gateway quota, read from the response headers. None means the
    #: response did not carry it - never a default.
    quota_limit: int | None = None
    quota_remaining: int | None = None
    quota_reset_seconds: int | None = None
    quota_exhausted: bool = False

    exhausted: bool = False
    truncated_by: str | None = None

    #: The cause of every failed attempt that STOOD, in order: `HTTP 503`,
    #: `ReadTimeout`. READ BY scripts/fetch_model.py (the E2X stage line) and
    #: collect/industry_ai/harvest.py `failure_of`, so the next failure says what
    #: it was - until 2026-11-24 only a count was kept, and 40 failed runs over
    #: three days could not be diagnosed from the record.
    failures: list[str] = field(default_factory=list)
    #: The cause of every failed attempt a later attempt recovered from - kept,
    #: never dropped (rule 12), and apart from `failures` so a reader names only
    #: what stood (#652 review). READ BY the E2X stage line.
    recovered_failures: list[str] = field(default_factory=list)
    #: Attempts made again after a failure that may pass, and how many FAILED
    #: attempts a later attempt recovered from - so `http_errors - recovered` is
    #: the failures that stood. `recovered` is read by the E2X stage line and by
    #: collect/industry_ai/harvest.py `failure_of`; `retries` by neither yet -
    #: declared, its reader is the same stage line once a fetch needs it.
    retries: int = 0
    recovered: int = 0
    #: Failed requests the provider ANSWERED about what was asked
    #: (`collect.http.ANSWERED_STATUSES`): the account or query is wrong or gone,
    #: the provider is up. Never a 404: on X that is a wrong endpoint (`_attempt`).
    #: Read by collect/industry_ai/harvest.py `provider_failed` (#688 review), so a
    #: run of gone accounts does not stop the watch list.
    answered_errors: int = 0
    #: A TIMELINE read only (`XHarvester.user_tweets`, #768): whether paging stopped at
    #: the page cap while the account still had posts inside the window (rule 4: an
    #: account cut off must not read as one that posted less).
    cut_at_cap: bool = False

    @property
    def items_fetched(self) -> int:
        return len(self.posts)

    @property
    def items_kept(self) -> int:
        return len(self.stored)

    def harvest_run_fields(self) -> dict[str, Any]:
        return {
            "id": stable_id("hr", SOURCE_ID, self.query, self.started_at.isoformat()),
            "source_id": SOURCE_ID,
            # THE WHOLE DENOMINATOR IN THE STRING: the query, the sort that
            # produced it, and the page size. `Top` and `Latest` return
            # different populations for one query, so a row that said only the
            # query could not say which it drew from.
            "query_key": (
                f"{self.query} type:{self.search_type} count:{COUNT_PER_PAGE}"
            ),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "items_fetched": self.items_fetched,
            "items_kept": self.items_kept,
            "http_errors": self.http_errors,
            "exhausted": True if self.exhausted else None,
            "truncated_by": self.truncated_by,
            "pipeline_version": settings().pipeline_version,
            # ── homeless, pending #5 ──
            "pages_fetched": self.pages_fetched,
            "pages_stored": self.pages_stored,
            # `harvest_run_truncated_ck` has no 'quota' value, and quota means
            # "stop until the reset" while rate-limit means "retry shortly".
            # Same treatment as the Reddit adapter.
            "quota_exhausted": self.quota_exhausted,
        }


#: The run fields that detect a move of the provider's response shape (2026-12-04).
SHAPE_FIELDS = ("posts_without_date", "posts_without_text", "author_legacy_fallbacks",
                "unparseable_entries")


def shape_counts(run: XRun) -> dict[str, int]:
    """The schema-move detectors of one run, by name. Summed across queries by the
    callers that report them: the Industry AI run (`collect/industry_ai/harvest.py`
    `_X`) and the model fetch's X stage (`scripts/fetch_model.py`), #717 review."""
    return {f: int(getattr(run, f)) for f in SHAPE_FIELDS}


def shape_warnings(run: XRun | dict[str, int]) -> list[str]:
    """One warning line per detector that fired, for a run or for summed counts.

    THESE MUST REACH WHAT A REAL RUN RECORDS, NOT ONLY `counts()` (#717 review,
    point 1): on 2026-12-04 the provider moved where a tweet's date and text sit,
    and a whole day's posts were stored undated with nothing in any run's notes to
    say so. The callers above put these lines in their run log and run record."""
    c = run if isinstance(run, dict) else shape_counts(run)
    out = []
    if c["author_legacy_fallbacks"]:
        out.append(
            f"⚠ {c['author_legacy_fallbacks']} post(s) had author fields only "
            "under `legacy`, which is the path that returned zeros for a "
            "whole sweep — check the response schema"
        )
    if c["posts_without_date"] or c["posts_without_text"]:
        out.append(
            f"⚠ {c['posts_without_date']} post(s) had no date and "
            f"{c['posts_without_text']} no text on any path this adapter reads "
            "— the tweet shape may have moved again (2026-12-04)"
        )
    if c["unparseable_entries"]:
        out.append(
            f"⚠ {c['unparseable_entries']} entr(ies) matched the tweet shape "
            "and carried no readable id — the envelope may have changed"
        )
    return out


class XHarvester:
    """Search posts, store the page, sieve, store each post.

    ⚠  CANNOT BE CONSTRUCTED WITHOUT A RAPIDAPI KEY. That is the stop, and it is
       in `__init__` rather than in `_get` deliberately: a harvester that exists
       and fails per request looks configured, and something will eventually
       call it in a loop and record 40 http errors as a platform outage.

       This is the opposite placement from the TERMS gate, which is in
       `harvester_for_source` so tests can build the object without fabricating
       a reviewed source row. The two differ because a missing credential is a
       fact about the process that no test needs to fake, while a ruling is a
       document whose fixture would read as a real review.
    """

    def __init__(
        self,
        *,
        client: httpx.Client,
        store: RawStore,
        api_key: str | None = None,
        provider: str | None = None,
        limiter: HostLimiter | None = None,
        max_pages: int = DEFAULT_MAX_PAGES,
        count: int = COUNT_PER_PAGE,
        clock=lambda: datetime.now(UTC),
        sleeper=time.sleep,
    ) -> None:
        if api_key is not None:
            key, key_source = api_key, "argument"
        else:
            key, key_source = key_for()
        if not key:
            raise XCredentialMissing(
                "Neither X_RAPIDAPI_KEY nor RAPIDAPI_KEY is set, so no X request "
                "can be made. The X route is a RapidAPI scraper provider "
                f"(SCRAPER_PROVIDER, default {DEFAULT_PROVIDER!r}) and NOT X's "
                "own API, so the credential is a RapidAPI key.\n"
                "SET X_RAPIDAPI_KEY. It used to say the credential was 'the same "
                "one the Reddit path uses, billing the same subscription' - that "
                "was an assumption, and it is false here: measured 2026-09-10, "
                "this project's Reddit key returns 403 on twitter241 and its X "
                "key returns 403 on reddit34. Two accounts, two meters. "
                "RAPIDAPI_KEY is still accepted as a fallback, because one "
                "account subscribed to both providers is a real setup - but it "
                "is a fallback and not the same thing.\n"
                "A KEY IS NOT A CLEARANCE. contract/sources.yaml's ruling "
                "x-via-rapidapi-scraper permits internal development and "
                "testing ONLY, and only while nothing is published externally; "
                "it does NOT clear the reseller-credential, author-display or "
                "deletion conditions it records as unresolved. Read it before "
                "the first sweep, not after."
            )
        self._key = key
        #: WHICH VARIABLE SUPPLIED THE KEY. Carried so a 403 names it - the one
        #: thing that separates "wrong key" from "provider refusing us", which
        #: the gateway's response cannot.
        self._key_source = key_source
        # Raises XConfigError when SCRAPER_PROVIDER is unset, which is a
        # different failure from a missing key and says so.
        self._host = host_for(provider)
        self._base = f"https://{self._host}"
        self._client = client
        self._store = store
        self._limiter = (
            HostLimiter(min_interval=MIN_INTERVAL_SECONDS) if limiter is None else limiter
        )
        self._max_pages = max_pages
        self._count = count
        self._clock = clock
        self._sleep = sleeper

    @property
    def host(self) -> str:
        """The RapidAPI host this harvester will call. Derived, never stored."""
        return self._host

    @property
    def auth_headers(self) -> dict[str, str]:
        """The two headers RapidAPI routes and authenticates on.

        A property rather than client-level defaults, so the key is applied by
        THIS adapter and a client shared with another platform never carries
        it. The Reddit adapter builds its own client for the same reason - and
        note the two use different capitalisation of the same header names,
        which HTTP treats as identical.
        """
        return {"X-RapidAPI-Key": self._key, "X-RapidAPI-Host": self._host}

    def search_params(
        self, query: str, *, search_type: str = "Top", cursor: str | None = None
    ) -> dict[str, Any]:
        """Exactly what a search request sends. Buildable with no network.

        Exposed as its own method so the request shape is testable and
        reviewable before a credential exists - which is the whole point of
        stopping at the credential rather than leaving a stub.
        """
        if search_type not in SEARCH_TYPES:
            raise ValueError(
                f"search_type must be one of {SEARCH_TYPES}, got {search_type!r}. "
                "Spelled out rather than passed through, so a typo is a local "
                "error and not a silently different query."
            )
        params: dict[str, Any] = {
            "query": query,
            "type": search_type,
            "count": self._count,
        }
        if cursor:
            params["cursor"] = cursor
        return params

    def _get(self, path: str, params: dict[str, Any], run: XRun):
        """One request, tried once more after a wait if it failed in a way that
        may pass (`_TRANSIENT_STATUSES`, or no answer in time).

        WHY (2026-11-24): the scheduled fetches run ONE clubbed X query per
        model, so one failed first page empties that model's whole X harvest
        for the day and marks its run an error - which also keeps its "last
        success" old, so it is due again sooner. 19 such runs on 21 Nov, 2 on
        22 Nov, 19 on 23 Nov; a request made by hand on 24 Nov answered 200 in
        3.1 s. Most of those failures carried quota headers, so the gateway
        answered with a non-200 status; which status was never recorded.

        EVERY FAILED ATTEMPT IS RECORDED, so a retry can never make a failure
        invisible (rule 12): in `run.failures` when it stood, and in
        `run.recovered_failures` when a later attempt answered - kept apart so a
        reader names only the causes that stood (#652 review). A credential or
        endpoint failure (401/403/404) is not retried: waiting does not fix a
        wrong key. Nor is a 429 that says the quota is spent: waiting 5 s does
        not refill it, and the retry would be one more metered request.
        """
        pending: list[str] = []
        for attempt in range(TRANSIENT_RETRIES + 1):
            response, cause, transient = self._attempt(path, params, run)
            if response is not None:
                # Every failed attempt before this one was recovered from.
                run.recovered += len(pending)
                run.recovered_failures += pending
                return response
            pending.append(cause)
            if cause == "HTTP 429" and run.quota_exhausted:
                transient = False
            if not transient or attempt == TRANSIENT_RETRIES:
                run.failures += pending
                if cause == "HTTP 429":
                    run.truncated_by = "rate-limit"
                return None
            run.retries += 1
            log.warning("x: %s on %s; trying once more in %.0f s",
                        cause, path, TRANSIENT_RETRY_WAIT_SECONDS)
            self._sleep(TRANSIENT_RETRY_WAIT_SECONDS)
        return None

    def _attempt(self, path: str, params: dict[str, Any], run: XRun):
        """One request: `(response, None, False)` on a 200, else
        `(None, cause, may_pass)`, where `cause` names the status or exception."""
        url = f"{self._base}{path}"
        self._limiter.wait(url)
        try:
            response = self._client.get(url, params=params, headers=self.auth_headers)
        except httpx.HTTPError as error:
            run.http_errors += 1
            log.error("x: request failed on %s: %s", path, error)
            # A read, write or pool timeout may pass. A CONNECT timeout or error
            # is not retried here: the transport already retried it
            # (collect/http.py DEFAULT_CONNECT_RETRIES), so each kind of failure
            # is retried in one place only (#652 review).
            return None, type(error).__name__, isinstance(error, _RETRIED_TIMEOUTS)

        # ALL THREE HEADERS, not the one we happen to act on.
        for header, attribute in _QUOTA_HEADERS.items():
            value = response.headers.get(header)
            if value is None:
                continue
            with suppress(ValueError):
                setattr(run, attribute, int(value))
        if run.quota_remaining is not None and run.quota_remaining <= 0:
            run.quota_exhausted = True

        # `read_on` NAMES THE METER, and that is now the point rather than a
        # courtesy. This comment used to say "same key as Reddit, so the same
        # file"; measured 2026-09-10, it is not the same key - the two arms are
        # separate RapidAPI subscriptions with separate limits (X 100,000,
        # Reddit 1,000,000), each 403 on the other's provider.
        #
        # ⚠ SO THE SHARED FILE IS NOW WRONG, not merely coarse. One record means
        #   this X reading overwrites the last Reddit one and vice versa, and
        #   the panel renders whichever landed last. `read_on` lets a reader
        #   tell which - it does not stop the overwrite. Keying the store by
        #   arm is the fix; `judge/app.py:_rapidapi_quota` carries the same
        #   warning at the read end.
        #
        # Until this existed, an X-only run left the panel showing an older
        # Reddit number as though nothing had been spent.
        record_rapidapi_quota(
            remaining=run.quota_remaining,
            limit=run.quota_limit,
            read_on=SOURCE_ID,
            # `key_for()` RATHER THAN THE SETTING, because this arm has two
            # candidates and falls back X_RAPIDAPI_KEY -> RAPIDAPI_KEY. The
            # fingerprint must be of the key the request was actually made
            # with, or it identifies a subscription this reading is not of.
            api_key=key_for()[0],
            # Same header, same arm-specific meter. X's own reset is a DIFFERENT
            # boundary from Reddit's - separate subscriptions - so the two
            # windows must be dated independently and never inherited.
            reset_seconds=run.quota_reset_seconds,
        )

        if response.status_code == 429:
            # `truncated_by` is set by `_get`, and only once it gives up.
            run.http_errors += 1
            log.warning(
                "x: 429 on %s; quota remaining=%s", path, run.quota_remaining
            )
            return None, "HTTP 429", True
        if response.status_code == 404:
            # NAMED, because this is the failure mode the unverified path has.
            # A 404 is a wrong endpoint, not a query with no matches, and
            # reading it as the second would report the platform as silent.
            run.http_errors += 1
            log.error(
                "x: HTTP 404 on %s at host %s. SEARCH_PATH is unverified in this "
                "repository - no request had ever been made when it was written. "
                "This is a wrong endpoint for provider %r, NOT an empty result "
                "set. Check the provider's RapidAPI docs and correct "
                "SEARCH_PATH.", path, self._host, settings().scraper_provider,
            )
            return None, "HTTP 404", False
        if response.status_code in (401, 403):
            # NAMED FOR THE SAME REASON AS THE 404 ABOVE, and it is the failure
            # this project actually had. A gateway 401/403 is a CREDENTIAL
            # problem wearing a refusal's clothes: it looks like the provider
            # declining us, and it is usually the wrong key reaching the right
            # host. Nothing in the response says which - `x-rapidapi-proxy-
            # response: true` marks it as the gateway's answer and not the
            # provider's, and that is all it marks.
            #
            # So the log names the VARIABLE. Measured 2026-09-10: this project's
            # two RapidAPI keys are different subscriptions, and each returns
            # 403 on the other's provider - the exact shape below.
            run.http_errors += 1
            log.error(
                "x: HTTP %s on %s at host %s, key from %s. A gateway 401/403 is "
                "a CREDENTIAL failure that reads as the provider refusing us. "
                "Check that %s holds a key subscribed to %r - RapidAPI keys are "
                "per-account and a key valid for another provider 403s here. "
                "proxy-response=%s",
                response.status_code, path, self._host, self._key_source,
                self._key_source, settings().scraper_provider,
                response.headers.get("x-rapidapi-proxy-response"),
            )
            return None, f"HTTP {response.status_code}", False
        if response.status_code != 200:
            run.http_errors += 1
            if response.status_code in ANSWERED_STATUSES:
                run.answered_errors += 1
            log.warning("x: HTTP %s on %s", response.status_code, path)
            return (None, f"HTTP {response.status_code}",
                    response.status_code in _TRANSIENT_STATUSES)
        return response, None, False

    def search(
        self, query: str, *, search_type: str = "Top", run: XRun | None = None
    ) -> XRun:
        """Issue the query, storing each page before anything is sieved."""
        run = (
            run
            if run is not None
            else XRun(query=query, search_type=search_type, started_at=self._clock())
        )
        cursor: str | None = None

        for page in range(1, self._max_pages + 1):
            response = self._get(
                SEARCH_PATH,
                self.search_params(query, search_type=search_type, cursor=cursor),
                run,
            )
            run.search_calls += 1
            run.pages_fetched = page
            if response is None:
                break

            # Stored BEFORE the sieve, so a rejected post's text survives and a
            # re-sieve is possible over what this run actually saw.
            stored = self._store.put(response.content, namespace=RAW)
            run.discovery_refs.append(stored.ref)
            run.pages_stored += 1

            try:
                payload = response.json()
            except ValueError:
                run.http_errors += 1
                log.error("x: search response for %r is not JSON", query)
                break

            flat = _flat_items(payload)
            refusal = _not_ok(payload, flat)
            if refusal is not None:
                # THE PROVIDER SAID IT DID NOT ANSWER (#772 review, point 1): a flat
                # page whose `ok` is not true is a failure with its own words, never
                # "answered with nothing", whatever its `items` hold.
                run.http_errors += 1
                run.failures.append(refusal)
                log.error("x: %s for %r", refusal, query)
                break
            if flat is not None:
                read = [(item, _post_of_item(item, run)) for item in flat]
                cursor = _flat_cursor(payload)
            else:
                results = _tweet_results(payload)
                read = [(result, _post_of(result, run)) for result in results]
                cursor = _next_cursor(payload)

            found = 0
            for _, post in read:
                if post is None:
                    run.unparseable_entries += 1
                    continue
                run.posts.append(post)
                found += 1

            # A PAGE THIS ADAPTER CANNOT READ IS A FAILURE, NEVER "NO POSTS" (rule
            # 12). Two cases: a flat page whose items all failed to read, and a
            # page with no flat items, no tweet result and no cursor - which is
            # how the 16 Dec page looked to the walker, night after night.
            if (read and not found) or (flat is None and not read and not cursor):
                run.http_errors += 1
                run.failures.append(UNRECOGNISED_PAGE)
                log.error("x: %s for %r (top-level keys: %s)", UNRECOGNISED_PAGE, query,
                          sorted(payload)[:10] if isinstance(payload, dict)
                          else type(payload).__name__)
                break
            run.result_count = (run.result_count or 0) + found

            run.next_cursor = cursor
            if not found or not cursor:
                run.exhausted = True
                break
        else:
            if run.next_cursor:
                run.truncated_by = run.truncated_by or "query-budget"

        run.finished_at = self._clock()
        return run

    def lookup_user(self, handle: str, run: XRun) -> tuple[str, str | None] | None:
        """`(user id, screen name)` for a handle, or None (#768). One request,
        recorded on `run` as a search call is (`search_calls`), so its failure is read
        by `failure_of` like any other. None with no failure recorded means the
        provider answered with no account: the handle is wrong or gone, an ANSWER
        (`answered_errors`), so a few gone accounts do not stop the watch list."""
        response = self._get(USER_PATH, {"username": handle}, run)
        run.search_calls += 1
        if response is None:
            return None
        try:
            payload = response.json()
        except ValueError:
            run.http_errors += 1
            run.failures.append("user lookup not JSON")
            return None
        data = ((payload.get("result") or {}).get("data")
                if isinstance(payload, dict) else None)
        if not isinstance(data, dict):
            # Not "no such account": an answer we cannot read (#768 review, point 1), so
            # a moved shape never marks every listed account as gone.
            run.http_errors += 1
            run.failures.append("page shape not recognised")
            return None
        user = ((data.get("user_result") or {}).get("result") or {})
        user_id = user.get("rest_id")
        if not user_id:
            run.http_errors += 1
            run.answered_errors += 1
            run.failures.append("no such account")
            return None
        name = (user.get("core") or {}).get("screen_name") or (
            user.get("legacy") or {}).get("screen_name")
        return str(user_id), name

    def user_tweets(self, user_id: str, *, since: datetime, run: XRun) -> XRun:
        """One account's timeline, newest first, paged back to `since` (#768).

        Stops when a page's oldest post (the pinned post aside) is older than `since`,
        when there is no next page, or at `max_pages` - and in that last case, with the
        account still posting inside the window, `run.cut_at_cap` says so. Every page
        is stored before anything is read, as search's are. Nothing is dropped here but
        subscriber-only posts, whose text X does not send (`run.subscriber_only`): the
        pinned post, posts older than `since`, retweets and replies all go into
        `run.posts`, and the caller decides (collect/industry_ai/harvest.py)."""
        cursor: str | None = None
        for page in range(1, self._max_pages + 1):
            params: dict[str, Any] = {"user": user_id, "count": self._count}
            if cursor:
                params["cursor"] = cursor
            response = self._get(TIMELINE_PATH, params, run)
            run.search_calls += 1
            run.pages_fetched = page
            if response is None:
                break
            stored = self._store.put(response.content, namespace=RAW)
            run.discovery_refs.append(stored.ref)
            run.pages_stored += 1
            try:
                payload = response.json()
            except ValueError:
                run.http_errors += 1
                run.failures.append("timeline page not JSON")
                break
            if not _is_timeline_page(payload):
                # A PAGE IN A SHAPE WE DO NOT KNOW IS A FAILURE, NEVER "NO POSTS" (#768
                # review, point 1): the provider moved search to a flat `items` shape
                # overnight 15-16 Dec, and the model fetch then read 14 of 14 X searches
                # as ok with 0 posts. An account with no posts still answers a timeline.
                run.http_errors += 1
                run.failures.append("page shape not recognised")
                break
            # The pinned post comes first on every page and may be old: it is skipped
            # when deciding how far back a page reached, never dropped here.
            pinned = _pinned_ids(payload)
            previews = _preview_ids(payload)
            found, oldest, preview_only = 0, None, 0
            for result in _timeline_results(payload):
                if str(result.get("rest_id") or "") in previews:
                    run.subscriber_only += 1
                    preview_only += 1
                    # Its own date still says how far back the page reached (review
                    # of #801): else an account posting only these pages to the cap.
                    when = _preview_time(result)
                    if when is not None and str(result.get("rest_id")) not in pinned:
                        oldest = when if oldest is None else min(oldest, when)
                    continue
                post = _post_of(result, run)
                if post is None:
                    run.unparseable_entries += 1
                    continue
                run.posts.append(post)
                found += 1
                when = post_time(post)
                if post.post_id not in pinned and when is not None:
                    oldest = when if oldest is None else min(oldest, when)
            run.result_count = (run.result_count or 0) + found
            cursor = _next_cursor(payload)
            run.next_cursor = cursor
            # A page of only subscriber-only posts still reached posts: read on.
            if not (found or preview_only) or not cursor or (oldest is not None and oldest < since):
                run.exhausted = True
                break
        else:
            if run.next_cursor:
                run.truncated_by = run.truncated_by or "query-budget"
                run.cut_at_cap = True
        run.finished_at = self._clock()
        return run

    def sieve_run(self, run: XRun, terms) -> XRun:
        """Apply the terms locally. NOT optional on this platform.

        The recorded sweep measured it: 993 posts returned, **573 survived a
        literal keyword match**. Retrieval here returns related posts as well
        as matches, so `candidates` is a retrieval count and the sieve is what
        counts mentions (rule 7).
        """
        from collect.adapters.queries.sieve import sieve

        for post in run.posts:
            verdict = sieve(terms, post.sieve_text)
            run.verdicts.append(verdict)
            if verdict.passed:
                run.survivors.append(post)
        return run

    def store_posts(self, run: XRun, posts) -> XRun:
        """Write each post's own payload. No request - the bytes are in hand."""
        for post in posts:
            put = self._store.put(post.payload, namespace=RAW)
            run.stored.append((post, put.ref, put.content_hash))
        return run

    def harvest(
        self,
        query: str,
        terms=None,
        *,
        search_type: str = "Top",
        run: XRun | None = None,
        max_store: int | None = None,
    ) -> XRun:
        run = self.search(query, search_type=search_type, run=run)
        if terms is not None:
            self.sieve_run(run, terms)
            survivors = run.survivors
        else:
            # NO SIEVE IS NOT AN EMPTY SIEVE. A caller with no rendered terms
            # keeps every candidate, and `verdicts` stays empty so
            # `sieve_pass_rate` is absent rather than 1.0 (rule 6).
            survivors = list(run.posts)
        if max_store is not None and len(survivors) > max_store:
            run.truncated_by = run.truncated_by or "query-budget"
            survivors = survivors[:max_store]
        self.store_posts(run, survivors)
        run.finished_at = self._clock()
        return run

    def drafts(self, run: XRun) -> list[DocumentDraft]:
        drafts = []
        for post, ref, chash in run.stored:
            drafts.append(
                DocumentDraft(
                    source=DOCUMENT_SOURCE,
                    external_id=post.external_id,
                    url=post.url,
                    text_ref=ref,
                    content_hash=chash,
                    created_at=post.created_at,
                    author_external_id=post.author_external_id,
                    author_handle=post.author_handle,
                    # X declares a language per post. Recorded, not detected -
                    # and carried rather than written, because
                    # `column_states.yaml` declares `document.lang` reserved.
                    lang=post.lang,
                    thread_root_external_id=post.conversation_id,
                    parent_external_id=post.replied_to_id,
                    engagement=post.engagement,
                )
            )
        return drafts

    def write_documents(
        self,
        conn,
        run: XRun,
        *,
        retrieval_provenance: str,
        harvest_run_id: str | None = None,
        batch: int = 500,
    ) -> WriteReport:
        from collect.adapters.documents import write_documents as write

        return write(
            conn,
            self.drafts(run),
            retrieval_provenance=retrieval_provenance,
            harvest_run_id=harvest_run_id,
            batch=batch,
        )

    def counts(self, run: XRun) -> SweepCounts:
        notes = [
            f"route: RapidAPI provider {settings().scraper_provider!r} at "
            f"{self._host} — NOT X's own API",
            "candidates are RETRIEVAL hits; the recorded sweep measured 993 "
            "returned against 573 surviving a literal match, so this is not a "
            "mention count",
        ]
        notes += shape_warnings(run)
        if run.quota_limit is not None or run.quota_remaining is not None:
            notes.append(
                f"RapidAPI quota (SHARED WITH REDDIT): remaining="
                f"{run.quota_remaining} of limit={run.quota_limit}, reset in "
                f"{run.quota_reset_seconds}s — observed, not assumed"
            )
        return SweepCounts(
            platform=SOURCE_ID,
            requests_issued=run.search_calls,
            candidates=run.items_fetched,
            stored=run.items_kept,
            http_errors=run.http_errors,
            notes=notes,
        )


# ── parsing ──────────────────────────────────────────────────────────────
#
# THE ENVELOPE IS WALKED RATHER THAN INDEXED, and that is a decision with a
# cost. X's GraphQL search response nests tweets under
# instructions -> entries -> content -> itemContent -> tweet_results -> result,
# and a RapidAPI provider may wrap or flatten that. Indexing a fixed path
# against a shape nobody here has seen would produce zero posts on any
# variation, and zero posts reads as a platform with nothing to say.
#
# So: find every object that LOOKS like a tweet result - `rest_id` plus a
# `legacy` or `core` - wherever it sits. The cost is that a genuine change in
# what a tweet object looks like returns nothing rather than raising, which is
# why `unparseable_entries` is counted and reported.


def _tweet_results(payload: Any) -> list[dict[str, Any]]:
    """Every tweet-result object in the response, wherever the provider put it."""
    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("rest_id") and ("legacy" in node or "core" in node):
                if id(node) not in seen:
                    seen.add(id(node))
                    found.append(node)
                # Do not descend: a quoted or retweeted post hangs off this one
                # and is a different document that this query did not retrieve.
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return found


def _timeline_results(payload: Any) -> list[dict[str, Any]]:
    """`_tweet_results` without the accounts a timeline page carries beside its posts
    (a "who to follow" carousel: `__typename` `User`, which `_tweet_results` takes for
    a post because it has a `rest_id` and a `core`). Search pages carry none, so
    search keeps its own reader unchanged."""
    return [r for r in _tweet_results(payload) if r.get("__typename") != "User"]


def _is_timeline_page(payload: Any) -> bool:
    """Whether a 200 answer is a timeline page we know how to read: `result.timeline`
    with its `instructions` list (an account with no posts answers one too), or at
    least one post `_timeline_results` can find. Anything else - the flat `items`
    shape search moved to on 15-16 Dec, an error body - is not (#768 review, point 1)."""
    if not isinstance(payload, dict):
        return False
    timeline = (payload.get("result") or {}).get("timeline") if isinstance(
        payload.get("result"), dict) else None
    if isinstance(timeline, dict) and isinstance(timeline.get("instructions"), list):
        return True
    return bool(_timeline_results(payload))


def _preview_time(result: dict[str, Any]) -> datetime | None:
    """A subscriber-only post's date, from its preview's `created_at` (X's legacy
    form, "Tue Dec 15 02:32:36 +0000 2026"). None where it is missing or unreadable:
    never a guessed date (rule 6)."""
    try:
        return datetime.strptime(str(result.get("created_at")), "%a %b %d %H:%M:%S %z %Y")
    except ValueError:
        return None


def _preview_ids(payload: Any) -> set[str]:
    """The ids of the posts a timeline page shows only as a subscriber preview: the
    tweet under a `TweetPreviewDisplay` wrapper (`subscriber_only` on XRun)."""
    out: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("__typename") == "TweetPreviewDisplay":
                out.update(str(r["rest_id"]) for r in _tweet_results(node) if r.get("rest_id"))
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return out


def _pinned_ids(payload: Any) -> set[str]:
    """The pinned post's id on a timeline page: the tweet under the
    `TimelinePinEntry` instruction. Empty where the account pinned nothing."""
    out: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if "TimelinePinEntry" in (node.get("__typename"), node.get("type")):
                out.update(str(r["rest_id"]) for r in _tweet_results(node) if r.get("rest_id"))
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return out


def replied_user_id(post: XPost) -> str | None:
    """The id of the account a reply answers, from the post's payload: the 2026-12-04
    shape's `reply_to_user_results`, else `legacy.in_reply_to_user_id_str`. None for
    a post that answers no one, or where neither path says (rule 6)."""
    result = json.loads(post.payload) if post.payload else {}
    user = ((result.get("reply_to_user_results") or {}).get("result") or {})
    uid = user.get("rest_id") or (result.get("legacy") or {}).get("in_reply_to_user_id_str")
    return str(uid) if uid else None


def is_repost(post: XPost) -> bool:
    """A retweet: the post carries the post it reposts (`retweeted_status_result`, in
    either shape), or its text is X's own `RT @` form. None were on the two test pages
    of 2026-12-15, so this is the search suffix's `-is:retweet` kept, not a measured
    case."""
    result = json.loads(post.payload) if post.payload else {}
    legacy = result.get("legacy") or {}
    return bool(result.get("retweeted_status_result") or legacy.get("retweeted_status_result")
                or post.text.startswith("RT @"))


def post_time(post: XPost) -> datetime | None:
    """A post's time from X's legacy timestamp (`_legacy_date`'s form), else None."""
    if not post.created_at:
        return None
    try:
        return datetime.strptime(post.created_at, "%a %b %d %H:%M:%S %z %Y")
    except ValueError:
        return None


def _next_cursor(payload: Any) -> str | None:
    """The `Bottom` cursor, wherever it sits. None where there is no next page."""
    cursors: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            kind = node.get("cursorType") or node.get("cursor_type")
            value = node.get("value")
            if kind and str(kind).casefold() == "bottom" and isinstance(value, str):
                cursors.append(value)
            for item in node.values():
                walk(item)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return cursors[0] if cursors else None


def _author_of(result: dict[str, Any], run: XRun) -> tuple[str | None, str | None]:
    """`(author_external_id, handle)`, preferring the CURRENT paths.

    ⚠  `legacy` IS THE TRAP AND IT IS MEASURED. The recorded sweep found that
       `legacy` comes back empty on search results, and that the previous
       provider code read `user_legacy.followers_count` and therefore recorded
       every author as 0 followers for a whole sweep. A fallback that is not
       counted is the same defect with a different field.

    So the current paths are read first, `legacy` second, and every fallback
    increments `run.author_legacy_fallbacks`.
    """
    user = (
        (result.get("core") or {}).get("user_results", {}).get("result")
        or result.get("user_results", {}).get("result")
        or {}
    )
    if not isinstance(user, dict):
        return None, None

    # `rest_id` is the stable numeric account id and survives a rename, which is
    # the same reason Reddit keys on `t2_` and GitHub on `user.id`. Never the
    # screen name: a rename would split one person and a reused name merges two.
    external_id = user.get("rest_id") or user.get("id_str")

    handle = user.get("screen_name") or (user.get("core") or {}).get("screen_name")
    if not handle:
        legacy = user.get("legacy") or {}
        handle = legacy.get("screen_name")
        if handle:
            run.author_legacy_fallbacks += 1

    return (str(external_id) if external_id else None), handle


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_COUNT_FIELDS = ("favorite_count", "reply_count", "retweet_count", "quote_count", "bookmark_count")


def _legacy_date(ms: Any) -> str | None:
    """`details.created_at_ms` -> X's legacy timestamp (`Sat May 16 07:41:54 +0000
    2026`), the one form every reader downstream already parses
    (`documents._as_timestamp`, the Industry AI rules). English names from a table,
    never `strftime`'s locale. None for anything that is not a whole number."""
    if isinstance(ms, bool) or not isinstance(ms, int | str):
        return None
    if isinstance(ms, str):
        if not ms.isdigit():
            return None
        ms = int(ms)
    dt = datetime.fromtimestamp(ms / 1000, tz=UTC)
    return (f"{_DAYS[dt.weekday()]} {_MONTHS[dt.month - 1]} {dt.day:02d} "
            f"{dt:%H:%M:%S} +0000 {dt.year}")


def _post_of(result: dict[str, Any], run: XRun) -> XPost | None:
    """One tweet result -> an `XPost`, or None where there is no readable id.

    Each field is read from the 2026-12-04 shape first (`details`, `counts`,
    `reply_to_results`) and from `legacy` second (module docstring)."""
    post_id = result.get("rest_id")
    legacy = result.get("legacy") or {}
    details = result.get("details") or {}
    counts = result.get("counts") or {}
    if not post_id:
        post_id = legacy.get("id_str")
    if not post_id:
        return None

    before = run.author_legacy_fallbacks
    author_id, handle = _author_of(result, run)
    from_legacy = run.author_legacy_fallbacks > before

    # A LONG POST'S TEXT IS NOT IN `full_text`. X truncates it there and puts
    # the whole thing under `note_tweet`; taking `full_text` would store a
    # truncated document that reads as complete, and a quote from its tail
    # would fail verification against text nobody has.
    note = (
        ((result.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result")
        or {}
    )
    text = (note.get("text") or details.get("full_text") or legacy.get("full_text")
            or legacy.get("text") or "")
    created_at = _legacy_date(details.get("created_at_ms")) or legacy.get("created_at")
    if not text.strip():
        run.posts_without_text += 1
    if not created_at:
        run.posts_without_date += 1

    views = (result.get("views") or {}).get("count")
    # Each count from `counts` where it is there, else `legacy`; absent in both
    # stays None, never 0 (rule 6).
    metrics: dict[str, Any] = {
        k: counts[k] if counts.get(k) is not None else legacy.get(k) for k in _COUNT_FIELDS}
    # Absent on some posts by design; stays None. Stringified by the API,
    # so it is coerced here and left None where it will not coerce.
    metrics["view_count"] = int(views) if isinstance(views, str) and views.isdigit() else views

    replied_to = ((result.get("reply_to_results") or {}).get("rest_id")
                  or legacy.get("in_reply_to_status_id_str"))
    return XPost(
        post_id=str(post_id),
        text=text,
        author_external_id=author_id,
        author_handle=handle,
        created_at=created_at,
        lang=legacy.get("lang") or details.get("lang"),
        # Not in the 2026-12-04 shape on any of the 135 results read: None, never
        # guessed from the post's own id (rule 6).
        conversation_id=(
            str(legacy["conversation_id_str"])
            if legacy.get("conversation_id_str")
            else None
        ),
        replied_to_id=str(replied_to) if replied_to else None,
        metrics=metrics,
        author_from_legacy=from_legacy,
        payload=json.dumps(result, sort_keys=True, ensure_ascii=False),
    )


# ── the flat page (on or before 2026-12-16; module docstring) ──────────────


def _flat_items(payload: Any) -> list[Any] | None:
    """The flat page's `items`, or None where the page is not that shape. An EMPTY
    list is a page that answered with nothing, which is not the same as None."""
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return payload["items"]
    return None


#: How a page that says it did not answer is recorded in `XRun.failures`.
NOT_OK_PAGE = "provider answered without ok: true"
#: The fields a not-ok page may explain itself in, read in this order; at most
#: this many characters of it go into the failure.
_NOT_OK_FIELDS = ("message", "error", "detail")
_NOT_OK_CHARS = 160


def _not_ok(payload: Any, flat: list[Any] | None) -> str | None:
    """The failure to record when the page says it did not answer, else None.

    A flat page (`items` a list) must carry `ok: true`; any page that carries an
    `ok` at all must carry it as true. Anything else - false, missing on a flat
    page, a string - is the provider not answering, with its own message where
    it gave one (#772 review, point 1)."""
    if not isinstance(payload, dict):
        return None
    if flat is None and "ok" not in payload:
        return None
    ok = payload.get("ok")
    if ok is True:
        return None
    said = next(
        (str(payload[k]) for k in _NOT_OK_FIELDS if isinstance(payload.get(k), (str, dict))),
        None,
    )
    tail = f": {said[:_NOT_OK_CHARS]}" if said else ""
    return f"{NOT_OK_PAGE} (ok={ok!r}){tail}"


def _flat_cursor(payload: dict[str, Any]) -> str | None:
    """The flat page's `next_cursor`. Page 2 of a 16 Dec query, asked with it,
    held 20 items and none of page 1's."""
    cursor = payload.get("next_cursor")
    return cursor if isinstance(cursor, str) and cursor else None


#: The flat page's `stats` names -> the `metrics` names every reader already uses
#: (`XPost.engagement`).
_FLAT_STATS = {"likes": "favorite_count", "replies": "reply_count",
               "reposts": "retweet_count", "quotes": "quote_count",
               "bookmarks": "bookmark_count", "views": "view_count"}


def _flat_date(item: dict[str, Any]) -> str | None:
    """`timestamp` (epoch seconds), else the ISO `created_at`, as X's legacy
    timestamp - the one form every reader downstream parses (`_legacy_date`).
    None for anything else, never a guess (rule 6)."""
    seconds = item.get("timestamp")
    if isinstance(seconds, int) and not isinstance(seconds, bool):
        return _legacy_date(seconds * 1000)
    iso = item.get("created_at")
    if isinstance(iso, str):
        with suppress(ValueError):
            moment = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            if moment.tzinfo is not None:
                return _legacy_date(int(moment.timestamp() * 1000))
    return None


def _post_of_item(item: Any, run: XRun) -> XPost | None:
    """One flat item -> an `XPost`, or None where there is no readable id.

    The author is the stable numeric `author.id` (never the handle, as in
    `_author_of`), an absent count stays None (rule 6), and the payload kept is
    the item itself: `collect/assemble/prose.py` reads its top-level `text`."""
    if not isinstance(item, dict):
        return None
    post_id = item.get("id")
    if isinstance(post_id, bool) or not isinstance(post_id, str | int) \
            or not str(post_id).isdigit():
        return None
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    stats = item.get("stats") if isinstance(item.get("stats"), dict) else {}
    reply = item.get("reply_to") if isinstance(item.get("reply_to"), dict) else {}

    text = item.get("text") if isinstance(item.get("text"), str) else ""
    created_at = _flat_date(item)
    if not text.strip():
        run.posts_without_text += 1
    if not created_at:
        run.posts_without_date += 1

    metrics: dict[str, Any] = {}
    for key, name in _FLAT_STATS.items():
        value = stats.get(key)
        metrics[name] = int(value) if isinstance(value, str) and value.isdigit() else value

    author_id = author.get("id")
    conversation = item.get("conversation_id")
    replied_to = reply.get("post_id")
    return XPost(
        post_id=str(post_id),
        text=text,
        author_external_id=str(author_id) if author_id else None,
        author_handle=author.get("username") or None,
        created_at=created_at,
        lang=item.get("lang") or None,
        conversation_id=str(conversation) if conversation else None,
        replied_to_id=str(replied_to) if replied_to else None,
        metrics=metrics,
        author_from_legacy=False,
        payload=json.dumps(item, sort_keys=True, ensure_ascii=False),
    )


def x_document_id(external_id: str) -> str:
    """`document.id` for an X post. The shared convention."""
    from collect.adapters.documents import document_id

    return document_id(DOCUMENT_SOURCE, external_id)


# ── the gated entry point ────────────────────────────────────────────────


def observe_x_use() -> dict[str, object]:
    """This run's live observations for the terms gate.

    THREE FACTS, and each one is a precondition a ruling should be able to pin:

        access_path        `rapidapi-reseller`, always. This route is NOT X's
                           own API and the ruling must not read as though it
                           were - Reddit's ruling records a reseller route as
                           an UNRESOLVED condition, and X's will too.
        scraper_provider   which provider, read from the environment. A ruling
                           reviewed for one provider stops applying when
                           somebody swaps it, rather than when somebody
                           remembers to revisit it - and a swap also changes the
                           response envelope the parser reads.
        credential_present whether a key exists at all.

    ⚠  FOUR FACTS SINCE 2026-09-08, AND `use_basis` IS THE FOURTH. This
       docstring used to say the basis was deliberately absent because "the
       basis belongs on the ruling, and this observes the ROUTE" - and then
       said what to do if a ruling ever rested on internal-development-only:
       share `observe_reddit_use`'s precondition rather than reimplement it
       here. `x-via-rapidapi-scraper` was ratified on that basis, so the
       sentence's own condition fired, and the shared observation now lives in
       `collect/adapters/basis.py` and is used by all three paths.

    ⚠  THE BASIS OBSERVATION IS A PROXY FOR `ENVIRONMENT` AND OBSERVES NOTHING
       ABOUT PUBLICATION, which is the condition the ruling actually turns on.
       `contract/sources.yaml`'s ENFORCEMENT block states that gap rather than
       letting this precondition imply a guard that does not exist.
    """
    config = settings()
    return {
        "access_path": "rapidapi-reseller",
        "scraper_provider": config.scraper_provider,
        # WHICH VARIABLE, not just whether one exists. `bool(rapidapi_key)` read
        # True while X's arm was 403ing on a Reddit key, because a key WAS
        # present - just not one subscribed to this provider. Presence was never
        # the question; provenance is.
        "credential_present": bool(key_for()[0]),
        "credential_source": key_for()[1],
        **observe_use_basis(),
    }


def harvester_for_source(source, *, rulings=None, **kwargs) -> XHarvester:
    """Build a harvester for a `source` row: ToS gate, then the credential.

    ⚠  BOTH REFUSALS ARE LIVE AND THE ORDER IS DELIBERATE. The terms gate runs
       FIRST, so the answer to "why can't I harvest X" is "nobody has read the
       terms" rather than "you need a key" - a key obtained to satisfy an error
       message is a key obtained before the question that matters was asked.
    """
    from collect.registry.assertions import assert_terms_reviewed, source_field

    source_id = source_field(source, "id", "?")
    assert_terms_reviewed(
        [source],
        rulings=rulings,
        observations={source_id: observe_x_use()},
    )
    return XHarvester(**kwargs)
