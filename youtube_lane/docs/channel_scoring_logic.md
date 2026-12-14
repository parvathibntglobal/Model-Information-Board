# Channel Scoring Logic Documentation

## Overview

This document defines the comprehensive scoring logic for YouTube channels in the YTVideoCollection system. The channel score is a composite metric (0-100) that evaluates channel quality based on both static metadata and dynamic AI selection performance.

## Score Components

The channel score consists of **5 weighted components**, each contributing to the final 0-100 normalized score:

| Component | Weight | Max Points | Description |
|-----------|--------|------------|-------------|
| Trust Tag | 35% | 35 | Manual quality classification |
| Selection Rate | 30% | 30 | AI selection vs. rejection ratio |
| Subscriber Scale | 15% | 15 | Audience size (logarithmic) |
| Engagement Quality | 12% | 12 | Per-video view performance |
| Content Consistency | 8% | 8 | Publishing frequency & volume |

---

## 1. Trust Tag Score (35 points max)

### Definition
Manual quality classification assigned to each channel based on content credibility, accuracy, and trustworthiness.

### Database Field
- **Table:** `channels`
- **Column:** [`trust_tag`](../db/migrations/071_add_trust_tags_table_and_channel_trust_tag.sql)
- **Type:** `VARCHAR(50)` (Foreign Key to `trust_tags.name`)
- **Reference:** [`trust_tags`](../db/migrations/071_add_trust_tags_table_and_channel_trust_tag.sql) lookup table

### Trust Tag Values & Weights

```sql
SELECT name, description, points
FROM (VALUES
    ('trusted',   'Consistently accurate and transparent',          35),
    ('reliable',  'Generally accurate; minor issues rare',          28),
    ('mixed',     'Varies; some accurate, some questionable',       17),
    ('dubious',   'Frequent red flags; requires verification',      8),
    ('untrusted', 'Regularly misleading or low-credibility',        0),
    ('unknown',   'Not enough signal yet (default baseline)',       12)
) AS trust_scores(name, description, points);
```

### Calculation
```python
def calculate_trust_score(trust_tag: str) -> float:
    """Returns 0-35 points based on trust tag."""
    trust_weights = {
        'trusted': 35,
        'reliable': 28,
        'mixed': 17,
        'dubious': 8,
        'untrusted': 0,
        'unknown': 12  # Default for new channels
    }
    return trust_weights.get(trust_tag.lower(), 12)
```

### SQL Query
```sql
SELECT 
    c.yt_channel_id,
    c.trust_tag,
    CASE c.trust_tag
        WHEN 'trusted' THEN 35
        WHEN 'reliable' THEN 28
        WHEN 'mixed' THEN 17
        WHEN 'dubious' THEN 8
        WHEN 'untrusted' THEN 0
        ELSE 12  -- 'unknown' or NULL
    END AS trust_score
FROM channels c;
```

---

## 2. Selection Rate Score (30 points max)

### Definition
Percentage of channel videos selected by AI for inclusion (status='SELECTED') versus those skipped/rejected. This measures how well the channel's content aligns with AI quality/relevance criteria.

### Database Fields
- **Table:** `videos`
- **Columns:** 
  - [`status`](../db/schema.sql:68) - video_status ENUM
  - [`yt_channel_id`](../db/schema.sql:51) - Channel reference
- **Relevant statuses:**
  - `'SELECTED'` - AI approved for processing
  - `'SKIPPED'` - AI rejected (not relevant/quality)
  - `'NEW'` - Not yet evaluated (excluded from calculation)

### Calculation Formula

```
selection_rate = selected_count / (selected_count + skipped_count)
selection_score = selection_rate × 30
```

Where:
- **selected_count** = COUNT of videos with `status = 'SELECTED'`
- **skipped_count** = COUNT of videos with `status = 'SKIPPED'`
- **Exclude** videos with `status = 'NEW'` (not yet evaluated)

