# Implementing Cron Jobs with APScheduler + FastAPI

Complete implementation logic for in-process scheduled jobs that start on server startup.
Uses the same pattern as this project (`src/internal_api.py`).

---

## 1. Dependencies

```bash
pip install apscheduler pyyaml
```

APScheduler 3.x — `BackgroundScheduler` runs jobs in a background thread pool inside the FastAPI process.

---

## 2. Config File (`config/config.yml`)

Define all cron schedules in a YAML file. Use standard 5-field crontab syntax.

```yaml
timezone: Asia/Kolkata          # IANA timezone for all schedules

jobs:
  # Static value
  home_recs_daily: "15 4 * * *"

  # Env-overridable with default fallback
  transcription_daily: ${TRANSCRIPTION_DAILY_CRON:-"10 18 * * *"}
  newsboard_daily: ${NEWSBOARD_DAILY_CRON:-"0 7 * * *"}
  logs_backup_daily: ${LOGS_BACKUP_DAILY_CRON:-"10 1 * * *"}
  keyword_mining_daily: ${KEYWORD_MINING_DAILY_CRON:-"0 2 * * *"}
  monitoring_jobs_hourly: ${MONITORING_JOBS_HOURLY_CRON:-"0 * * * *"}
```

**Crontab cheat sheet:**
```
┌───────────── minute (0-59)
│ ┌───────────── hour (0-23)
│ │ ┌───────────── day of month (1-31)
│ │ │ ┌───────────── month (1-12)
│ │ │ │ ┌───────────── day of week (0-6, 0=Mon in APScheduler)
│ │ │ │ │
* * * * *

"0 7 * * *"        → every day at 7:00 AM
"30 */4 * * *"      → every 4 hours at :30
"0 3 * * 0"         → every Sunday at 3:00 AM
"0 8,20 * * *"      → twice daily at 8 AM and 8 PM
"0 * * * *"         → every hour at :00
"*/5 * * * *"       → every 5 minutes
```

---

## 3. Environment Variable Substitution in YAML

YAML doesn't natively support `${VAR:-default}`. Expand placeholders before parsing.

```python
import re, os
from yaml import safe_load

_ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")

def _expand_env_placeholders(raw: str) -> str:
    """Replace ${VAR_NAME:-default} with env value or default."""
    def repl(m: re.Match) -> str:
        key = m.group(1)
        default = m.group(2)
        val = os.getenv(key)
        return val if val is not None else (default or "")
    return _ENV_VAR_PATTERN.sub(repl, raw)

def _load_config_dict() -> dict:
    raw = Path("config/config.yml").read_text(encoding="utf-8")
    expanded = _expand_env_placeholders(raw)
    data = safe_load(expanded) or {}
    return data if isinstance(data, dict) else {}
```

**Resolution order for a cron expression:**
1. Environment variable (e.g. `TRANSCRIPTION_DAILY_CRON=...`) → injected into YAML via `${}`
2. Default in YAML (after `:-`)
3. Static string in YAML (no `${}` wrapper)

---

## 4. Timezone Resolution

```python
from zoneinfo import ZoneInfo

DEFAULT_SCHEDULER_TZ = "UTC"

def _resolve_scheduler_timezone(cfg: dict) -> ZoneInfo:
    tz_name = str(cfg.get("timezone") or DEFAULT_SCHEDULER_TZ)
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo(DEFAULT_SCHEDULER_TZ)
```

---

## 5. Core Scheduler Setup (Thread-Safe)

```python
import threading
from typing import Optional, Dict, Any
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

_scheduler: Optional[BackgroundScheduler] = None
_scheduler_lock = threading.Lock()
```

**Why `threading.Lock`?** The scheduler is a singleton accessed by:
- The startup event (creates it)
- API endpoints (trigger jobs, reload schedules)
- The shutdown event (stops it)

---

## 6. Job Dispatch Function

Central dispatcher that maps job names to handler functions. Uses **lazy imports** to avoid circular imports and reduce startup time.

