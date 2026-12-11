# AI Video Sampling & Channel Classification Logic

## 1. Objective

Design a scalable and reproducible logic to:

- Select **100 videos** from a given list of channels
- Classify each video as **AI-related** or **Non-AI-related**
- Compute **AI vs Non-AI ratio** per channel
- Aggregate **total views of AI-related videos** per channel

This output will help rank and understand how strongly each channel focuses on AI content.

---

## 2. Inputs

### 2.1 Channel List (Source of Truth)

All channels are taken **directly from the database**.

Source table: `channels`

- `id` (SERIAL PRIMARY KEY - Internal numeric id)
- `yt_channel_id` (TEXT NOT NULL UNIQUE - YouTube channel id, primary join key across the app)
- `name` (TEXT)
- `custom_url` (TEXT)
- `subscribers_est` (BIGINT)
- `country` (TEXT)
- `initial_full_scrape_completed` (BOOLEAN DEFAULT FALSE NOT NULL)
- `is_subscribed` (BOOLEAN DEFAULT FALSE NOT NULL)
- `initial_scraped_at` (TIMESTAMPTZ)
- `created_at` (TIMESTAMPTZ DEFAULT NOW() NOT NULL)
- `updated_at` (TIMESTAMPTZ DEFAULT NOW() NOT NULL)

Notes:

- Joins in this project use `yt_channel_id`.
- No columns for `total_video_count` or `last_video_published_at` exist; derive these from `videos` where needed.

**Important:**

- No external or manual channel list is used
- Sampling always considers **all channels present in the DB at runtime**
- Newly added channels are automatically included in the next sampling run

---

### 2.2 Videos Dataset

From `videos` table:

- `id` (BIGSERIAL PRIMARY KEY - Internal numeric id)
- `yt_video_id` (TEXT NOT NULL UNIQUE - YouTube video id)
- `yt_channel_id` (TEXT NOT NULL - YouTube channel id, join key to channels)
- `title` (TEXT NOT NULL)
- `watch_url` (TEXT NOT NULL)
- `description` (TEXT)
- `published_at` (TIMESTAMPTZ)
- `duration_sec` (INT)
- `view_count` (BIGINT)
- `like_count` (BIGINT)
- `comment_count` (BIGINT)
- `is_live` (BOOLEAN DEFAULT FALSE)
- `language` (TEXT)
- `category` (TEXT)
- `thumbnail_url` (TEXT)
- `thumb_object_key` (TEXT)
- `raw_payload` (JSONB)
- `keywords_csv` (TEXT - normalized comma-separated keywords from RapidAPI enrichment)
- `relevance_score` (NUMERIC - optional score 0..1 from selection agents)
- `status` (video_status NOT NULL DEFAULT 'NEW')
- `created_at` (TIMESTAMPTZ DEFAULT NOW() NOT NULL)
- `updated_at` (TIMESTAMPTZ DEFAULT NOW() NOT NULL)

Related tagging tables (optional joins):

- `video_tags(yt_video_id, tag_id)` and `tags(id, name, type)`

---

## 3. Video Selection Logic (100 Videos)

### 3.1 Goal

Ensure fair, recent, and representative sampling across all channels. Since RapidAPI returns paginated results (typically 30 videos per call), implement continuation-based pagination to collect sufficient videos per channel.

### 3.2 Strategy

**Stratified Sampling by Channel with Pagination**

1. Let `N` = total number of channels
2. Initial quota per channel:
   ```
   base_quota = floor(100 / N)
   ```
3. Remaining slots:
   ```
   remaining = 100 - (base_quota * N)
   ```
4. Distribute remaining slots to channels with:
   - Higher subscribers
   - Higher recent upload frequency

### 3.3 Video Collection via RapidAPI

**Pagination Logic:**
- Each RapidAPI call returns ~30 videos plus a `continuation` token
- Use continuation token for subsequent calls to get more videos
- Continue until quota is filled or no more videos available

**Response Structure:**
```json
{
  "continuation": "next_page_token...",
  "data": [
    {
      "type": "video",
      "videoId": "string",
      "title": "string",
      "description": "string",
      "viewCountText": "90,664 views",
      "viewCount": "90664",
      "publishedTimeText": "1 year ago",
      "publishDate": "2025-01-20",
      "publishedAt": "2025-01-20T00:00:00Z",
      "lengthText": "23:11"
    }
  ]
}
```

### 3.4 Video Selection Rules (per channel)

Videos are ordered by:

1. `published_at DESC` (recency first from API response)
2. `view_count DESC` (popularity tie-breaker)

Select top `allocated_quota` videos per channel (identified by `yt_channel_id`).

### 3.5 Edge Cases