### Python Implementation
```python
def calculate_selection_score(selected: int, skipped: int) -> float:
    """Returns 0-30 points based on selection rate.
    
    Args:
        selected: Count of SELECTED videos
        skipped: Count of SKIPPED videos
        
    Returns:
        Score from 0 to 30
    """
    total_evaluated = selected + skipped
    if total_evaluated == 0:
        return 15.0  # Neutral score for channels with no evaluations yet
    
    selection_rate = selected / total_evaluated
    return selection_rate * 30
```

### SQL Query
```sql
SELECT 
    c.yt_channel_id,
    COUNT(*) FILTER (WHERE v.status = 'SELECTED') AS selected_count,
    COUNT(*) FILTER (WHERE v.status = 'SKIPPED') AS skipped_count,
    COUNT(*) FILTER (WHERE v.status IN ('SELECTED', 'SKIPPED')) AS total_evaluated,
    -- Selection rate (0.0 to 1.0)
    CASE 
        WHEN COUNT(*) FILTER (WHERE v.status IN ('SELECTED', 'SKIPPED')) > 0 
        THEN CAST(COUNT(*) FILTER (WHERE v.status = 'SELECTED') AS FLOAT) / 
             COUNT(*) FILTER (WHERE v.status IN ('SELECTED', 'SKIPPED'))
        ELSE 0.5  -- Neutral for unevaluated channels
    END AS selection_rate,
    -- Score (0-30)
    CASE 
        WHEN COUNT(*) FILTER (WHERE v.status IN ('SELECTED', 'SKIPPED')) > 0 
        THEN (CAST(COUNT(*) FILTER (WHERE v.status = 'SELECTED') AS FLOAT) / 
              COUNT(*) FILTER (WHERE v.status IN ('SELECTED', 'SKIPPED'))) * 30
        ELSE 15.0
    END AS selection_score
FROM channels c
LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
GROUP BY c.yt_channel_id;
```

### Edge Cases
- **No videos evaluated:** Return 15 points (neutral, 50% rate)
- **All selected (100% rate):** Return 30 points (perfect)
- **All skipped (0% rate):** Return 0 points (worst)

---

## 3. Subscriber Scale Score (15 points max)

### Definition
Logarithmic scoring of subscriber count to reward audience reach while preventing mega-channels from dominating. Uses log₁₀ scale to compress the range.

### Database Field
- **Table:** `channels`
- **Column:** [`subscribers_est`](../db/schema.sql:39)
- **Type:** `BIGINT`
- **Source:** Estimated from scraped `subscribers_text` or API data

### Calculation Formula

```
subscriber_score = min(15, log₁₀(subscribers_est) × 2.5)
```

### Scale Examples

| Subscribers | log₁₀ | Score | Percentile |
|------------|-------|-------|-----------|
| 1,000 | 3.0 | 7.5 | ~30% |
| 10,000 | 4.0 | 10.0 | ~50% |
| 100,000 | 5.0 | 12.5 | ~70% |
| 1,000,000 | 6.0 | 15.0 (max) | ~90% |
| 10,000,000+ | 7.0+ | 15.0 (capped) | 100% |

### Python Implementation
```python
import math

def calculate_subscriber_score(subscribers_est: int) -> float:
    """Returns 0-15 points based on subscriber count (logarithmic scale).
    
    Args:
        subscribers_est: Estimated subscriber count
        
    Returns:
        Score from 0 to 15
    """
    if subscribers_est <= 0:
        return 0.0
    
    log_scale = math.log10(subscribers_est)
    score = log_scale * 2.5
    return min(15.0, score)
```

### SQL Query
```sql
SELECT 
    c.yt_channel_id,
    c.subscribers_est,
    -- Logarithmic score with cap at 15
    LEAST(15, LOG(10, GREATEST(c.subscribers_est, 1)) * 2.5) AS subscriber_score
FROM channels c;
```

### Rationale
- **Logarithmic scale:** A channel with 100K subs is not 10× better than 10K; diminishing returns
- **Cap at 15 points:** Prevents mega-channels (10M+) from auto-winning
- **Minimum 1 for log:** Avoids log(0) error, treats 0 subs as score=0

