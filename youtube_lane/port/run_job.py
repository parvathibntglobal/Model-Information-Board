"""Run one job through the scheduler's own dispatcher, internal_api._run_job.

    .venv/Scripts/python.exe port/run_job.py <job> [<job> ...]

The team's POST /jobs/run-now goes through api.utils._run_job, which knows 11
of the scheduler's 28 jobs (port/compare_dispatchers.py). This calls the
dispatcher the scheduler calls, so a job runs exactly as at its cron time.
Importing internal_api builds the app but starts no scheduler (that happens on
the server's startup event).

EXIT CODES (2026-12-16, for Windows Task Scheduler, port/youtube_scheduled.cmd;
the feeds' scripts/browser_feeds_scheduled.cmd reports the same way):

    0  every job ran, and every browser session it started ended clean; or the
       last job was refused ONLY by time (shared_browser.waits: quiet hours,
       the daily cap, the gap), which lifts by itself (#858 review, the feeds'
       split from #841: a routine 0x2 teaches people to ignore 0x2)
    2  a browser job was REFUSED for a reason that waits on a person: paused or
       switched off (src/shared_browser.py refusals), alone or beside a time
       reason, asked before the job starts; or a refusal by time left later
       jobs in the list unrun; or a job that reported success recorded no
       session, so why is not known here (the lock stayed held, robots.txt).
       Jobs after a refusal do not run.
    1  a job failed, including a browser job that failed before it opened the
       browser (no session; e.g. the database was down, 2026-12-24); or a
       browser session it started did not end "ok" (YouTube
       is then paused or switched off, and a person looks at it); or, before
       any job, the model waiting list could not be read and was moved aside
       (#795 review: the line printed names the file)
    4  no job ran: the machine had no internet (2026-12-29, the feeds' own code
       and check). 3 is youtube_scheduled.cmd's: local Postgres did not start

The team's collectors catch their own errors and _run_job then reports
SUCCESS, so a browser job's result is read from the session it recorded in
$BROWSER_FEEDS_DIR/state/youtube.json, not from _run_job's answer.
"""

import json
import logging
import os
import sys
from typing import Any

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
    for i, job in enumerate(jobs):
        before = None
        if job in BROWSER_JOBS:
            sb, st = _browser_state()
            # One `now` for both questions, so a minute passing between them
            # cannot turn a wait into a refusal nobody can explain.
            cfg, now = sb.stops_config(), sb._now()
            refused = sb.refusals(cfg, st, now)
            if refused:
                print(job, json.dumps({"ok": False, "status": "REFUSED", "reasons": refused}))
                unrun = list(jobs[i + 1:])
                if unrun:
                    print("not run after the refusal:", " ".join(unrun))
                if not unrun and set(refused) <= set(sb.waits(cfg, st, now)):
                    return code, ran_any  # only "not now"; an earlier failure stays 1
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
            if not new and not result.get("ok"):
                # The job failed before it opened the browser (on 2026-12-24 the
                # local database was still starting up). That is a failure, 1,
                # never a refusal: 2 would tell the reader a rule stopped it.
                print(job, "recorded no browser session: the job failed before it, see above")
            elif not new:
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


def waiting_list_check() -> bool:
    """Before the jobs: a waiting list that cannot be read is moved aside and
    this run stops, naming the file (#795 review). Carrying on would start an
    empty list and lose the videos on the old one without anyone seeing it.
    True when the run may go ahead."""
    from src.services import llm_waiting

    aside = llm_waiting.set_aside_if_damaged()
    if aside is None:
        return True
    print(f"WAITING LIST DAMAGED: moved to {aside}. No job ran. The videos on it are "
          f"waiting for a model and are not re-sent until it is repaired and moved back "
          f"to {llm_waiting.WAIT_DIR / 'waiting.json'}; the next run starts an empty list.")
    return False


#: Exit code when the machine had no internet (scripts/browser_feeds.py EXIT_OFFLINE).
EXIT_OFFLINE = 4


def internet_check() -> bool:
    """Before the jobs: every one of them reads the internet, so with none the run
    stops here (2026-12-28: robots.txt gave no answer for home and subscriptions,
    and the caption job tried video after video). The board's own check and the
    feeds' own hosts and wait (contract/browser_feeds.yaml, `network`), so one
    setting covers all six platforms. True when the run may go ahead."""
    from pathlib import Path

    repo = str(Path(__file__).resolve().parents[2])
    if repo not in sys.path:
        sys.path.append(repo)
    from collect.browser_feeds import config as feeds_config
    from collect.browser_feeds import online

    cfg = feeds_config.load()
    if online.wait_until_online(cfg.network_hosts, cfg.network_wait_seconds):
        return True
    print("NO INTERNET: no job ran and nothing was recorded; the next slot tries again")
    return False