- If a channel has fewer videos than its quota, take all available
- Redistribute unused quota to other channels
- Handle rate limits and API failures gracefully
- Store continuation tokens for resumable pagination

---

## 4. AI Classification Logic

### 4.1 Classification Output

Each video is tagged as:

- `is_ai_related = true | false`

### 4.2 Hybrid Classification Approach (Recommended)

#### A. Keyword-Based Heuristic (Fast filter)

Check title, description, and available keywords for AI terms:

**Core AI Keywords**

- artificial intelligence
- ai
- machine learning
- deep learning
- llm, gpt, chatgpt
- generative ai
- computer vision
- neural network
- prompt engineering

Keyword hit score:

```
ai_score = number of keyword matches
```

Threshold:

```
ai_score >= 1  -> AI-related
```

#### B. LLM-Based Classification (High accuracy)

For precise AI classification, use the same agent architecture as current home selection. The LLM prompt should be based on `prompts/home_selection_prompt.txt` but adapted for channel history collection:

Input format (per video from RapidAPI):
```json
{
  "videoId": "f4-a2li1Dp0",
  "title": "Goodbye ChatGPT o1... Ultimate Claude 3 Guide 2025 (How to use Claude AI for beginners)",
  "description": "#sponsored Check out Lyzr AI here! https://hubs.ly/Q02_mB_z0...",
  "viewCountText": "90,664 views",
  "viewCount": "90664",
  "publishedTimeText": "1 year ago",
  "publishDate": "2025-01-20",
  "publishedAt": "2025-01-20T00:00:00Z",
  "lengthText": "23:11",
  "language": "en",
  "durationSec": 1391,
  "channelId": "string",
  "keywords_csv": "string",
  "category": "string"
}
```

Expected output format:
```json
{
  "decisions": [
    {
      "videoId": "string",
      "status": "SELECTED" | "SKIPPED",
      "skip_reason": "STRING" | null,
      "select_reason": "STRING" | null,
      "relevanceScore": 7,
      "rationale": "explanation for the relevanceScore"
    }
  ]
}
```

Map LLM output to database fields:
- `status == "SELECTED"` → `is_ai_related = true`
- `status == "SKIPPED"` → `is_ai_related = false`
- `ai_classification_source = 'llm'`
- `ai_classified_at = NOW()`
- `relevanceScore` → update existing `relevance_score` column

Notes:
- Use surface = 'HISTORY_COLLECTION' to distinguish from HOME surface decisions
- Apply same AI-only scope as home selection: explicit AI/ML/LLM keywords required
- Leverage existing prompt structure and validation logic from `prompts/home_selection_prompt.txt`
- Convert RapidAPI response fields to match existing agent input format
- Duration calculation: parse `lengthText` ("23:11") to `durationSec` (1391)

---

## 5. Data Model Additions

### 5.1 Videos Table (Derived Fields)

The following columns are to be added on `videos` (proposed migration):

```sql
ALTER TABLE videos ADD COLUMN is_ai_related BOOLEAN;
ALTER TABLE videos ADD COLUMN ai_classified_at TIMESTAMPTZ;
ALTER TABLE videos ADD COLUMN ai_classification_source TEXT; -- 'keyword' | 'llm'
```

### 5.2 Channel Metrics Table (Optional Materialized View)

```
yt_channel_id
sampled_video_count
ai_video_count
non_ai_video_count
ai_ratio
ai_total_views
```

---

## 6. Metrics & Calculations

### 6.1 Per Channel Metrics

**AI Video Count**

```
ai_video_count = COUNT(*) WHERE is_ai_related = true
```

**Non-AI Video Count**

```
non_ai_video_count = COUNT(*) WHERE is_ai_related = false
```

**AI Ratio**

```
ai_ratio = ai_video_count / total_sampled_videos
```

**Total AI Views**

```
ai_total_views = SUM(view_count) WHERE is_ai_related = true
```

---

## 7. Example SQL (Conceptual)

### 7.1 AI Ratio per Channel

Assuming a temporary CTE `sampled` that holds the 100 sampled videos per Section 3 and includes `yt_video_id`, `yt_channel_id`, and the derived `is_ai_related` flag (stored on `videos`):

```
WITH sampled AS (
  -- Populate according to Section 3's sampling logic
  -- Columns: yt_video_id, yt_channel_id
  SELECT ...
)
SELECT
  v.yt_channel_id,
  COUNT(*) AS sampled_videos,
  COUNT(*) FILTER (WHERE v.is_ai_related) AS ai_videos,
  ROUND(
    COUNT(*) FILTER (WHERE v.is_ai_related)::NUMERIC / COUNT(*),
    2
  ) AS ai_ratio
FROM sampled s
JOIN videos v ON v.yt_video_id = s.yt_video_id
GROUP BY v.yt_channel_id;
```

