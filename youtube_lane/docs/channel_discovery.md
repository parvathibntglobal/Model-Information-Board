# Channel Discovery

**Branch:** V.1.0
**Audit Reference:** `docs/ai_pis/youtube-pipeline-audit.md` §1, §7, §9
**Last Updated:** 2026-03-05

---

## Overview

Channel discovery is the process by which the system finds new YouTube channels worth subscribing to. Before this system existed, channels could only enter the pipeline if they happened to appear organically in the home feed or subscription feed. The discovery system adds three proactive mechanisms on top of that, plus automated trust maintenance and a human-review suggestions flow.

---

## How a Channel Enters the System

A channel row is created in the `channels` table through any of the following paths:

| Source | How | Fields populated |
|--------|-----|-----------------|
| Subscription collector (Playwright) | Scrapes your YouTube subscriptions page | Full metadata — name, handle, custom_url, thumbnail, subscribers, description |
| Subscription feed collector | Video seen in subscription feed | name, handle, custom_url, thumbnail, subscribers |
| Home / AI / New-to-you collector | Video seen in home recommendations | name, handle, custom_url, thumbnail, subscribers |
| Keyword monitoring collector | Video returned by keyword search | name, custom_url |
| RapidAPI search client | Video returned by RapidAPI video search | name, custom_url |
| Manual admin API | Human adds channel explicitly | Full metadata |
| Transcription pipeline | FK stub created so transcript can reference channel | yt_channel_id only |
| **T4-1 keyword→channel discovery** | RapidAPI channel search per keyword | yt_channel_id, name, subscribers_est |
| **T4-2 related-channel graph traversal** | RapidAPI channel/about featured list | yt_channel_id, name, notes (source channel) |
| **T4-9 zero-overlap seeding** | RapidAPI channel search with seed queries | yt_channel_id, name, notes |

All paths use `ON CONFLICT (yt_channel_id) DO NOTHING` or `DO UPDATE` — no duplicate rows are created.

---

## The Three Discovery Mechanisms

### T4-1 — Keyword → Channel Discovery

**File:** `src/jobs/keyword_channel_discovery_cron.py`
**Cron key:** `keyword_channel_discovery_weekly` (runs every Sunday at 05:00)
**Enable:** `ENABLE_KEYWORD_CHANNEL_DISCOVERY=1` (default off)
**Limit:** `KEYWORD_CHANNEL_DISCOVERY_LIMIT` — max channels per keyword (default 5)

**What it does:**
Takes every active `primary` or `secondary` keyword from the `relevance_keywords` table (filtered by `source_scope IN ('all', 'youtube_search')`, ordered by `weight DESC`) and searches YouTube for *channels* — not videos — that cover that topic. Any channel not already in the database is upserted and linked to the keyword via `keyword_channel_targets`.

**RapidAPI call:**
```
Endpoint: GET https://yt-api.p.rapidapi.com/search
Params:
  query    → keyword text from relevance_keywords
  type     → "channel"
  sort_by  → "relevance"
  hl       → "en"
  gl       → "US"
Headers:
  x-rapidapi-key  → RAPID_API_KEY / RAPIDAPI_KEY
  x-rapidapi-host → yt-api.p.rapidapi.com
```

**DB writes:**
- `channels` — `INSERT (yt_channel_id, name, subscribers_est) ON CONFLICT DO NOTHING`
- `keyword_channel_targets` — `INSERT (keyword_id, yt_channel_id) ON CONFLICT DO NOTHING`

**Flow:**
```
Load active keywords (primary/secondary, source_scope=all/youtube_search)
  └─ For each keyword
       └─ RapidAPI /search?type=channel&sort_by=relevance  (1 API call)
            └─ For each result in full response (no client-side limit)
                 ├─ Upsert into channels (DO NOTHING if exists)
                 └─ Link keyword → channel in keyword_channel_targets
```

---

### T4-2 — Related-Channel Graph Traversal