---

## 4. Engagement Quality Score (12 points max)

### Definition
Average views per video, measuring how well the channel's content performs relative to its output volume. High views-per-video indicates strong audience engagement.

### Database Fields
- **Table:** `channels`
- **Columns:**
  - [`total_views`](../db/migrations/059_add_channel_about_stats.sql:7) - Lifetime channel views
  - [`videos_count`](../db/migrations/059_add_channel_about_stats.sql:6) - Total published videos

### Calculation Formula

```
avg_views_per_video = total_views / videos_count
engagement_score = min(12, (avg_views_per_video / 50000) × 12)
```

Where:
- **Baseline:** 50,000 views/video = 12 points (excellent)
- **Scale:** Linear up to baseline, then capped

### Scale Examples

| Avg Views/Video | Score | Quality Tier |
|----------------|-------|--------------|
| 5,000 | 1.2 | Low engagement |
| 10,000 | 2.4 | Below average |
| 25,000 | 6.0 | Average |
| 50,000 | 12.0 (max) | Excellent |
| 100,000+ | 12.0 (capped) | Elite |

### Python Implementation
```python
def calculate_engagement_score(total_views: int, videos_count: int) -> float:
    """Returns 0-12 points based on average views per video.
    
    Args:
        total_views: Total channel views
        videos_count: Total videos published
        
    Returns:
        Score from 0 to 12
    """
    if videos_count <= 0:
        return 0.0
    
    avg_views_per_video = total_views / videos_count
    score = (avg_views_per_video / 50000) * 12
    return min(12.0, score)
```

### SQL Query
```sql
SELECT 
    c.yt_channel_id,
    c.total_views,
    c.videos_count,
    CASE 
        WHEN c.videos_count > 0 
        THEN c.total_views::FLOAT / c.videos_count 
        ELSE 0 
    END AS avg_views_per_video,
    -- Score with cap at 12
    LEAST(12, 
        CASE 
            WHEN c.videos_count > 0 
            THEN (c.total_views::FLOAT / c.videos_count / 50000.0) * 12 
            ELSE 0 
        END
    ) AS engagement_score
FROM channels c;
```

### Edge Cases
- **No videos (videos_count=0):** Return 0 points
- **Very high engagement (>50K avg):** Capped at 12 points
- **NULL values:** Treat as 0 for safe calculation

---

## 5. Content Consistency Score (8 points max)

### Definition
Reward for publishing volume and regularity. More videos indicates an active, established channel.

### Database Field
- **Table:** `channels`
- **Column:** [`videos_count`](../db/migrations/059_add_channel_about_stats.sql:6)
- **Type:** `INT`

### Calculation Formula

```
consistency_score = min(8, (videos_count / 250) × 8)
```

Where:
- **Baseline:** 250 videos = 8 points (very consistent)
- **Scale:** Linear growth, capped at 8 points

### Scale Examples

| Videos Published | Score | Consistency Tier |
|-----------------|-------|------------------|
| 25 | 0.8 | New channel |
| 50 | 1.6 | Growing |
| 100 | 3.2 | Active |
| 250 | 8.0 (max) | Very consistent |
| 500+ | 8.0 (capped) | Prolific |

### Python Implementation
```python
def calculate_consistency_score(videos_count: int) -> float:
    """Returns 0-8 points based on video publishing volume.
    
    Args:
        videos_count: Total videos published
        
    Returns:
        Score from 0 to 8
    """
    if videos_count <= 0:
        return 0.0
    
    score = (videos_count / 250) * 8
    return min(8.0, score)
```

### SQL Query
```sql
SELECT 
    c.yt_channel_id,
    c.videos_count,
    -- Score with cap at 8
    LEAST(8, (c.videos_count::FLOAT / 250.0) * 8) AS consistency_score
FROM channels c;
```

---

## Final Score Calculation

### Composite Formula