### 7.2 Total AI Views per Channel

```
WITH sampled AS (
  -- Populate according to Section 3's sampling logic
  -- Columns: yt_video_id, yt_channel_id
  SELECT ...
)
SELECT
  v.yt_channel_id,
  SUM(v.view_count) AS ai_total_views
FROM sampled s
JOIN videos v ON v.yt_video_id = s.yt_video_id
WHERE v.is_ai_related = true
GROUP BY v.yt_channel_id;
```

---

## 8. Output Dataset

Final output per channel:

- `yt_channel_id`
- `channel_name` (from `channels.name`)
- `sampled_video_count`
- `ai_video_count`
- `non_ai_video_count`
- `ai_ratio`
- `ai_total_views`

---

## 9. Automation & Refresh Strategy

### 9.1 Ingestion Sources and Canonical Storage

The `videos` table is the canonical store for discovered videos (not AI-only). Ingestion sources include `SUBSCRIPTIONS`, `HOME`, `KEYWORDS`, `AI_FILTERED`, and `NEW_TO_YOU` (tracked via `ingestion_runs.source`). For HOME-like runs, occurrences are logged to the mapping table `home_run_items` for analytics.

---

### 9.2 New Video Identification Logic

A video is considered **new** if:

```
yt_video_id NOT IN (SELECT yt_video_id FROM videos)
```

Sources of truth for discovery/logging:

- Insertions into `videos` by the collectors
- Occurrence logs in `home_run_items` (per run)

---

### 9.3 Processing Flow (Idempotent)

1. Fetch latest uploads from each source (subscriptions/home/keywords/etc.)
2. Upsert into `videos` (canonical store)
3. Log occurrences to `home_run_items` for HOME-like runs
4. Run AI classification on:
   - Newly inserted videos, or
   - Videos without `is_ai_related` decision
5. Update `videos` with:
   - `is_ai_related`
   - `ai_classified_at`
   - `ai_classification_source`

---

### 9.4 Required Metadata Additions

#### Videos Table (proposed additions)

```sql
ALTER TABLE videos ADD COLUMN is_ai_related BOOLEAN;
ALTER TABLE videos ADD COLUMN ai_classified_at TIMESTAMPTZ;
ALTER TABLE videos ADD COLUMN ai_classification_source TEXT; -- 'keyword' | 'llm'
```

Existing helpful columns:

- `keywords_csv` (TEXT)
- `relevance_score` (NUMERIC)
- `status` (video_status)

#### History Collection Mapping (new table needed)

For channel history collection runs, create a mapping table similar to `home_run_items`:

```sql
CREATE TABLE channel_history_run_items (
  id BIGSERIAL PRIMARY KEY,
  run_id UUID NOT NULL,
  yt_video_id TEXT NOT NULL,
  yt_channel_id TEXT NOT NULL,
  surface TEXT NOT NULL DEFAULT 'HISTORY_COLLECTION',
  rank_position INT,
  collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  context JSONB,
  CONSTRAINT channel_history_run_items_run_vid_uk UNIQUE (run_id, yt_video_id)
);

CREATE INDEX ix_channel_history_run_items_vid ON channel_history_run_items (yt_video_id);
CREATE INDEX ix_channel_history_run_items_run ON channel_history_run_items (run_id);
CREATE INDEX ix_channel_history_run_items_channel ON channel_history_run_items (yt_channel_id);
```

#### Run Metadata (existing)

```sql
ingestion_runs (
  id BIGSERIAL PRIMARY KEY,
  source ingestion_source NOT NULL,  -- includes SUBSCRIPTIONS, HOME, KEYWORDS, AI_FILTERED, NEW_TO_YOU
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ended_at TIMESTAMPTZ,
  status ingestion_status NOT NULL,
  counters JSONB,
  error_summary TEXT
)
```

Add new ingestion source for channel history:

```sql
ALTER TYPE ingestion_source ADD VALUE 'CHANNEL_HISTORY';
```

---

### 9.5 Example Update Logic (Conceptual SQL)

```sql
-- Update AI flags on existing/newly inserted videos after classification
UPDATE videos v
SET
  is_ai_related = s.is_ai_related,
  ai_classified_at = NOW(),
  ai_classification_source = s.source,
  relevance_score = s.relevance_score
FROM (
  SELECT
    yt_video_id,
    CASE WHEN status = 'SELECTED' THEN true ELSE false END as is_ai_related,
    'llm' as source,
    relevance_score
  FROM staging_ai_classifications  -- ephemeral staging with LLM outputs
) s
WHERE v.yt_video_id = s.yt_video_id;

-- Log the collection run items
INSERT INTO channel_history_run_items (run_id, yt_video_id, yt_channel_id, rank_position, context)
SELECT
  :run_id,
  yt_video_id,
  yt_channel_id,
  ROW_NUMBER() OVER (PARTITION BY yt_channel_id ORDER BY published_at DESC),
  jsonb_build_object('sampled_for_ai_classification', true)
FROM sampled_videos_for_classification;
```

