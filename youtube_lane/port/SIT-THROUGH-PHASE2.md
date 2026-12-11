# Phase 2 sit-through: our port against the team's project

Done 2026-12-11, on branch `feat/youtube-lane-build` (local), against the
team's repo at main 0fac27b. Every count below was taken that day on the
local database `yt_lane_dev`, from a handful of capped runs. It is test data,
not a week of collection.

## 1. What Phase 2 asks for, and where it stands

From the plan page's Phase 2 ("Discovery and channels"):

| Plan item | Team's code | In our port | Ran here |
| --- | --- | --- | --- |
| Search, details and channels through YT-API | `rapidapi_search_client`, `rapidapi_client`, `rapidapi_channel_client` | ported (1 fix) | yes: keyword search, `/video/info`, `/channel/about` |
| Keyword search | `keywords` job | ported | yes, twice |
| Channel discovery | keyword and related discovery jobs; `channel_history_collector` | the two discovery jobs ported (fix); **channel history NOT ported** | keyword discovery yes; related discovery has nothing to read (team defect 12) |
| Subscriptions, Home, chip rotation | three collectors and `chip_rotation_cron` | ported (fixes 18, 19) | yes, each once or twice, 1 scroll |
| Channel scores and the trust queue | DB procedure `refresh_channel_scores`, called only by the weekly trust review | ported unchanged | yes: 186 of 186 channels scored, 1 inactive channel queued |
| Daily keyword mining with candidates | `keyword_performance_cron` | ported unchanged; Claude Code is the model, by hand | checked offline; no input until Phase 3 |
| Engagement tags | a DB trigger on `videos` (migration 064) | present (team's migrations) | yes, but see finding 2 |
| Keyword analytics | `routes/keyword_analytics.py` (screens only) | **not switched on** | no |
| Admin screens | `channels`, `admin_channels`, `channel_suggestions`, `keywords`, `keyword_analytics`, `admin_keyword_tags`, `chip_rotation`, `admin_home`, `channel_history`, `rapid_search`, `rapidapi` routers | **not switched on** (`# NOT PORTED YET`) | no |
| Done when: seven days of counts | — | — | **not started** |

The 14 scheduler jobs that belong to Phase 2:

| Job | State | Note |
| --- | --- | --- |
| subscriptions, home, chip_rotation | ported, ran | browser jobs, off in the scheduler, run by hand |
| keywords, keyword_channel_discovery, related_channel_discovery | ported, ran | |
| channel_trust_review | ported unchanged, ran | |
| keyword_mining, keyword_performance | ported unchanged | mining by hand; performance's trending step fails on a missing import (team defect 17) |
| channel_history | **not ported** | samples channels' recent uploads through RapidAPI `/channel/videos` |
| auto_play | **not ported** | watches selected videos 40–85% to shape recommendations; needs the person-imitating methods we removed |
| ai_filtered, new_to_you | **not ported** | the legacy separate collectors; chip rotation covers both chips |
| keyword_hits | not Phase 2 | indexes keywords in transcript segments: Phase 5 |

## 2. Files

`port/manifest.py`: 240 files identical to the team's, 14 edited, 2 ours
(`official_api_bridge.py`, `yt_rapidapi_call_logger.py`); 196 of 197
migrations identical.

Every change in an edited Python file carries a marker. A check over all 62
change blocks found each one with a `PORT FIX`, `PORT NOTE` or
`NOT PORTED YET` comment on it or on the block it belongs to. It also found
one stale note: the Home collector still said `anti_detection` was not
ported. Corrected.

What we changed, by kind:

- **Defects fixed in our copy (anooj's go-ahead each time):** 10 (keyword
  videos lost their publish date), 11 (discovery jobs misused the connection
  pool), 15 (YouTube RapidAPI calls not logged to the database), 18 (Home
  never saw a NEW video), 19 (subscription cards parsed as "Unknown" after
  YouTube renamed its classes).
- **Our decisions:** `anti_detection` keeps only pacing, the navigation cap
  and the captcha stop. Sign-in is done by hand in plain Chrome
  (`port/youtube_login.py`), and `authentication_recovery` refuses instead
  of signing in. The legacy subscription fallback runs only when the feed
  collector cannot be imported. Keyword mining's model is Claude Code, by
  hand.
- **Environment:** launches use `PLAYWRIGHT_CHANNEL=chrome`, because the
  bundled Chromium cannot read Chrome's saved login on Windows.

## 3. Does it behave like the team's?

- **Log records have the same shape.** The team's repo keeps its own run logs
  from February 2026. The field names in ours match theirs exactly in the
  four logs both sides have: home recommendations (10 key paths), Home
  enrichment audit (4), keyword search (13) and channel details (12). The
  fifth, `logs/discovery`, is written by the Home selection agent (Phase 3),
  so ours is empty.
- **Run records:** like the team's, only `ingestion_runs` records the
  collectors. The discovery jobs, keyword mining and the trust review leave
  no run record in either system (only transcription, articles and caption
  backfill write `cron_runs`).
- **Silent gaps:** 28 `src.*` modules are imported somewhere in our port but
  not ported, every one inside a `try`. For Phase 2 code they are the two
  selection agents (Phase 3), `audio_prefetch` (Phase 4) and the legacy
  collectors. Each is skipped with a logged error or quietly. None stops a
  Phase 2 job; the selection agent's missing import is logged after every
  Home and chip run.

## 4. Findings

1. **The config's tiny collection limits are not in force** (team defect
   21). Home's `max_cards: 3` is read and only logged, so a run keeps every
   card in its scroll window (46 here). The feed's `feed_video_limit: 3` is
   read only by the legacy collector. Our plan page lists them as a finding
   ("3 Home cards, 3 feed videos"), and that line is wrong in effect. Also,
   by design: the subscriptions first-run cap is dropped as soon as a batch
   holds any video already stored by another feed.
