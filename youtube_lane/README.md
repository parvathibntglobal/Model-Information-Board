# YouTube lane: the team's system, ported phase by phase

This folder is the team's YouTube system, brought over one phase at a time.
Its code is the team's own: files are copied unchanged, and the few that must
differ are listed in `port/MANIFEST.md`, which `port/manifest.py` regenerates
by comparing every file's hash with the team's repo. Nothing here follows the
board's own design; where the two disagree, this folder follows the team.

Pushed for review on 2026-12-14 (anooj agreed that the team's code may go to
this repository's PR). The model steps and the two sources are proposed
CLAUDE.md entries (rule 2, and the sixth exception under "Stack decisions"),
and they are not in force until that PR merges.

## Phase 1: server and running it

What is here, all from the team's repo:

- `src/internal_api.py`: the FastAPI service and its APScheduler. Timezone and
  jobs come from `config/config.yml`, every job is behind its
  `ENABLE_<KEY>_CRON` switch, cron overrides are read from the `settings`
  table, a randomised start (splay) is applied to three jobs, and
  `POST /api/v1/jobs/reload-schedule` reloads the schedule.
- `src/settings_provider.py`, `src/crypto_utils.py`: settings resolve as the
  database first, then the environment, then the default. Values stored
  encrypted (`enc:v1:`) are decrypted.
- `src/db_pool.py`: the API and background connection pools.
- `src/jobs/_cron_run_recorder.py`: one `cron_runs` row per run.
- `src/llm_usage_tracker.py`, `src/llm_call_monitor.py`: every model call is
  logged to `llm_usage_log`, whether recorded explicitly or caught
  automatically.
- Routes: auth, settings, jobs and runs, metrics, LLM usage, agent I/O logs.
- `db/schema.sql`, all 197 files in `db/migrations/`, and `scripts/init_db.py`:
  the team's way of building the database.

The five edited files are:

- **The three package `__init__.py` files**, cut down because the team's import
  every router in the codebase.
- **`src/internal_api.py`**: routers whose code is not ported yet are commented
  out with `# NOT PORTED YET:`. `port/gate_routers.py` switches each one back on
  in its phase.
- **`db/yt_video_collection_data`**: seeds the same rows with no credential
  values and no user row.

## Phase 2: finding videos and channels (part 1, the API-driven jobs)

These files are copied from the team (three of them carry the fixes listed
under "Port fixes" below; the rest are unchanged):

- `src/services/rapidapi_search_client.py`, which contains the `keywords` job
- `src/services/rapidapi_channel_client.py`
- `src/services/channel_id_resolver.py`
- `src/storage.py`
- `src/telemetry.py`, which writes the `ingestion_runs` rows
- the three channel jobs: keyword discovery, related-channel discovery and the
  weekly trust review
- the keyword admin routes, `/api/v1/admin/relevance-keywords` and
  `/candidate-keywords`

**The data source is the only part that is ours:
`src/services/official_api_bridge.py`.** With `YT_DATA_SOURCE=official` it
answers the team's RapidAPI requests from the YouTube Data API v3, shaped like
YT-API's responses. It patches `httpx` the same way their
`llm_call_monitor.py` does, so their files stay unchanged. It works as follows:

- `/search` (videos and channels) and `/channel/about` are bridged. Any other
  path gets a 501.
- A field the official API has no source for is left out, not invented.
- Their `@handle` lookup fetches youtube.com pages with a browser User-Agent.
  The bridge answers it from `channels.list(forHandle=)` instead, and refuses
  any other direct page fetch.
- Each official call writes one `rapidapi_call_log` row
  (`pipeline='youtube_official'`) with its quota units.

**Since 2026-12-11 the lane runs on RapidAPI** (`YT_DATA_SOURCE=rapid`,
`RAPID_API_KEY`, `RAPIDAPI_HOST=yt-api.p.rapidapi.com`), and the bridge is
inactive. Setting `YT_DATA_SOURCE=official` again turns it back on.

### Port fixes (team code changed, each marked `PORT FIX` in the file)

Defects in the team's code that would hit any data source. Each fix is
the smallest change that follows a pattern the team already uses elsewhere.

1. **Keyword videos had no publish date.** `_extract_search_videos` in
   `rapidapi_search_client.py` built its list without `publishedTimeText`, so
   the job's own `PostgresStorage._parse_relative_time` step never ran and
   every keyword video was stored with `published_at` NULL (20 of 20 on
   2026-12-11). The list now carries it, and an absent value stays None
   instead of becoming the text "None". The team's method, parsing the
   relative text, is kept; YT-API also sends an exact `publishDate`, which
   the job does not read.
2. **Both channel-discovery jobs failed on every database call.** They used
   `get_bg_connection()` as a plain function (`conn = _get_conn()` ...
   `conn.close()`), but it is a context manager. Now `with _get_conn() as conn:`,
   as `category_backfill_cron.py` and three other team jobs do. Keyword
   discovery then linked 20 channels from 2 keywords.
   **Not fixed:** related discovery's upsert names a `channels.notes` column
   that no migration creates, so its write still fails, at DEBUG level. It
   matters only once `featuredChannels` appears in a response, which it did
   in none of the team's saved responses.
3. **YouTube RapidAPI calls were not counted in the database.**
   `src/services/yt_rapidapi_call_logger.py` (ours) writes one
   `rapidapi_call_log` row per YT-API call (`pipeline='youtube_rapidapi'`)
   with the same columns and header logic as the team's X logger,
   `src/x/twitter/rapidapi_logger.py`. It hooks `httpx`, sync and async, so
   their client files stay unchanged. On this plan RapidAPI sends only the
   `x-ratelimit-requests-*` headers, so `units_consumed` stays NULL (the X
   logger's rule when it cannot be derived); each row is one request, and
   `requests_remaining` tracks the plan.
4. **Engagement tags measured the trend wrongly** (team defect #20). The
   `videos` trigger from migration 064 treated a rewrite of an unchanged view
   count as 0 views an hour, so the video became `declining`. Every Home video
   was tagged `declining`, because enrichment and persistence write the count
   twice in one run. A real change was divided by the 0.01-hour floor, so 100
   views over a day read as `viral_trending`.
   `db/migrations/177_fix_engagement_tag_trend.sql` now measures the trend
   only between two real counts, over the time since the previous count was
   recorded, and keeps the tag when nothing new was measured. The thresholds
   are the team's.
   `178_backfill_engagement_tags.sql` re-derives the stored tags with 064's
   own views-per-hour backfill, and clears the tag on rows that have no
   views-per-hour figure.
   Test: `tests/integration/test_engagement_tag_trigger_db.py`, written to
   fail on the old function (3 of 4 failed) and passing after 177 (4 of 4).
   The selection's virality signal (Phase 3) reads this tag.
5. **A channel handle was resolved by fetching youtube.com with a browser
   User-Agent** (team defect #22, found 2026-12-11). This happened in two
   places. `src/services/channel_id_resolver.py`, used by both subscriptions
   collectors, fetches `/@handle/about` and takes the first `UC…`-shaped
   string anywhere in the page, then falls back to two `yt-dlp` runs. In
   `src/services/rapidapi_channel_client.py` (`_canonicalize_channel_id`),
   three youtube.com pages are fetched before `/channel/about`. Our bridge
   refused these fetches only under `YT_DATA_SOURCE=official`, and the
   resolver's `urllib` fetch never passed through it, so both went out during
   the 2026-12-11 browser runs. We do not send a browser User-Agent
   (decided 2026-12-09), and that decision was never written into the code,
   so I missed these fetches when the data source changed. The cost: **50 of
   the 192 channel ids stored by then do not exist** (official API
   `channels.list`, 2026-12-11), all written by the two subscriptions runs.
   Some are fragments of other strings in the page.
   Now (anooj, 2026-12-11: "Yes please"): neither page fetch nor yt-dlp
   runs. The channel client passes a handle straight to RapidAPI as
   `forUsername`, which is the team's own path whenever its fetch fails
   (`_params`). The resolver sends a handle through that same client
   (`_resolve_via_rapidapi`), and accepts the answer only when it is a `UC…`
   id whose `channelHandle` is the handle asked for. Anything else resolves
   to nothing, and the callers skip the channel. The check matters: for a
   handle that does not exist, the team's client answers "ok" with the handle
   itself as `channelId`. RapidAPI's `forUsername` answers in Home run 2 were
   right for 24 of 24 handles (official API).

   **Repair, `port/repair_channel_ids.py`** (dry run by default, `--apply` in
   one transaction, plan saved under `var/repair_channel_ids/`):
   - Step 1: the 50 ids the official API does not know were looked up by
     the handle on the row or in their videos' channel link. 23 rows were
     renamed in place (their videos follow by `ON UPDATE CASCADE`). For 24,
     the real channel was already stored, so their videos were moved to it;
     most channels had been stored under two different wrong ids, one per
     run. 3 rows were left: 2 have no handle anywhere, and 1 row's handle
     disagrees with its video's link. Only ids change; a stored handle can
     itself be on the wrong row.
   - Step 2 (`--videos`) covers the case an existence check cannot see:
     the first match is sometimes a real channel's id, just not this one's.
     26 subscription videos sat under Fireship or Lenny's Podcast. Each
     subscription video's channel was compared with the official API's
     answer; 6 missing channels were created as the collector creates them,
     and the 26 videos were moved.
   - Two videos the handle could not place were moved by hand to the
     channel the official API names.
   - Result: all 342 stored videos sit under the channel the official API
     names for them. The 27 channel rows left that do not exist on YouTube,
     with nothing pointing at them, were deleted by `--delete-orphans`
     (anooj: "yes delete them"); their rows are kept in `var/`. All 171
     stored channel ids now exist.
   - Subscriptions run 3 (one scroll), with the new lookup: SUCCESS. 49
     videos in the window, 45 stored, 4 skipped by the team's code because
     their card had no channel link. 23 RapidAPI `forUsername` lookups, 0
     lookups refused, 0 new channels. Afterwards every one of the 342 videos
     still matches the official API's channel. A run now costs about one
     RapidAPI call per distinct channel in the feed (the lookup is cached
     only within a run).
   It took 132 RapidAPI `/channel/about` calls, counted from the team's
   per-call file: the dry run ran before the script imported our call
   logger, so `rapidapi_call_log` does not hold them all.

The fixes for #18 and #19 are described under their collectors below.

### The YouTube browser profile (for Home, subscriptions, chips)

`PLAYWRIGHT_PERSISTENT_CONTEXT_DIR` (the team's setting) points at
`C:/Users/anooj/.mib-yt/profile`, outside every repo. A person signs in there
with `port/youtube_login.py`, which opens plain Chrome (no automation), as
the board's feed-browser does for X and Reddit. The team's own
`src/youtube_login.py` is not ported: it signs in through Playwright with
the flag that hides automation, which we do not use. Runs must open the
folder with the installed Chrome (`channel="chrome"`), because the bundled
Chromium cannot read the saved login.

### Home feed collector

Copied unchanged: `src/agents/ai_video_discovery_agent.py` (keyword scoring,
no model call), `src/browser_lock.py` and `src/services/rapidapi_client.py`
(`/video/info`, one call per Home video). Three marked edits:

- `home_recommendations_collector.py`: launches with `PLAYWRIGHT_CHANNEL`
  (`chrome` here), and drops the unused `channel_actions` import, which
  would pull in the team's `anti_detection`.
- `authentication_recovery.py`: refuses instead of signing in through
  Playwright, so a signed-out profile stops the run and a person signs in
  with `port/youtube_login.py`.

Not ported, so they do nothing: `channel_actions`, the team's `youtube_login.py`, `services/audio_prefetch` (Phase 4; the
collector's call to it is inside a try and is skipped), and
`agents/home_recommendation_selection_agent` (Phase 3; its import error is
logged after each run). **Porting audio_prefetch later switches on an audio
download for every Home video**, so that has to be a deliberate step.

All seven browser jobs (home, home partial, subscriptions, AI-filtered,
new-to-you, auto-play, chip rotation) are switched off in the scheduler by
their `ENABLE_*_CRON=false` in `.env`. They run only by hand:

```bash
API_AUTH_DISABLED=true HOME_RECS_SCROLL_STEPS=1 .venv/Scripts/python.exe port/run_job.py home
```

First run, 2026-12-11, one scroll: 46 Home videos, each with a publish date
and duration from `/video/info`, 46 `rapidapi_call_log` rows, 46
`home_run_items`, status SUCCESS. Its counters read `new 0`, wrong because of
a team defect: enrichment inserts the rows before persistence decides what
is new, so nothing is ever new (and the new-video channel scrape plans 0).

**Fixed (anooj, 2026-12-11), marked `PORT FIX (team defect #18)`:** `collect()`
reads which videos are already stored *before* enrichment, and persistence
uses that set for everything that means "new": the counters, the new-channel
scrape, the auto-select stamp, the trust-policy status writes and the audio
prefetch list (prefetch is not ported). The placeholder insert still uses the
team's own "not in the DB now". If that early read fails, the team's
behaviour returns. Second run, one scroll: counters new 24 / existing 15 over
the 39 videos with a channel id. Of the run's 46 videos, `videos.created_at`
puts 30 as created during the run. The now-working new-channel step made 24
RapidAPI `/channel/about` calls (no browser).

### Subscriptions feed and chip rotation

Copied unchanged: `src/subscription_feed_collector.py` (the scheduler's
collector), `src/chip_filtered_collector.py`, `src/jobs/chip_rotation_cron.py`
and `scripts/sync_subscriptions.py` (imported, never called). Three marked
edits:

- `anti_detection.py` (both collectors use it): only the pacing is kept,
  meaning delays between navigations, the per-hour navigation cap, and the
  captcha and "unusual traffic" stop. The methods that imitate a person (random
  mouse moves, scrolls, hovers, watching videos) are removed. No code calls them.
- `subscription_collector.py`, the legacy fallback: launches with
  `PLAYWRIGHT_CHANNEL` and without `--disable-blink-features=AutomationControlled`.
- `internal_api.py`: the scheduler falls back to that legacy collector only
  when the feed collector cannot be imported. Before the edit it fell back
  after any failure, so a captcha stop led straight into a second browser run.

Both jobs are off in the scheduler. Chip rotation also needs its own master
switch, `CHIP_ROTATION_ENABLED` (default false). One manual run each:

```bash
SUBSCRIPTIONS_MAX_SCROLL_STEPS=1 SUBSCRIPTIONS_INITIAL_FULL_LIMIT=30 .venv/Scripts/python.exe port/run_job.py subscriptions
CHIP_ROTATION_ENABLED=true CHIP_ROTATION_NO_JITTER=1 HOME_RECS_SCROLL_STEPS=1 .venv/Scripts/python.exe port/run_job.py chip_rotation
```

Runs on 2026-12-11:

- **Subscriptions** (one page load of the feed, one scroll): 200 cards, 187
  stored (13 had no channel id), 0 RapidAPI calls, SUCCESS. **Every new row
  has age, duration and views stored as "Unknown"**, because YouTube has
  renamed the card classes since the team wrote the parser: `yt-badge-shape__text`
  is now `ytBadgeShapeText` and `yt-content-metadata-view-model__metadata-row`
  is now `ytContentMetadataViewModelMetadataRow`. The text is also shorter:
  "35k" with no "views", and "4 hr ago", which the age filter's
  `hour|day|...` pattern does not match. As a result `published_at` is NULL
  and the 24-hour filter lets every card through. A one-page probe confirmed
  the page language is English (en-GB). **Fixed (anooj, 2026-12-11),
  marked `PORT FIX (team defect #19)`:** the camelCase classes are
  added beside the old ones. An age is read from the span's `aria-label`,
  which keeps the full form ("3 hours ago"), so the team's parsers work
  unchanged. A view count is stored as the visible text plus " views"
  ("37k views"), which the team's `_parse_view_count` reads. A second probe
  of 107 cards found only "N hr ago", "N day(s) ago" and "Streamed …", each
  with a full-form `aria-label`. Second run: the 24-hour filter kept 50 of
  199 cards. All 46 stored rows have `published_at`, `duration_sec` and
  `view_count`, and none has a duration on the end of its title. The 140
  rows from the first run that have aged out of the window keep "Unknown".
  The
  `SUBSCRIPTIONS_INITIAL_FULL_LIMIT=30` cap did not limit this run, and the 7
  videos already stored from Home were relabelled `SUBSCRIPTION`.
- **Chip rotation**: picked "New to you", clicked it, and confirmed the grid
  changed (the collector's own check that at least 4 of the top 6 videos
  differ). It collected 34 videos, each with a publish date and duration from
  `/video/info` (34 calls), and recorded one `chip_rotation_runs` row with
  status success. It also folded the 7 chips it saw into `candidate_chips`.
  The "AI" chip waits for a later run, because the job enforces a 60-minute
  gap between runs.

### Channel history

Copied unchanged: `src/channel_history_collector.py` and
`src/api/routes/channel_history.py`. The router is switched on in
`internal_api.py` (`port/gate_routers.py`). There is no scheduled job: a
person starts it from the API.

```bash
# server running (see "Run it locally"), then:
curl -X POST localhost:8010/api/v1/channel-history/collect -H 'content-type: application/json' \
  -d '{"channel_ids": ["UC..."], "sample_size": 5}'
```

Always name `channel_ids`. Without them it runs over **every** channel in
the database, at least one RapidAPI call each.

For each channel it pages RapidAPI `/channel/videos` until it has
`sample_size` videos. It keeps the **whole last page**, so `sample_size`
works as a minimum: 5 asked gave 30 for one channel. The videos are stored
with `feed_type='HISTORY_COLLECTION'`, and each is listed in
`channel_history_run_items`. An `@handle` is sent to RapidAPI as
`forUsername`, as in the channel client. The LLM classification step is
skipped, with its error logged, until its Phase 3 agent is ported.

Run on 2026-12-11, two channels at `sample_size` 5: run 11, SUCCESS, 2
`/channel/videos` calls. The first channel gave 30 videos. RapidAPI answered
"This channel does not exist" for the second, whose stored id was one of the
50 wrong ids above (port fix 5, since repaired); the collector then used its 4 videos already
in the database. That made 34 `channel_history_run_items` and 29 videos
stored, all with publish date, duration and views. Two team defects, left as
they are:

- `ingestion_runs.counters` reports `mapping_rows: 0` for that run, beside
  34 item rows.
- `docs/channel_history_api.md` describes a fixed total sample across
  channels, but the code samples per channel.

`docs/` holds the team's feature docs for what is ported so far, copied
unchanged (one per feature, as in their repo).

### Keyword mining: Claude Code is the model, by hand (anooj, 2026-12-11)

`src/jobs/keyword_performance_cron.py` and its two prompts are copied
unchanged. The team's daily `keyword_mining` job sends up to 100 titles
(YouTube `topics` titles and `SELECTED` video titles, both from the last 2
days) to OpenRouter. `port/keyword_mining_by_hand.py` runs that same job and
replaces only the model call:

```bash
.venv/Scripts/python.exe port/keyword_mining_by_hand.py export   # prompts -> var/keyword_mining/<id>.prompt.txt
# Claude Code answers each in var/keyword_mining/<id>.reply.txt (one comma-separated line, as the prompt asks)
.venv/Scripts/python.exe port/keyword_mining_by_hand.py ingest   # the team's parsing, filters and inserts
.venv/Scripts/python.exe port/keyword_mining_by_hand.py status
```

`--ner` does the same for the weekly NER step. No model is called, so no
`llm_usage_log` row is written. The scheduled job is untouched; with no
OpenRouter key it skips, as the team's code does. **It has no input yet:**
topics and `SELECTED` videos come from Phase 3. `port/keyword_mining_check.py`
proves the round trip on throwaway rows (5 of 5 pass).

`port/phase2_fix_check.py` checks all three offline, with no key and no
network: a stub answers below `httpx` with YT-API-shaped responses, and the
rows it creates are deleted.

Not yet in this phase:

- The admin channel, chip, keyword-analytics and RapidAPI routes.
- Team defect #26: some channel rows carry another channel's handle.

`port/run_job.py <job>` runs a job through the scheduler's own dispatcher. The
team's `/jobs/run-now` uses a different dispatcher that knows only 11 of the
28 jobs (`port/compare_dispatchers.py`).

## Phase 3: selection (started 2026-12-11)

Copied unchanged: the three selection agents
(`src/agents/home_recommendation_selection_agent.py`,
`video_selection_agent.py`, `multi_signal_selection_agent.py`),
`src/agents/tools/agent_io_logger.py`, `src/transcript_processor.py`,
`src/scoring/` (virality, user interest, importance),
`src/jobs/growth_tracker.py`, `src/jobs/multi_signal_scoring_job.py`, the
routes `admin_selection`, `relevance_test` (the relevance test bench),
`prompts` (the editable test prompt) and `multi_signal`, and the prompts
`home_selection_prompt.txt`, `multi_signal_selection_prompt.txt` and
`home_selection_test.txt`. The four routers are switched on.

Where selection runs in the team's system: the Home collector calls the
Home selection agent after each run (model batches of 20); the
subscriptions collector calls the multi-signal agent inline (Round 3); the
channel-history collector uses the Home agent's classifier; the
`multi_signal_scoring` job (daily 22:30) and `POST
/api/v1/admin/selection/run` start it by hand. In the team's system every
model call goes to OpenRouter (`google/gemini-2.5-flash` by default); here
Claude Code answers by hand (below). With no OpenRouter key,
the Home agent falls back to the collector's keyword pre-score and still
writes SELECTED/SKIPPED.

Held, so nothing here downloads captions or audio:

- After selecting, both agents fetch subtitles for each selected video
  through `src/agents/srt_fetcher.py` (RapidAPI, then the watch page through
  `youtube-transcript-api`, then the same with a cookies file). That file is
  not ported, so its import fails inside the per-video `try` and is logged.
  It is a Phase 4 decision.
- `src/transcript_processor.py` imports the transcriber's `srt_utils` inside
  a `try` with a fallback; the transcriber package is not ported.
- `src/scoring/publish_date.py` is not copied: nothing in the team's repo
  imports it, and it fetches watch pages with a browser User-Agent.
- `ENABLE_MULTI_SIGNAL_SCORING_CRON=false` in `.env`, like the browser jobs.

**Outbound check.** `port/outbound_check.py` scans `src/` for a browser
User-Agent, yt-dlp, cookie files, `urllib` fetches, direct youtube.com page
fetches and `youtube-transcript-api`, and fails on any hit not reviewed in
`port/outbound_allowlist.txt` (held, unreached or allowed, each with its
reason). `port/manifest.py` runs it on every regeneration. It exists
because of port fix 5: the 2026-12-09 decision (no disguise) was enforced
only by the bridge, which went off with the data-source switch.

### Port fixes in this phase (numbering continues from Phase 2)

6. **A short keyword matched inside other words** (team defect #3).
   `_score_ai_relevance` in `src/agents/ai_video_discovery_agent.py` tested
   `keyword in text`, so `ai` matched "s**ai**d", "J**ai**n" and "f**ai**l",
   and `ml` matched "ht**ml**". The fix applies the team's own rule from
   `src/scoring/user_interest.py`: a keyword of 4 characters or fewer must
   match as a whole word; longer ones still match as a substring. Over the
   342 stored videos (all sources, 2026-12-11), 35 move from pre-selected to
   not and none the other way; the terms lost are `ai` 52 times, `gpt` 20,
   `ml` 9 and `llm` 4. Reading all 35: most are plainly not about AI, and
   about 8 are, but had matched only by accident (inside a name or another
   word). Those 8 are a gap in the keyword list, not in the fix: this local
   database holds 2 approved relevance keywords, against the team's library.
7. **Round 3 overturned a Round 1 skip on popularity** (team defect #7). The
   subscriptions collector passes every Round 1 video to the multi-signal
   agent, and its final status replaced Round 1's, so a video Round 1
   skipped as off-topic came back SELECTED when one signal, such as
   virality, reached 7. `keep_round1_skips` in
   `src/agents/multi_signal_selection_agent.py` now keeps a Round 1 SKIPPED
   unless Round 3's AI relevance is at least 8, the team's own "strong AI"
   bar (`src/scoring/importance.py`). A kept skip says so in its reason and
   carries `round1_skip_kept` in its score breakdown.
8. **A refused keyword search read as an empty one** (team defect #41).
   `RapidAPISearchClient.search` returned ok for HTTP 200 with an
   `{"error": ...}` body. It is a failure now (see lane rule 4, below).

`tests/unit/test_selection_port_fixes.py` covers 6 and 7 (14 cases; no
database); `tests/unit/test_search_client_lane.py` covers 8.

### The model is Claude Code, by hand (anooj, 2026-12-11)

`src/services/llm_by_hand.py` (ours) replaces only the transport, as the
keyword-mining runbook does: the team's agents build their request and parse
the answer unchanged. `src/internal_api.py` imports it before the team's
`llm_call_monitor`, so the monitor still logs every call.

- `LLM_BY_HAND=true` in `.env`: no request to openrouter.ai leaves the
  machine. Each chat request is written to
  `var/llm_by_hand/<stamp>-<hash>.request.json` and `.prompt.txt`, and the
  answer is whatever is written to `<stamp>-<hash>.reply.txt`, in the JSON
  the prompt asks for.
- `LLM_BY_HAND_WAIT_SECONDS` (default 0) is how long a call waits for that
  reply. Set it only on a run someone is watching. With 0 the call is
  answered 503 at once and the team's own fallback runs (the Home agent's
  keyword pre-score), so a scheduled job never blocks.
- Only model `claude-code-by-hand` is answered. Both agents read
  `OPENROUTER_MODEL` from the `settings` table before the environment, and
  the monitor records the model the request names, so that row is set to
  `claude-code-by-hand` in this database (it was `google/gemini-2.5-flash`).
  A request naming any other model is refused: answering it would log a
  model that never answered.
- `OPENROUTER_API_KEY=by-hand` is a placeholder and is refused even with the
  switch off.
- No tokens or cost are invented. Each reply carries an id
  (`byhand-<stamp>-<hash>-<random>`), so the agent's `track_llm_usage` row
  and the monitor's row merge into one `llm_usage_log` row, as they do for a
  real OpenRouter reply. With an id, the tracker asks OpenRouter's
  `/generation` endpoint for the cost; that request is answered 503 locally
  (three tries, about 4 s), so `cost_usd` stays NULL.

Run a selection with a watched wait:

```bash
LLM_BY_HAND_WAIT_SECONDS=1800 .venv/Scripts/python.exe port/run_job.py <job>
# Claude Code reads var/llm_by_hand/*.prompt.txt and writes the matching *.reply.txt
```

`port/llm_by_hand_check.py` proves it end to end on a throwaway video, with
no request leaving the machine (7 of 7 pass, 2026-12-11). It deletes its
files and rows.

### First selection run (2026-12-11)

`port/selection_run.py` (ours) calls the job's own function,
`run_multi_signal_selection`, with its `video_ids` argument on 12 unscored
videos from each `feed_type`, ordered by md5 of the id. The job itself takes
the newest videos first, so a small run would cover one or two collectors.
The sample is written to `var/selection_runs/`.

```bash
LLM_BY_HAND_WAIT_SECONDS=1800 .venv/Scripts/python.exe port/selection_run.py 12
# a run's choices, for a person to read and mark (reader_verdict, reader_note):
.venv/Scripts/python.exe port/export_choices.py var/selection_runs/<stamp>.json
```

The first attempt was stopped before it saved anything: one of the three
replies carried reasons that said "Skipped" on videos the prompt's
any-signal rule selects. The RapidAPI view refresh had already run (60 of 60
ok), so the rerun used `MULTI_SIGNAL_REFRESH_GROWTH=false`. Result, 60 videos
answered by Claude Code in 3 calls (3 `llm_usage_log` rows, cost NULL):

| feed_type | scored | selected | selected with AI relevance below 7 | skipped |
| --- | --- | --- | --- | --- |
| HISTORY_COLLECTION | 12 | 12 | 4 | 0 |
| HOME | 12 | 9 | 5 | 3 |
| KEYWORD | 12 | 12 | 0 | 0 |
| NEW_TO_YOU | 12 | 11 | 3 | 1 |
| SUBSCRIPTION | 12 | 6 | 0 | 6 |
| all | 60 | 50 | 12 | 10 |

Population: these 60 of the 342 stored videos (all collected 2026-12-11), one
run. What it shows, before anyone reads the choices:

- **The prompt's "SELECT if ANY single signal >= 7" counts every signal.**
  12 of the 50 selections have AI relevance below 7: 5 on sentiment alone
  (the prompt scores "thoughtful, educational, analytical" content 7-10, so
  a 2010 lecture on power was selected), and 7 on popularity, user interest
  or freshness (a business leader's clip, a trade deal, a personal-branding
  course). The answers follow the prompt as written; whether that is the
  team's intent is a question for them (team decision 4, the prompt retune).
- **Most subscription rows reach the model with little to judge.** 136 of
  the 186 stored subscription videos have their length in the title
  ("... 10 minutes, 9 seconds") and 134 have no duration or upload date.
  The collector's title comes from the card link's text. So the model scores
  them on a title alone, and 6 of the 12 were skipped.
- **The language field is not the video's language.** 47 of the 342 videos
  say `ar` and 7 say `bn`; all 9 of them in this sample have English
  titles. The value comes from the data provider. The prompt prefers
  English, so it would count against them if it decided anything; here it
  did not.

### The run, read by a person (anooj, 2026-12-11)

59 of the 60 choices labelled on a review page (one left unlabelled):

| feed_type | selected: right / wrong | skipped: right / missed |
| --- | --- | --- |
| HISTORY_COLLECTION | 12 / 0 | - |
| HOME | 4 / 5 | 1 / 2 |
| KEYWORD | 12 / 0 | - |
| NEW_TO_YOU | 10 / 0 | 0 / 1 |
| SUBSCRIPTION | 6 / 0 | 2 / 4 |
| all | 44 / 5 | 3 / 7 |

The 5 wrong selections are all Home: self-help and business talks and one
news report. Notes on five old videos kept them "because the topic is
genuine" while asking for fresh data. Four of the seven "missed" are not
about AI, so what counts as relevant is wider than AI; that is still open.

### Lane rules (ours, anooj 2026-12-11)

The team's project is inactive, and the leads' instruction is to build our
own on its architecture. These rules followed the labels.
`src/agents/lane_rules.py` holds them; every number is a setting.

1. **Fresh data.** The subscriptions collector keeps the team's own 24-hour
   window (`SUBSCRIPTIONS_PUBLISH_WINDOW_HOURS`, unchanged). In selection, a
   video's importance score is multiplied by an age factor: 1.0 up to 7 days
   after upload, falling in a line to 0.5 at 60 days. `video_retention`
   (`src/jobs/video_retention_job.py`, daily 03:45) deletes videos uploaded
   more than 60 days ago; every table that points at a video deletes its
   rows with it (20 tables, all `ON DELETE CASCADE`). A video with no upload
   date is neither decayed nor deleted. First run, 2026-12-11: 57 deleted,
   285 kept, 154 of them without an upload date.
2. **Same content from two accounts.** Among SELECTED videos, titles from
   different channels at least 0.80 alike (the team's own near-duplicate
   measure and threshold, `src/ai_pis/module_9_2.py`) form a group. The
   trusted account's video is kept; another account's is kept instead only
   if its score is strictly higher. Without a trusted video, the highest
   score is kept. The rest become SKIPPED, naming the kept video.
   **Measured on the 342 stored videos (2026-12-11), titles are a weak
   test.** One cross-channel pair reached 0.80, and it is two different
   videos with one title template. One real re-post (a clip and a longer cut
   of one talk, from two accounts, months apart) scored 0.62. So this catches
   exact re-uploads only, until content can be compared (transcripts, Phase 4).
3. **News channels.** A video from a channel whose `channel_type` is
   `media_outlet` is SKIPPED unless its score is at least 80. No code sets
   `channel_type` in the team's system or ours; it is set by hand, as trust
   tags are (the team's admin routes), in the next phases.

4. **Keyword search keeps only fresh results** (anooj, 2026-12-11, after
   the date backfill below found keyword videos up to three years old).
   `fresh_search_items` runs in `run_keywords_via_rapidapi` right after the
   reply is read, before anything is stored or sent to the selector. A
   result whose `publishedTimeText` ("2 months ago"), read by the team's
   `_parse_relative_time`, is `VIDEO_RETENTION_DAYS` (60) or more whole days
   old is dropped. The text is coarse and the parser counts a month as 30
   days. "2 months ago" therefore reads as exactly 60 and is dropped, since
   YouTube shows it only once a video is two months old. "8 weeks ago" (56)
   is kept. A result with no readable time is kept. The run's counters gain
   `too_old` and `undated_kept`.
   **Replayed on the 9 search replies saved 2026-12-11 (48 distinct
   videos, `sort_by=relevance` as the team sends it): 40 dropped, 8 kept,
   0 undated.** 16 of the 40 were "1 year ago". So keyword search now
   brings in a handful of videos per run.

   **The search's own date option, tried 2026-12-11** (`port/keyword_date_trial.py`,
   10 calls in two runs, of which 3 were wasted on a wrong sort value; replies
   in `var/keyword_date_trial/`). Three keywords: the two stored primary
   keywords and "AI coding agents". Kept = passes the 60-day rule, out of the
   videos returned:

   | keyword | `upload_date=month` | `sort_by=date` | team's (`relevance`) |
   | --- | --- | --- | --- |
   | claude code workflow | 20 of 20 | 5 of 20 | 2 of 10 |
   | system prompt engineering | 20 of 20 | 1 of 20 | 1 of 10 |
   | AI coding agents | 20 of 20 | 10 of 20 | 12 of 20 |

   `upload_date=month` returned the full page with the newest result at
   "4 weeks ago" / "1 month ago", and every title read on topic (all 60 read
   by hand). 58 distinct videos, of which 6 were already stored. `sort_by=date`
   is not newest-first: 12 of its 20 "system prompt engineering" results were
   "1 year ago". The sort values the API accepts are relevance, rating, date,
   views and popularity. It answers a wrong value with HTTP 200 and an
   `{"error": ...}` body, which the team's client reports as ok, with 0
   videos.

   **Adopted (anooj, 2026-12-11).** `run_keywords_via_rapidapi` sends
   `upload_date` from the setting `KEYWORDS_UPLOAD_DATE` (default `month`;
   `none` sends nothing, as the team did). The 60-day filter stays behind
   it. Channel discovery's searches are unchanged. PORT FIX 8 (defect #41):
   a 200 reply whose body is `{"error": ...}` is now a failed search, not an
   empty one. Tests: `tests/unit/test_search_client_lane.py`. The job itself
   has not been run since.

`tests/unit/test_lane_rules.py` (14 cases; no database).
`port/lane_rules_dry_run.py` shows what rules 2 and retention would change.

### Missing upload dates filled (2026-12-11)

    .venv/Scripts/python.exe port/backfill_video_details.py [--limit N]

The 154 undated videos were 134 from the subscriptions feed and 20 from
keyword search. The feed's cards carry no date, and the search results kept
none. The backfill uses the team's own mechanism: one RapidAPI `/video/info`
call per video through `RapidAPIClient`, with their field mapping
(`uploadDate` or `publishDate` to `published_at`, `lengthSeconds` to
`duration_sec`, and `description` only where it is empty). It writes only
empty fields. Counts are left to the growth refresh. A subscription title
that is the API title plus the length text ("... 6 minutes, 10 seconds",
team defect #32) is replaced by the API title, and any other difference is
left alone.

Run 2026-12-11: 154 calls, 154 dated, 0 failed. 134 durations and 134
descriptions filled. 129 titles cleaned. 6 titles were left as they were:
5 videos whose creators have renamed them since the feed was read, and 1
keyword title stored with `&amp;`. One line per video is in
`var/backfill_runs/` (not in git).

Once dated, all 134 subscription videos were inside 60 days, because the
24-hour window held. 17 of the 20 keyword videos were older than 60 days;
the oldest was uploaded 2023-09-05. **Keyword search keeps results of any
age.** `video_retention` then deleted those 17 (7 of them SELECTED), which
left 268 videos, none undated, the oldest uploaded 2026-10-19. The list as
it was before the deletion is in
`var/backfill_runs/20261211-older-than-60-before-delete.txt`.

### A sample of SKIPPED videos goes on anyway (LANE RULE, anooj 2026-12-14)

Selection decides which videos get captions and an article, so it is a gate,
and how often it skips wrongly has not been measured (#748 review, point 2;
the board's CLAUDE.md rule 8). So every SKIPPED video gets one equal-chance
draw, and a drawn one is processed like a SELECTED video:

- `src/agents/skip_audit.py`: `draw()` takes every SKIPPED video with no
  draw yet (whatever skipped it: the team's model, the Home agent, our lane
  rules), draws ceil(rate x batch) of them with a stored seed, and writes a
  row for every video in the batch, drawn or not.
- `config/selection_audit.yaml`: `skipped_sample_rate: 0.2`. No default in
  code; without it the caption job stops.
- `db/migrations/180_skip_audit_draw.sql`: the table. Applied to
  `yt_lane_dev` on 2026-12-14 on its own (init_db's re-seed was not run).
- `src/jobs/srt_backfill_cron.py` (EDITED): draws before it picks caption
  candidates, and both candidate queries let a drawn video through
  (`CANDIDATE_STATUS_SQL`). A drawn video still meets the length, live and
  age filters, as a SELECTED one does.
- Admin marks sampled videos and articles "skip sample", and
  `port/export_choices.py` has a `skip_audit` column. A person's verdict on
  the sampled videos is the measurement.

Checked on 2026-12-14, in a transaction rolled back: the 7 SKIPPED videos
in `yt_lane_dev` gave a batch of 7, 2 drawn, and a second draw found nothing
undrawn.

**The rate is per batch, so the error rate is too.** Rounding up gives a batch
of n SKIPPED videos ceil(0.2 x n) draws: a batch of 1 to 5 is sampled at 20% to
100%. Within a batch every video has the same chance; across batches it
differs. So the skip error rate is computed per batch (`draw_id`), or weighted
by each batch's own rate (each drawn video stands for n / drawn videos of its
batch), and never by pooling all drawn videos. `skip_audit_draw` keeps a row for
every video in every batch, drawn or not, so both are possible.

**What it costs.** Each drawn video that passes the caption job's length, live
and age filters gets captions (1 RapidAPI request) and an article (3 model
calls: the article, the system-topic and the category classifier), as a
SELECTED one does. The only full day measured, 2026-12-14: one Home and one
subscriptions collection stored 67 videos, 28 of them SKIPPED; the first draw
over the lane's 35 undrawn SKIPPED videos (those 28 and 7 older) drew 7, and 5
of the 7 passed the filters. So expect about **5 to 6 extra captions and 5 to 6
extra articles (15 to 18 model calls) per collection round** of that size. One
day of two collectors is a small base; it is re-counted once a week of rounds
has run. The articles are written by Claude Code by hand today, so they cost no
model spend; the caption requests come out of the plan below.

### A fallback's verdict is not the first selection (LANE RULE, anooj 2026-12-14)

When no model answers (with Claude Code by hand, a run started with
`LLM_BY_HAND_WAIT_SECONDS=0`), the Home agent falls back to the collector's
heuristic, and its force-fill skips any id the model left out. Both set
`status`, and the writer then also recorded them as the video's first
selection (`selection_status`, which is written once and never replaced). Two
things read that first selection: Round 3's keep-skip rule (PORT FIX #7) and
the caption job, which skips a video whose `selection_status` is SKIPPED.

What it did, 2026-12-14: the Home collector at 14:39 ran with no wait, the
fallback skipped all 38 Home videos, and the by-hand selection afterwards
(Claude Code, 63 answered, 4 auto-selected) could not undo it. Keep-skip held
20 of those Home videos at SKIPPED, and the 15 that passed it were SELECTED in
`status` but still SKIPPED in `selection_status`, so no captions.

Now:
- `home_recommendation_selection_agent.FALLBACK_RATIONALE` marks the
  fallback's and the force-fill's decisions; `split_fallback_updates` sends
  them to `update_video_selection_with_score(..., record_selection=False)`,
  which sets `status` and leaves `selection_status` as it was.
- `keep_round1_skips` reads the first selection from `selection_status`, not
  `status`, so only a decision a model (or Claude Code) made is kept.
- The 15 rows were repaired by hand the same day: `selection_status` set to
  SELECTED where `status` was SELECTED and the stored skip reason was the
  fallback's sentence (one transaction, refused unless exactly 15 changed).
- `tests/unit/test_selection_port_fixes.py`.

The 20 kept-skips were not re-run. Most were off-topic for this lane (a
jet-engine build, a layoff vlog, a motivational speech); a few were AI talks
with AI relevance 5 to 7.

`port/selection_run.py --created-after <ISO time with offset>` takes every
unscored video stored since then, with no per-source cap (used for the run
above: `--created-after 2026-12-14T14:30+05:30`, 67 videos).

### RapidAPI on the board's meters (2026-12-14)

`src/services/yt_rapidapi_call_logger.py` also records each YT-API
response's `x-ratelimit-requests-*` reading through the board's own writer
(`collect/usage.py`, meter `youtube`), so the lane's RapidAPI use shows in
Admin -> API usage beside Reddit and X (#748 review, point 3). The machine's
`var/rapidapi-quota.json` is always written. The shared tables are written
only when `BOARD_TELEMETRY_DATABASE_URL` is set, never through the lane's
own `DATABASE_URL`.

**The plan.** The YT-API headers give a monthly quota of **1,770,500
requests** (reading of 2026-12-14 09:14 UTC: 1,769,711 left, reset in 2,090,413
seconds, about 24 days). RapidAPI does not send the tier's name, so it is not
recorded here; the account's RapidAPI page shows it.

**`BOARD_TELEMETRY_DATABASE_URL` is to be set on the lane's machine** (#748
review, agreed 2026-12-14): a quota row on the shared database is the same kind
of write as Reddit's and X's. **Until it is set, the YouTube tab in Admin -> API
usage on the deployed board shows "not measured"**, and the readings stay in
that machine's `var/rapidapi-quota.json`.

## Phase 4: after selection, on captions only (started 2026-12-11)

anooj, 2026-12-11: OpenAI whisper-1 is the transcription engine, as in the
team's code. Access comes from the team and is not here yet, so Phase 4 starts
**without audio transcription** and adds it later.

**What the team's code does after selection** (`src/transcribe_api.py`,
`src/jobs/transcription_cron.py`; neither is ported):

- Captions are fetched first (`src/agents/srt_fetcher.py`). That is enough
  for a quick article (`source='srt'`).
- Audio is then transcribed for every SELECTED video of 10 min to 3.5 h whose
  `merged_text` is empty, captions or not. Captions replace the audio only
  when the download fails (`SRT_FALLBACK_STARTED`).
- The audio path: RapidAPI `/dl`, then a yt-dlp download with cookies, then
  pyannote 3.1 diarization (CPU by default), then whisper-1 in 30 s pieces,
  then enrichment, the article (`source='transcription'`), topics,
  sponsorship and speakers.
- There is no local-Whisper option and no provider switch.

**Ported now** (copied unchanged unless marked):

- `srt_fetcher`, `jobs/srt_backfill_cron` and `services/srt_storage`.
- `ai_pis/module_9_3_external`, for its RapidAPI `/get_transcript` call.
- `srt_article_generation_agent` and `article_generation_agent`.
- `category_classifier` and `system_topic_classifier`.
- The team's OpenRouter client and 5 prompt files.

The article and the two classifiers call a model through `httpx`. With
`LLM_BY_HAND=true` every such call is a by-hand request, as in Phase 3.
Nothing in the port serves an article: the team's `user_articles` routes are
not ported, so an article here is a stored draft.

**Held, and how:**

- **Caption tiers 2 and 3** (youtube-transcript-api against YouTube directly;
  tier 3 with a signed-in account's cookies) run only when
  `SRT_DIRECT_YOUTUBE` is true (LANE RULE in `srt_fetcher.py`). It defaults
  to false, and the local `.env` sets false. A held tier is recorded as
  `held`, and the reason then comes from the RapidAPI tier.
  `tests/unit/test_srt_fetcher_lane.py`.
- **Schedules:** the local `.env` sets `ENABLE_SRT_BACKFILL_HOURLY_CRON`,
  `ENABLE_TRANSCRIPTION_CRON`, `ENABLE_ARTICLE_GENERATION_CRON` and
  `ENABLE_SRT_BACKUP_DAILY_CRON` to false. These steps run by hand
  (`port/run_job.py srt_backfill`).
- **Caption files** go to `downloads/<id>.srt`, which is gitignored
  (`youtube_lane/.gitignore`). They are YouTube's text and never go into
  this repo. S3 is not configured, so `srt_storage` finds nothing there.
- **The yt-dlp subtitle path** (`video_selection_agent.download_subtitle_for_video`)
  stays unreachable: its only route runs through `ai_pis/module_9_5`, which is
  not ported (`port/outbound_allowlist.txt`).

**First run, 2026-12-11, captions only**
(`SRT_BACKFILL_BATCH_SIZE=24 SRT_BACKFILL_GENERATE_ARTICLE=false SRT_BACKFILL_RUN_CLASSIFIERS=false`):

- 24 of the 28 SELECTED videos qualified; the other 4 are under 10 minutes.
- **All 24 got captions from RapidAPI**, with 0 failures, in 88 s (24 calls).
- `video_texts.subtitle` was filled for all 24, averaging 22,285 characters.
  The shortest, a 10-minute video, has 10,315.
- The captions are YouTube's auto-generated text: punctuated, with filler
  words, and overlapping timings. Two files were read against their titles.

**Caption articles, 2026-12-11, two videos, by hand**
(`LLM_BY_HAND_WAIT_SECONDS=1800 SRT_ARTICLE_BATCH_SIZE=2`; the job's
articleless pass):

- 6 model calls, all answered by Claude Code: per video, the article (team
  prompt `article_generation_srt_prompt.md`), then the system-topic
  classifier, then the category classifier. 6 `llm_usage_log` rows, model
  `claude-code-by-hand`, cost NULL. 2 `video_articles` rows,
  `source='srt'`, `status='completed'`. Each got 2 system topics
  (`video_system_topic_mappings`) and 1 category (`video_texts.categories_csv`).
- The writer sent the captions cut at 30,000 characters (until 2026-12-14,
  see "Quotes checked in the lane" below). The 49-minute BharatGen
  interview therefore reached the writer only up to about its midpoint, and
  its article covers that half.
- **Every quoted passage was checked against the caption text the writer
  was given before a reply went back** (9 quotes, 9 found; the check was a
  scratch script then, lane code since 2026-12-14). The team's code checks no quote. Every
  figure in the two articles is in the captions or the description.
- Caption errors were not copied. "LlamaGraph" was left out. "Two cents
  per second" was written as two cents a request, which the talk's own
  figures (1 million requests, $20,000 a month) give. Domain-model names
  that the captions spell inconsistently were described by their field.
- **Open on 2026-12-11:** 25 of 268 videos (2 SELECTED) belonged to a channel row with no
  name and no handle, all from the Home feed, so their article had no
  channel name (19 nameless rows named on 2026-12-14 by
  `port/fill_channel_details.py`). Still open: the team's system-topic prompt joins topic names with
  commas, and one name, "Ideas, Opportunities & Money-Making", contains a
  comma (private defect #42).
- Nothing serves these articles. The team serves any `completed` article
  with no approval step (private defect #38). Both were set to `pending`
  when the approval step below was added.

### Approval before readers see an article (anooj, 2026-12-11)

"Add the approval step just like the team does." What the team does (read
in its code, not assumed):

- The generator writes every article `status='completed'`, and the reader
  route (`user_articles.py`, not ported) serves only `completed`. So an
  article is public the moment it is written.
- An admin can change that afterwards through
  `PATCH /api/v1/admin/articles/{id}` (`status` is `completed`, `pending`
  or `failed`; title and body can be edited too) or `DELETE`. That is
  taking down after publishing, not approving before. The team repo has
  no admin frontend for it.

The lane keeps the team's field and route, and changes only the order:

| | team | lane |
| --- | --- | --- |
| written as | `completed` (public) | `pending` (`ARTICLE_INITIAL_STATUS`; `completed` restores the team's behaviour, anything else is refused) |
| approve | n/a | `PATCH {"status": "completed"}` |
| reject | `PATCH {"status": "failed"}` or `DELETE`, after the fact | `PATCH {"status": "failed"}`: kept, never shown |
| regenerated text | stays `completed` | back to `pending`, even if the old text was approved |

The existence checks change with it (LANE RULE in each file): an article of
**any** status counts as written, so one waiting for approval, or one
rejected, is not written again on every run (`refresh=True` still
rewrites). Before, a non-`completed` article would have been regenerated
every 10 minutes. Files: `article_generation_agent.py` (`_persist_article`,
`_initial_article_status`, the transcription check),
`srt_article_generation_agent.py`, `srt_backfill_cron.py`
(`_select_articleless_candidates`), and `metrics.py` (its "no article yet"
count). Its "completed" count now means approved. The team's admin route
(`admin_articles.py`) was copied unchanged and switched on in
`internal_api.py`. Its `POST generate/{id}` still refuses only when a
`completed` article exists. For a pending one it starts a run that skips
the video, unless `refresh=true`.

**The approver's side** is `port/article_review.py`. It calls the team's
route in-process (FastAPI's TestClient: no server, no scheduler), signed
in through `/api/v1/auth/admin/login` as a local admin, so the route's own
admin check and validation run:

```
.venv/Scripts/python.exe port/article_review.py setup      # once: local admin in .env, team bootstrap
.venv/Scripts/python.exe port/article_review.py pending    # lists them, writes var/article_review/<id>-<video>.md to read
.venv/Scripts/python.exe port/article_review.py approve <id> --note "..."
.venv/Scripts/python.exe port/article_review.py reject  <id> --note "..."
```

`setup` adds `INTERNAL_ADMIN_EMAIL=lane-admin@local` and a generated
`INTERNAL_ADMIN_PASSWORD` to the gitignored `.env` when they are missing.
It never prints the password. Then it runs the team's
`bootstrap_super_admin_account`. Every decision is appended to
`var/article_review/decisions.jsonl` with the status it replaced.

**State on 2026-12-11:** articles 1 and 2 were approved by anooj (2 rows in
`decisions.jsonl`). Then 10 more were written by hand in one run
(`SRT_ARTICLE_BATCH_SIZE=10`, 30 by-hand calls: per video the article, the
system-topic classifier and the category classifier). All 10 are `pending`.
50 quoted passages were checked against the captions the writer was given,
and all 50 were found. One video (49 min) passed the 30,000-character cut
(private defect #43), so its article covers about the first 69% of it.
anooj approved 9 of those 10 and rejected 1 (the 49-minute one).

The remaining 12 captioned SELECTED videos were then written the same way
(36 by-hand calls); 86 quoted passages, all found in the captions. anooj
approved all 12, so 23 articles are `completed` and 1 is `failed`. Two passed the cut: a 31-minute interview-questions talk (the
article covers about 84% of its captions, and its text does not say so) and
a 48-minute walkthrough (about 51%; its text says so). The review page flags
both. Local
Postgres went down twice mid-run when the session that started it ended;
the two articles lost were re-asked with the same request ids and saved,
and article ids skip 54-83 because a restarted server skips cached
sequence values.

### Reading approved articles (anooj, 2026-12-11)

The team's readers' routes are ported unchanged: `src/api/routes/user_articles.py`
and `src/api/models/user_articles.py`, mounted in `src/internal_api.py`. Each
query keeps the team's `va.status = 'completed'` filter, so only an approved
article is served; `tests/unit/test_user_articles_serving.py` fails if a later
copy drops it.

| route | sign-in |
| --- | --- |
| `GET /api/v1/user-app/feeds/articles` (filters, `sort_by`, paging) | optional |
| `GET /api/v1/user-app/feeds/articles/{id}` (full article) | required |
| `GET /api/v1/user-app/feeds/articles/{id}/related` (three rails) | optional |

Checked in-process against the local database on 2026-12-11 (23 completed, 1
failed, 0 pending): the list returned 23, without the rejected article; the
date, relevance, popularity and channel-score sorts and the system-topic
filter answered; the detail returned the article for a signed-in user, 401 for
a guest and 404 for the rejected one; related gave 3 from the same channel and
6 with similar topics.

Also ported: `src/api/routes/user_system_topics.py` and
`src/api/models/system_topics.py` (unchanged; the eight topics the Reader's
topic chips read), and one PORT FIX in `list_articles`: the category filter
also matches `video_texts.categories_csv`, because the topics table holds no
YouTube rows yet and the team's JOIN-only filter returned nothing for every
category (private defect #45). Checked 2026-12-11: software 15, ai-research 9,
startups 4, marketing 2, finance 0, software+startups 18, every card matching,
the same as the `categories_csv` counts over the 23.

**The team's readers' app is not in their repository**, so the page is ours:
**Admin -> YouTube lane -> Reader** in the board's web app (`web/src/ytlane/`).
It lists the approved articles with search, category and topic chips and five
orders, and opens an article with its video (loaded on click, from
youtube-nocookie), key takeaways, body and the three related rails. It reads
these routes through the dev server's `/yt-lane` proxy and writes nothing.

- Category chips come from the categories the approved articles carry,
  counted, because the team's reader takes its list from `GET /user-app/feeds`,
  in `user_app.py`, which is not ported (it imports their AI query modules).
  A chip whose filter comes back empty says so as an error, not as "none".
- "Trending" is the team's `relevance` sort as a guest gets it: views, reader
  engagement and recency, weighted by channel trust. `popularity` is left out:
  it orders exactly as `view_count` does.
- `topics` in the detail and the "same speakers" rail are empty, because
  topics and speakers come from the audio path; the rail says so.

To run it:

```bash
# the lane API, READ ONLY (no scheduler), with sign-in on (defect #44)
API_AUTH_DISABLED=false youtube_lane/.venv/Scripts/python.exe youtube_lane/port/serve_read_only.py 8010
# the board's web app, with the lane's address (dev only; no default address)
cd web && YT_LANE_URL=http://127.0.0.1:8010 npm run dev     # or YT_LANE_URL in the repo's .env
# then /admin -> YouTube lane
```

⚠ **Plain `uvicorn src.internal_api:app` also starts the team's scheduler.**
On 2026-12-11 a start made only to read articles registered 14 jobs (a
five-minute pool watchdog meant to send ntfy alerts, an hourly monitoring job,
weekly discovery through RapidAPI, ...), and the watchdog fired within a
minute; its module is not ported, so it failed on import and sent nothing.
`port/serve_read_only.py` removes the scheduler's startup hook and refuses to
serve if it is not found; `tests/unit/test_reader_support.py` checks the hook
is still where the launcher expects it.

### Quotes checked in the lane, and captions no longer cut at 30,000 (LANE RULE, 2026-12-14)

`src/agents/article_quote_check.py` (OURS) is the scratch checker moved into
the lane. `generate_srt_article_for_video` runs it on every article, from a
model or from Claude Code by hand, against exactly the caption text the
writer was given, BEFORE `_persist_article`. A quote is a `> "..."`
blockquote line or any quoted span of 6+ words; case, whitespace, curly
quotes and the captions' `>>` speaker markers are ignored, anything else must
match. One miss and the article is **not stored**: the call returns
`unmatched_quotes` with the misses, and the article is kept for a person to
read in `var/article_refusals/<stamp>-<video>.json`. Nothing is corrected.
Not checked: who a quote is attributed to, and whether the prose around it is
faithful. The approver reads for those.

Run over the 24 stored articles against their full captions on 2026-12-14:
155 quotes, 0 misses. 50 shorter quoted spans were not checked; a sample read
as terms ("vibe coding", "tests pass"), not passages. 0 blockquote lines
lacked a quotation mark, so none escaped the check that way.

`_SRT_MAX_CHARS` went from 30,000 to 150,000. Over the same 24 articles the
old cut had shortened 4 captions: 59,199 characters (51% reached the
writer), 45,277 (66%), 43,402 (69%, an article that had already failed) and
35,676 (84%). A caption over 150,000 is still cut, and the result says so in
`transcript_cut_at`. The audio-transcript writer (`article_generation_agent.py`)
keeps its own 30,000 cut and has no quote check: audio is not being worked on.

**The 3 cut articles rewritten, 2026-12-14** (`port/rewrite_articles.py 14 1 86`,
by hand, from the full captions): #14 (35,676 characters, 84% seen before),
#1 (45,277, 66%) and #86 (59,199, 51%). Each old row, approval included, is
kept in `var/article_rewrites/` before the writer runs. All three passed the
in-lane quote check (7, 8 and 8 quotes) and went back to `pending`; anooj
approved all three the same day (`var/article_review/decisions.jsonl`), so 23
articles are `completed`, 1 `failed` and 0 `pending` (14 Dec 2026).
#1 was written twice: the first text gave the guest a gendered pronoun
inferred from a name, so it was reworded and re-run through the same path.
#9, also cut, had failed before and was not rewritten.

### Data clean-up and a caption-duplicate flag (2026-12-14)

- **Team defect #26 (a channel row carrying another channel's handle):**
  checked over the 171 channel rows on 2026-12-14. 97 have a handle. A
  unique index on the normalised handle (migration 093) already stops two
  rows sharing one, so the check that means something is whether a handle
  belongs to its row: the 24 rows whose `custom_url` is a handle link agree
  with it, 24 of 24, and all 97 were read against their channel names with
  none belonging to another channel. One was malformed,
  `@nateherk|aiautomation`, built from the display name; a handle cannot
  contain `|`, so it was set to NULL (absent rather than wrong).
- **Team defect #42:** the system-topic prompt listed topic names joined by
  ", ", and "Ideas, Opportunities & Money-Making" contains a comma. It now
  lists one name per line (`PORT FIX` in `src/system_topic_classifier.py`).
  The feed-category names contain no comma, so `category_classifier.py` is
  unchanged.
- **`port/caption_duplicates.py` (OURS):** for every pair of held captions,
  the share of the shorter one's 8-word runs found in the longer one. A clip
  or re-upload scores near 100%, two different talks near 0 (pinned by
  `tests/unit/test_caption_duplicates.py`). It is a flag for a person to
  read, never a gate (rule 8): nothing is dropped or deselected, and it
  writes only `var/caption_duplicates/<stamp>.json`. First run, 2026-12-14:
  24 captions, 276 pairs, highest share 0.4%, none at the 50% default. Its
  threshold is unmeasured until a real duplicate turns up.

### The lane's own admin, and a local Videos page on Blogs (anooj, 2026-12-14)

The team's admin (an Angular app, 62 screens, described in their
`docs/client/05_admin_app_analysis.md`) is not in their repository either, so
these are ours too. Under **Admin -> YouTube lane**, beside the Reader:

- **Dashboard**: the pipeline stage by stage (collected, selected, captions,
  audio, articles, approved; audio is shown as not built), videos by source and
  selection status, model answers and spend, RapidAPI calls in 7 days, and the
  latest runs. A run with no end that started over an hour ago reads "never
  finished".
- **Videos**: every stored video by selection status and source, with search,
  the selection reason and a link to its article.
- **Channels**: channels with their video, selected and approved-article counts
  and a link to each, and a button that copies the not-subscribed ones (name,
  tab, URL) for subscribing by hand.
- **Articles**: every article by status, warning where the captions were cut.
- **Browser control**: the shared browser lock and each platform's state (below).

They read `port/lane_admin.py` (`/api/v1/lane-admin/*`), mounted only by
`port/serve_read_only.py`. Every query runs in a read-only transaction and the
router has no write route (`tests/unit/test_shared_browser.py` checks both).

**The trusted channels are not here.** A channel is trusted when its
`trust_tag` points at a `trust_tags` row with `auto_select`; a person sets that
in the team's admin, so the list lives only in the team's production database.
Neither the repository nor its data dump nor its migrations carry a channel
row. Someone with access would run
`SELECT name, handle, yt_channel_id FROM channels WHERE trust_tag = 'trusted'`.

**Blogs -> Videos** (`/blogs/videos`, `web/src/ytlane/VideosHub.jsx`) lays the
approved articles out the way the team's reader app does in their wireframes
(`docs/frontend/user-app-desktop-wireframes.html`): category pills, speakers,
trending topics and video cards; an article opens with its video first, then
key takeaways and the body. It shows only when `YT_LANE_URL` is set, so it is
local only; without it `/blogs/videos` goes back to `/blogs`.

### The trusted-channel list (LANE RULE, anooj 2026-12-14)

The channels behind our selected videos were never a trust list: selection
picks videos, one at a time, and a channel met through one good video is not
thereby credible (anooj: "randomly selecting these accounts as the trusted
accounts reduce the credibility"). The list is built instead from the
channels this account SUBSCRIBES to, judged on what they publish:

1. `port/fill_channel_details.py [--apply]`: names for channel rows that had
   none (RapidAPI /channel/about, one call each; 19 rows on 2026-12-14).
2. `port/channel_uploads.py --subscribed`: each subscribed channel's uploads,
   one page of RapidAPI /channel/videos (run 14: 37 calls, 1,109 videos).
   It imports `src.internal_api` first, so LLM_BY_HAND and the RapidAPI call
   log are in force, and switches the collector's model step off. **A script
   that calls a team collector WITHOUT that import runs with neither**: the
   by-hand transport is a patch installed by that import. The lane's
   OPENROUTER_API_KEY is the `by-hand` placeholder, so OpenRouter would
   refuse such a request and nothing would be spent, but the request (video
   titles) would leave the machine. The first two runs of step 1 were made
   that way and their 38 RapidAPI calls are not in `rapidapi_call_log`
   (records in var/fill_channel_details/).
3. `port/trust_evidence.py`: per channel, length, news-style, hype and AI
   titles counted over the uploads held, with the proposal rule.
4. `config/trusted_channels.yaml`: the proposal: the rule's answer, the
   reading where it differs, and the evidence, channel by channel; news
   channels marked (and hidden from Admin's channel list). **A news channel
   is a news COMPANY, named by a person** (anooj, 2026-12-14): 7 found by
   reading all 171 channel rows (CNBC, Financial Times, NDTV Profit, Yahoo
   Finance, New York Times Events, Business Today, TIME). A creator who
   covers AI news (Matt Wolfe, WorldofAI…) stays on the list; news-style
   titles, 1 in 8 or more, only keep it out of `trusted`. The first draft
   called 5 subscribed creators "news" by their titles, and that was wrong.
5. `port/apply_trust_list.py --apply`: writes the tags to `channels.trust_tag`
   only when the file says `status: approved` with `approved_by` and
   `approved_on`. A proposal is refused. **Approved by anooj and applied
   2026-12-14** to the local yt_lane_dev: 16 tags written (3 trusted, 13
   reliable), record in var/apply_trust_list/. The 7 news companies stay
   `unknown`, not `untrusted`: whether their videos are auto-rejected was
   left open.

The team's tags are six: `trusted` selects EVERY upload with no model check,
`untrusted` rejects every upload, and `reliable`, `mixed`, `dubious` and
`unknown` leave each video to selection. So `trusted` is kept for channels
whose uploads are nearly all on topic, and a credible channel that also
covers other subjects (a general podcast, a university's whole catalogue) is
`reliable`. Admin -> YouTube lane -> Channels -> Trust list shows the list.

### One browser for YouTube and the board's browser feeds (LANE RULE, 2026-12-14)

The board's browser feeds (X, Reddit, GitHub, daily.dev, Substack, Medium) and
this lane's YouTube collectors drive the same machine's Chrome. They now share
one lock and one way of pausing, so the two can become one task later
(anooj: "eventually these two will come inside one single task").

- `src/shared_browser.py` (ours): `BROWSER_FEEDS_DIR` (the feeds' folder, no
  default) holds `browser.lock`, taken in the feeds' format and refused at
  once if anything holds it, and `state/youtube.json`, in the feeds' keys.
  A sign-in wall or any error pauses YouTube; the next run refuses until a
  person resumes it with a note.
- `src/browser_lock.py` (team file, PORT FIX): `browser_profile_lock`, which
  every YouTube collector opens Chrome inside, now also runs inside
  `youtube_session`.
- `port/browser_control.py` (ours): `status` prints the lock and every
  platform; `resume youtube --note "..."` resumes.

Browser control also reads each feed's run log (`logs/<platform>.log`),
because the state file records only sessions that opened a browser. A run
the lock refused, one skipped for quiet hours, and one stopped before it
finished appear there alone. From 12 to 14 Dec 2026 every feed run refused on
a lock left by a Reddit run that died, while the state read "ready" and Task
Scheduler showed success; the lock was deleted by hand on 14 Dec.

**Browser feeds in Admin** (anooj, 2026-12-14: "each browser control platform
should get space in showcasing the content"): one section per feed (X,
Reddit, GitHub, daily.dev, Substack, Medium) lists the posts each session
kept, with selection's status and reason and a person's verdict, read from
the feeds' session records (`/lane-admin/feeds`, `/lane-admin/feed-posts`).

**A block page switches YouTube off (LANE RULE, anooj 2026-12-14: "fix the
youtube block page").** Before this, the team's subscriptions collector met a
captcha or "unusual traffic" page with a 60 s wait and up to 3 retries, and
the team's check matched its keywords over the page's whole HTML, so a video
title containing "blocked" or "are you a robot" counted as a block. Now
every YouTube collector runs `src/shared_browser.check_page` after it opens a
page: the Home feed, the sign-in check, the chip feed, the subscriptions feed,
and the legacy collector through the team's `check_for_blocks`.

- **Objection:** a 403 or 429 on the page, an address such as
  `google.com/sorry`, a bot-check or "unusual traffic" phrase in the page's
  VISIBLE text, or a captcha element (`config/browser_stops.yaml`). It is
  written to `state/youtube.json` as `switched_off` at once, the browser
  context is closed, and `YouTubeObjected` is raised. Recording and closing
  come first because the team's code catches broad `Exception`s: even a
  swallowed raise leaves nothing to browse with, and the next run refuses.
- **Sign-in address** (`accounts.google.com`, `ServiceLogin`): pauses, as
  before; a person signs in with `port/youtube_login.py` and resumes.
- **Turning it back on:** `resume` refuses an objection. The team lists the
  session id under `objections_cleared` in `config/browser_stops.yaml`, in a
  reviewed change, and a person then resumes with a note.
- The phrases are the interstitials' own words. The team's "are you a robot"
  and "blocked" are left out, since a video title can carry them and a wrong
  objection costs a reviewed change to undo. A miss is not proof all is well.
- The chip rotation job's own timed pause (`settings.chip_collection_paused_until`)
  is left as the team wrote it; it cannot restart YouTube, because every run
  passes `youtube_session`, which refuses while YouTube is switched off.
- `tests/unit/test_shared_browser.py` pins it: each kind of objection, a
  swallowed raise still recorded, a title with "robot" not an objection, a
  sign-in only pausing, only a listed session resuming, missing rules refusing.

**A daily cap and robots.txt (LANE RULE, anooj 2026-12-14: "add robots.txt
and daily cap for youtube").** Both are in `config/browser_stops.yaml` and
enforced in `src/shared_browser.youtube_session`, before Chrome opens:

- **Cap:** at most `sessions_per_day` (2, the feeds' figure for one signed-in
  account) YouTube sessions start on one local date, whatever their outcome.
  Home and the subscriptions feed fill a day, so a chip run that day is
  refused. A refused run is not a session and pauses nothing.
- **robots.txt:** asked about the job's own pages (`robots.pages`, by its
  `browser_profile_lock` job name; a job not listed is refused) through the
  board's `RobotsGate` with the board's identifying `USER_AGENT` (the lane's
  `.env`; no USER_AGENT refuses). Every youtube.com page `check_page` then sees
  is asked on the same gate; consent and sign-in pages on other hosts are
  judged by the stop rules. The answers stay on the session record.
  `on_disallow: stop`: YouTube OBEYS robots.txt (the feeds only record it). A
  Disallow refuses the run before Chrome opens, or pauses YouTube when a later
  page is disallowed. On 2026-12-14 robots.txt allowed `/`,
  `/feed/subscriptions` and `/@<handle>/videos` for that User-Agent.
- `tests/unit/test_shared_browser.py` pins both, with a test gate (no network).

Still not met, compared with the feeds: the browser's User-Agent is Chrome's
own, without the board's identifying string (robots.txt is asked with it), and
there is no minimum gap between sessions or quiet hours.

### Topic articles from the five feeds (LANE RULE, anooj 2026-12-14)

anooj: "Just like we are making articles for a single youtube video, we have
to make article combining topics from the other 5 platforms". The choices,
answered by anooj the same day: SELECTED posts of the last 7 days; a topic
needs 3+ posts from 2+ platforms; X, Reddit, Substack, daily.dev and GitHub
only (YouTube keeps its per-video articles); the same shape as a video
article, pending until a person approves.

It follows the team's X research pipeline (one subject per topic, clusters of
at least 3, then one article from the cluster's posts), with the output
fields of the team's `article_generation_srt_prompt.md`. All of it is ours:

- `prompts/topic_grouping_prompt.md`, `prompts/topic_article_prompt.md`.
- `src/agents/topic_articles.py`: the pool (SELECTED, non-promoted posts with
  text, one copy per post, the latest session's), code's check of the
  grouping (a post in one topic at most; a topic short of posts or platforms
  is dropped with its reason) and of each article: a quote must appear in a
  Substack, daily.dev or GitHub post (X and Reddit are paraphrased, never
  quoted); every number in digits must appear in the posts; no link, domain
  or handle; sources from 2+ platforms. A failing article is stored nowhere,
  only written to `var/topic_article_refusals/`.
- `db/migrations/179_topic_articles.sql`: `topic_articles` (status pending /
  completed / failed, as `video_articles`) and `topic_article_sources` (a
  post's id, link and author, never its text).
- `port/topic_articles.py`: `pool`, `group`, `write <run.json> [--topic N]`
  (a topic already stored from that run is skipped), `pending` (review files
  in `var/topic_article_review/`), `approve` / `reject <id>`.

Not checked by code: whether the prose is faithful to the posts. The
approver reads for that.

**First run, 2026-12-14:** 287 SELECTED posts from 8 to 14 Dec (X 148,
Reddit 90, daily.dev 28, Substack 16, GitHub 5). Grouping, by hand, kept 18
topics; clusters with posts from one platform only (SEO after AI Overviews and
MCP servers on Reddit, image and video models and healthcare AI on X, RAG
explainers on daily.dev) do not qualify. No topic used a GitHub post. 18
articles stored, pending. A dict-row connection broke the first store
(`KeyError: 0`, rolled back, nothing kept), so `persist` now asks for tuple
rows. Wording that the posts do not support was removed by hand from 6 pending
articles; each change is listed in `var/topic_article_review/edits-20261214.md`.

### Topics and clustering from captions (LANE RULE, anooj 2026-12-14)

anooj: "start with topics and clustering captions". The team's stage 5 (their
`docs/system-flow.md`): each video split into topics, each topic mapped to the
segments that discuss it with their time ranges, plus tags, personas and
categories. The team runs it on audio transcripts; the lane has captions only,
so it runs on those. The team already labels caption-based topics
`transcript_source = 'srt'` (`ai_pis/module_9_3_external.py`), and so do we.

Copied unchanged: `src/agents/topic_generation_agent.py` and its two prompts
(`prompts/Topic_Generation_Enriched_Prompt.md`, `Topic_Generation_Agent_Prompt.md`).
The live path is its `run_enriched` (topic generation and clustering in one
pass, sections of 2,500-3,000 tokens, topics with one title merged across
sections); the team's separate `ClusteringAgent` is not on that path and is
not copied. Its quality gate and SQL come from `transcribe_api.py`, which is
not copied (it downloads audio); they are in our file with their line numbers.

Ours: `src/agents/caption_topics.py` and `port/caption_topics.py`
(`candidates`, `run <video_id>...`, `show <video_id>`).

- **Segments:** caption cues joined into segments of about 30 seconds
  (`CAPTION_SEGMENT_SECONDS`), since captions have no speaker turns.
- **Checks before storing** (a failing topic is refused, never corrected, and
  listed in the run's report, `var/caption_topics/<id>-<stamp>.json`): parts
  present; each segment one of the video's, with its times exactly as given;
  personas and categories from the active lists; tag scores 0-100; every
  number in digits in the captions. A section whose model call failed
  refuses the whole video. **Not checked:** whether a summary is faithful to
  the captions, and whether a segment really discusses its topic.
- **PORT FIX** (team defects in the copied SQL): the short `summary` was
  overwritten by `detailed_summary`; `transcript_quality_score` was computed
  and never stored; `transcript_source` was hard-coded `'whisper'`; a
  "General" topic was filed under the first category in the table, and an
  unknown category name was created as a new category; all of a video's topics
  now go in one transaction.

**First run, 2026-12-14, by hand:** 2 of the 24 SELECTED videos with captions:
a 10-minute talk (20 segments, 1 section, quality 8.6) and a 44-minute
interview in English and Hindi (86 segments, 3 sections, quality 7.6). 37
topics proposed, 37 stored, none refused: 134 topic segments, 116 persona
rows, 119 topic tags, every topic with a category. Wording was reread against
the captions before each reply; names the captions spell by ear (people,
some products) were left out rather than repeated.

**Second run, 2026-12-14, by hand:** the other 22 of those 24 videos, 34
sections (12 videos in 1 section, 10 in 2 to 5), caption quality 7.4 to 9.4.
186 topics drafted; 9 continued a topic from an earlier section under the same
title and were merged by the team's code; 177 stored, none refused by the
checks. With the first run: 214 topics over all 24 videos, 1,165 topic
segments, 540 persona rows, 682 topic tags, 254 category links; no topic
without a segment, and no video with captions left without topics (counted on
the local `yt_lane_dev` after the run). The reread changed wording before
submitting in 17 of the 34 sections (counted from the session's notes; most
names were already left out when drafting): misheard caption words were left
out rather than corrected into a guess, people were named by role, claims were
attributed to the video, and a sponsored segment is mentioned, never made a
topic. One clip (an argument with a chatbot, no information in it) was left
without a topic. The run logs psycopg's "rolling back returned connection" 7
times: a read-only connection going back to the pool, not a failed write.

## Run it locally

```bash
# once: Postgres on :5433 (the board's dev server), then
/c/Users/anooj/AppData/Local/Python/pythoncore-3.11-64/python.exe -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-phase1.txt
# .env (gitignored): POSTGRES_URL / DATABASE_URL = postgresql://postgres@localhost:5433/yt_lane_dev
DATABASE_URL=postgresql://postgres@localhost:5433/yt_lane_dev .venv/Scripts/python.exe scripts/init_db.py
# the API without the team's scheduler (plain uvicorn runs their jobs: see "Reading approved articles")
API_AUTH_DISABLED=false .venv/Scripts/python.exe port/serve_read_only.py 8010
.venv/Scripts/python.exe port/phase1_check.py      # run records and cost logging, offline
# tests: the team's tests/conftest.py, unchanged; integration tests need POSTGRES_URL
# and delete their own 'test-' rows afterwards
set -a; . ./.env; set +a; .venv/Scripts/python.exe -m pytest tests -m integration
```

New migrations go in `db/migrations/` as the team's do: the next number after
their last (176), a `-- Migration NNN:` header with the background, no
`BEGIN`/`COMMIT` (as in their 173-176), applied by `scripts/init_db.py`, which
records each file in `migration_history`. Ours say `PORT FIX` in the header.
A migration that has been applied is never edited: a change goes in the next
number.

`API_AUTH_DISABLED` must be set in the shell, not only in `.env`.
`src/api/utils.py` reads it when it is first imported, and that happens before
`internal_api.py` calls `load_dotenv()`. The team's code behaves the same way.

Speech-to-text is not built: Phase 4 runs on captions only until the team's
Whisper access arrives (see Phase 4). Data comes from RapidAPI since
2026-12-11; the official YouTube API bridge stays as the backup.
