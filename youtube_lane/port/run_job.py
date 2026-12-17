"""Run one job through the scheduler's own dispatcher, internal_api._run_job.

    .venv/Scripts/python.exe port/run_job.py <job> [<job> ...]

The team's POST /jobs/run-now goes through api.utils._run_job, which knows 11
of the scheduler's 28 jobs (port/compare_dispatchers.py). This calls the
dispatcher the scheduler calls, so a job runs exactly as at its cron time.
Importing internal_api builds the app but starts no scheduler (that happens on
the server's startup event).

EXIT CODES (2026-12-16, for Windows Task Scheduler, port/youtube_scheduled.cmd;
the feeds' scripts/browser_feeds_scheduled.cmd reports the same way):

    0  every job ran, and every browser session it started ended clean
    2  a browser job was REFUSED: paused, switched off, quiet hours, the daily
       cap or the gap (src/shared_browser.py refusals), asked before the job
       starts; or the collector recorded no session (the lock stayed held, or
       robots.txt). Jobs after a refusal do not run.
    1  a job failed, or a browser session it started did not end "ok" (YouTube
       is then paused or switched off, and a person looks at it)

The team's collectors catch their own errors and _run_job then reports
SUCCESS, so a browser job's result is read from the session it recorded in
$BROWSER_FEEDS_DIR/state/youtube.json, not from _run_job's answer.
"""

import json
import logging
import os
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())

#: The jobs that open Chrome (through browser_profile_lock): asked the shared
#: browser's rules before they start, and judged by the session they record.
BROWSER_JOBS = frozenset(
    {"home", "subscriptions", "ai_filtered", "new_to_you", "auto_play", "chip_rotation"}
)


def _browser_state():
    from src import shared_browser as sb

    root = sb.feeds_dir()
    return sb, sb.load_state(root)


def run(jobs, run_job=None):
    """Run the jobs in order. Returns (exit code, whether any job ran)."""
    if run_job is None:
        from src.internal_api import _run_job as run_job

    code, ran_any = 0, False
    for job in jobs:
        before = None
        if job in BROWSER_JOBS:
            sb, st = _browser_state()
            refused = sb.refusals(sb.stops_config(), st)
            if refused:
                print(job, json.dumps({"ok": False, "status": "REFUSED", "reasons": refused}))
                return max(code, 2), ran_any
            before = len(st.get("sessions") or [])
        result = run_job(job)
        ran_any = True
        print(job, json.dumps(result, default=str))
        if not result.get("ok"):
            code = 1
        if before is not None:
            _, st = _browser_state()
            new = (st.get("sessions") or [])[before:]
            if not new:
                print(job, "recorded no browser session: refused inside the collector, see above")
                code = max(code, 2)
            elif any(s.get("outcome") != "ok" for s in new):
                print(job, "browser session ended", [s.get("outcome") for s in new])
                code = 1
    return code, ran_any


def model_settings_check() -> None:
    """With the paid model on, say before the jobs which settings name another
    model: the gate refuses every call from a step that reads one (#795 review),
    and a day of refusals is a slow way to find that out."""
    if (os.getenv("LLM_BY_HAND") or "").strip().lower() in ("1", "true", "yes"):
        return
    from src.services import llm_gate

    for problem in llm_gate.model_setting_problems():
        print(f"MODEL SETTING: {problem}; steps that read it are refused by the gate "
              f"(only {os.getenv(llm_gate.MODEL_ENV)!r} is sent)")


if __name__ == "__main__":
    model_settings_check()
    rc, ran_any = run(sys.argv[1:])
    # THE ADMIN COPY (2026-12-14, PROPOSED; scripts/sync_lane_admin.py in the
    # board's repository): after the jobs, copy the lane's admin to the board so
    # the deployed Admin -> YouTube lane shows what they did. In its own process,
    # with this interpreter; a copy that fails says why and never fails the jobs
    # (--after-run). Not when nothing ran: nothing changed.
    if ran_any:
        import subprocess
        from pathlib import Path

        push = Path(__file__).resolve().parents[2] / "scripts" / "sync_lane_admin.py"
        subprocess.run([sys.executable, str(push), "--write", "--after-run"], check=False)
        # THE SPEND RECORD (#795 review): the gate's calls on this machine become
        # spend_ledger rows (stage yt_lane) after every run. Idempotent, so a
        # failure here is printed, never fails the jobs, and the next run writes
        # what this one could not.
        spend = Path(__file__).resolve().parents[2] / "scripts" / "yt_lane_spend.py"
        done = subprocess.run([sys.executable, str(spend), "--apply", "--after-run"], check=False)
        if done.returncode:
            print(f"yt_lane_spend exited {done.returncode}: see above; the run is unaffected")
    sys.exit(rc)
