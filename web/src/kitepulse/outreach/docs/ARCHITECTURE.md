# Kite Pulse Outreach — Architecture

Written 2026-11-06 from `Outward Marketing Strategy.md` (4 Nov 2026).
**Status: design only. Nothing here is built.**

This is the technical design for the strategy's six agents: what runs where,
what is stored, which steps call a model, which steps are plain code, and what
a person decides. The strategy says *what* and *why*. This document says
*how*.

---

## 1. Scope and the one rule

The system **finds** public threads where people ask about problems Kite Pulse
solves, **shortlists** them, **drafts** a disclosed, helpful reply, and
**shows** that draft to a team member. The team member edits it, approves it
and **posts it by hand from their own account**.

> **No component holds a posting credential.** The system only reads from
> forums. Posting is a person copying text into a browser. This is a property
> of the design, not a setting: if no write token exists, no bug and no
> prompt injection can post.

Not in scope: Kite Pulse's product code, the SEO site build
(`web/src/kitepulse/docs/ARCHITECTURE.md`), and MIB's evidence pipeline.
Outreach shares the app's shell, sign-in, admin and spend ledger with MIB. It
shares **no evidence tables**: it never writes `document`, `claim` or
`thread_context`, and MIB never reads outreach tables.

---

## 2. Constraints this design inherits