**File:** `src/jobs/related_channel_discovery_cron.py`
**Cron key:** `related_channel_discovery_weekly` (runs every Sunday at 06:00)
**Enable:** `ENABLE_RELATED_CHANNEL_DISCOVERY=1` (default off)
**Limits:**
- `RELATED_CHANNEL_DISCOVERY_LIMIT` — max trusted channels to traverse per run (default 20)
- `RELATED_CHANNEL_PER_CHANNEL_LIMIT` — max featured channels to extract per source (default 10)

**What it does:**
Takes channels already tagged `trusted` or `reliable` (ordered by `channel_scores.total_score DESC`) and asks the RapidAPI `/channel/about` endpoint what channels that creator has chosen to feature on their page. Those featured channels are upserted as new unsubscribed candidates. The logic is: if a channel you already trust endorses another channel, it is a warm signal worth investigating.

**RapidAPI call:**
```
Endpoint: GET https://yt-api.p.rapidapi.com/channel/about
Params:
  id  → YouTube channel ID of the trusted source channel (e.g. UCxxxxxx)
Headers:
  X-RapidAPI-Key  → RAPID_API_KEY / RAPIDAPI_KEY
  X-RapidAPI-Host → yt-api.p.rapidapi.com
```

Response fields used: `featuredChannels` or `relatedChannels` — a list of `{channelId, title}` objects.

**DB writes:**
- `channels` — `INSERT (yt_channel_id, name, is_subscribed=FALSE, notes) ON CONFLICT DO UPDATE SET name=COALESCE(existing, new), updated_at=NOW()`
- `notes` field records: `"Discovered via related-channel traversal from {source_channel_id}"`

**Flow:**
```
Load trusted/reliable channels ordered by total_score DESC (up to RELATED_CHANNEL_DISCOVERY_LIMIT)
Load existing channel IDs (to detect genuinely new ones)
  └─ For each trusted channel
       └─ RapidAPI /channel/about?id={channel_id}
            └─ Read featuredChannels / relatedChannels list
                 └─ For each featured channel (up to RELATED_CHANNEL_PER_CHANNEL_LIMIT)
                      ├─ Skip if already seen this run or is the source itself
                      └─ Upsert into channels with note referencing source channel
```

---

### T4-9 — Zero-Overlap Channel Seeding

**File:** `src/jobs/keyword_performance_cron.py` → `seed_zero_overlap_channels()`
**Cron key:** Part of `keyword_performance_weekly` (runs every Sunday at 03:00)
**Enable:** `ENABLE_CHANNEL_SEEDING=1` (default off)

**What it does:**
Runs three hardcoded seed queries against the RapidAPI channel search and picks up any channel not already in the database. Unlike T4-1 (which is anchored to your existing keywords) and T4-2 (which is anchored to your existing trusted channels), this mechanism deliberately starts from scratch — its purpose is to break echo chambers by finding channels that have no overlap with anything already known.

**RapidAPI call:**
```
Endpoint: GET https://yt-api.p.rapidapi.com/search
Params:
  query    → one of the three seed strings below
  type     → "channel"
  sort_by  → "relevance"
  hl       → "en"
  gl       → "US"
Headers:
  X-RapidAPI-Key  → RAPID_API_KEY / RAPIDAPI_KEY
  X-RapidAPI-Host → yt-api.p.rapidapi.com
```

**Hardcoded seed queries:**
```python
seed_queries = [
    "AI research independent creator",
    "machine learning tutorials new channel",
    "generative AI explainer",
]
```

**DB writes:**
- `channels` — `INSERT (yt_channel_id, name, is_subscribed=FALSE, notes='Seeded via zero-overlap channel discovery (T4-9)') ON CONFLICT DO NOTHING`
- Only channels not already in `channels` table are counted as discovered

**Flow:**
```
Pre-load all existing channel IDs from DB
  └─ For each seed query (3 total)
       └─ RapidAPI /search?type=channel&sort_by=relevance
            └─ For each result
                 ├─ Skip if channel ID already in existing set
                 └─ Upsert into channels with T4-9 note
```