2. **Engagement tags turn to "declining" on any rewrite** (team defect 20).
   The trigger fires on an UPDATE that names `view_count`, even with the
   same value, and then computes a trend of 0. Tested in a rolled-back
   transaction: four videos tagged `low_engagement`, `moderate` and `rising`
   all became `declining`. In our database every Home video (69 of 69) and
   33 of 34 "New to you" videos read `declining`. Phase 3's virality signal
   (weight 0.25) is read from this tag.
3. **Fix 10 reaches the database, for new videos only.** The second keyword
   run stored 4 new videos, each with a publish date. The 9 already stored
   keep their empty date, because storage does not refresh an existing row.
   That run's counters (found 20, new 4, existing 9) do not add up; not
   traced.
4. **Subscription rows from before fix 19 keep "Unknown"** (140 of 186): the
   24-hour window no longer reaches them.

## 5. Phase 2 state, 2026-12-11

| Source | Videos | With publish date | With duration | 10 min or longer |
| --- | ---: | ---: | ---: | ---: |
| Subscriptions | 186 | 52 | 52 | 36 |
| Home | 69 | 69 | 69 | 57 |
| New to you (chip) | 34 | 34 | 34 | 33 |
| Keyword search | 24 | 4 | 24 | 19 |

Channels: 192. The 186 that existed when the trust review ran are scored;
the 6 added by the later keyword run wait for the next review. RapidAPI: 160
YT-API requests logged (`pipeline='youtube_rapidapi'`); the plan's
remaining count read 1,770,340 of 1,770,500 at the lowest. The official API, used before the RapidAPI key
arrived: 28 calls.

## 6. Left for Phase 2, and the decisions in it

- Port `channel_history_collector` (RapidAPI, no browser).
- Switch on the Phase 2 routers listed in section 1, which give the
  channels, trust queue, chips, keywords and keyword analytics screens.
- Decide on `auto_play`. It is part of the team's system, but it works by
  watching videos the way a person would, which the 2026-12-09 decision
  rules out.
- Decide on defects 20 and 21.
- The seven days of counts: the browser jobs would have to run on a
  schedule on this machine.
