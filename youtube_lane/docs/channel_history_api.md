# Channel History Collection API

Version: 1.0.0
Base Path: `/api/v1`
Auth: Bearer token (unless `API_AUTH_DISABLED=true`)

Implementation files:
- [src/api/routes/channel_history.py](src/api/routes/channel_history.py)
- [src/channel_history_collector.py](src/channel_history_collector.py)

DB migrations and schema additions:
- [db/migrations/089_add_ai_classification_to_videos.sql](db/migrations/089_add_ai_classification_to_videos.sql)
- [db/migrations/090_create_channel_history_run_items.sql](db/migrations/090_create_channel_history_run_items.sql)

---

## 1. Overview

This API runs an on-demand “Channel History” sampling and AI classification workflow across YouTube channels:

- Stratified sampling of a fixed total sample size across channels (default 100 videos)
- RapidAPI collection of channel videos with continuation pagination
- LLM-based AI classification using existing home-selection prompt and infrastructure
- Per-channel metrics: AI ratio, AI total views, counts
- Full run audit trail under `ingestion_runs` (source = CHANNEL_HISTORY) and `channel_history_run_items`

---

## 2. Authentication

- Header: `Authorization: Bearer <token>`
- When `API_AUTH_DISABLED=true`, auth is bypassed (development only).

Standard error envelope (representative):
```
{
  "detail": "…"
}
```

---

## 3. Endpoints

### 3.1 Run Channel History Collection (sync)

POST `/api/v1/channel-history/collect`

Runs the full pipeline synchronously and returns results when finished.

Body (all optional):
```
{
  "channel_ids": ["UC…", "UC…"],  // limit run to specific channels (default: all subscribed)
  "sample_size": 100                 // total videos to sample across channels (10..500)
}
```

200 Response (example):
```
{
  "success": true,
  "run_id": 1234,
  "counters": {
    "channels": 42,
    "sampled_videos": 100,
    "classified_videos": 100,
    "ai_videos": 68,
    "non_ai_videos": 32
  },
  "channel_metrics": [
    {
      "yt_channel_id": "UCxxxxxxxxxxxxxxxxxxxxxx",
      "channel_name": "Example Channel",
      "sampled_video_count": 5,
      "ai_video_count": 4,
      "non_ai_video_count": 1,
      "ai_ratio": 0.8,
      "ai_total_views": 120340,
      "total_views": 220340
    }
  ]
}
```

Errors: 400/401/500

Curl:
```
curl -X POST "http://localhost:8000/api/v1/channel-history/collect" \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
        "channel_ids": ["UC_x5XG1OV2P6uZZ5FSM9Ttw", "UCYO_jab_esuFRV4b17AJtAw"],
        "sample_size": 100
      }'
```

---

### 3.2 Run Channel History Collection (async)

POST `/api/v1/channel-history/collect-async`

Launches the collection in background and returns immediately.

Body (same as sync):
```
{
  "channel_ids": ["UC…"],
  "sample_size": 100
}
```

200 Response:
```
{ "message": "Channel history collection started for … channels", "status": "running" }
```

---

### 3.3 Get Metrics for a Run

GET `/api/v1/channel-history/metrics/{run_id}`

Returns channel-level AI metrics for a specific `ingestion_runs.id` where `source = 'CHANNEL_HISTORY'`.

Path params:
- `run_id`: integer run id from `ingestion_runs`

200 Response (example):
```
{
  "run_id": 1234,
  "total_channels": 40,
  "total_videos": 100,
  "ai_videos": 68,
  "non_ai_videos": 32,
  "overall_ai_ratio": 0.68,
  "top_ai_channels": [ { … up to 10 … } ]
}
```

Errors: 401 / 404 (run not found or no classified videos) / 500

Curl:
```
curl "http://localhost:8000/api/v1/channel-history/metrics/1234" \
  -H "Authorization: Bearer $API_TOKEN"
```

---

### 3.4 List Recent Runs

GET `/api/v1/channel-history/runs`

Query params:
- `limit` (default 20)

200 Response:
```
{
  "runs": [
    {
      "id": 1234,
      "source": "CHANNEL_HISTORY",
      "status": "SUCCESS",
      "started_at": "2026-01-20T11:45:00Z",
      "ended_at": "2026-01-20T11:47:30Z",
      "counters": { … },
      "collected_videos": 100
    }
  ]
}
```

---

## 4. Processing Semantics

1) Target channels
- If `channel_ids` supplied, only those are sampled
- Otherwise, all `channels.is_subscribed = true` are considered

2) Stratified sampling
- Base quota = `floor(sample_size / N)` for N channels
- Remaining slots distributed by `subscribers_est` descending

3) RapidAPI collection
- Endpoint: `GET https://yt-api.p.rapidapi.com/channel/videos?id=<UC…>[&continuation=…]`
- Auth headers required: `X-RapidAPI-Key`, `X-RapidAPI-Host`
- Pagination via `continuation` until per-channel quota is met

4) Classification
- Uses existing LLM prompt/flow; maps `SELECTED → is_ai_related=true`, `SKIPPED → false`
- Persists `relevance_score` and `relevance_rationale` on `videos`
- Columns added by migration 089

5) Persistence & audit
- All videos upserted into canonical `videos`
- Per-run mapping in `channel_history_run_items` with `run_id`, `yt_video_id`, `yt_channel_id`, `rank_position`
- Run metadata in `ingestion_runs` with `source = 'CHANNEL_HISTORY'`

---

## 5. Example: Minimal End-to-End Test

1) Run a collection for selected channels:
```
curl -X POST http://localhost:8000/api/v1/channel-history/collect \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{ "channel_ids": ["UC_x5XG1OV2P6uZZ5FSM9Ttw"], "sample_size": 20 }'
```

2) Inspect run metrics:
```
curl http://localhost:8000/api/v1/channel-history/metrics/<RUN_ID> \
  -H "Authorization: Bearer $API_TOKEN"
```

3) List recent runs:
```
curl http://localhost:8000/api/v1/channel-history/runs \
  -H "Authorization: Bearer $API_TOKEN"
```

---

## 6. Notes & Guarantees

- Idempotent: existing videos are not duplicated; unclassified videos are updated in-place
- Only long-form videos are considered by default; shorts can be filtered at the client when needed
- Safe to re-run with same `channel_ids`; decisions re-apply to any new/unclassified videos collected