```python
def _run_job(job: str) -> Dict[str, Any]:
    started_at = datetime.now(timezone.utc).isoformat()
    try:
        j = (job or "").strip().lower()

        if j == "transcription":
            from src.jobs.transcription_cron import run_transcription_daily
            run_transcription_daily()

        elif j == "newsboard":
            from src.jobs.newsboard_cron import run_newsboard_daily
            run_newsboard_daily()

        elif j == "logs_backup":
            from src.jobs.logs_backup_cron import run_logs_backup_daily
            run_logs_backup_daily()

        # ... add more elif branches for each job ...

        else:
            return {"ok": False, "error": f"Unknown job '{job}'", "startedAt": started_at}

        return {"ok": True, "source": j.upper(), "status": "SUCCESS", "startedAt": started_at}
    except Exception as exc:
        return {"ok": False, "source": job, "status": "FAILED", "error": str(exc), "startedAt": started_at}
```

**Wrapper** called by APScheduler (adds logging):
```python
def _execute_scheduled_job(job_name: str, config_key: str) -> None:
    logging.getLogger("yt.internal_api").info(
        "Scheduler triggered '%s' (config=%s)", job_name, config_key
    )
    _run_job(job_name)
```

---

## 7. Job Registration

Maps config keys → internal job names, parses cron strings, registers with APScheduler.

```python
def _register_scheduled_jobs(scheduler: BackgroundScheduler, cfg: dict) -> int:
    jobs_cfg = cfg.get("jobs") or {}
    if not isinstance(jobs_cfg, dict):
        return 0

    # Config key → internal job name
    MAP = {
        "transcription_daily": "transcription",
        "newsboard_daily": "newsboard",
        "logs_backup_daily": "logs_backup",
        "keyword_mining_daily": "keyword_mining",
        "monitoring_jobs_hourly": "monitoring_jobs",
        # add new jobs here
    }

    registered = 0
    for key, expr in jobs_cfg.items():
        job = MAP.get(key)
        if not job:
            continue

        # Optional: feature flag gate
        # if key == "transcription_daily":
        #     if not get_bool("ENABLE_TRANSCRIPTION_CRON", True):
        #         continue

        cron = str(expr or "").strip().strip('"').strip("'")
        if not cron:
            continue

        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _execute_scheduled_job,
                trigger=trigger,
                args=[job, key],
                id=f"{job}:{key}",
                max_instances=1,           # prevents overlapping runs of same job
                replace_existing=True,     # safe to re-register on reload
                misfire_grace_time=300,    # run if missed by up to 5 minutes
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error(
                "Invalid cron '%s' for %s: %s", cron, key, exc
            )

    return registered
```

**Key `add_job` parameters explained:**

| Parameter | Value | Why |
|-----------|-------|-----|
| `max_instances` | `1` | Never run 2 copies of the same job concurrently |
| `replace_existing` | `True` | On reload, safely overwrites the old schedule |
| `misfire_grace_time` | `300` | If the app was down at cron time, still run if within 5 min |

---

## 8. Startup Event — Ties It All Together

```python
from fastapi import FastAPI

app = FastAPI()

@app.on_event("startup")
def _start_background_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        # Guard against double-start
        if _scheduler is not None and getattr(_scheduler, "running", False):
            return

        # 1. Load config
        cfg = _load_config_dict()

        # 2. (Optional) Apply DB cron overrides
        # cfg = _apply_db_cron_overrides(cfg)

        # 3. Resolve timezone
        tz = _resolve_scheduler_timezone(cfg)

        # 4. Create scheduler
        scheduler = BackgroundScheduler(timezone=tz)

        try:
            # 5. Register all jobs
            n = _register_scheduled_jobs(scheduler, cfg)

            # 6. Start the scheduler
            scheduler.start()

            _log = logging.getLogger("yt.internal_api")
            _log.info("Background scheduler started with %d job(s)", n)

            # 7. Log next run times for visibility
            for j in scheduler.get_jobs():
                nrt = getattr(j, "next_run_time", None)
                if nrt:
                    local_nrt = nrt.astimezone(scheduler.timezone)
                    _log.info("Job id=%s next_run=%s", j.id, local_nrt.isoformat())

            # 8. Store globally
            _scheduler = scheduler

        except Exception:
            scheduler.shutdown(wait=False)
            logging.getLogger("yt.internal_api").exception(
                "Failed to initialize background scheduler"
            )
```