#: The publish step's name in cron_runs (web/src/ytlane/LaneAdmin.jsx JOBS labels it).
PUBLISH_RUN = "publish_video_articles"
#: scripts/sync_yt_video_articles.py RESULT_PREFIX: its last line, then JSON counts.
RESULT_PREFIX = "result: "


def publish_result(stdout: str) -> dict | None:
    """The sync's counts from its last `result: {...}` line; None when there is
    none, which is a failure, never a run that published nothing (rule 12)."""
    for line in reversed((stdout or "").splitlines()):
        if line.startswith(RESULT_PREFIX):
            try:
                got = json.loads(line[len(RESULT_PREFIX):])
            except ValueError:
                return None
            return got if isinstance(got, dict) else None
    return None


def publish_summary(rc: int, result: dict | None) -> tuple[str, str]:
    """(cron_runs status, one line) for the publish step (#807 review).

    FAILED: no counts came back (the sync stopped: no board key, the board or the
    lane unreachable, a crash). PARTIAL: it ran and refused at least one approved
    article (exit 1 with counts). SUCCESS otherwise. A missing count stays
    missing in the line ("?"), never 0 (rule 6)."""
    if result is None:
        return "FAILED", f"failed: exit {rc}, no result line from the sync (see its output above)"

    def n(k: str) -> Any:
        v = result.get(k)
        return v if isinstance(v, int) else "?"

    pub = (n("inserted") + n("updated")
           if isinstance(n("inserted"), int) and isinstance(n("updated"), int) else "?")
    line = (f"published {pub} (new {n('inserted')}, changed {n('updated')}), "
            f"left waiting for a person {n('waiting_for_person')}")
    if n("refused") not in (0, "?"):
        line += f", refused {n('refused')} (REFUSED lines above)"
    if rc and n("refused") in (0, "?"):
        return "FAILED", f"failed: exit {rc} after counting; {line}"
    return ("PARTIAL" if rc else "SUCCESS"), line


def publish_and_record(sync_script) -> None:
    """Run the publish sync, echo its output, record it as one cron_runs row, and
    print its one line with the end-of-run lines. Never fails the jobs: the
    recorder swallows its own database errors, and the line is printed either way."""
    import subprocess

    from src.jobs._cron_run_recorder import record_cron_run

    with record_cron_run(PUBLISH_RUN) as ctx:
        done = subprocess.run(
            [sys.executable, str(sync_script), "--write"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        sys.stdout.write(done.stdout or "")
        sys.stderr.write(done.stderr or "")
        result = publish_result(done.stdout)
        status, line = publish_summary(done.returncode, result)
        ctx["status"] = status
        ctx["counters"] = dict(result or {}, exit=done.returncode)
        ctx["error_summary"] = None if status == "SUCCESS" else line
    print(f"PUBLISH: {line}")


def print_waiting() -> None:
    from src.services import llm_waiting

    print(llm_waiting.summary_line())


if __name__ == "__main__":
    model_settings_check()
    if not waiting_list_check():
        sys.exit(1)
    if not internet_check():
        print_waiting()
        sys.exit(EXIT_OFFLINE)
    rc, ran_any = run(sys.argv[1:])
    # THE ADMIN COPY (2026-12-14, PROPOSED; scripts/sync_lane_admin.py in the
    # board's repository): after the jobs, copy the lane's admin to the board so
    # the deployed Admin -> YouTube lane shows what they did. In its own process,
    # with this interpreter; a copy that fails says why and never fails the jobs
    # (--after-run). Not when nothing ran: nothing changed.
    if ran_any:
        import subprocess
        from pathlib import Path

        scripts = Path(__file__).resolve().parents[2] / "scripts"
        push = scripts / "sync_lane_admin.py"
        subprocess.run([sys.executable, str(push), "--write", "--after-run"], check=False)
        # THEN PUBLISH (2026-12-17, anooj: the site's Videos shelf sat on the same
        # videos for three days while approved write-ups waited for a hand sync).
        # The copy above has just applied the Approve / Reject decisions made in
        # the deployed Admin, so this publishes them in the same run, under
        # contract/video_articles.yaml's `publish` rule. Its own process; its
        # exit code is printed and never fails the jobs.
        publish_and_record(scripts / "sync_yt_video_articles.py")
        # THE SPEND RECORD (#795 review): the gate's calls on this machine become
        # spend_ledger rows (stage yt_lane) after every run. Idempotent, so a
        # failure here is printed, never fails the jobs, and the next run writes
        # what this one could not.
        spend = scripts / "yt_lane_spend.py"
        done = subprocess.run([sys.executable, str(spend), "--apply", "--after-run"], check=False)
        if done.returncode:
            print(f"yt_lane_spend exited {done.returncode}: see above; the run is unaffected")
    # THE WAITING LIST (#795 review): how many videos wait for a model, by step,
    # after every run, so days of refusals never read as a quiet lane.
    print_waiting()
    sys.exit(rc)