---

### 9.6 Guarantees

- No duplicate videos in `videos`
- Only AI-related videos are promoted
- Full audit trail preserved in history table
- Safe to re-run (idempotent)

---

## 10. AI Classification Flagging (Canonical Videos Table)

### 10.1 Core Rule

All discovered videos are stored in `videos`. AI detection sets flags on those rows; no separate promotion step is required.

---

### 10.2 Relevant Tables

```
videos
- yt_video_id (PK)
- yt_channel_id
- title
- description
- published_at
- view_count
- keywords_csv
- relevance_score
- is_ai_related (proposed)
- ai_classified_at (proposed)
- ai_classification_source (proposed)

home_run_items (mapping per run)
ingestion_runs (run metadata)
```

---

### 10.3 New Video Detection

A video is considered **new** if:

```
yt_video_id NOT IN (SELECT yt_video_id FROM videos)
```

Only these new (or previously unclassified) videos are queued for AI classification and flagging.

---

### 10.4 Classification Workflow (Idempotent)

1. Collect latest uploads from each channel/source
2. Insert/upsert into `videos`
3. For new/unclassified videos, run AI classification
4. Update flags on `videos` as per Section 9.5

---

### 10.5 Example Classification Update SQL

```sql
-- Step 1: Determine channel quotas using stratified sampling
WITH channel_quotas AS (
  SELECT
    c.yt_channel_id,
    c.name,
    GREATEST(1, FLOOR(100.0 / COUNT(*) OVER())) as base_quota,
    c.subscribers_est
  FROM channels c
  WHERE c.is_subscribed = true
)
SELECT * FROM channel_quotas ORDER BY subscribers_est DESC;

-- Step 2: Collect videos via RapidAPI channel history calls
-- (Implemented in application code with pagination using continuation tokens)
-- For each channel:
--   1. Call RapidAPI channel videos endpoint
--   2. Collect up to base_quota videos using continuation pagination
--   3. Parse response and insert into videos table
--   4. Log to channel_history_run_items table

-- Step 3: Feed sampled videos to LLM for classification
WITH sampled_videos AS (
  SELECT
    v.yt_video_id,
    v.yt_channel_id,
    v.title,
    v.description,
    v.keywords_csv,
    v.language,
    v.duration_sec,
    v.view_count,
    v.category,
    v.status,
    chr.run_id
  FROM videos v
  JOIN channel_history_run_items chr ON v.yt_video_id = chr.yt_video_id
  WHERE chr.surface = 'HISTORY_COLLECTION'
    AND v.is_ai_related IS NULL  -- Only unclassified videos
    AND chr.run_id = :current_run_id
)
SELECT
  yt_video_id as videoId,
  title,
  description,
  COALESCE(language, 'en') as language,
  COALESCE(duration_sec, 0) as durationSec,
  yt_channel_id as channelId,
  COALESCE(view_count, 0) as viewCount,
  COALESCE(keywords_csv, '') as keywords_csv,
  COALESCE(category, '') as category
FROM sampled_videos;

-- Step 4: Update videos with AI classification results
UPDATE videos v
SET
  is_ai_related = s.is_ai_related,
  ai_classified_at = NOW(),
  ai_classification_source = 'llm',
  relevance_score = s.relevance_score,
  status = CASE
    WHEN s.is_ai_related THEN 'SELECTED'::video_status
    ELSE 'SKIPPED'::video_status
  END
FROM (
  SELECT
    yt_video_id,
    CASE WHEN status = 'SELECTED' THEN true ELSE false END as is_ai_related,
    relevance_score::NUMERIC / 10.0 as relevance_score  -- Convert 1-10 to 0-1
  FROM staging_llm_decisions
) s
WHERE v.yt_video_id = s.yt_video_id;
```

---

## 11. Summary

This design ensures:

- Fair cross-channel representation in the 100 video sample
- Reliable AI vs Non-AI classification using LLM agents (based on existing `prompts/home_selection_prompt.txt`)
- Actionable channel-level AI metrics and ratios
- Complete schema alignment with existing database structure
- Integration with existing ingestion pipeline and run tracking
- Scalable and auditable implementation with proper logging

Key implementation notes:

- Leverage existing LLM classification infrastructure
- Use `feed_type = 'HISTORY_COLLECTION'` to distinguish from HOME decisions
- Apply proposed migrations for AI classification fields
- Create `channel_history_run_items` table for proper audit trail
- Update `ingestion_source` enum with `'CHANNEL_HISTORY'` value