---

## How Trust Tags Are Assigned

The `trust_tag` column on the `channels` table controls which channels T4-2 uses as sources. Available values: `trusted`, `reliable`, `mixed`, `dubious`, `untrusted`, `unknown`.

### Manual assignment
A human sets `trust_tag` directly via the admin API or database. This is the only way to reach `trusted` — the highest level.

### Automatic promotion (T3-6)
**File:** `src/jobs/channel_trust_review_cron.py` → `promote_high_performing_channels()`

Runs weekly. Upgrades a channel to `reliable` when:
- Current tag is `NULL`, `unknown`, or `mixed`
- At least **20 evaluated videos** (status = `SELECTED` or `SKIPPED`)
- Rolling selection rate **> 70%** (configurable via `CHANNEL_TRUST_PROMOTE_THRESHOLD`)

### Automatic demotion (T3-7)
**File:** `src/jobs/channel_trust_review_cron.py` → `demote_low_performing_channels()`

Runs weekly. Downgrades a channel from `trusted`/`reliable` to `mixed` when:
- At least **20 evaluated videos**
- Rolling selection rate **< 30%** (configurable via `CHANNEL_TRUST_DEMOTE_THRESHOLD`)
- Channel is added to `credibility_review_queue` for human review

### Stale channel flagging
**File:** `src/jobs/channel_trust_review_cron.py` → `queue_stale_channels()`

Subscribed channels with no video published in **> 90 days** are added to `credibility_review_queue` with reason `stale_channel`.

---

## Channel Suggestions Flow

Discovered channels do not go directly into the active collection pipeline. They surface in the **channel suggestions** UI for human review.

**File:** `src/api/routes/channel_suggestions.py`

A channel appears in suggestions when:
- `is_subscribed = FALSE`
- `is_suggested = FALSE`
- `COUNT(videos WHERE status='SELECTED') >= CHANNEL_SUGGEST_MIN_SELECTED` (default 5, configurable)
- `COALESCE(channel_scores.total_score, 0) >= CHANNEL_SUGGEST_MIN_SCORE` (default 0, configurable — set to 50 to enforce the audit recommendation)

**Ordering:** `selected_count DESC, channel_score DESC, updated_at DESC`

From the suggestions UI a human can:
- **Subscribe** — triggers Playwright-based YouTube subscription + sets `is_subscribed = TRUE`
- **Dismiss** — sets `is_suggested = TRUE` (removes from suggestions without subscribing)
- **Refresh details** — re-scrapes channel metadata (name, subscribers, description, joined date)

**Rate limiting on subscribe:** enforced via `subscription_actions` table rolling window — configurable via `SUBSCRIBE_MAX_PER_HOUR` (default 3) and `SUBSCRIBE_MAX_PER_DAY` (default 10).

---

## Database Tables

| Table | Role |
|-------|------|
| `channels` | Primary record for every known channel. Columns: `yt_channel_id`, `name`, `custom_url`, `handle`, `thumbnail_url`, `description`, `subscribers_text`, `subscribers_est`, `is_subscribed`, `is_suggested`, `trust_tag`, `channel_type`, `score`, `notes`, `created_at`, `updated_at` |
| `channel_scores` | Materialized scoring view. Components: Trust 25 / Selection 30 / Subscriber 10 / Engagement 15 / Consistency 10 / Recency 10 = 100 total |
| `keyword_channel_targets` | Links `relevance_keywords.id → channels.yt_channel_id`. Created by T4-1 |
| `credibility_review_queue` | Channels flagged for human review (auto-demoted or stale) |
| `subscription_actions` | Audit log of subscribe actions for rate-limit enforcement |
| `trust_tags` | Reference table for trust tag values and descriptions |

---

## Manual Trigger (API)

All three discovery jobs and the trust review job can be triggered manually via the jobs API without waiting for the cron schedule.

**Async (fire and forget):**
```
POST /api/v1/jobs/run
{ "job": "keyword_channel_discovery" }
{ "job": "related_channel_discovery" }
{ "job": "channel_trust_review" }
```