```
channel_score = trust_score + selection_score + subscriber_score + 
                engagement_score + consistency_score
```

### Total Breakdown
- Trust Tag: **0-35 points**
- Selection Rate: **0-30 points**
- Subscriber Scale: **0-15 points**
- Engagement Quality: **0-12 points**
- Content Consistency: **0-8 points**
- **Maximum Total: 100 points**

### Python Implementation
```python
def calculate_channel_score(
    trust_tag: str,
    selected_count: int,
    skipped_count: int,
    subscribers_est: int,
    total_views: int,
    videos_count: int
) -> dict:
    """Calculate comprehensive channel score.
    
    Returns:
        Dictionary with component scores and total
    """
    trust = calculate_trust_score(trust_tag)
    selection = calculate_selection_score(selected_count, skipped_count)
    subscribers = calculate_subscriber_score(subscribers_est)
    engagement = calculate_engagement_score(total_views, videos_count)
    consistency = calculate_consistency_score(videos_count)
    
    total = trust + selection + subscribers + engagement + consistency
    
    return {
        'total_score': round(total, 2),
        'components': {
            'trust_score': round(trust, 2),
            'selection_score': round(selection, 2),
            'subscriber_score': round(subscribers, 2),
            'engagement_score': round(engagement, 2),
            'consistency_score': round(consistency, 2)
        }
    }
```

### Complete SQL Query
```sql
WITH channel_stats AS (
    SELECT 
        c.yt_channel_id,
        c.name,
        c.trust_tag,
        c.subscribers_est,
        c.total_views,
        c.videos_count,
        COUNT(*) FILTER (WHERE v.status = 'SELECTED') AS selected_count,
        COUNT(*) FILTER (WHERE v.status = 'SKIPPED') AS skipped_count
    FROM channels c
    LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
    GROUP BY c.yt_channel_id, c.name, c.trust_tag, c.subscribers_est, 
             c.total_views, c.videos_count
),
component_scores AS (
    SELECT 
        yt_channel_id,
        name,
        -- 1. Trust Score (0-35)
        CASE trust_tag
            WHEN 'trusted' THEN 35
            WHEN 'reliable' THEN 28
            WHEN 'mixed' THEN 17
            WHEN 'dubious' THEN 8
            WHEN 'untrusted' THEN 0
            ELSE 12
        END AS trust_score,
        
        -- 2. Selection Score (0-30)
        CASE 
            WHEN (selected_count + skipped_count) > 0 
            THEN (selected_count::FLOAT / (selected_count + skipped_count)) * 30
            ELSE 15.0
        END AS selection_score,
        
        -- 3. Subscriber Score (0-15)
        LEAST(15, LOG(10, GREATEST(subscribers_est, 1)) * 2.5) AS subscriber_score,
        
        -- 4. Engagement Score (0-12)
        LEAST(12, 
            CASE 
                WHEN videos_count > 0 
                THEN (total_views::FLOAT / videos_count / 50000.0) * 12 
                ELSE 0 
            END
        ) AS engagement_score,
        
        -- 5. Consistency Score (0-8)
        LEAST(8, (videos_count::FLOAT / 250.0) * 8) AS consistency_score,
        
        -- Raw stats for reference
        selected_count,
        skipped_count,
        subscribers_est,
        total_views,
        videos_count
    FROM channel_stats
)
SELECT 
    yt_channel_id,
    name,
    trust_score,
    selection_score,
    subscriber_score,
    engagement_score,
    consistency_score,
    -- Final composite score
    ROUND(
        trust_score + selection_score + subscriber_score + 
        engagement_score + consistency_score, 
        2
    ) AS total_score,
    -- Include raw stats
    selected_count,
    skipped_count,
    subscribers_est,
    total_views,
    videos_count
FROM component_scores
ORDER BY total_score DESC;
```

---

## Perfect Score Example

A channel achieving a **perfect score of 100** would have:

| Component | Requirement | Points |
|-----------|------------|--------|
| Trust Tag | `'trusted'` | 35 |
| Selection Rate | 100% (all videos selected) | 30 |
| Subscribers | ≥1,000,000 | 15 |
| Engagement | ≥50,000 views/video avg | 12 |
| Consistency | ≥250 videos published | 8 |
| **TOTAL** | | **100** |

### Real-World Perfect Score Profile
```json
{
    "channel_id": "UC_example_perfect",
    "name": "AI Research Channel",
    "trust_tag": "trusted",
    "subscribers_est": 1500000,
    "total_views": 150000000,
    "videos_count": 300,
    "selected_count": 250,
    "skipped_count": 0,
    "score": {
        "total": 100.0,
        "trust": 35.0,
        "selection": 30.0,
        "subscribers": 15.0,
        "engagement": 12.0,
        "consistency": 8.0
    }
}
```

---

## Score Interpretation & Tiers

| Score Range | Tier | Description | Action |
|-------------|------|-------------|--------|
| 90-100 | **Elite** | Exceptional quality & performance | Auto-select all content |
| 75-89 | **Premium** | High quality, strong metrics | Prioritize in recommendations |
| 60-74 | **Good** | Above average, reliable | Include in standard flow |
| 40-59 | **Moderate** | Mixed performance | Review selectively |
| 20-39 | **Low** | Below standards | Monitor closely |
| 0-19 | **Poor** | Not meeting criteria | Consider for removal |

---

## Usage Examples

### 1. Get Top Channels by Score
```sql
-- See full query in "Complete SQL Query" section above
SELECT yt_channel_id, name, total_score
FROM (/* full query */)
ORDER BY total_score DESC
LIMIT 20;
```

### 2. Find Channels Needing Trust Tag Update
```sql
-- High-performing channels still marked 'unknown'
SELECT yt_channel_id, name, trust_tag, total_score
FROM (/* full query */)
WHERE trust_tag = 'unknown' 
  AND total_score > 60
ORDER BY total_score DESC;
```

### 3. Identify Low Selection Rate Issues
```sql
-- Channels with poor AI selection performance
SELECT yt_channel_id, name, 
       selected_count, skipped_count, selection_score
FROM (/* full query */)
WHERE selection_score < 15  -- Less than 50% selection rate
  AND (selected_count + skipped_count) >= 10  -- Minimum evaluations
ORDER BY selection_score ASC;
```

---

## Implementation Notes

### Data Requirements
All scoring components require the following database fields to be populated:
- [`channels.trust_tag`](../db/migrations/071_add_trust_tags_table_and_channel_trust_tag.sql)
- [`channels.subscribers_est`](../db/schema.sql:39)
- [`channels.total_views`](../db/migrations/059_add_channel_about_stats.sql:7)
- [`channels.videos_count`](../db/migrations/059_add_channel_about_stats.sql:6)
- [`videos.status`](../db/schema.sql:68) (for selected/skipped counts)

### Performance Considerations
- Use **materialized view** or **cached table** for score calculations in production
- Recalculate scores on:
  - Daily cron job (scheduled)
  - After bulk video evaluation (event-driven)
  - When trust tag is manually updated
  
### API Integration
The scoring logic should be exposed via:
- `GET /api/channels?sort=score&order=desc` - List with score sorting
- `GET /api/channels/{channelId}` - Include score in response
- `GET /api/metrics/channels/scores` - Bulk score calculation endpoint

---

## References

- Channel Schema: [`db/schema.sql:34-46`](../db/schema.sql)
- Trust Tags: [`db/migrations/071_add_trust_tags_table_and_channel_trust_tag.sql`](../db/migrations/071_add_trust_tags_table_and_channel_trust_tag.sql)
- Video Status Schema: [`db/schema.sql:11-32`](../db/schema.sql)
- Channel API: [`src/api/routes/channels.py`](../src/api/routes/channels.py)
- Admin Channel API: [`src/api/routes/admin_channels.py`](../src/api/routes/admin_channels.py)