**What happens at startup:**
```
uvicorn starts → FastAPI fires "startup" event
  → _start_background_scheduler()
    → loads config.yml (with env substitution)
    → creates BackgroundScheduler(timezone=Asia/Kolkata)
    → registers each job from config MAP
    → scheduler.start()  ← jobs now live, firing on schedule
    → logs all jobs and their next run times
```

---

## 9. Shutdown Event

```python
@app.on_event("shutdown")
def _shutdown_background_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        sched = _scheduler
        _scheduler = None
    if not sched:
        return
    try:
        sched.shutdown(wait=False)   # don't wait for running jobs to finish
        logging.getLogger("yt.internal_api").info("Background scheduler stopped")
    except Exception:
        logging.getLogger("yt.internal_api").exception("Error stopping background scheduler")
```

---

## 10. Job Handler File Pattern (`src/jobs/*.py`)

Each job lives in its own file under `src/jobs/`. Standard pattern:

```python
# src/jobs/my_job_cron.py
import logging
from typing import Any, Dict

logger = logging.getLogger("yt.jobs.my_job")

def run_my_job() -> Dict[str, Any]:
    """Entry point. Called by _run_job() dispatcher."""

    # Optional: feature flag gate
    # from src.settings_provider import get_bool
    # if not get_bool("ENABLE_MY_JOB_CRON", True):
    #     return {"ok": True, "skipped": "disabled by setting"}

    logger.info("my_job started")
    try:
        # --- your logic here ---
        processed = 0
        # ...
        logger.info("my_job completed, processed=%d", processed)
        return {"ok": True, "processed": processed}
    except Exception as e:
        logger.exception("my_job failed")
        return {"ok": False, "error": str(e)}
```

**Conventions:**
- Return `Dict[str, Any]` with `ok: True/False`
- Use lazy imports inside `_run_job()` to avoid circular deps
- Gate with feature flag if the job should be opt-in
- Log start/end/errors

---

## 11. (Optional) DB Cron Overrides

Override cron schedules at runtime via a `settings` table — no redeploy needed.

### DB Table

```sql
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    type  TEXT DEFAULT 'string'
);
```

### Mapping: DB key → config key

```python
SETTING_TO_CONFIG_KEY = {
    "TRANSCRIPTION_DAILY_CRON": "transcription_daily",
    "NEWSBOARD_DAILY_CRON": "newsboard_daily",
    "LOGS_BACKUP_DAILY_CRON": "logs_backup_daily",
    # add more as needed
}
```

### Fetch + validate + merge

```python
def _fetch_db_cron_overrides() -> Dict[str, str]:
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM settings WHERE key = ANY(%s)",
                (list(SETTING_TO_CONFIG_KEY.keys()),),
            )
            rows = cur.fetchall() or []
    except Exception:
        return {}
    finally:
        conn.close()

    out = {}
    for r in rows:
        k = r["key"].strip()
        v = r["value"].strip()
        if not v:
            continue
        try:
            CronTrigger.from_crontab(v)   # validate before accepting
            out[k] = v
        except Exception as exc:
            logger.error("Ignoring invalid cron '%s' for %s: %s", v, k, exc)
    return out

def _apply_db_cron_overrides(cfg: dict) -> dict:
    overrides = _fetch_db_cron_overrides()
    if not overrides:
        return cfg
    jobs = dict(cfg.get("jobs") or {})
    for setting_key, config_key in SETTING_TO_CONFIG_KEY.items():
        cron = overrides.get(setting_key)
        if cron:
            jobs[config_key] = cron
    return {**cfg, "jobs": jobs}
```