**Sync (wait for result):**
```
POST /api/v1/jobs/run-now
{ "job": "keyword_channel_discovery" }
{ "job": "related_channel_discovery" }
{ "job": "channel_trust_review" }
```

Note: T4-9 (zero-overlap seeding) has no dedicated job key — trigger it via `{ "job": "keyword_performance" }` which runs it as part of the weekly batch.

---

## Environment Variables

| Variable | Default | Controls |
|----------|---------|----------|
| `ENABLE_KEYWORD_CHANNEL_DISCOVERY` | `0` | Enable T4-1 keyword→channel cron |
| `ENABLE_RELATED_CHANNEL_DISCOVERY` | `0` | Enable T4-2 graph traversal cron |
| `RELATED_CHANNEL_DISCOVERY_LIMIT` | `20` | Max trusted channels traversed per run |
| `RELATED_CHANNEL_PER_CHANNEL_LIMIT` | `10` | Max featured channels extracted per source |
| `ENABLE_CHANNEL_SEEDING` | `0` | Enable T4-9 zero-overlap seeding |
| `ENABLE_CHANNEL_TRUST_REVIEW_CRON` | `false` | Enable weekly trust auto-promote/demote |
| `CHANNEL_TRUST_PROMOTE_THRESHOLD` | `0.70` | Selection rate above which channel is promoted to `reliable` |
| `CHANNEL_TRUST_DEMOTE_THRESHOLD` | `0.30` | Selection rate below which channel is demoted to `mixed` |
| `CHANNEL_TRUST_MIN_EVALUATED` | `20` | Minimum evaluated videos before trust rules apply |
| `CHANNEL_SUGGEST_MIN_SELECTED` | `5` | Min SELECTED videos for suggestion to appear |
| `CHANNEL_SUGGEST_MIN_SCORE` | `0` | Min composite channel score for suggestion to appear (audit recommends 50) |
| `SUBSCRIBE_MAX_PER_HOUR` | `3` | Max subscribe actions per hour |
| `SUBSCRIBE_MAX_PER_DAY` | `10` | Max subscribe actions per 24 hours |
| `RAPID_API_KEY` / `RAPIDAPI_KEY` | — | RapidAPI authentication key |
| `RAPIDAPI_HOST` | `yt-api.p.rapidapi.com` | RapidAPI host override |

---

## End-to-End Flow Summary

```
                    ┌─────────────────────────────────────────────┐
                    │             Discovery Sources                │
                    │                                             │
                    │  T4-1: relevance_keywords → /search         │
                    │  T4-2: trusted channels  → /channel/about   │
                    │  T4-9: seed queries      → /search          │
                    └────────────────┬────────────────────────────┘
                                     │ upsert
                                     ▼
                            ┌─────────────────┐
                            │    channels      │  (is_subscribed=FALSE)
                            └────────┬────────┘
                                     │
                    ┌────────────────▼────────────────────────────┐
                    │         Weekly trust review cron             │
                    │  promote: selection_rate > 70% → reliable   │
                    │  demote:  selection_rate < 30% → mixed      │
                    │  stale:   no upload > 90 days → review queue│
                    └────────────────┬────────────────────────────┘
                                     │
                    ┌────────────────▼────────────────────────────┐
                    │           Channel Suggestions API            │
                    │  Filter: not subscribed, not dismissed       │
                    │          selected_count ≥ MIN_SELECTED       │
                    │          channel_score  ≥ MIN_SCORE          │
                    │  Order:  selected_count DESC, score DESC     │
                    └────────────────┬────────────────────────────┘
                                     │ human reviews
                              ┌──────┴──────┐
                              │             │
                         Subscribe       Dismiss
                              │             │
                    is_subscribed=TRUE  is_suggested=TRUE
                              │
                    ┌─────────▼──────────┐
                    │ Active collection   │
                    │ (subscription feed, │
                    │  channel history)   │
                    └────────────────────┘
```
