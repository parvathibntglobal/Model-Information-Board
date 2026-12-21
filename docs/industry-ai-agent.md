# Industry AI agent: AI data from industries and functions

*Design and handover for the lane built in #644 (2026-11-20). Plan by Parvathi; the
code points here as "docs/industry-ai-agent.md §N". The domains, keywords and queries
are the team's, loaded in #645 (anooj). Keep this file in step with the code: a change
to how a stage works is a change here too. The contract file itself is the source for
which domains, terms and queries exist; this document describes how they are used.*

> **Names (2026-12-16).** The pipeline is **AI Watch** wherever a person reads it:
> the workflow (named "AI Watch", was "Industry AI harvest"), Admin, the Scheduler
> and run summaries. The code keeps its old names on purpose, so files, tables and
> settings stay put: `scripts/run_industry_ai.py`, `contract/industry_ai.yaml`,
> `collect/industry_ai/` and `judge/industry_ai/`, the `iai_*` tables,
> `INDUSTRY_AI_ENABLED`, the workflow file `industry-ai-harvest.yml`, the schedule
> key `industry-ai` and the `/admin/industry-ai` routes. "Industry AI" in any of
> those means AI Watch. The "AI in industries" blogs are a different thing and keep
> their name.

## 1. Goal

The **Industry AI agent** is a **separate part of the modelboard** that collects as
much data as possible about **AI in industries and functions**.

**The domains** (as loaded by #645, 2026-11-20; `contract/industry_ai.yaml` is the
source):
- **20 umbrellas:** 11 industries (`kind: industry`) and 9 functions (`kind:
  function`, roles that cut across industries), with about 536 two-word workflow
  keywords as their terms.
- **Five are `active` for the first test run:** Marketing, Content & SEO; Design &
  Creative; Security & IT; Retail & E-commerce; Personal & Everyday Life. They were
  chosen as the umbrellas with the highest share of keywords showing strong AI
  evidence on Reddit and Hacker News (#645).
  - **Recounted in #646:** a keyword that carries "AI" itself passes that evidence
    test by construction, so those keywords are left out of the count.
  - That took Leaders & Founders from 14/23 to 10/19 strong, so Personal & Everyday
    Life (15/25) replaced it.
- **The build's starter five** (Finance, Healthcare, Hospitality, Engineering,
  Governance) stay in the file, complete, with `active: false`. Each is one line to
  switch back on.
- **Groups:** Engineering (*Software & AI*, *Physical*), Film (four groups) and
  Governance (*Public Sector & Nonprofit*, *AI Policy & Governance*).

It harvests from Reddit, X, GitHub, Hacker News, dev.to, Bluesky and blog/RSS feeds,
driven by **keywords per domain per platform** in `contract/industry_ai.yaml`. The
observer (below) also reads **Instagram**, by watched account only (since 2026-11-25).