**Precedence with DB overrides:** DB value > env variable > config.yml default.

Call `_apply_db_cron_overrides(cfg)` after `_load_config_dict()` in the startup event.

---

## 12. (Optional) Hot Reload Without Restart

API endpoint to reload schedules from config + DB without restarting the server.

```python
def _reload_scheduler_jobs_internal() -> Dict[str, Any]:
    global _scheduler
    with _scheduler_lock:
        sched = _scheduler
        if sched is None or not getattr(sched, "running", False):
            return {"ok": False, "error": "Scheduler not running"}

        # Rebuild config
        cfg = _load_config_dict()
        cfg = _apply_db_cron_overrides(cfg)

        # Remove existing jobs
        removed = 0
        for job in sched.get_jobs():
            try:
                sched.remove_job(job.id)
                removed += 1
            except Exception:
                pass

        # Re-register
        registered = _register_scheduled_jobs(sched, cfg)

        return {
            "ok": True,
            "removed": removed,
            "registered": registered,
            "timezone": str(sched.timezone),
        }
```

Expose via FastAPI route:
```python
@router.post("/api/v1/jobs/reload-schedule")
def reload_schedule():
    return _reload_scheduler_jobs_internal()
```

---

## 13. (Optional) Manual Trigger via API

```python
from fastapi import BackgroundTasks

@router.post("/api/v1/jobs/run")
def run_job_async(body: dict, bg: BackgroundTasks):
    """Queue a job for immediate async execution."""
    job = body.get("job", "")
    bg.add_task(_run_job, job)
    return {"accepted": True, "job": job, "queuedAt": datetime.now(timezone.utc).isoformat()}

@router.post("/api/v1/jobs/run-now")
def run_job_sync(body: dict):
    """Run a job synchronously and return result."""
    job = body.get("job", "")
    result = _run_job(job)
    return result
```

---

## 14. (Advanced) Splay Wrapper — Random Delay Window

Prevent thundering herd by adding a random delay after cron fires.

**Problem:** If cron fires at exactly `*/4 * * * *`, multiple jobs or external API calls hit at the same second.

**Solution:** Cron triggers a wrapper that schedules the actual job at a random time within a window.

```python
def _schedule_splayed_run(job_name: str, config_key: str, window_minutes: int = 30) -> None:
    with _scheduler_lock:
        sched = _scheduler
    if sched is None or not getattr(sched, "running", False):
        return

    # Env override for testing
    env_val = os.getenv(f"{job_name.upper()}_SPLAY_WINDOW_MINUTES")
    if env_val:
        window_minutes = int(env_val)

    # Don't replace an existing future splay
    job_id = f"{job_name}:{config_key}:splay"
    existing = sched.get_job(job_id)
    if existing:
        nrt = getattr(existing, "next_run_time", None)
        if nrt and nrt > datetime.now(sched.timezone):
            return  # already scheduled

    # Random offset
    delay_seconds = int(random.uniform(0, max(1, window_minutes) * 60))
    run_at = datetime.now(sched.timezone) + timedelta(seconds=delay_seconds)

    sched.add_job(
        _execute_scheduled_job,
        trigger="date",             # one-off execution
        run_date=run_at,
        args=[job_name, config_key],
        id=job_id,
        replace_existing=True,
        max_instances=1,
        misfire_grace_time=300,
    )

def _splayed_wrapper(config_key: str) -> None:
    """Cron calls this; it schedules actual run with random delay."""
    _schedule_splayed_run("ai_filtered", config_key, window_minutes=30)
```

Register the wrapper (not the actual job) on the cron:
```python
scheduler.add_job(
    _splayed_wrapper,
    trigger=CronTrigger.from_crontab("30 */4 * * *", timezone=tz),
    args=["ai_filtered"],
    id="ai_filtered:ai_filtered",
    max_instances=1,
    replace_existing=True,
    misfire_grace_time=300,
)
```

