# YouTube lane: the team's system, ported phase by phase

This folder is the team's YouTube system, brought over one phase at a time.
Its code is the team's own: files are copied unchanged, and the few that must
differ are listed in `port/MANIFEST.md`, which `port/manifest.py` regenerates
by comparing every file's hash with the team's repo. Nothing here follows the
board's own design; where the two disagree, this folder follows the team.

Local branch only. It has not been pushed, and it should not be until the team
agrees that their code may sit in this repository.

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

## Run it locally

```bash
# once: Postgres on :5433 (the board's dev server), then
/c/Users/anooj/AppData/Local/Python/pythoncore-3.11-64/python.exe -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-phase1.txt
# .env (gitignored): POSTGRES_URL / DATABASE_URL = postgresql://postgres@localhost:5433/yt_lane_dev
DATABASE_URL=postgresql://postgres@localhost:5433/yt_lane_dev .venv/Scripts/python.exe scripts/init_db.py
API_AUTH_DISABLED=true .venv/Scripts/python.exe -m uvicorn src.internal_api:app --port 8010
.venv/Scripts/python.exe port/phase1_check.py      # run records and cost logging, offline
```

`API_AUTH_DISABLED` must be set in the shell, not only in `.env`.
`src/api/utils.py` reads it when it is first imported, and that happens before
`internal_api.py` calls `load_dotenv()`. The team's code behaves the same way.

Speech-to-text runs on local open-source Whisper until the team's keys
arrive, and data comes from the official YouTube API as a backup until the
RapidAPI key arrives. Both are phase 2 and 4 matters.