**How the contract expresses this** (#644 review):
- **`kind`:** each domain is an `industry` or a `function` (a role that cuts across
  industries, like marketing or support).
- **`active`:** only `active: true` domains are harvested, so the file can hold every
  umbrella while a few run.
- **`groups`:** a domain may hold groups, each with its own terms, exclusions and
  queries. Engineering has two: *Software & AI* and *Physical*.

> **Removed 2026-12-15** (anooj on #760): the AI in industries pages below, which
> showed the old keyword search's posts, are gone with that search. Its posts stay in
> `iai_item` as a hidden archive; AI Watch (`/ai-watch`) is the only post page, and the
> stories' overview and writing notes moved to Admin -> AI in industries blogs. The
> sections are kept as a record.

A signed-in **AI in industries** page (`/ai-in-industries`) showed how much data had
been collected for each domain, by content type. It shows **counts only, never post
text.** Each card opens that domain's own page (§4), which lists the posts as excerpts.
Since 2026-11-25 it counts the **keyword agent's** posts only; the observer's are on
the signed-in **AI Watch** page (`/ai-watch`, §4).

**Code only:** no language model, no LLM-named subcategories, no polarity. An LLM is
an optional later step (§9), added only if the sample check (§7) shows the code
labels are too inaccurate.

### What is kept, and how it is labelled

Every kept item gets a **content type**, assigned by code (`type_patterns`; the first
type in `type_order` that matches wins):

| Type | Examples |
|---|---|
| `use_case` | AI deployed, piloted or tried first-hand for a real task |
| `how_to` | tips, prompt lists, guides, tutorials, and courses that teach something; a question ASKING how to do something is discussion (iai-13) |
| `tool_or_product` | an AI tool, product or open-source project for the domain; GitHub items by default; a release in its maker's words ("is out", "now live", "download the model") |
| `news` | announcements, launches, plans, acquisitions, funding rounds, roll-outs, weekly roundups |
| `discussion` | questions, opinions, predictions; also an item that matches no type |
| `research` | papers, studies, reports |

A `use_case` also gets a **stage guess**: `deployed`, `pilot` or `first_hand`.

The patterns were re-cut against 300 hand-labelled posts on 2026-12-01 (iai-13). On
the half nobody read while writing them, the code's type matched the person's on 89 of
169 (53%, from 50%), counting a person's "not about using AI" as `discussion` and
"tool review" as `tool_or_product`; 63 of 169 (from 61) with those kept apart:
`docs/measurements/iai-type-labels-2026-12-01.md`.

### What is dropped (and counted by reason)

Anything that is not data about AI in these industries:
- spam and scams;
- sponsored, affiliate or discount content;
- course or webinar **sign-up ads** (a post that teaches something is kept as
  `how_to`);
- hiring posts;
- bots;
- non-English posts;
- off-topic matches from ambiguous words;
- duplicates, which count as reach on the item they copy.

### The observer: the keyword agent's twin (watch lists; anooj, 2026-11-20)

The queries under `domains:` find posts **by keyword**. The observer finds them **by
who or where**: the newest posts of chosen communities, accounts and lists, with no
keyword. It catches what our keywords would never have guessed: new tools and
workflows, launches, and opinions from the people who shape the field.

**One lane, one pipeline, one page.** It runs the same stages (§3) into the same
tables. A post found by both a keyword query and a watch source is **one row with
both query keys**.

**Instagram, watched accounts only (anooj, 2026-11-25).** `watch.instagram` holds
`[handle, "id"]` pairs; a run asks each account's newest 12 posts by its numeric id
(one request; `collect/adapters/instagram.py`, RapidAPI provider `instagram-looter2`,
ruling `instagram-via-rapidapi-scraper`). No keyword search, and nothing reaches a
public page (contract/publication.yaml). A post with no caption is left out rather
than labelled; a page where no post has one is the query's failure (the provider
returned captionless posts on 9-17 Nov 2026). Needs `INSTAGRAM_PROVIDER` set
(repo variable for the workflow); unset, Instagram is skipped with that reason.

**Where it differs:**
- **The sieve:** a watched post needs an AI term; an industry term is optional.
- **The label (option A), for a post found ONLY by watch lists:**
  - one that names industry terms is filed under **every domain whose terms it
    names**, flagged `domain_from_terms:<domain>`;
  - one that names none is kept as **General AI** (flag `general_ai`).
  - General AI is counted apart from "domain unconfirmed", which means a keyword
    query's own domain was not confirmed. They are two different absences (rule 4).
  - **A post a keyword query also found keeps the keyword agent's label and window**
    (#650 review), so a post is never labelled differently just because a watch list
    also saw it.
- **The watch window** (#650 review, point 1; changed in iai-17):
  - a post found only by watch lists is kept when it was under
    `watch.max_age_days` old **when first seen** (`first_seen_at`);
  - otherwise it is dropped as `outside_watch_window`.
  - Counted from first sight, not from today, so a re-run of the raw store gives the
    same answer on any later day (team review, 2026-12-09). A post does not age out
    here; a page showing "the last 30 days" filters on the post's date when it reads.
  - `watch.lookback_days` is only how far back each run **reads**. Until iai-17 it
    was also the keep rule (2 days from first sight), which dropped a one-off 30-day
    backfill on its own run.
  - **Why it is needed:** Reddit's newest page and Bluesky's `from:` feed return posts
    of any age. X (`since:`) and Hacker News (`created_at_i>`) already ask for the
    window.
  - **Measured from first sight, not from today,** so a later `--relabel` never drops
    a watched post just because time has passed.
- **Its own switch and caps:** `watch.enabled` and `watch.max_requests`, so watching
  can never spend the keyword queries' budget.
  - **Quota:** with the watch lists on, a weekly run spends up to 30 more X and 25
    more Reddit requests, on top of the keyword queries' 110 and 40, from the same
    monthly RapidAPI quota the model fetches use.
- **One query loop:** both loops run each query through `_run_query`, so watched
  sources get #648's failure handling too. A failed request is marked `error`, never
  "0 items".

**The lists** (`contract/industry_ai.yaml` `watch:`, at most 20 per platform for now):

| Platform | What is watched | How |
|---|---|---|
| Reddit | communities | `list_subreddit`, newest first |
| X | AI personalities (accounts) | **Since #768 (`watch.x_read: timeline`):** each account's own timeline by its stored user id (`/user-tweets`; the id looked up once with `/user` and kept in `iai_x_account`), at most `watch.x_timeline_pages` pages (5 since 2026-12-21; 3 before, when 21 busy accounts were cut off on 18 Dec), back to `watch.lookback_days`. Reposts, replies to other accounts and posts older than the window are not kept; the author's own replies under a post are joined onto it (`thread_parts`). Subscriber-only posts, which X sends as a preview only, are counted in the run's note and not kept. **`watch.x_read: search`** goes back to `(from:a OR from:b …) since:<date>`, paged (`watch.x_pages`), with `watch.x_suffix` |
| Bluesky | accounts | `from:<handle>` search |
| Hacker News | Show HN, Ask HN, front page, and authors | Algolia tags; an author's stories **and** comments |

- **Each source has a query key,** `watch:<platform>:<source>`, and its own yield in
  the run log, so a source that brings nothing gets flagged for pruning.
- **Designed, not built yet:** dev.to tags, GitHub repos, and newsletters. Until each
  one's runner exists, a list for it is refused, not ignored.

**One person, several handles** (`watch.people`, 2026-11-24). Six watched people post
on two or three platforms. Without a map, a person counted as one author per platform,
and their same post on X and Bluesky stayed two items.
- **Measured 2026-11-20,** over one 7-day window of the X, Bluesky and Hacker News
  watch lists: Ethan Mollick's kept posts (18 Bluesky, 17 X) counted as 2 authors and
  Simon Willison's as 3; of 3 same-text cross-posts, the dedupe caught 1.
- **How a post finds its person:**
  - X: the handle in the post's URL;
  - Bluesky: the author's DID, which the map holds as `bluesky_did` (resolved by hand
    on 2026-11-24), so a post found by a keyword query links too. A post found by the
    `from:<handle>` query whose author is a different DID links to no one: the handle
    has passed to another account. A person written without a DID links by handle;
  - Hacker News: the author's username.
- **A quiet handle is noted.** When a mapped handle's watch query answers and finds
  nothing in `watch.lookback_days`, the run log says so: the person was quiet, or the
  handle changed. "Nothing" is counted before the sieve: the account posted nothing at
  all. A note, never a gate. A skipped, capped or failed query says nothing about the
  handle, so it gives no note.
- **A handle that changed hands is noted too.** When a mapped Bluesky handle's `from:`
  query returns posts by an account other than the person's DID, the run log says so,
  with the count, and asks for the DID to be re-resolved. Those posts already link to
  no one; the note makes visible that the watch list is harvesting a stranger.
- **What it changes:**
  - the post carries a `person:<key>` flag, and a person is **one author** in the run
    log and on the page;
  - a person's same text on two platforms, posted within `watch.cross_post_hours`, is
    folded as `cross_post` (dedupe pass 3).
- **Never guessed:** only a person written in the map links two handles. Every handle
  must already be in its platform's watch list, a person needs at least two platforms,
  and a handle can belong to only one person.

**Runs:**
- `--watch-only` runs only them: the AI Watch run, the one the schedule runs. It
  runs them even while `watch.enabled` is false.
- `--watch` adds the watch lists to a keyword run, **with `--dry-run` only**. Since
  #760 a run that writes is one arm or the other, never both, so a writing run with
  `--watch` is refused.
- A scheduled run includes them once `watch.enabled` is true.

---

## 2. Principles

1. **Stages are numbered in the order they run** (§3). The model pipeline's numbering
   is misleading (its "vet" checks run before extraction), and this lane does not
   repeat that.
2. **Every check runs in code, before anything that costs money.** Today the only
   cost is metered API requests (Reddit and X, via RapidAPI). If an LLM is ever
   added (§9), it is the **last** step and sees only items that passed every filter.
3. **A dropped item is really dropped.**
   - In the model pipeline, triage's "dropped" verdict is ignored by the selection
     that feeds the LLM. Here, no later stage looks at a dropped item.
   - **Dropped items are stored with their stage and reason.** They are the page's
     denominator (rules 4 and 7), and `--relabel` re-applies changed rules to them.
4. **Noise is cut as early as possible:** at the search (definite-noise exclusions,
   language filter), at the sieve (AI term plus industry term, with context rules),
   then at the filters.
5. **When the domain is doubtful, the item goes to "domain unconfirmed"** (rule 6).
   It is never forced into a domain.
6. **A separate lane,** like `news_item` / `topic_item`.
   - It writes `iai_item` and `iai_run` only.
   - The model pipeline never reads them.
   - This lane reads only the model registry's names, read-only, as extra AI terms.
7. **Every kept item's text and link are stored**, so a classifier or subcategories can
   be added later without re-harvesting.
8. **Config lives in `contract/`** (rule 5). The loader refuses a missing key or a
   broken pattern by name (rule 12).
9. **No spend without a go-ahead.** Each platform has a request cap per run, `--plan`
   and `--relabel` make no request, and `--dry-run` writes nothing.

---

## 3. Stages (in run order)

```
1 Harvest ─▶ 2 Sieve ─▶ 3 Dedupe ─▶ 4 Filter ─▶ 5 Label ─▶ 6 Store
```

Code: `collect/industry_ai/` (`harvest.py`, `rules.py`, `pipeline.py`, `store.py`),
composed by `scripts/run_industry_ai.py`. Stages 2–5 run over **the whole stored
collection** on every run, so dedupe sees every copy and a rule change applies to old
items too.

### 1. Harvest (`harvest.py`)

- **Queries:** the contract's queries per **active** domain, and per group, × platform:
  - Reddit: subreddit listings and searches;
  - X: searches, with `query_suffix` (`lang:en -is:retweet -hiring -giveaway`);
  - GitHub: issue searches;
  - Hacker News, dev.to, Bluesky: searches;
  - feeds: ids from `contract/sources.yaml` `feeds:`.
- **Gates:** each platform is built through its **own gated entry point**
  (`harvester_for_source`, or `fetcher_for_source` for feeds). Terms rulings,
  robots.txt, rate limits and RapidAPI quota recording therefore apply exactly as in
  the model fetch. A refused or unconfigured platform is reported and skipped; the
  others still run.
- **The request cap** (`run.max_requests`) is checked **before each query**. A query
  that would pass it is not run, and the run log says "capped". Every raw page is
  stored in the raw store before it is read.
- **Queries are taken round-robin across domains** within each platform, so every
  domain gets its first query before any gets its second. Walked in file order, one
  cap per platform would starve whichever domains come last.
- **X pages per query:** a query clubbing at least `run.x_clubbed_min_keywords` (5
  since #645; a list rarely splits into sixes) quoted keywords gets
  `pages_per_query.x_clubbed` (5) pages; any other gets
  `pages_per_query.x`.
  - Measured 2026-11-20 on our X route: a six-keyword `("a" OR "b" ...) (AI OR LLM
    ...)` query returned 100 distinct posts over 5 pages, with more after.
  - **An X query plus its suffix must stay within 480 characters.** X cuts a longer
    query off rather than refusing it, so the loader refuses it instead.
- **Platform quirks:**
  - **The X suffix** (`lang:en -is:retweet ...`) is untested on our route (a
    scraper). Record one query with and without it on the first dry run.
  - **Reddit search ignores quotes, minus signs and OR** on our route, so a Reddit
    query is loose words, and the sieve decides. Judge a Reddit query by its yield
    in the run log.
- **One item per id**, however many queries found it. Each finding domain becomes a
  **hint**, never a label.
- **Not in this version: Reddit comments.** Only posts are read, which saves RapidAPI
  requests. Domain and type are decided from the post itself anyway.

### 2. Sieve (`rules.sieve`, `rules.outside_window`)

- **Window:** an item posted before `run.window_days` is dropped (`outside_window`).
  An undated item is kept (rule 6).
- **AI term:** the item's **title or body** (never comments) names one of `ai_terms`
  or a registry model name.
  - **"AI" in capitals counts on its own, as a whole word.** Lower-case "ai" and
    `.ai` (a file type or web domain) do not.
- **Industry term:** a term of **any** domain or group, matched **outside** the
  excluded phrases. The order is: global exclusions, then the domain's (for all its
  terms), then a group's (for that group's own terms only):
  - "prompt engineering" counts for Engineering's *Software & AI* group (anooj,
    #645) and never for *Physical*; "context engineering" matches neither;
  - "software engineering" and its relatives are excluded from *Physical* only;
    they are *Software & AI*'s own terms;
  - a term must never be cancelled by its own exclusions: a test checks every
    domain and group (#645);
  - "data / corporate governance" are not Governance;
  - `.ai` and "artificial insemination" are not AI.
- **The matched terms are kept** (`matched_terms`, `ai_terms`): which terms of which
  domain and group an item named. One post can count for several keywords.
- **Ambiguous terms** (`ambiguous_terms`, e.g. bank, claims, trading, patient, guests)
  count only with one of their context words within `run.context_window_words`.
  **A phrase works too since iai-12** (2026-11-30, a #685 follow-up): an ambiguous
  term of several words ("AI strategy") is found in the text, and its window counts
  back from its first word and on from its last. Until then the check compared one
  word at a time, so the six phrases in the contract ("image generation", "image
  upscaling", "AI transformation", "AI adoption", "AI strategy", "AI implementation")
  never matched (found 2026-11-26). A hyphenated or underscored term takes the same
  route, so its spaced form still matches (#700 review); a plain one-word term is
  compared as before.
- **Software senses of Supply chain (iai-7):** its `exclude_phrases` remove a software
  supply chain ("npm supply chain", "supply chain attack") and a "root-cause
  analysis" with a software word (outage, incident, logs, observability, SRE…) in the
  same sentence.
- **A hyphen in a term matches a space too** (`term_pattern`), so a hyphenated term can
  match an everyday phrase: "put-away" matched "AI must be put away". On 2026-11-26
  (stored iai-4 labels, read-only), 55 kept posts had it among their matched Supply
  chain terms, none of them warehouse posts; 54 of those 55 no longer match it now
  that the spaced form is excluded unless a warehouse word follows in the sentence.
- **What is matched (iai-7, 2026-11-26):** the title and body with `run.match_strip`
  taken out first: links and @handles. A word inside a link or a handle is not the
  author writing about it. **Hashtags stay**: they are the author's own topic label.
  Measured on the 11,549 kept posts that day: links cost 32 posts their AI word and
  20 keyword posts their industry word; @handles, 11 and 3.
- **Drops:** `no_ai_term`, `no_domain_term`.

### 3. Dedupe (`pipeline._dedupe`)

Five passes, each over what the previous pass left:

1. **The same article on several platforms** is one item. Links are compared after
   `canonical_url`: tracking parameters, `www.` and trailing slashes are removed.
   The copies are dropped as `shared_link` and counted on the kept item as **reach**
   (`share_count`).
2. **The same author posting the same text again:** one is kept, the rest are dropped
   as `repeat_post`, and the author is flagged `repeat_author`.
2b. **Other accounts posting the same text on one platform** (iai-7): one is kept,
   the copies are dropped as `copied_post` and counted as its reach. Compared with
   links and @handles out (`rules.copy_text`), since each copy carries its own
   short link. Only **identical** text, 20 characters or more: a text that merely
   starts the same (a template opening) stays two posts. **A post a watch list found wins the fold**
   (#685 review): the observer's own post stays on AI Watch rather than becoming a
   keyword copy's share; otherwise the earliest is kept. On 2026-11-26, 25 texts
   were kept 2-3 times this way: pass 2 compares one account at a time, and pass 4
   gives no signature below 200 tokens, which is nearly every X and Bluesky post.
3. **The same text, two platforms**: one is kept, the
   rest are dropped as `cross_post` and counted as its reach, and the kept one is
   flagged `cross_post`. **By anyone since iai-7** (until then only `watch.people`,
   so a keyword-found cross-post was kept twice: 10 texts on 2026-11-26); a mapped
   person's two handles are still matched through `watch.people`. **A post a watch list found
   is the one kept** (#685 review), as in pass 2b; the window is still measured from the
   earliest post. Mentions, tags and links are left out of the text
   comparison, since each platform spells them differently. A copy is folded only
   when all of these hold (#653 review):
   - it is on a **different platform** from the earlier post (a same-platform repeat
     is pass 2's);
   - it was posted within **`watch.cross_post_hours`** of it (6; the 3 folds read by
     eye on 2026-11-24 were 0 to 4 minutes apart);
   - when **both** carry an article link, it is the **same link**;
   - both are **dated** and the text is **20 characters or more**.
4. **Near-duplicate text** is clustered by the corpus's own MinHash
   (`collect/assemble/dedupe.py`) and dropped as `near_duplicate`. Texts below its
   token floor are never merged, because over-merging is the worse failure.

### 4. Filter (`rules.filter_reason`)

In order. The first that matches drops the item:

| Reason | What |
|---|---|
| `too_short` | under `run.min_text_chars` of text with links removed. **A pure link to an article is kept** (flag `link_share`) and deduped onto the article. |
| `bot` | an author the bot list declares (`contract/bots.yaml`), only on platforms the list covers |
| `non_english` | the platform's declared language, or a small function-word check where none is declared |
| `spam` | `spam_patterns`: trading bots, "1000% returns", signals groups, engagement bait, giveaways |
| `promo` | `promo_patterns`: sponsored, affiliate parameters, promo or discount codes |
| `hiring` | `hiring_patterns` |
| `signup_ad` | `ad_patterns`, **unless** `teach_patterns` also match (then it is kept as `how_to`) |

**Flag, never a drop:** `low_engagement`, for score, likes or points at or below
`run.low_engagement_max`.

**Review flags (iai-7, the 2026-11-26 kept-post review, agreed with the team).** Each
marks a kept post that may not belong. **None drops** (rule 8): each is counted and its
hits hand-checked before it could become a drop. The names are fixed in
`config.FLAG_NAMES`, so each has its words on the pages (`posts.jsx FLAG_LABEL`) and in
the Info view ("Flags for review"). A flag pattern may carry `unless` patterns (iai-8)
that keep the flag off a post matching any of them.

| Flag | Set by | What it marks |
|---|---|---|
| `github_tracking` | `flag_patterns.github_tracking`, GitHub only | a project's to-do list: checklists, [Bug], [Feature], EPIC, P0–P3, acceptance criteria, backlog (~600 of 756 kept GitHub posts read as such on 2026-11-26). The markers, not "industry word in the title", which would also drop a real report |
| `market_chatter` | `flag_patterns.market_chatter` | two or more $TICKERs, or share-price and market-cap phrases. AI start-up funding news is not matched |
| `for_sale` | `flag_patterns.for_sale` | domains, brands or datasets offered for sale |
| `support_chatter` (iai-8) | `flag_patterns.support_chatter`, Reddit only | a post that OPENS (first ~160 characters: the title and first line) on an AI tool's account rather than its use: usage or rate limits, quota resets, billing and refunds, bans, error messages, outages. Not set when one of its `unless` patterns matches anywhere: the post also says what someone did with the tool (a workflow, a saving, a how-to). On 2026-11-27 it flagged 27 of the 1,009 kept AI Watch Reddit posts, about 26 of them support chatter by one reading; next, 100 hand-labelled hits decide between a drop and a "Product support" content type AI Watch hides by default |
| `reply_fragment` | `run.reply_min_own_words`, X only | a reply (text starts with an @handle) with too few words of its own; its context is the post it answers |
| `ai_far_from_industry` | `run.ai_near_industry_words`, in `rules.label` | no filed industry word has an AI term that close |
| `heavy_poster` | `run.heavy_poster_min_posts`, in `pipeline.evaluate` | every kept post of an account with that many kept posts; posts from watched accounts are never counted or flagged; posts from watched communities (subreddits, HN lists) are counted since iai-17 and flagged `heavy_poster_community` instead, which no page hides on yet |
| `busy_account_day` (iai-17) | `run.busy_account_day_max`, in `pipeline.evaluate` | a WATCHED account's kept posts past that many on one UTC day; its posts over the show bar, then its earliest, stay unflagged. Watched accounts are exempt from `heavy_poster`, and one X account had 20-63 kept posts a day on eight days (shared database, 2026-12-09: 75 of 1,489 account-days over 5, 545 posts past the fifth) |
| `link_only` (iai-17) | `run.link_only`, in `rules.link_only` | on X, Bluesky or Instagram, a link to an article (not a social host, so not the post's own picture or video) and at most 8 words of its own once links, @handles and #hashtags are out (0 of 3,430 such kept watch posts on the shared database and 1 of 255 on the local run, 2026-12-10; X rows stored before iai-17 hold only the t.co link, so it cannot fire on them). Not Reddit or HN, where a title plus a link is a headline. A row with no text is never flagged |
| `weak_ai_long_post` | `run.long_post_words` and `run.weak_ai_terms`, in `pipeline.evaluate` | a post of that many words (links and @handles out) whose only AI terms are the weak ones (the bare "ai") |

**Why the far-apart posts got in (measured 2026-11-26, the 708 kept keyword posts with
the two words over 60 apart):** every search asks only for both words *somewhere* in
the post (an X query ANDs its keyword group with `(AI OR ChatGPT OR Claude OR LLM)`;
GitHub matches an issue's whole body), and the sieve asks the same. 578 of the 708 were
200+ words long (X long posts 586, GitHub issues 98; Bluesky's 300-character posts
none), 250 were kept on the bare word "ai" alone, and 620 were filed by a single
industry word. `ai_far_from_industry` and `weak_ai_long_post` mark exactly that; each
can become a drop for long posts once its hits are hand-checked (rule 8).

### 5. Label (`rules.label`)

- **Domain:** the hinted domains whose own terms (or their groups' terms) matched.
  If none was confirmed, the item goes to **domain unconfirmed** (empty `domains`).
- **Groups:** within a confirmed domain, every group whose own terms matched, stored
  as `"<domain>/<group>"`. Another domain whose terms
  matched is recorded as the flag `also_matches:<domain>`. An item confirmed for two
  domains counts in both, and the page says so.
- **Type:** the first of `type_order` with a matching pattern. GitHub items are
  `tool_or_product` unless a use-case pattern matches. No match means `discussion`.
  **Every use-case pattern names AI since iai-7.** "In production", "pilot", "since
  <month>", "case study", "automated our/the" and "cut ... by N" carry a `sentence`
  group: they count only when the sentence around the match (`rules.sentence_of`: to
  the nearest . ! ? or line break, at most 120 characters each way) names an AI term.
  On 2026-11-26 those six, then with no such condition, set 200 of the 254 kept
  keyword posts' use-case labels, and about 10 of 15 read were not uses.
- **Stage** (use cases only): the first of `stage_patterns`, in the contract's order.

### 6. Store (`store.py`)

- **Inserting:** a new item is inserted. One found again refreshes `last_seen_at` and
  its engagement, and widens its domain hints and query keys.
- **Labels:** the label columns are rewritten by every run and every `--relabel`.
  Every run labels the WHOLE collection, so labelling time grows with it. A term,
  AI or industry, is only searched for when its first word is in the post
  (`rules._index_by_first_word`), and the global exclusions and the post's words are
  worked out once per post, not once per industry (2026-11-30, relabel speed). Both
  give the same answer as asking every term: pinned by
  `tests/test_industry_ai_relabel_speed.py` and `tests/test_industry_ai_ai_terms.py`.
- **Nothing is ever deleted.**
- **Each run** is a row in `iai_run`, holding requests, quota, per-query yields,
  counts and status.

---

## 4. The "AI in industries" page (removed 2026-12-15)

- **Route:** `/ai-in-industries`, signed-in (`web/src/routes/IndustryAI.jsx`).
- **API:** `GET /industry-ai` (`judge/industry_ai/view.py`), which reads `iai_item` and
  `iai_run` live.
- **Per domain** (active domains, and any switched-off domain that still holds data):
  - kept, and found by its queries;
  - kept per group;
  - distinct authors;
  - reach;
  - kept by content type (the top four, the rest named), by platform (one sorted line),
    and by use-case stage;
  - **in tabs, one population each:** *Collecting* (domains whose own searches run, as
    cards, most kept first), *Not filed under a domain* (domain unconfirmed), *Filtered
    out* (by reason) and *Nothing collected*. (*Watch lists only* and General AI moved to
    AI Watch on 2026-11-25.) The whole card opens the domain's page. No month
    chart on the cards (2026-11-24): nearly every post is from the harvest window, so it
    drew one spike; the domain's page shows the months;
  - undated items.
- **Also:** totals collected, kept and filtered out; the domain-unconfirmed bucket;
  filtered out by reason; the last run.
- **No post text, link or author** leaves the API (`tests/test_industry_ai.py`
  checks this).
- **Empty states:** "Nothing collected yet" when there is no data, and a clear message
  if the migration has not run.

- **Kept for a few minutes** (`judge/industry_ai/cache.py`, 2026-11-24): each view (the
  summary; each domain's tab, filters, order and page) is worked out once and kept for
  10 minutes. After that the old answer is still sent at once while ONE background
  refresh replaces it. Refreshes happen only when someone asks, so an answer older than
  an hour is recounted while the visitor waits (~5 s), ONE recount per view (anyone
  arriving meanwhile gets the old answer at once); the old one is sent only if that
  recount fails, its `counted_at` showing its age. The summary and each collecting domain's first view are worked
  out at API startup. Every answer carries `counted_at`, shown on the page. Measured on
  2026-11-24 from a developer machine against the shared database: ~5 s uncached,
  under 0.04 s kept.

### One domain's page (2026-11-24, Parvathi)

- **Route:** `/ai-in-industries/<key>`, signed-in (`web/src/routes/IndustryAIDomain.jsx`),
  opened from the domain's card. `unconfirmed` opens that bucket (General AI is on AI
  Watch since 2026-11-25).
- **API:** `GET /industry-ai/{key}` (`industry_ai_domain_view`), live, signed in.
  Unlike the summary, **it carries post text**: each post's text up to its first
  600 characters, with its link, author id, dates and engagement. **Most posts are
  shorter, so are shown whole** (on 2026-11-25, 5,476 of 7,693 stored posts with
  text: every Bluesky and dev.to post, 1,571 of 2,184 X posts, 647 of 1,341 Reddit
  posts); a longer one is cut, and the link leads to the rest.
- **Two populations, never added together:** kept by the domain's own queries (the
  card's "kept") and filtered out (found by the domain's queries), each with its count.
  Watch-list posts filed here by their terms are on AI Watch's *Mentions* tab, linked
  from the page header (2026-11-25).
- **Two view tabs:** *Posts* (a row of dropdown filters, more under "More filters", and
  compact posts whose extra labels fold under "Details") and *Breakdowns* (collapsible
  sections; clicking a bar filters the posts and opens them).
- **Breakdowns, each one a filter:** content type, what the row is, platform,
  use-case stage, drop reason, group, the industry words and AI terms that matched,
  flags, month posted, and the search or watch list that found it. Plus a text search
  and four orders (newest, oldest, most engaged, newest found). *Most engaged* adds up
  each platform's own counts, views included, so on a mixed list it mostly means X
  (the page says so); filter to one platform for a fair order. The filters live in
  the address, so a filtered view can be shared.
- **What a row is** is not stored; it is read from each platform's own id and link:
  Reddit `t3_` post / `t1_` comment; GitHub issue, pull request or discussion by its
  link; a Hacker News item with a title is a story, without one a comment; dev.to and
  feeds are articles. **X and Bluesky replies are not told apart from posts**, since
  nothing stored says which is which. On 2026-11-24, of the 7,693 stored items, all
  1,341 Reddit items were posts, all 792 GitHub items issues, and 71 of 540 Hacker News
  items comments.

### AI Watch: the observer agent's page (2026-11-25, Parvathi; anooj's proposal on #667)

- **Route:** `/ai-watch`, signed-in (`web/src/routes/AIWatch.jsx`), with its own Info
  view (`?view=info`: the observer agent, its watch lists and people, from the contract).
- **API:** `GET /ai-watch` (counts only, `ai_watch_view`) and `GET /ai-watch/posts`
  (a page of posts as excerpts, `ai_watch_posts`), both signed in and cached like the
  pages above.
- **One population per page, by `query_keys`** (`view.py` `KEYWORD_ARM` / `WATCH_ARM`):
  a post any keyword query found is on AI in industries; a post only watch lists found,
  or General AI (kept only because a watch list found it), is on AI Watch. No post is on
  both. On the shared database on 2026-11-25: 13,315 stored posts, 10,690 keyword and
  2,625 watch, none on both and none on neither.
- **Tabs:** *Feed* (General AI, or every kept post), *Sources* (each watched community,
  account and list from the contract, per platform: found, kept, filtered out, how many
  a keyword query also found, newest post; a source no longer listed is still shown,
  marked), *People* (`watch.people`, one author across platforms), *Mentions an
  industry* (posts filed under an industry by its words, each industry linking to its
  page) and *Filtered out* (by reason, with the posts).
- **A source's yield counts every post it found**, including posts a keyword query also
  found ("Also by keyword"), so it is the source's own figure and is never added to the
  page's totals. X watch queries club accounts, so an X account's yield is read from the
  handle in each post's link.
- **The feed opens on "Sources in turn"** (2026-11-27, the AI Watch review, item 8;
  `view.py` `_in_turn`, sort `in_turn`, AI Watch only): platforms take turns; within a
  platform, sources take turns (the source with the newest post first); each source
  gives its newest post, then its next. It is #687's picture-cap order (`ocr.in_turn`)
  in SQL, with the watch source in place of the account (an X post's source is the
  account in its link, as on the Sources tab). Ordering only: every post and count is
  unchanged, and "Newest posted" still gives strict date order. Read-only on 2026-11-27,
  the first 25 kept posts went from 17 Reddit and 17 sources to 5 per platform and 25
  sources.
- **A source's flagged posts** (2026-11-27, the AI Watch review, item 8): the Sources
  tab's *Flagged* column counts its kept posts carrying any review flag, with their share
  of its kept posts and, on hover, each flag's count; the run log prints the same per
  watch query key, busiest first. Counts only: no post is dropped or reordered for its
  source. They are the input for the agreed next steps, a fair feed order (sources in
  turn) and fewer pages per run for sources that come out mostly flagged, per source in
  the contract.

---

## 5. Storage

Migration `contract/migrations/20261120T1000_industry_ai.sql`, mirrored in
`contract/tables.sql`. Every column is declared in `contract/column_states.yaml`.

- **`iai_item`:** one row per harvested root post or article.
  - Identity, text and engagement: id, platform, url, title, body, created_at,
    author_id, lang, engagement.
  - What found it: link, domain_hints, query_keys.
  - The verdict: verdict, drop_stage, drop_reason, flags.
  - The labels: domains, groups, content_type, matched_pattern, stage_guess.
  - What matched: matched_terms (`{domain: {"terms": [...], "groups": {group:
    [...]}}}`) and ai_terms.
  - Dedupe: canonical_of, share_count, canonical_url.
  - pipeline_version.
  - text_cleared_at: when text retention emptied title and body (below).
- **`iai_run`:** one row per run (harvest or relabel), holding status, requests per
  platform, RapidAPI quota, per-query yields and the counts.

**Text retention** (`retention:` in the contract; anooj, 2026-11-24; migration
`20261124T1200_iai_text_retention.sql`). Until 2026-12-05 a row was never deleted,
only its text.
- **Filtered-out rows are deleted once `retention.delete_dropped` is true** (anooj,
  2026-12-05, while the shared database was paused for memory; `keep_dropped_stages`).
  It merged FALSE (#720 review, 2026-12-07): the first deleting run removes about
  40,000 rows on the shared database, so it is switched on by its own commit on an
  announced day. Only a harvest deletes; `--relabel` never does. Every deleted row
  leaves a row in `iai_dropped` without its text (id, link, queries, posted date,
  stage and reason, agent, rules version, a sha256 of the text), and AI Watch's
  per-source yields count those. After
  labelling, each deleting run deletes every row it labelled dropped except dedupe copies
  (each card's reach is counted from them) and "not readable" posts (nobody judged
  them), and records what it deleted, by agent, stage and reason, in
  `iai_run.counts.deleted`. The pages say since when, and give the latest run's
  figures beside every filtered-out count. A kept post that ages past
  `run.window_days` is dropped by the next run and deleted the same way.
- **What this gives up, recorded rather than hidden.** These rows stayed because the
  page's "Filtered out" counts were counted from them (rule 4) and the filters were
  not measured (rule 8): deleting on labelling makes a wrong drop unrecoverable. One
  filter has been measured since. Of 15 posts anooj labelled from the
  `no_domain_term` drops on 2026-12-04, 6 were wanted
  (`docs/measurements/iai-collection-pool-2026-12-04.md`, on #718). A later rule cannot
  bring a deleted post back unless a search finds it again.
- **Whose text is cleared,** `clear_text_after_days` (30) after the post was first
  stored:
  - every **dropped** row: spam, sign-up ads, hiring, sponsored, and dedupe copies;
  - **kept** rows in a `kept_domains` domain (Personal: people's own debts, diet,
    parenting, relationships), even when also filed under another domain.
- **What clearing does:** each run, after labelling, `store.clear_text` empties title
  and body and stamps `text_cleared_at`. The row, its verdict, labels, flags and
  counts stay, and the page is unchanged.
- **A cleared row is not re-labelled.** Every run re-labels the collection, and empty
  text would be re-judged ("no AI term"), shifting the drop counts. So
  `store.load_items` leaves cleared rows out, and they keep the labels their text
  earned. The cost: a rule changed later does not reach them, and a new copy of a
  cleared post is not folded into it.
- **30 days** covers the first-run review and the §7 hand-check, which read samples.
- **Raw pages are not kept in the shared database** (#656 review; anooj, 2026-11-24).
  A harvested search page carries the full text of every post it returned, and the
  shared raw store (`raw_blob`) keeps pages for good, so clearing `iai_item` alone
  would leave the same words behind. This lane's raw store is **local only**
  (`scripts/run_industry_ai.py` `raw_store`, `remote=None`, whatever
  `RAW_STORE_REMOTE` says): on a GitHub runner the pages go when the run ends.
  Nothing reads them, since every run re-labels from `iai_item`. The cost: no
  re-sieve from the original pages, and `discovery_ref` names a page nobody can fetch.
- **Personal posts lose their words after 30 days,** so a post or guide drafted from
  Personal uses must quote them within that window.
- **The run log's stage counts cover rows with their text only.** Cleared rows are not
  loaded, so those counts shrink as rows age, while the page counts every row.

---

## 6. Operations and logs

- **`scripts/run_industry_ai.py`:**
  - `--plan`: lists every query and cap; no network;
  - `--dry-run`: harvests and prints counts; writes nothing;
  - no flag: harvests, labels and stores;
  - `--relabel`: re-applies the rules to stored items; no network;
  - `--domains`, `--platforms`: narrow any of them;
  - `--post-summary`: posts the counts to `INDUSTRY_AI_ISSUE`.
- **The run log** prints every stage: requests and items per platform, capped or
  skipped queries, quota, drops by stage and reason, and kept items per domain by
  type and platform.
- **Two switches:**
  - `run.enabled` in the contract: `false` refuses a harvest, while `--plan`,
    `--dry-run` and `--relabel` still work;
  - `INDUSTRY_AI_ENABLED`, the repository variable for the scheduled workflow.
- **Which domains run** is set in the contract (`active`). `--domains` narrows within
  the active ones and refuses an inactive one.
- **Workflow:** `.github/workflows/industry-ai-harvest.yml`.
  - Named "AI Watch" in Actions (was "Industry AI harvest" until 2026-12-16).
  - **Mon, Wed and Fri since #753** (2026-12-14; daily from 2026-11-25, weekly before).
    It starts when the nightly agent fetch finishes, never beside the model or agent
    fetch: they share RapidAPI's Reddit plan and its per-minute limit. A 17:00 UTC
    cron is the backup, and the nightly guard (`contract/nightly_guard.yaml`) stands
    it down on other days, while a model or agent fetch runs, or once it ran that day.
    Its finish starts the coding lane.
  - The AI Watch run (`--watch-only`), its own `iai_run` row. The keyword run
    (`--no-watch`) runs before it only when `INDUSTRY_AI_KEYWORD_ENABLED=1`, off since
    2026-12-13. Its own concurrency group.
  - **Off until `INDUSTRY_AI_ENABLED=1`.** A manual start defaults to a dry run.
  - Shared staging database. No shared raw store (#656): the search pages stay on
    the runner and go when the run ends.
- **Admin:** the "AI Watch" scheduler tab (`judge/sections_status.py` `FEEDS`).

---

## 7. Measure once, before trusting the counts

1. **Run** a dry run, then a capped real run. Read the yields and prune queries that
   return nothing.
2. **Hand-check a sample:** about 150–200 **kept** items and about 50 **dropped** ones,
   across domains, platforms and types. Mark each one's correct domain and type, and
   whether its drop was right. The `flags` and `matched_pattern` columns show why
   each was labelled as it was.
3. **Report on the lane's issue:**
   - domain accuracy;
   - type accuracy (especially `use_case`);
   - wrong drops, by reason;
   - the size of "domain unconfirmed".

   **Sample Governance on its own:** "AI governance" is common in vendor marketing.
4. **Tune** the contract, then run `--relabel` (no requests) and re-check.

---

## 8. Known risks

| Risk | Handling |
|---|---|
| "prompt engineering" in Engineering | *Software & AI* only, never *Physical* (#645) |
| "AI governance" vendor marketing in Governance | sampled on its own in §7 |
| busy keywords crowd out quiet ones in a clubbed X query | per-keyword counts from `matched_terms` |
| airline "pilots" read as pilot programmes | the pilot pattern needs a programme context |
| `.ai` files, "artificial insemination" | excluded phrases; "AI" in capitals only |
| finance scam spam | `spam_patterns` |
| one article counted many times across platforms | link dedupe; shares count as reach |
| a doubtful domain inflating a count | the "domain unconfirmed" bucket |
| false drops from patterns | the sample check (§7), then `--relabel` |
| metered requests | caps per run, weekly cadence, dry run first |

---

## 9. Stage 7: what kind of post, asked of a decision model (iai-17; decides since 2026-12-21)

The team decided on 2026-12-09 to add a model at the end (Parvathi). Code drops plain
junk well; what it lets through needs reading. On the 2026-12-04 blind pool's 149 kept
posts a reader wanted 0 of the 20 "not about AI", 0 of the 15 selling and 2 of the 10
questions, and of the 106 code typed `discussion`, anooj typed 35 discussion.

- **What:** one question per kept AI Watch post, "what kind of post is this?", with
  one answer from `kind_read.kinds` (news, research, tool or product, how-to, use
  case, opinion, question, selling, not about AI). Asked of TypeSafe's Jev 1.14, a
  decision model, on OpenRouter's Decisions endpoint: it returns a key and a
  confidence and writes no text.
- **Where:** `judge/industry_ai/kind_read.py`, run by `scripts/run_industry_ai.py`
  after the labels are committed, on the observer's run only, never on `--relabel`.
  In `judge/` because `collect/` never calls a model or imports the spend ledger.
- **Input:** the post's title and body and the platform's text with its media
  (`media_text`), cut to `max_chars`. Never `ocr_text`, which is itself in shadow.
- **Checks:** an answer counts only when OpenRouter says the model asked for served
  it and the choice is one of the keys. Otherwise it is stored as `refusal`,
  `invalid` or `failed` with its reason, never corrected.
- **Which posts:** the kept AI Watch posts (`view.WATCH_ARM`, the page's own
  definition) that the run harvested: `last_seen_at` at or after the run's start, read
  from the database's clock before storing, so a post first stored by an earlier or
  keyword run and found again is asked too. Never the backlog: a stored post this run
  did not find is not asked (Parvathi, 2026-12-09; `last_seen_at` and the AI Watch
  definition since 2026-12-10).
- **Stored:** `iai_kind_read`, one row per post, with code's type beside it. An
  answered, refused or off-list post is never asked again. Posts over `max_per_run`
  are stored `over_cap`, posts after the budget stops `over_budget`, and posts left
  when the run stops asking `stopped` - after `stop_after_failures` failed calls in a
  row or `max_minutes` (migration 20261210T1000). Those, and `failed`, are asked again
  by each later scheduled run, after its own posts, while the post was first stored
  under `retry_days` ago.
- **Spend:** each call is a `spend_ledger` row, stage `iai_kind`, at OpenRouter's
  reported cost, outside the extraction cap, under `kind_read.daily_budget_usd`. No
  call after an unpriced one that day.
- **IT DECIDES, since 2026-12-21** (Parvathi; Anooj's four conditions, #760): Jev is a
  decision model, and CLAUDE.md rule 2 binds the model fetch, not this. With
  `kind_read.affects_labels: true`, AI Watch's list leaves out a kept post it read as
  `selling` at 0.9 or more (`kind_read.hide`), says how many, and the "Jev says: Hidden by
  Jev" filter and Admin -> AI Watch list them. Nothing is dropped, no label, flag, show-bar
  point or total changes, and the public readers (Community trends, the News page, the
  Analysis and industry-blog writers) do not read it. Its answers are also read by
  `scripts/measure_iai_kind_read.py` and the Info view's counts. The shadow week's hand check
  (every post it would hide, read in full, for 16 and 18 Dec: 35 of 35, by Claude Code with Parvathi's check; no person has read all 35 yet) is in the
  contract's `kind_read.hide` comment and CLAUDE.md; it measures what the rule hides, not
  what it misses.
- **On** since 2026-12-09 (shadow until 2026-12-21), once its migration is applied; before
  that a run asks nothing and says so. `kind_read.enabled: false` stops every call and the
  hiding with it.
- **Run log:** every `kind_read.run` returns a summary (posts to ask, calls, outcome
  by state, kinds, input/output/cached tokens, cost as reported, unpriced calls, why
  it stopped) and appends it to `var/iai-kind-read-runs.jsonl` (`IAI_KIND_LOG_PATH`)
  on whatever machine runs it, a local branch run included. The scheduled run also
  stores it in `iai_run.counts.kind_read`.
- **Info view (AI Watch -> Info):** "Kind of post" shows the settings, THE PROMPT
  (the request body exactly as `kind_read.request_body` builds it, with a placeholder
  for the post), the run log of the last scheduled runs, the answers by outcome and
  kind, and the stage's total spend (`GET /industry-ai/kind-runs`).
- **No prompt cache:** OpenRouter lists no cache price or implicit caching for Jev
  1.14 and the Decisions API has no cache field (checked 2026-12-09). About 560 of a
  call's ~740 input tokens are the fixed question, paid on every call.
- **Measured** on the 2026-12-04 collection pool before switching on:
  `docs/measurements/iai-kind-read-2026-12-09.md`.
- **Stage 7 on its own:** `scripts/run_industry_ai.py --kind-read RUN_ID` asks about
  the kept AI Watch posts that one finished harvest run harvested and nobody
  answered, with no harvest - for a run that saved posts but never reached stage 7, or
  whose calls failed or ran over the cap or budget. Never the backlog.
  It is an `iai_run` row of mode `kind_read` (migration 20261209T1400), so the Info
  view's run log lists it.
- **The hide rule, in force on AI Watch's list since 2026-12-21** (`kind_read.hide`, written 2026-12-09):
  `selling` at confidence 0.9 or more. On the pool, answers at 0.9+ agreed with the
  hand type on 68 of 78, and Jev found 14 of the 24 hand-typed selling posts;
  `not_about_ai` is left out (22 of its 30 picks right). AI Watch's list, its
  "Jev says" filter (`would_hide`, or any kind), the Info view's count and Admin's list
  read `kind_read.would_hide_sql`; the list leaves the posts out only when
  `kind_read.decides`. Reading it on the public pages is its own change, with the public
  readers agreed. The threshold has no default in code: the contract check refuses a block
  without it.

**Subcategories, also optional:** keyword groups per domain in the contract, assigned
in code.

---

## 10. Tuning notes from the build's test runs

From starter queries only, on Hacker News and dev.to, 2026-11-20: pointers, not
measurements.

1. **AI terms with other meanings.**
   - Acronyms ("RAG", "NLP", "LLM") match in any case, so "rag" counts as AI.
   - Gemini, Llama, Claude and Mistral are also ordinary words.
2. **Broad industry terms:** "agency/agencies", "council/councils", "engineers" and
   "simulation" became `ambiguous_terms` in #644. "booking", "reservations", "tax" and
   "payments" are still plain terms and are candidates too.
3. **Type patterns.**
   - "launched", "introducing" and "meet" over-count `tool_or_product`.
   - The `use_case` phrasings are narrow.
4. **Hacker News items are often a title only,** so they are judged on the headline.
   Hacker News **comments** carry much of the first-hand work: in a 2026-11-12 sample
   of board entries, 16 of 29 met the bar of first-hand plus concrete work plus a
   named model. The comments phase, or the observer arm, should add Hacker News
   comment search.
5. **Retention.** `iai_item.body` stores post text, Reddit's included, in the shared
   database. It is never shown, but the main pipeline's Reddit data-retention
   question applies here too.

**From the #645 review** (the umbrellas' contract, read 2026-11-20; the team's to tune):

6. **Terms that pass the AI test by themselves. Fixed in #646 for Leaders & Founders.**
   - **The problem:** "AI adoption", "AI strategy", "AI transformation" and "AI
     implementation" contain "AI", so a post naming one passed both sieve checks with
     one phrase.
   - **The fix:** they are now `ambiguous_terms`, counted only with a leaders word
     nearby (founder, startup, CEO, CTO, our team, our company, board, leadership), and
     no longer searched on their own.
   - **The recount:** they were also strong by construction in the evidence test, so
     the domain choice was recounted without them (§1).
   - **A test now pins this:** no active domain has an AI term as a domain term.
   - **Still open:** Governance's AI-policy group has the same shape. Fix it before
     Governance is switched on.
7. **Terms that name the AI capability, not the work. Fixed in #646.** Design &
   Creative's "image generation" and "image upscaling" are now `ambiguous_terms`,
   counted only with a design word nearby (designer, client, brand, studio, agency,
   our team), and no longer searched on their own.
8. **Broad phrases in the active five:** "blog posts", "landing pages", "LinkedIn
   posts", "product launches", "small business", "fundraising", "cost cutting",
   "pricing strategy", "product reviews".
9. **The X AI group's bare `agent`: fixed in #646.** It also matched travel,
   real-estate and support agents. The group is now `(AI OR ChatGPT OR Claude OR LLM)`
   in all 93 X queries.
10. **Governance's domain-level terms** (government, public sector, courts and others)
    sit in no group, so its group counts would be incomplete. Move them into its
    groups before Governance is switched on.
11. **Quota.**
    - **X:** since #646 the cap is 110, for the active five's 21 queries × 5 pages
      (105 requests), so a new X query is capped until the cap rises.
    - **Per run:** a weekly run spends up to 110 X and 40 Reddit requests from the
      RapidAPI quota the model fetches share.
    - **The first dry run** (2026-11-20, on #646's contract) used 105 X and 35 Reddit.
      Its counts are on #646.

**From the #646 review** (Personal & Everyday Life, active since #646; the team's to
tune):

12. **"self-learning" is also an AI phrase.** "self-learning algorithm / agents / AI"
    are common in AI research and tool news. A post like that names an AI term too, so
    it would count as Personal. Make it ambiguous with a learner's context (learn,
    course, study, skill, language, myself), or exclude
    `\bself-learning (AI|model|system|agent|algorithm)s?\b` in **Personal's own**
    `exclude_phrases`, not `global_exclude_phrases`: a domain's exclusions only remove
    text before that domain's terms are matched, while the global ones also apply
    before AI terms are found, so there it would remove "AI" from "self-learning AI"
    for every domain (anooj, #648 review).

    **Done in iai-12** (#700, anooj's ruling, 2026-11-30): "self-learning" is now one
    of Personal's `ambiguous_terms`, counted only with a study word near (course,
    student, tutor, homework, exam, studying, self-study, "learn a language",
    "language learning"). On the stored posts that day it went from 132 kept posts to
    8. Of those 8, about 5 read as learning on one's own and 2 as the AI sense let in
    by "course" ("a course on building self-learning agents", "course correction").
    Those 2 are left for the first-run reading list.
13. **"mental health" and "health questions" bring the most sensitive posts in the
    collection.** They reach six platforms: "mental health" is Personal's first search
    on Reddit, Hacker News, dev.to, Bluesky and GitHub (`mental health llm`), and both
    keywords are in one of its grouped X queries. They bring people's own accounts of
    using chatbots for therapy, and news about AI and mental-health harms. The page
    shows counts only, but `iai_item.body` stores that text in the shared database, so
    point 5's retention question is most pressing here.

    **Decided for the test run** (anooj, 2026-11-20): both keywords and their queries
    are removed from Personal, and its X groups are rebuilt so each still clubs 5 or
    more keywords (in the observer PR). **Before they come back:** (a) no stored `body`
    for Personal items beyond what `--relabel` needs, or (b) a retention limit for the
    lane.
14. **A failed search must not read as "found nothing".** In the first dry run
    (2026-11-20), GitHub's 9 searches (401, an invalid local token) and 4 of dev.to's
    14 (429, rate limited) showed as `ok` with 0 items, because the runners read no
    failure from the adapters. **Fixed in #648:** `harvest.failure_of` reads each adapter's record
    (`http_errors`, `rate_limited`, `empty_response`), and such a search is marked
    `error` with the reason, keeping any items the pages that answered gave. A real
    zero result (the site answered, nothing matched) stays `ok` (rule 4).

---

## 11. Open points

- **Governance scope: decided** (anooj, #644 review). It covers the public sector's
  use of AI **and** AI policy and governance practice, as two groups since #645.
- **First-harvest lookback** (`run.window_days`, 365 to start).
- **Domain feed lists.** Add feeds to `contract/sources.yaml` `feeds:` (each needs a
  terms ruling), then list them per domain.
- **Vendor case studies:** whether to count them separately within `use_case`.

---

## 12. Verification

- **`tests/test_industry_ai.py`:**
  - the fixture cases (prompt tips → `how_to`; deployment and pilot → `use_case` with
    stage; "prompt engineering", `.ai`, "artificial insemination", trading-bot spam,
    sign-up ad, hiring, "AI governance");
  - cross-platform link dedupe; repeated posts; two domains; the unconfirmed bucket;
    the window;
  - the request cap; strict config;
  - a database round trip through the page builder that checks no text leaks.
- **Repo guards:** lane boundary, migrations, column states, API fields, routes, SEO
  files, CSS classes, Admin surfaces, script encoding.
- **End to end:** a dry run, then a capped run on the shared database. Compare the
  run log, the page and direct SQL counts.

---

## 13. After merge: what the team does next

**There are no prompts to adjust:** this version uses no LLM. Everything below is
configuration and running.

### 1. Set up

- **Run the migration on the shared database straight after merge, in the order
  agreed on #644** (`python -m collect.cli db migrate`), and announce it.
  - `db migrate` applies **every** pending migration. #640's content-workspace
    migration (`20261119T1200`) was deliberately left unapplied, and it needs
    `python -m judge.content_workspace seed --development-write` straight after.
  - So either both run together with that seed, announced on both PRs, or this one
    waits.
- **Create the lane's summary issue and set the repository variables:**
  - `INDUSTRY_AI_ISSUE`: that issue's number. **Done 2026-11-24: #657**;
  - `INDUSTRY_AI_ENABLED`: **leave unset (off)** until the tuning below is done.
- **Do NOT set `RAW_STORE_REMOTE=postgres` for this lane** (#656). Its raw search
  pages carry every post's full text and would stay in `raw_blob` for good;
  `scripts/run_industry_ai.py` builds its store with `remote=None` whatever the
  environment says. (This line used to say the opposite.)
- **AI Watch by hand while it is off in the contract:** the workflow's `watch` box
  runs the AI Watch step (`--watch-only`) even while `watch.enabled` is false,
  without switching it on for the schedule. One run never writes both arms (#760).
- **Confirm the RapidAPI keys** (Reddit, X) are in the repository secrets.

### 2. Fill the config (`contract/industry_ai.yaml`)

- **Queries per domain per platform:**
  - Reddit: subreddits plus searches;
  - X: searches;
  - GitHub: narrow searches;
  - Hacker News, dev.to, Bluesky: searches.
- **Feed lists per domain.** Each feed needs a terms ruling in `contract/sources.yaml`
  first.
- **Terms, context terms and excluded phrases**, including the Governance scope
  (§11), and the tuning notes in §10.
- **Patterns:** spam, ad, hiring, promo and type patterns.
- **Run settings:** `window_days` and `max_requests` per platform, which keeps
  RapidAPI spend capped.
- **Every change goes through a PR**, since the file is under `contract/`. After it
  merges, run `--relabel`.

### 3. Run and check

- **Dry run first**, then a small capped real run for one domain, then all five.
- **Prune** queries that return nothing.
- **Do the sample check (§7)**, record the rates on the lane's issue, tune the rules,
  and run `--relabel`.
- **Compare the page's counts with direct database counts.**

### 4. Turn it on

- **Set `INDUSTRY_AI_ENABLED`** for the weekly schedule, only after the sample check.
- **Watch RapidAPI usage.** This lane shares the monthly quota with the model fetches.

### 5. Rules for whoever tunes it

- **Change the YAML, not the code.**
- **Never put Reddit or X text on a public page.** The page is signed-in and
  counts-only.
- **No LLM step without a separate decision** (§9).
- **Anything that spends beyond the caps is announced first.**