**Flow:**
```
Cron fires at 4:30 → _splayed_wrapper()
  → random delay = 847 seconds (~14 min)
  → schedules one-off DateTrigger at 4:44:07
  → actual job runs at 4:44:07
```

---

## 15. Complete Minimal Example

```python
# internal_api.py — minimal working example
import logging, os, re, threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any

from fastapi import FastAPI
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from yaml import safe_load
from zoneinfo import ZoneInfo

app = FastAPI()
_scheduler: Optional[BackgroundScheduler] = None
_scheduler_lock = threading.Lock()
_ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")

def _expand_env_placeholders(raw: str) -> str:
    def repl(m): return os.getenv(m.group(1)) or m.group(2) or ""
    return _ENV_VAR_PATTERN.sub(repl, raw)

def _load_config() -> dict:
    raw = Path("config/config.yml").read_text()
    return safe_load(_expand_env_placeholders(raw)) or {}

def _run_job(job: str) -> Dict[str, Any]:
    try:
        if job == "transcription":
            from src.jobs.transcription_cron import run_transcription_daily
            run_transcription_daily()
        elif job == "newsboard":
            from src.jobs.newsboard_cron import run_newsboard_daily
            run_newsboard_daily()
        else:
            return {"ok": False, "error": f"Unknown job '{job}'"}
        return {"ok": True, "job": job}
    except Exception as e:
        return {"ok": False, "error": str(e)}

def _execute_scheduled_job(job_name: str, config_key: str) -> None:
    logging.getLogger("scheduler").info("Triggered '%s'", job_name)
    _run_job(job_name)

@app.on_event("startup")
def _start_scheduler():
    global _scheduler
    with _scheduler_lock:
        if _scheduler and getattr(_scheduler, "running", False):
            return
        cfg = _load_config()
        tz = ZoneInfo(cfg.get("timezone", "UTC"))
        scheduler = BackgroundScheduler(timezone=tz)

        MAP = {
            "transcription_daily": "transcription",
            "newsboard_daily": "newsboard",
        }
        jobs_cfg = cfg.get("jobs") or {}
        for key, expr in jobs_cfg.items():
            job = MAP.get(key)
            if not job:
                continue
            cron = str(expr).strip().strip('"').strip("'")
            if not cron:
                continue
            try:
                trigger = CronTrigger.from_crontab(cron, timezone=tz)
                scheduler.add_job(
                    _execute_scheduled_job, trigger=trigger,
                    args=[job, key], id=f"{job}:{key}",
                    max_instances=1, replace_existing=True, misfire_grace_time=300,
                )
            except Exception as e:
                logging.error("Bad cron '%s' for %s: %s", cron, key, e)

        scheduler.start()
        _scheduler = scheduler
        logging.getLogger("scheduler").info("Started with %d jobs", len(scheduler.get_jobs()))

@app.on_event("shutdown")
def _stop_scheduler():
    global _scheduler
    with _scheduler_lock:
        sched, _scheduler = _scheduler, None
    if sched:
        sched.shutdown(wait=False)
```

Run with:
```bash
uvicorn internal_api:app --host 0.0.0.0 --port 8000
```

On startup, APScheduler begins firing jobs on their cron schedules automatically.

---

## Summary: Adding a New Cron Job (Checklist)

1. **`config/config.yml`** — add cron expression under `jobs:`
2. **`src/jobs/<name>_cron.py`** — create handler function returning `Dict[str, Any]`
3. **`internal_api.py` → `MAP`** — add `"config_key": "job_name"` mapping
4. **`internal_api.py` → `_run_job()`** — add `elif` dispatch to your handler
5. *(Optional)* **`SETTING_TO_CONFIG_KEY`** — add DB override mapping
6. *(Optional)* **Feature flag** — gate with `get_bool("ENABLE_<NAME>_CRON", True)`
7. *(Optional)* **`_reload_scheduler_jobs_internal()`** — add to remove/re-register list if hot reload needed