| # | Constraint | Source | What it means here |
|---|---|---|---|
| C1 | **A model may propose, never decide.** A new model-calling stage needs a recorded agreement. | `CLAUDE.md` rule 2 | Outreach is a new caller (stage `outreach`). It needs the same agreement the blog generator (#508) got **before the Shortlister or Reply Writer runs**. Phase 1 (section 9) needs no model and can start without it. |
| C2 | Every model call is a `spend_ledger` row at OpenRouter's reported cost. | rule 2, `judge/spend_ledger.py` | Add `STAGE_OUTREACH` to `RECORDED_STAGES`, with its own daily cap, outside `EXTRACTION_DAILY_BUDGET_USD`. |
| C3 | An unmeasured check ships as a weight, not a gate. | rule 8 | The model's relevance label **orders** the review list. It does not remove threads from it (section 5.2). |
| C4 | Official APIs and public feeds only; identifying User-Agent. | Stack decisions | Each source uses its documented API. No scraping, no logged-in browsing, no search-engine scraping. |
| C5 | Config in versioned YAML, not code. | rule 5 | Queries, community allowlist, approved claims, pace limits are YAML files in the outreach package (section 4), **not** in `contract/` (KP config stays out of `contract/`, SEO architecture §3.3). |
| C6 | ~~Migrations live in `contract/migrations/` and get two eyes.~~ | `CLAUDE.md` | **Superseded 2026-11-09:** outreach has its own database (section 6), so its migrations live in `outreach/migrations/`, applied by `setup_db.py` with their own ledger. They are not a `contract/` change. |
| C7 | Product claims come from MSoT Section 1 only. | SEO architecture §2.3 | The Reply Writer's approved-claims list is built from MSoT Section 1. The MSoT's "Website corrections" become refused phrasings. |
| C8 | Disclosure is mandatory. | Strategy, "ground rule"; FTC / ASCI | A code check refuses any draft without a disclosure line. The reviewer cannot approve it without one either (section 5.4). |

---

## 3. System overview

```
                       config/*.yaml  (queries · communities · claims · pace)
                                 │
   ┌─────────────────────────────┼─────────────────────────────────────────┐
   │  BACKEND (Python, cron)     ▼                                         │
   │                                                                       │
   │  1 FINDER ──────► kp_outreach_thread   (status: found)                │
   │  plain code        one row per thread, deduped on (source, ext_id)    │
   │                         │                                             │
   │                         ▼                                             │
   │  2 SHORTLISTER                                                        │
   │    a. code filters  ── age · open · allowlisted community ·           │
   │                        not already answered by us · pace cap          │
   │    b. model         ── PROPOSES: problem label, relevance (H/M/L),     │
   │       (DeepSeek V4     best article slug, one-line reason             │
   │        Flash)                                                         │
   │    c. code          ── verifies slug exists & is public; orders list  │
   │                         │                    (status: shortlisted)    │
   │                         ▼                                             │
   │  3 REPLY WRITER                                                       │
   │    a. model         ── PROPOSES a draft                               │
   │    b. REPLY CHECK   ── code: disclosure · ≤1 product mention ·        │
   │       (code only)      claims ⊂ approved list · links ⊂ allowed ·     │
   │                        no refused phrasing · length                   │
   │                      fail → retry once, then status: draft_refused    │
   │                         │                    (status: drafted)        │
   └─────────────────────────┼─────────────────────────────────────────────┘
                             ▼
   ┌───────────────────────────────────────────────────────────────────────┐
   │  4 REVIEW SCREEN   Admin → Kite Pulse Outreach                        │
   │    thread · draft · edit box · Approve / Skip                         │
   │    edited text re-runs the REPLY CHECK before Approve is enabled      │
   │                         │                                             │
   │    PERSON copies the reply, posts it from their own account,          │
   │    pastes the posted URL back  ──►  kp_outreach_reply (posted)        │
   └─────────────────────────┼─────────────────────────────────────────────┘
                             ▼
   5 ARTICLE SHARER  (same draft → check → review path, different source)
   6 REPORTER        plain code: re-reads posted replies via the same APIs,
                     reads UTM clicks from site analytics, weekly summary
```

Every arrow into the review screen is a **proposal**. The only transitions to
`approved` and `posted` are made by a signed-in person.

---

## 4. Where the code lives

Everything lives under `web/src/kitepulse/outreach/`, **one folder per
platform**, each run as a script by its path (the way
`web/src/kitepulse/shared/import_sheet.py` is).

```
web/src/kitepulse/outreach/
├── docs/                             strategy, this document
├── common/                           shared by every platform folder
│   ├── thread.py                     the Thread record, statuses, drop reasons, flags
│   ├── filters.py                    the code filters (5.2a)
│   ├── config.py                     loads a platform's config/*.yaml, no defaults in code
│   ├── text.py                       HTML → plain text
│   ├── match.py                      phrase matching in code (whole words), for unsearchable sources
│   └── http.py                       GET-only, paced client that obeys robots.txt
├── hackernews/                       BUILT 2026-11-06 (phase 1 Finder)
│   ├── find.py                       py -3.12 web/src/kitepulse/outreach/hackernews/find.py
│   ├── finder.py                     search → deduplicate → filter
│   ├── client.py                     GET-only calls to Algolia HN Search
│   ├── parse.py                      API hit → Thread
│   └── config/
│       ├── queries.yaml              search phrases per problem
│       ├── communities.yaml          vendor-reply policy and a link to the rules
│       └── pace.yaml                 max thread age, team accounts
├── discourse/                        BUILT 2026-11-06 (phase 1 Finder, same shape)
│   ├── find.py                       py -3.12 web/src/kitepulse/outreach/discourse/find.py
│   ├── finder.py                     list this week's topics → match phrases → filter
│   ├── client.py                     GET-only, checked against each forum's robots.txt
│   ├── parse.py                      listing topic → Thread
│   └── config/                       communities.yaml has one entry per forum
├── devto/                            BUILT 2026-11-06 (phase 1 Finder, same shape)
│   ├── find.py                       py -3.12 web/src/kitepulse/outreach/devto/find.py
│   ├── finder.py                     each tag's week → deduplicate → match phrases → filter
│   ├── client.py                     Forem API; fails if dev.to ignores the tag or date filter
│   ├── parse.py                      listing article → Thread
│   └── config/                       tags.yaml lists the tags read, with measured volumes
├── github/                           BUILT 2026-11-06 (phase 1 Finder, same shape)
│   ├── find.py                       py -3.12 web/src/kitepulse/outreach/github/find.py
│   ├── finder.py                     search each phrase → confirm in code → deduplicate → filter
│   ├── client.py                     GraphQL queries only (the one POST in outreach), KP_GITHUB_TOKEN
│   ├── parse.py                      search node → Thread
│   └── config/                       one community entry for all of GitHub
├── reddit/                           BUILT 2026-11-10 (phase 1 Finder, same shape as discourse/)
│   ├── find.py                       py -3.12 web/src/kitepulse/outreach/reddit/find.py
│   ├── finder.py                     list each subreddit's week → match phrases (titles) → filter
│   ├── client.py                     RapidAPI reddit34, GET only, MIB's RAPIDAPI_KEY (shared quota)
│   ├── parse.py                      listing post → Thread
│   └── config/                       communities.yaml has one entry per subreddit
├── x/                                to build, same shape
│
│   to build in phase 2 and 3, location to settle then (see below):
├── writer                            Reply Writer (5.4a)
├── articles, sharer, reporter        article index, Article Sharer, Reporter
├── api                               FastAPI router, mounted under /admin/outreach
├── OutreachPanel.jsx, outreach.css   Admin → Kite Pulse Outreach (review screen)
└── claims.yaml, disclosure.yaml      approved product sentences, disclosure lines

├── common/db.py                      connect to the outreach database; refuses MIB's
├── common/store.py                   every Finder inserts its threads into kp_outreach_thread
│                                     (new only; a known thread is never overwritten).
│                                     --no-db skips it; a --phrase run never writes
├── common/spend.py                   phase-2 model spend: record a call, daily cap (UTC)
├── config/claims.yaml                approved product sentences, refused phrases, disclosure
│                                     line (from the MSoT, 2026-10-28; product owner review pending)
├── config/reply_rules.yaml           the REPLY CHECK's links and lengths per source
├── reply_check.py                    the REPLY CHECK (5.4b), plain code. BUILT 2026-11-09;
│                                     ADVISORY in phase 1 (review screen "Check my reply",
│                                     POST /admin/outreach/threads/{id}/check), not a gate
├── shortlist.py                      the SHORTLISTER (5.2). BUILT 2026-11-09.
│                                     py -3.12 web/src/kitepulse/outreach/shortlist.py --limit N
│                                     (--dry-run prints the prompt and the counts, sends nothing)
├── config/shortlist.yaml             model, limits, the set-aside rules (with their measurement)
├── prompts/shortlist/                system.md, user.md, tool.json: every word the model is sent;
│                                     the hash of the three is each row's prompt_version
├── common/llm.py                     one forced tool call to OpenRouter; cost as reported or NULL.
│                                     The one POST to a model provider (guard test pins it)
├── common/match.py: span()           fewest words holding a phrase (the words_far_apart rule)
├── spend_report.py                   py -3.12 web/src/kitepulse/outreach/spend_report.py
├── kp_review.py                      phase-1 review queue: list, skip, mark posted, reopen
├── setup_db.py                       py -3.12 web/src/kitepulse/outreach/setup_db.py
├── migrations/<ts>_*.sql             the outreach database's tables (section 6)

var/outreach/                         Finder output today (gitignored)
tests/test_kp_outreach_*.py                   checks, filters, no-posting guard
```

**Why not `collect/`.** `collect/adapters/` already search Reddit, HN, dev.to,
GitHub Discussions, Discourse and X, but every adapter's job ends in a
`document` row for MIB's evidence corpus. Outreach must not write there
(section 1). No outreach folder imports anything from `collect/` except
`collect.config` for the User-Agent, and `tests/test_kp_outreach_guards.py`
enforces that, and the no-posting rule, over every folder (section 10).

**How the backend reaches this folder (decided 2026-11-09, phase-1 review
screen).** `judge/app.py:_kp_review` APPENDS this folder to `sys.path` (never
prepends, so it cannot shadow a board module) and imports `kp_review.py`, which
fails if `common` resolved anywhere else. The routes are
`/admin/outreach/threads` (GET) and `.../{id}/skip`, `/posted`, `/reopen`
(POST), all behind the app-wide token gate, all on outreach's own database,
never `_conn()`. The panel is `web/src/kitepulse/admin/OutreachPanel.jsx`,
section `kite-outreach` of the Kite Pulse project in Admin.

**Hooks outside these folders** (keep to three, as the SEO site did):

| File | Change |
|---|---|
| `judge/app.py` | `app.include_router(outreach_router, prefix="/admin/outreach")` behind the existing admin auth |
| `judge/spend_ledger.py` | `STAGE_OUTREACH = "outreach"`, added to `RECORDED_STAGES` and `STAGE_LABELS` |
| `web/src/routes/Admin.jsx` | "Projects" group: Kite Pulse Outreach |

---

## 5. Components

### 5.1 Finder (plain code)

| | |
|---|---|
| **Runs** | Once a day (decided 2026-11-10, aloysiuspellissery; was every 4 hours). Each run re-reads the 7-day window, so every 4 hours would read each week six times over; on Reddit that is roughly 150-300 RapidAPI calls a run (estimated; 32 measured for r/ClaudeCode alone). No scheduler exists yet: each Finder's `find.py` is run by hand |
| **Input** | `queries.yaml`: each problem has phrases per source, e.g. problem `claude-limits` → `"hit my claude limit"`, `"claude code usage limit"`, `"5 hour limit claude"` |
| **Does** | Calls each source's search API for posts from the last 7 days; normalises to `Thread {source, ext_id, community, url, title, body, author, created_at, is_open, reply_count}`; upserts on `(source, ext_id)` |
| **Output** | `kp_outreach_thread` rows, `status='found'`, `matched_problem`, `matched_phrase` |
| **Model** | None |

Source notes (each is an open item in section 11 until confirmed):

| Source | API | Note |
|---|---|---|
| Reddit | RapidAPI `reddit34` `/getPostsBySubreddit?sort=new`, phrases matched in code | **Built 2026-11-10** (aloysiuspellissery), not the planned Data API. Uses MIB's `RAPIDAPI_KEY`, so it spends the board's monthly quota and shares its per-minute limit (paced at 20/min against MIB's 25; 429 at 32). The 2026-11-06 skip was for exactly this shared key; accepted rather than resolved. **Not search**: `/getSearchPosts` has no phrase operator (1 of 22 NEW and 0 of 22 TOP-week results held `claude code usage limit`, 2026-11-10) and takes `time` only with TOP. **Titles only**: neither endpoint sends `selftext`. First run, r/ClaudeCode: 650 posts in the week, 27 pages, 18 matched. Subreddits in `reddit/config/communities.yaml`, all `pending_review`. **Terms open**: MIB's `reddit-via-rapidapi` ruling covers internal development, not marketing. Decision 2 below chose RapidAPI only (2026-11-11), which settles the API but not this terms question. |
| Hacker News | Algolia HN Search | Free, no key |
| dev.to | Forem API `/api/articles?tag=<tag>&top=7&per_page=1000`, phrases matched in code | Free, no key. robots.txt disallows `/search?q=*` and the API has no text search, so each tag's week is listed (paged until a page is short) and title + description matched. Tags in `devto/config/tags.yaml`. Built 2026-11-06 |
| GitHub Discussions | GraphQL `search(type: DISCUSSION)`, `"<phrase>" in:title,body created:>=<date>`, hits confirmed in code | Kite Pulse's own `KP_GITHUB_TOKEN` (fine-grained, public read-only), never MIB's `GITHUB_TOKEN`; GitHub counts a personal token's limit per account, so use a different account to keep MIB's budget separate. Quoted phrases: 73 vs 268 unquoted for `usage limit` in one week. Pages of 25 (100 with body text exceeded GitHub's resource limit). Built 2026-11-06 |
| Developer forums | Discourse `/latest.json?order=created`, phrases matched in code | Per forum; listed in `discourse/config/communities.yaml`. **Not `/search.json`**: every forum checked disallows `/search` in robots.txt (2026-11-06), so the Finder pages through the week's newest topics and matches title + excerpt. Built 2026-11-06 |
| X | X API v2 search | Paid tier. Leave off until the cost is agreed. |
| Stack Overflow / Stack Exchange | API 2.3 `/search/advanced`, `/questions?tagged=` | **Measured, not built (2026-11-09).** Free, no key (300 requests/day per IP), robots.txt is a 404 (no rules). Too quiet to be worth a Finder: all of stackoverflow.com received 289 new questions in the 7 days to 2026-11-09. In that week, tags `claude`, `claude-code`, `anthropic`, `openai-api` and `cursor-ide` had 0 questions each; `claude-code` had 1 in 90 days. Phrase search over the same week: `usage limit` 2, `claude code` 1, `claude limit` 0, `token cost` 0. For comparison, GitHub Discussions had 73 for quoted `usage limit` in one week (2026-11-06). The AI-specific sites are small too: ai.stackexchange.com 6 and genai.stackexchange.com 7 questions that week, on any topic. Re-measure before building. |

### 5.2 Shortlister

> **BUILT 2026-11-09, and how it differs from the plan below** (`shortlist.py`):
>
> - **Step a is split.** The Finders already apply the five gates at fetch
>   time. The Shortlister adds three checks of its own that **set a thread
>   aside without dropping it**: `too_old` (re-checked, a thread ages while it
>   waits), `hiring_thread`, and `words_far_apart` (no matched phrase has its
>   words within `closeness_window_words`). A set-aside thread stays in To
>   review, collapsed at the bottom, saying why (C3, rule 8). Measured on the
>   280 threads waiting on 2026-11-09: 190 set aside, 90 sendable; a hand read
>   of 20 set-aside threads found 17 right and 3 misses, all on Hacker News.
>   Numbers and method in `config/shortlist.yaml`.
> - **The thread's status does not change.** A shortlisted thread stays
>   `found`; the answer is a row in `kp_outreach_shortlist` (not the
>   `kp_outreach_proposal` table section 6 drew), one per thread per prompt
>   version. `kp_review.listing` orders To review by it, in six groups named in
>   words on the page: high, medium, not sorted yet, low, none, set aside.
> - **`reason` says why the thread fits the problem**, not why an article
>   answers it: there is no article index yet, so `article_slug` is always null.
> - **Spend is `kp_outreach_spend`, step `shortlist`** (decision #10), not
>   `spend_ledger`. First 10 calls, 2026-11-09: $0.0011 in all, $0.00006 to
>   $0.00016 each, about 1,050-1,180 tokens in and 115 out per call.
> - **The prompt was revised once after reading the first 5 answers**: two
>   dev.to tutorials were rated high, one about agents spending money and one
>   whose title was a question. The same 5 re-run under the revision all read
>   right. 5 is a spot check, not a measured error rate.

Three steps, in this order. **The model never sees a thread that code has
already ruled out, and code makes every keep/drop decision.**

**a. Code filters (gates; each one is a rule a person wrote, not a measured
classifier):**

| Filter | Rule | Drop reason stored |
|---|---|---|
| Age | `created_at` within `pace.yaml: max_thread_age_days` (default proposed: 7) | `too_old` |
| Open | Not locked/archived/closed per the API | `closed` |
| Community | `community` is in `communities.yaml` with `vendor_replies: allowed` | `community_not_allowed` |
| Already ours | No `kp_outreach_reply` posted in this thread; no team account (from `pace.yaml: team_accounts`) among its commenters | `already_answered` |
| Pace | The community's weekly cap not reached | `pace_cap` |

Dropped rows stay in the table with the reason (rule 6: an absence we caused
must not read as one we found). The review screen has a "Dropped" tab.

**b. Model proposal (DeepSeek V4 Flash, one call per thread that passed a):**
a tool-call schema with exactly these fields:

```
problem        one of the problem keys in queries.yaml, or "none"
relevance      high | medium | low
article_slug   one slug from the article index, or null
reason         ≤ 30 words: why this article answers this thread
```

The thread text is untrusted input. It goes in a delimited user message; the
model's only output channel is the schema above.

**c. Code verifies and orders:**

- `article_slug` must exist in the article index (5.3). An unknown slug
  becomes `null` and is flagged; it is never "corrected" to a near match
  (rule 12).
- Order within the review list: `high` before `medium` before `low`, then
  newest first. **`low` and `problem: none` are shown, collapsed, not
  dropped** (C3). If after a measured period reviewers skip, say, every `low`
  thread, that measurement is the evidence for turning it into a gate.

### 5.3 Article index (plain code)

The set of pages a reply may link to. Built from `web/src/kitepulse/shared/data/sheet.json`
(the Page Map) and the prototype registry in `web/src/kitepulse/shared/site.js`.

**A page is linkable only when it is live on the public Kite Pulse domain.**
Today every page is an internal preview behind sign-in (SEO architecture
phase 3 not done). So until the public site is live, the index is empty, and
the Shortlister proposes `article_slug: null` — the reply helps without a link.
That is a valid phase-1 and phase-2 state, not a failure.

Each index entry: `slug`, `public_url`, `title`, `problems` (which
`queries.yaml` problem keys it answers), `summary` (from the sheet).

### 5.4 Reply Writer and the REPLY CHECK

**a. Model proposal (DeepSeek V4 Flash).** Input: the thread, the chosen
article's title, URL and summary, the approved claims relevant to the
problem, the community's rules note, and the reviewer's chosen disclosure line.
Output schema: `body` (the reply text, markdown).

**b. REPLY CHECK (`checks.py`, no model).** Every rule is a pure function of
the text and the config. It runs on the model's draft **and again on the
reviewer's edited text**; Approve stays disabled until it passes.

| Check | Rule | Example refusal |
|---|---|---|
| Disclosure | Contains one of the lines in `disclosure.yaml` verbatim | `no_disclosure` |
| One mention | "Kite Pulse" (case-insensitive, any spacing/hyphen) appears ≤ 2 times: once in the disclosure, once at most in the body | `too_many_mentions: 3` |
| Claims | Every sentence that mentions Kite Pulse, other than the disclosure, matches a sentence in `claims.yaml: approved` (exact after whitespace normalisation) | `unapproved_claim: "Kite Pulse tracks cost for every tool"` |
| Refused phrasing | No phrase from `claims.yaml: refused` (from the MSoT's "Website corrections") | `refused_phrase: "Org Overview"` |
| Links | Every URL is either the chosen article's `public_url` (with UTM, 5.6) or a domain in `communities.yaml: allowed_link_domains` for that community; at most one Kite Pulse link | `link_not_allowed` |
| Numbers | Every number in digits appears in the thread text, in an approved claim, or in the article summary | `number_not_in_sources: 40%` |
| Length | Within the community's `max_reply_chars` | `too_long` |
| Answers first | The first Kite Pulse mention is not in the first paragraph | `pitch_first` |

The checks stop the drafts that break the ground rule. They **do not** check
that the answer is correct or helpful. That is the reviewer's job, and the
review screen says so (rule 4: a passed check must not read as a verified
answer).

On failure the writer retries once with the refusal reasons in the prompt; a
second failure stores `status='draft_refused'` with the reasons, visible to the
reviewer, who may still write a reply by hand.

### 5.5 Review screen (Admin → Kite Pulse Outreach)

Tabs: **To review** (drafted, ordered per 5.2c) · **Approved, not posted** ·
**Posted** · **Skipped** · **Dropped** · **Report**.

Each item shows: thread title, community, age, a link to the live thread, the
thread text, the model's `problem`/`relevance`/`reason` labelled *"suggested by
the model"*, the chosen article, the draft in an edit box, live REPLY CHECK
results, and the community's rules note.

Actions and what they record:

| Action | Who | Records |
|---|---|---|
| Approve | Signed-in admin | `approved_by`, `approved_at`, final text, check result. Only enabled when the check passes. |
| Copy | — | Copies the final text. The person posts it themselves. |
| Mark posted | The person who posted | `posted_url` (must be a URL inside the same thread on the same source — code-checked), `posted_by_account`, `posted_at` |
| Skip | Signed-in admin | `skip_reason` from a short list (not relevant, already answered, community wouldn't welcome it, draft not salvageable, other + note). These are the measurement for 5.2c and for the model upgrade decision in the strategy. |

Endpoints (`kitepulse_outreach/api.py`, all behind admin auth):

```
GET  /admin/outreach/items?status=drafted
GET  /admin/outreach/items/{id}
POST /admin/outreach/items/{id}/check      body: {text}   → check result
POST /admin/outreach/items/{id}/approve    body: {text}   → re-checks, then records
POST /admin/outreach/items/{id}/posted     body: {url, account}
POST /admin/outreach/items/{id}/skip       body: {reason, note}
GET  /admin/outreach/report?week=2026-W45
```

There is no endpoint that posts to a forum.

### 5.6 Measuring clicks

Each Kite Pulse link in an approved reply carries UTM parameters:
`?utm_source=<source>&utm_medium=community&utm_campaign=outreach&utm_content=<reply_id>`.
Clicks are read from the public site's analytics. **This depends on the public
site existing and having analytics** (SEO architecture phase 3), so until then
the Reporter shows clicks as *"not measurable yet"*, never as 0 (rule 6).

### 5.7 Article Sharer

Same path as the Reply Writer with a different input: a published article
instead of a thread. Draft types: dev.to / Hashnode / Medium cross-post (with a
canonical link to the original), a "Show HN" draft (only when an entry in
`sharer.yaml: releases` names a real release), and a newsletter pitch. Same
REPLY CHECK with type-specific limits; same review screen, own tab. Starts in
phase 3.

### 5.8 Reporter (plain code)

Weekly, Monday 06:00 UTC. For each `posted` reply it re-reads the reply via
the same source API: still visible or removed, score, replies to it. Plus UTM
clicks (5.6), skip reasons, and the most common `matched_problem` values.
Output: the Report tab and one `kp_outreach_report` row per week.

Every figure on the report states its population, e.g. *"12 replies posted
this week by 2 people, in 5 communities"*, not *"12 replies"* (rule 7). A
removed reply is a reported fact, shown prominently: it is the earliest
signal that a community does not welcome us.

---

## 6. Data model

**Outreach has its own database (decided 2026-11-09)**, named by
`KP_OUTREACH_DATABASE_URL`; locally `kite_pulse_outreach_local`, on the same
Postgres server as MIB's but a separate database. `common/db.py` never falls
back to `DATABASE_URL` and refuses any database holding an MIB table, read
from the open connection. `setup_db.py` creates the database (local hosts
only) and applies `migrations/*.sql` in order, each file and its
`kp_outreach_migration` ledger row in one transaction.

**Spend (decided 2026-11-09, decision #10):** this supersedes "shares the
spend ledger" in section 1. Every phase-2 model call is a row in
`kp_outreach_spend` in this database: step (`shortlist` | `draft`), model,
tokens, the cost OpenRouter reported (NULL when it reports none, never 0) and
the machine. `common/spend.py:check` runs before each call against
`OUTREACH_DAILY_BUDGET_USD` per UTC day, and also stops the day when a call had
no reported cost, since the total is then only a floor.
`py -3.12 web/src/kitepulse/outreach/spend_report.py` shows today against the
cap and the last 14 days. MIB's Admin → API usage does not show this spend.

**Built so far:** `kp_outreach_thread` only
(`migrations/20261109T0000_kp_outreach_thread.sql`). It has the Thread
record's columns, so `matched_problems`, `matched_phrases` and `flags` are
arrays where the sketch below has single values. The other tables arrive with
the phase that writes them. Prefix `kp_` stays, so a misdirected query is
obvious.

```sql
kp_outreach_thread
  id               bigserial PK
  source           text NOT NULL          -- reddit | hackernews | devto | github | discourse | x
  ext_id           text NOT NULL
  community        text NOT NULL          -- r/ClaudeAI, a forum host, a repo
  url              text NOT NULL
  title            text
  body             text                   -- as fetched; never published by us
  author           text
  created_at       timestamptz NOT NULL
  fetched_at       timestamptz NOT NULL
  matched_problem  text NOT NULL
  matched_phrase   text NOT NULL
  status           text NOT NULL          -- found | dropped | shortlisted | drafted |
                                          -- draft_refused | approved | posted | skipped
  drop_reason      text
  UNIQUE (source, ext_id)

kp_outreach_proposal                       -- the model's shortlist output, as proposed
  thread_id        FK → kp_outreach_thread
  problem          text, relevance text, article_slug text NULL, reason text
  slug_verified    boolean NOT NULL
  model            text NOT NULL, pipeline_version text NOT NULL, created_at

kp_outreach_draft                          -- every draft, including refused ones
  id, thread_id (or article_slug for sharer drafts), kind text  -- reply | crosspost | show_hn | pitch
  body             text NOT NULL
  check_passed     boolean NOT NULL
  check_failures   jsonb NOT NULL          -- [] when passed
  model            text NULL               -- NULL when a person wrote it
  pipeline_version text NOT NULL, created_at

kp_outreach_reply                          -- what a person approved and posted
  id, draft_id FK, thread_id FK
  final_body       text NOT NULL
  approved_by      text NOT NULL, approved_at timestamptz NOT NULL
  posted_url       text NULL, posted_by_account text NULL, posted_at timestamptz NULL
  skip_reason      text NULL, skip_note text NULL

kp_outreach_observation                    -- Reporter's re-reads
  reply_id FK, observed_at, visible boolean, score int NULL, reply_count int NULL,
  clicks int NULL                          -- NULL = not measurable, never 0

kp_outreach_report
  week text PK, body jsonb NOT NULL, created_at
```

Every column has a named reader (rule 9): the review screen reads thread,
proposal, draft and reply; the Reporter reads reply and observation; the
proposal's `relevance` and the reply's `skip_reason` together are the
measurement that decides whether `relevance` ever becomes a gate.

Retention: `body` of threads that were dropped or skipped is deleted after 30
days (we keep the URL and the reason). We store other people's posts only as
long as we need them to answer.

---

## 7. Models and cost

| Step | Model | Calls |
|---|---|---|
| Finder, filters, checks, Reporter | none | — |
| Shortlister (5.2b) | DeepSeek V4 Flash via OpenRouter | one per thread that passes the code filters |
| Reply Writer (5.4a) | DeepSeek V4 Flash | one per shortlisted thread, plus at most one retry |
| Article Sharer | DeepSeek V4 Flash | one per draft type per article |

- The model ID lives in `config/models.yaml`, so switching the Reply Writer to
  Claude Haiku 5.5 (the strategy's upgrade path) is a config change, compared
  for a week using the skip reasons.
- Every call goes through `llm.py` → OpenRouter → a `spend_ledger` row with
  stage `outreach` at OpenRouter's reported cost, shown in Admin → API usage.
- **Cap:** `OUTREACH_DAILY_BUDGET_USD`, separate from the extraction cap. When
  reached, the run stops and the screen says *"daily outreach budget reached"*;
  unprocessed threads wait, they are not dropped.

**Cost reference, an estimate, not a measurement of this system:** one forum
thread read by DeepSeek V4 Flash cost about $0.002 for a similar but longer
reading task (3 calls on one thread, measured 2026-08-19,
`docs/measurements/extraction-token-counts.md`). If, say, 50 threads a day
passed the code filters and 5 were drafted, that would be roughly
55–60 calls a day, on the order of $0.10/day. Replace this with the measured
`spend_ledger` total after the first week of phase 2.

---

## 8. Schedule

Cron plus the jobs table (stack decision; no workflow engine).

| Job | When | Needs a model |
|---|---|---|
| `find` | daily (was every 4 h; changed 2026-11-10, see 5.1) | no |
| `shortlist` | after each `find` | yes (phase 2+; phase 1 runs filters only) |
| `draft` | after each `shortlist` | yes |
| `daily-list` | 08:00 IST | no — phase 1's emailed/Slack list of shortlisted threads |
| `report` | Monday 06:00 UTC | no |
| `retention` | daily | no |

---

## 9. Rollout, mapped to components

| Phase | Runs | Model calls | Prerequisites |
|---|---|---|---|
| **1. Find** | Finder, code filters, minimal review screen (thread + Skip/Mark posted, no draft), which is the daily list (decision 8) | **none** | Migration merged and applied; source API access (Reddit via RapidAPI, decision 2); `communities.yaml` written by a person who has read each community's rules |
| **2. Draft** | + Shortlister model step, Reply Writer, REPLY CHECK, full review screen | yes | **Rule-2 agreement for stage `outreach`** recorded in `CLAUDE.md`; `claims.yaml` built from MSoT §1 and reviewed by the product owner; spend stage added |
| **3. Share & report** | + Article Sharer, Reporter with clicks | yes | Public Kite Pulse site live with analytics (SEO phase 3); article index non-empty |

Phase 1 is useful on its own and needs no model, no agreement and no public
site. It also produces the first measurement: which communities and problems
the team actually replies to.

---

## 10. Tests that guard the design

| Test | Guards |
|---|---|
| `test_kp_outreach_cannot_post.py` | AST/grep over `kitepulse_outreach/`: no call to any posting endpoint (Reddit `/api/comment`, `/api/submit`, X `POST /2/tweets`, GitHub `addDiscussionComment`, dev.to `POST /articles`), no write-scope OAuth request |
| `test_kp_outreach_does_not_write_evidence.py` | No import of `collect/` writers; no SQL touching `document`, `claim`, `thread_context` |
| `test_kp_outreach_checks.py` | Each REPLY CHECK rule with a passing and a refused example; the edited-text path re-runs the check |
| `test_kp_outreach_filters.py` | Each code filter; dropped rows keep their reason |
| `test_kp_outreach_spend.py` | Every model call writes a `spend_ledger` row with stage `outreach`; the cap stops the run |
| `test_kp_outreach_unknown_slug.py` | An article slug not in the index becomes `null` and flagged, never a near match |

---

## 11. Decisions needed

| # | Decision | Who | Blocks |
|---|---|---|---|
| 1 | Rule-2 agreement for a new model stage `outreach` (propose-only, person approves, code checks, spend recorded) | Both MIB engineers | Phase 2 |
| 2 | ~~Reddit Data API: apply for commercial read access~~ Decided 2026-11-11 (aloysiuspellissery): **RapidAPI only**; no application for official access. The Reddit Finder therefore depends on an unofficial third-party reseller: if RapidAPI `reddit34` stops, changes its terms or its quota, the Reddit source stops with it. Whether MIB's `reddit-via-rapidapi` terms ruling covers marketing use is NOT settled by this (section 5.1). | — | — |
| 3 | X API: pay for search access, or leave X out | Product owner | X source |
| 4 | Who reviews and posts, from which accounts; list them in `pace.yaml: team_accounts` | Product owner | Phase 1 |
| 5 | The first `communities.yaml`: which communities, each checked against its own self-promotion rules | Reviewer(s) | Phase 1 |
| 6 | The approved-claims list (from MSoT §1) and the disclosure wording | Product owner | Phase 2 |
| 6a | ~~Disclosure wording~~ Decided 2026-11-09 (aloysiuspellissery): every reply carries the line **`Disclosure: I work on Kite Pulse`**, matched by the REPLY CHECK with any trailing punctuation. The claims list is still open. | — | — |
| 7 | ~~`OUTREACH_DAILY_BUDGET_USD` value~~ Decided 2026-11-09 (aloysiuspellissery): **$0.10 a day**. This equals the section 7 estimate (an extrapolation, not a measurement), so a busy day may reach it and leave threads waiting for the next day; revisit after the first week's measured spend. In `.env.example`; read by `common/spend.py:daily_budget`, no default. | — | — |
| 8 | ~~Phase-1 daily list delivery: email, Slack, or the admin screen only~~ Decided 2026-11-11 (aloysiuspellissery): **the admin screen only**. Nothing is emailed or posted to Slack; the review screen is the daily list, opened when a person chooses. Revisit with the scheduler: until Finders run on a schedule, a pushed list would have nothing new to send. | — | — |
| 9 | ~~Proposed migration (section 6) reviewed as a `contract/` change~~ Resolved 2026-11-09: outreach has its own database and migrations (section 6) | — | — |
| 10 | ~~Where phase-2 model spend is recorded~~ Decided 2026-11-09 (aloysiuspellissery): outreach's own `kp_outreach_spend` table (`migrations/20261109T1800_kp_outreach_spend.sql`), cap checked by `common/spend.py`, read by `spend_report.py`. Not in MIB's `spend_ledger`, so not in Admin → API usage; this supersedes C2 and the `judge/spend_ledger.py` hook in section 4. | — | — |

---

## 12. Risks

| Risk | Mitigation |
|---|---|
| A reply gets an account banned or the product named as a spammer | No auto-posting (no write credentials); community allowlist; pace caps; disclosure check; removed replies shown first in the report |
| Prompt injection in a thread steers the draft | Thread text is delimited untrusted input; output is schema-only; REPLY CHECK constrains claims, links and mentions; a person reads every draft |
| A draft states a product fact Kite Pulse does not have | Claims check against MSoT §1 sentences; refused phrasings from the MSoT corrections |
| A draft is wrong about the person's actual question | Not checkable by code; the review screen says so; skip reasons measure it |
| Reviewers rubber-stamp | Approve requires the check to pass on the final text; the report shows approvals per reviewer and edit rate (draft vs final) |
| "No clicks" read as "no interest" before the site exists | Clicks are NULL and shown as *"not measurable yet"* until analytics exist |
| Storing other people's posts longer than needed | 30-day deletion of thread bodies we did not answer |
| Outreach spend hides inside extraction spend | Own ledger stage and own cap |
