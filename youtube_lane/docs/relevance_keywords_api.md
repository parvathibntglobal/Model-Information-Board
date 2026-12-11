# Relevance Keywords Admin API

This document specifies the Admin CRUD API for managing the Relevance Keyword Library used for scoring/filtering. Implementation: [src/api/routes/relevance_keywords.py](src/api/routes/relevance_keywords.py). Database migration and seed data: [db/migrations/062_create_relevance_keywords.sql](db/migrations/062_create_relevance_keywords.sql).

- Base path: `/api/v1/admin/relevance-keywords`
- Auth: Bearer token required
- Role: Admin only (user.role must be "admin")
- Content-Type: `application/json`


## Data Model

Table: `relevance_keywords`
- id: integer (PK)
- keyword: text (case-insensitive unique)
- category: text (default "AI")
- priorityType: one of `primary | secondary | contextual | negative` (stored as `priority_type`)
- weight: number (float), recommended defaults:
  - primary = 3.0
  - secondary = 2.0
  - contextual = 1.5
  - negative = -2.0
- createdAt: ISO timestamp (stored as `created_at`)


## Endpoints

### 1) Create keyword
POST `/api/v1/admin/relevance-keywords`

Request body:
```
{
  "keyword": "transformer",
  "category": "AI",                 // optional, default: "AI"
  "priorityType": "secondary",      // required: primary|secondary|contextual|negative
  "weight": 2.0                     // optional; default by priorityType
}
```

Responses:
- 201 Created
```
{
  "item": {
    "id": 123,
    "keyword": "transformer",
    "category": "AI",
    "priorityType": "secondary",
    "weight": 2.0,
    "createdAt": "2025-01-01T12:00:00+00:00"
  }
}
```
- 400 Bad Request (missing/invalid fields)
- 401 Unauthorized (missing/invalid token)
- 403 Forbidden (non-admin)
- 409 Conflict (duplicate keyword)


### 2) List keywords
GET `/api/v1/admin/relevance-keywords`

Query params:
- `category` (optional; e.g. "AI")
- `priorityType` (optional; one of primary|secondary|contextual|negative)
- `q` (optional; substring search on keyword, case-insensitive)
- `limit` (optional; default 50; range 1..500)
- `offset` (optional; default 0)

Responses:
- 200 OK
```
{
  "items": [
    {
      "id": 1,
      "keyword": "artificial intelligence",
      "category": "AI",
      "priorityType": "primary",
      "weight": 3.0,
      "createdAt": "2025-01-01T12:00:00+00:00"
    }
  ],
  "totalCount": 1,
  "pagination": { "limit": 50, "offset": 0 }
}
```
- 400 Bad Request (invalid priorityType)
- 401 Unauthorized
- 403 Forbidden


### 3) Update keyword
PATCH `/api/v1/admin/relevance-keywords/{keywordId}`

Request body (any subset of fields):
```
{
  "keyword": "transformers",        // optional (must be non-empty when provided)
  "category": "AI",                 // optional
  "priorityType": "primary",        // optional
  "weight": 3.0                     // optional (must be numeric when provided)
}
```

Responses:
- 200 OK
```
{
  "item": {
    "id": 123,
    "keyword": "transformers",
    "category": "AI",
    "priorityType": "primary",
    "weight": 3.0,
    "createdAt": "2025-01-01T12:00:00+00:00"
  }
}
```
- 400 Bad Request (no updatable fields, invalid values)
- 401 Unauthorized
- 403 Forbidden
- 404 Not Found
- 409 Conflict (duplicate keyword after change)


### 4) Delete keyword
DELETE `/api/v1/admin/relevance-keywords/{keywordId}`

Responses:
- 200 OK
```
{ "ok": true, "deleted": 123 }
```
- 401 Unauthorized
- 403 Forbidden
- 404 Not Found


## Notes

- Case-insensitive uniqueness: enforced via unique index on `LOWER(keyword)`.
- Default weight is derived from `priorityType` when `weight` is not supplied on create:
  - primary: 3.0
  - secondary: 2.0
  - contextual: 1.5
  - negative: -2.0
- The crawler (keyword search ingestion) continues to read keywords from [config/config.yml](config/config.yml) under `keywords`, and can be managed via config endpoints in [src/api/routes/keywords.py](src/api/routes/keywords.py). The new DB-backed library is separate and intended for scoring/filtering.


## Curl Examples

Replace `TOKEN` with a valid admin Bearer token.

Create:
```
curl -X POST 'http://localhost:8000/api/v1/admin/relevance-keywords' \
  -H 'Authorization: Bearer TOKEN' \
  -H 'Content-Type: application/json' \
  -d '{
    "keyword": "attention mechanism",
    "priorityType": "secondary",
    "weight": 2.0
  }'
```

List (filter by priorityType):
```
curl -X GET 'http://localhost:8000/api/v1/admin/relevance-keywords?priorityType=secondary&limit=20&offset=0' \
  -H 'Authorization: Bearer TOKEN'
```

Update:
```
curl -X PATCH 'http://localhost:8000/api/v1/admin/relevance-keywords/123' \
  -H 'Authorization: Bearer TOKEN' \
  -H 'Content-Type: application/json' \
  -d '{ "priorityType": "primary", "weight": 3.0 }'
```

Delete:
```
curl -X DELETE 'http://localhost:8000/api/v1/admin/relevance-keywords/123' \
  -H 'Authorization: Bearer TOKEN'