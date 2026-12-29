#!/usr/bin/env python
"""Per-model fresh fetch — the evidence pipeline for ONE model, on demand.

Composition root: harvest is `collect/`'s, extraction is `judge/`'s, and only a
script outside both lanes may import both. The backend invokes this as a
SUBPROCESS (never an import) when the user clicks Fetch, so neither lane imports
the other. Nothing runs on its own — a fetch happens only on a click.

APPEND-ONLY, AND THAT IS LOAD-BEARING. This runs against the shared database, so:
  - it NEVER drops the schema (the sibling probe `harvest_github.py` does, which
    is exactly why that one cannot be reused here),
  - every document write is `ON CONFLICT DO NOTHING` (github.py:612),
  - curation, when wired, is SCOPED to the fetched model — never `rebuild_all`,
    which would recompute every other model's cells.
Nothing that already exists is edited or removed; a fetch only adds this model's
rows.

PROGRESS is written per stage to `var/fetch/<run_id>.jsonl` (local, gitignored).
The model page's fetch log polls it, so "which stage, what counts" is visible as
it happens rather than reconstructed after.

    python scripts/fetch_model.py <model_version_id> [--run-id ID] [--fetch-cap N]
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

# ⚠ REPO ROOT ON THE PATH BEFORE ANY FIRST-PARTY IMPORT. When this file is run
# as a subprocess (`python scripts/fetch_model.py`, how /fetch/start spawns it),
# sys.path[0] is scripts/, not the repo root, and there is no editable install —
# so `import judge` / `import collect` fail unless ROOT is inserted FIRST. The
# judge.* imports used to sit above this and crashed the subprocess at launch
# (No module named 'judge') before E1 (#502 regression).
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from collect import usage  # noqa: E402
from collect.adapters.github import GitHubHarvester  # noqa: E402
from collect.adapters.queries import load_queries, plan_searches  # noqa: E402
from collect.assemble import prose  # noqa: E402
from judge import fetch_console  # noqa: E402
from judge.extract.client import extractor_model  # noqa: E402
from judge.pipeline import EXTRACT_ATTEMPTS  # noqa: E402
from judge.scheduler import count_by_provider, extract_enabled, x_failure_kind  # noqa: E402

log = logging.getLogger(__name__)
from collect.config import settings  # noqa: E402
from collect.db import connect  # noqa: E402
from collect.http import build_client  # noqa: E402
from collect.rawstore import RawStore  # noqa: E402
from collect.registry.aliases import alias_rows  # noqa: E402
from collect.registry.assertions import assert_terms_reviewed  # noqa: E402
from collect.registry.seed import seed_models  # noqa: E402
from collect.registry.sources import load_sources  # noqa: E402

# The GitHub repos the sweep scopes to — the same set the probe uses, so the
# search space is the one that has actually returned model discussion before.
SCOPE = (
    "repo:langchain-ai/langchain",
    "repo:run-llama/llama_index",
    "repo:Aider-AI/aider",
    "repo:microsoft/autogen",
    "repo:crewAIInc/crewAI",
)
CAPABILITIES = (
    "tool_calling.schema_accuracy",
    "summarization.fidelity",
    "context.effective_window",
)

FETCH_DIR = ROOT / "var" / "fetch"

#: An on-demand fetch must stay responsive, and extraction is one LLM call per
#: thread whose latency scales with the prompt. A 45-comment thread produced a
#: ~13-minute E5 with no visible progress. Threads larger than this are HELD
#: BACK rather than read on a click; the cap is generous, so only
#: pathologically large threads are. Said to wait for "the nightly batch" until
#: #304: there is none, so nothing scheduled reads them (`NO_SCHEDULED_READER`).
MAX_FETCH_THREAD_CHARS = 30_000

#: Sources dedupe runs over. Every one has a prose extractor; a source
#: without one is refused by `dedupe_write` rather than signed raw.
DEDUPE_SOURCES = ("github", "reddit", "arxiv", "x", "devto", "hackernews", "huggingface",
                  "bluesky")

#: How many threads ONE fetch may send to the language model.
#:
#: The daily budget caps the money; this caps the WAIT.
#:
#: WHAT A THREAD COSTS IN TIME, AND WHY THE OLD FIGURE MISLED WITHOUT BEING
#: WRONG. This said "roughly 15 seconds per thread on 2026-08-31" and used it
#: to size the cap. 15s is a MEDIAN, and the distribution has a long right tail,
#: so a median is the one summary that cannot be multiplied by a thread count.
#:
#: Measured 2026-09-14 over **115 consecutive-thread intervals in the 5 fetch
#: logs on this machine that carry per-thread lines** - the gap between
#: `reading thread N` and `reading thread N+1`, which is one thread's whole E5
#: (call, verification, store). Not a sample of extraction in general: it is
#: five runs on four models, on one machine, against one extractor.
#:
#:     min 9s    p50 15s    mean 33s    p90 64s    max 580s
#:
#: So: **quote 33s to size a cap, 15s to describe a typical thread**, and never
#: swap them. A single 580s thread is not an anomaly to discount - it is why the
#: mean is what a wait is built from.
#:
#: AT THE MEAN, THEN: 50 x 33s is ~28 minutes expected, and the tail can double
#: it. The default was 25 (~14 minutes) until 2026-09-25, when it was raised to
#: 50 so an admin-page click reads 50 threads; the page sends no cap of its own
#: (`/fetch/start` passes only the model id), so this default IS the button's.
#: A long run is not reaped as abandoned: the reaper keys on silence (no new
#: line for FETCH_ABANDONED_AFTER_SECONDS, `judge/fetch_reaper.py`), not on
#: elapsed time, and a live run heartbeats every FETCH_HEARTBEAT_SECONDS.
#:
#: ⚠ THIS LINE SAID "~28 minutes" AND THAT WAS THIS COMMENT CONTRADICTING
#:   ITSELF. 28 minutes is 25 x 67s - the "~65 seconds per thread" figure the
#:   paragraph below disavows by name, as "how a tail becomes a typical case".
#:   The per-thread number was corrected when it was measured properly and the
#:   minutes derived from it were not, so the stale figure outlived its own
#:   retraction four lines away. Checked against git: the cap was already 25
#:   when "28 minutes" was written, so it was never a leftover from a larger
#:   cap - just arithmetic nobody redid. Rule 7: a figure travels with its
#:   denominator, and that includes the one it was multiplied by.
#:
#: (One figure this replaces was mine and was worse: "~65 seconds per thread",
#: computed as wall-clock over threads-completed on one run that happened to
#: contain the 580s outlier. It lands within a second of the p90 by coincidence.
#: A denominator of one run is how a tail becomes a typical case.)
#:
#: SMALL IS SAFE BECAUSE THE PIPELINE RESUMES. `already_extracted()` skips
#: threads already read at this pipeline version, so the next click continues
#: from here instead of re-reading. This is a pause, not a ceiling on what can
#: ever be extracted.
MAX_FETCH_THREADS = int(os.getenv("FETCH_MAX_THREADS", "50"))

#: WHETHER A PER-MODEL FETCH FILLS ITS CAP FROM THE BACKLOG. Off by default.
#:
#: The backlog is every unread thread that neither names this model nor holds a
#: document this run harvested. Filling the cap from it spent the 2026-09-24
#: GPT-5.5 fetch on 22 of 24 threads about other models - 27 minutes of LLM calls
#: for a button that says "fetch GPT-5.5". Off, the fetch reads this model's
#: threads only and the backlog stays unread. Not dropped: nothing is marked
#: read. `FETCH_BACKLOG=on` restores the old fill.
#:
#: ⚠ THIS SAID THE BACKLOG "WAITS FOR THE NIGHTLY BATCH, WHICH READS THE WHOLE
#:   UNREAD POOL". THERE IS NO SUCH BATCH (#304). `collect/ops/chain.py` has no
#:   extract stage and `scripts/run_scheduled_fetches.py` never sets this, so a
#:   fetch run with it on is the ONLY reader. "Deferred" with no reader reads as
#:   a decision about the threads when it is an absence we caused (rule 4).
#:   Turning it on is a spend decision, so the wording changed and the default
#:   did not.
FETCH_BACKLOG = os.getenv("FETCH_BACKLOG", "").strip().lower() in {"1", "on", "true", "yes"}

#: WHETHER THIS RUN EXTRACTS. `FETCH_EXTRACT=off` is a collect-only run: every
#: stage up to triage runs and E5 is skipped by name (`judge.scheduler.
#: extract_enabled` says why the scheduled workflow sets it). Read once here so
#: a bad value refuses before the first request, not after the harvest.
FETCH_EXTRACT = extract_enabled(os.getenv("FETCH_EXTRACT"))

#: Said on every stage line that leaves threads unread. One string, so the
#: claim is made once and tested once (`tests/test_fetch_model.py`).
NO_SCHEDULED_READER = (
    "no scheduled path reads them today - the nightly chain has no extract "
    "stage and scheduled fetches leave FETCH_BACKLOG off"
)

#: How far `len(prose(payload))` may differ from what `thread_context.offset_map`
#: says that member was, before the member is dropped rather than sliced.
#:
#: NOT A ROUND NUMBER. Measured over 4,525 documents on 2026-09-14: the largest
#: benign drift is +2, on github, where `github_issue_prose` joins title and body
#: with a separator the assembled text did not carry. The smallest real failure -
#: the payload loaded in place of the prose - is +1,239. Eight is four times the
#: former and two orders of magnitude below the latter.
#:
#: Widening this past ~10 stops it catching anything. If the github +2 is ever
#: fixed at its source this should go back to a much smaller number, because the
#: whole value of the check is that the gap it tolerates is tiny.
_MAX_PROSE_DRIFT = 8

#: A RUNAWAY GUARD on GitHub search calls, not a budget. GitHub is free; this
#: exists because `--fetch-cap` bounds only `rest_calls` (the per-issue fetches)
#: and the searches were counted by nothing at all.
#:
#: SET ABOVE WHAT A REAL RUN SPENDS, DELIBERATELY. The 2026-09-09 run issued 48
#: searches - 11 variants x 6 capability queries - in 107 seconds with no
#: throttling, so a cap of 12 was set on a 429 that never happened and would
#: have cut coverage by three quarters on the one platform that costs nothing.
#: 60 sits above the observed 48, so it does not bite in normal operation and
#: still stops an unbounded cross-product if the variant or capability list
#: grows: 20 variants x 6 queries is 120 searches nobody asked for.
MAX_GITHUB_SEARCHES = int(os.getenv("FETCH_MAX_GITHUB_SEARCHES", "60"))

#: GitHub Discussions (E2G): one GraphQL search per spelling of the model, at
#: one rate-limit point each from the 5,000-an-hour GraphQL budget - a
#: different bucket from the 30-a-minute REST search the issues arm spends.
#: Six covers every alias set seated on 2026-10-26; more spellings than that
#: are deduplicated forms, not more evidence.
MAX_DISCUSSION_SEARCHES = int(os.getenv("FETCH_MAX_DISCUSSION_SEARCHES", "6"))
#: Sieve survivors kept per search, newest first.
DISCUSSIONS_KEPT_PER_SEARCH = int(os.getenv("FETCH_DISCUSSIONS_PER_SEARCH", "25"))

#: X pages per model. NOT a post count - twitter241 ignores `count` and
#: paginates by cursor, so a page is 20 posts however many are asked for, and
#: this is the only depth lever there is. Three pages is ~60 retrieved against
#: X 100,000/month ceiling, which is a TENTH of Reddit and the reason this is
#: bounded at all.
X_PAGES_PER_MODEL = int(os.getenv("FETCH_X_PAGES", "3"))

#: Reddit threads per fetch whose COMMENT TREE is fetched and stored. Was the
#: literal 5 at the call site, sized for "Reddit 429s at ~32 rapid calls" -
#: written before the adapter paced itself (25 requests/minute, with a backoff
#: on 429). The cost of one more thread is one more paced request (~2.4 s) and
#: one unit of a 1,000,000-request quota (window 23.9 days, read 2026-08-18).
#:
#: It is the lever on how many threads a run can extract, and it is small for
#: a non-obvious reason: one Reddit thread is one post plus all its comments,
#: so 5 threads arrive as ~680 documents and leave as 5 threads. Measured on
#: 2026-10-05 (GPT-6.1 Sol Pro): 679 of 747 documents appended came from the 5.
#: The default stays 5 so nothing changes until a deployment raises it.
REDDIT_THREADS_PER_FETCH = int(os.getenv("FETCH_REDDIT_THREADS", "5"))


# ── THE TERMINAL ACCOUNT OF A RUN ───────────────────────────────────────────
#
# `judge/app.py` spawns this script with its streams INHERITED, so everything
# written here lands in the terminal running the backend. That is the only place
# a person can watch a fetch WITHOUT the model page open, and until those streams
# stopped going to DEVNULL there was no such place: a run harvested, called a
# paid model and wrote rows for up to twenty minutes in complete silence.
#
# THIS IS A SECOND RENDERING OF THE JSONL LOG, NEVER A SECOND SOURCE. Every line
# below is formatted from a record `Progress._write` has already put on disk, so
# the terminal cannot say something the log does not - and losing the terminal
# (a closed window, a redirect to a full disk) costs the rendering and not the
# record. That is the same reason the log is a file rather than a table.
#
# ASCII ONLY, DELIBERATELY. An arrow or a box-drawing character is one cp1252
# console away from a `UnicodeEncodeError` raised inside a print, which would end
# a run over its own progress report. This project has already paid for one
# UTF-8/cp1252 round trip (FRONTEND.md, the double-encoded em dashes); a log line
# is not worth a second.
CONSOLE_WIDTH = 100

#: Where `_say` also writes, once `open_transcript` has been called. The
#: terminal is the point of this output and the file is the copy: a scrollback
#: is gone the moment somebody closes the window, and an on-demand fetch is
#: exactly the thing you want to read AFTER it went wrong.
#:
#: NOT the same file as `logs/backend.log`. A fetch is one run with a beginning
#: and an end, so it gets one file per run named after it, the way
#: `var/fetch/<run_id>.jsonl` already is - interleaving twenty minutes of one
#: run into a rolling backend log would make both harder to read.
_TRANSCRIPT = None


def open_transcript(run_id: str) -> Path | None:
    """Start copying console output to `logs/fetch-<run_id>.log`.

    Never raises: a read-only checkout or a full disk costs the copy, not the
    run. Returns the path so the header can name it, or None when it could not
    be opened - which the header then says rather than implying a file exists.
    """
    global _TRANSCRIPT
    try:
        import logging_setup

        directory = logging_setup.logs_dir()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"fetch-{run_id}.log"
        _TRANSCRIPT = path.open("a", encoding="utf-8")
        return path
    except Exception:  # noqa: BLE001 - see the docstring
        _TRANSCRIPT = None
        return None


def transcript_name(run_id: str, model_slug: str | None = None) -> str:
    """`fetch-<model>-<run_id>.log`, or `fetch-<run_id>.log` when no name is known.

    THE MODEL NAME IS IN THE FILE NAME since 2026-09-24. A run started from the
    page gets a run id built on the registry id (`mv_1bb208f033c7ce0f-072e3516`),
    so a Grok 4.6 run was invisible to anyone looking for "grok" in `logs/`.
    `model_slug` is the canonical id with `/` as `_` (`x-ai_grok-4.6`); it is
    not repeated when the run id already starts with it, as it does for a run
    started by slug (`openai_gpt-6-astra-b6c576d3`).
    """
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", (model_slug or "").replace("/", "_")).strip("_.")
    if slug and not run_id.startswith(slug):
        return f"fetch-{slug}-{run_id}.log"
    return f"fetch-{run_id}.log"


def name_transcript(run_id: str, model_slug: str | None) -> Path | None:
    """Rename the open transcript once E1 knows which model this is. Never raises.

    The name is not known when the transcript opens - that is before E1 - so the
    file starts as `fetch-<run_id>.log` and is renamed here. CLOSED FIRST:
    Windows will not rename a file that is open. On any failure the copy keeps
    its first name and the run carries on; the header says which name it has.
    """
    global _TRANSCRIPT
    if _TRANSCRIPT is None:
        return None
    current = Path(_TRANSCRIPT.name)
    target = current.with_name(transcript_name(run_id, model_slug))
    if target == current:
        return current
    try:
        _TRANSCRIPT.close()
        current.rename(target)
        _TRANSCRIPT = target.open("a", encoding="utf-8")
        return target
    except Exception:  # noqa: BLE001 - see the docstring
        try:
            _TRANSCRIPT = current.open("a", encoding="utf-8")
        except Exception:  # noqa: BLE001
            _TRANSCRIPT = None
        return None


def _use_utf8_console() -> None:
    """Write UTF-8 to the terminal, replacing what it cannot take. Never raises.

    ⚠ ASCII IN OUR OWN STRINGS IS NOT ENOUGH, BECAUSE THE EVIDENCE IS NOT OURS.
      A thread title reads `Bend - A language...` with a real em dash, and
      quotes carry whatever an engineer typed. On Windows `sys.stderr` defaults
      to cp1252, so U+2014 goes out as the single byte 0x97 - which a terminal
      reading UTF-8 renders as a replacement character. Every quote this log
      prints was arriving visibly corrupted, and a log of VERBATIM QUOTES that
      silently mangles them is worse than one that prints nothing.

      Note the failure is not a crash here: cp1252 HAS an em dash, so nothing
      raised and the test over `_say` literals stayed green. It is a mismatch
      between what we encode and what the terminal decodes, which no check on
      our own string constants can see.

    `errors="replace"` keeps the guarantee this file cares about more: a
    character no encoding can carry becomes a `?` rather than an exception that
    ends a paid run inside its own progress report.
    """
    for stream in (sys.stderr, sys.stdout):
        # A redirected, wrapped or already-detached stream has no `reconfigure`.
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _say(line: str = "") -> None:
    """One line to the inherited terminal, and to the transcript. NEVER raises.

    A closed console, a full pipe or an encoding the stream will not take must
    not end a run that is otherwise fine. This is the REPORT of the work, not
    the work, and the record it is rendering is already on disk.

    The two writes are guarded SEPARATELY so a failing file cannot silence the
    terminal, and a closed terminal cannot stop the file.
    """
    try:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 - see the docstring
        pass
    if _TRANSCRIPT is not None:
        try:
            _TRANSCRIPT.write(line + "\n")
            _TRANSCRIPT.flush()
        except Exception:  # noqa: BLE001
            pass


def _rule(char: str = "-") -> None:
    _say(char * CONSOLE_WIDTH)


def _n(value) -> str:
    """A count with thousands separators, or `?` when we were given nothing.

    `?` rather than `0`, per rule 6: a token count we never received is not a
    call that used no tokens, and this line is read as a spend report.
    """
    return f"{value:,}" if isinstance(value, int) else "?"


def _usd(
    model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0
) -> str:
    """What this call cost, or why no figure is shown.

    MEASURED TIMES PUBLISHED, and neither half is invented: the tokens come from
    the provider's own usage block and the rate from `MODEL_PRICING`. A model we
    hold no rate for prints the tokens and says `unpriced` - it does NOT print
    `$0.0000`, which is rule 6 exactly (a missing price is not a free call) and
    is the same answer `spend_ledger.record` gives the ledger.
    """
    from judge.extract.budget import pricing_for
    from judge.spend_ledger import cost_of

    rate = pricing_for(model)
    if rate is None:
        return f"unpriced (no published rate for {model})"
    return f"${cost_of(input_tokens, output_tokens, rate, cached_input_tokens):.6f}"


#: How much of a quote reaches the terminal. The schema permits quotes far
#: longer than a line, and the point here is to let a reader RECOGNISE what the
#: model found - the verbatim span is stored in `claim.quote` and rendered in
#: full on the board, which is where it is read as evidence.
CONSOLE_QUOTE_CHARS = 150

#: The board's three sections as the page names them, in the page's order.
#: Keys are `BoardEntry.section` (`judge/extract/schema.py`).
BOARD_SECTION_LABELS = {
    "best_for": "Best for",
    "capability": "Capabilities",
    "metric": "Metrics",
}

#: `FETCH_LOG_TEXT=1` also dumps the flattened text of every thread before its
#: call. Off by default and deliberately so: 20 threads x up to 30,000 chars is
#: the whole corpus in the scrollback, and the text is already on disk under
#: `raw_store/flattened/`. On when somebody is debugging what the model was
#: actually shown, which is the one question the summary cannot answer.
LOG_SENT_TEXT = os.getenv("FETCH_LOG_TEXT", "").strip().lower() in {"1", "true", "yes"}

#: `FETCH_QUOTES=0` stops the per-claim quotes under each E5 thread. On by
#: default: they are how a person running a fetch sees what was filed where.
SHOW_QUOTES = os.getenv("FETCH_QUOTES", "1").strip().lower() not in {"0", "false", "no"}


def _title_of(thread) -> str:
    """The thread's title - the first line of what the model is shown.

    `prose.py` composes every document as `title + TITLE_SEPARATOR + body`, so
    the first non-empty line is the root post's title on every platform. Falls
    back to the opening of the body for a document that genuinely has no title,
    rather than printing an empty string that would read as a missing thread.
    """
    for line in (thread.flattened_text or "").splitlines():
        line = line.strip()
        if line:
            return line if len(line) <= 88 else line[:85] + "..."
    return "(no title - empty flattened text)"


class RunStopped(BaseException):
    """A person pressed Stop. NOT an `Exception`, deliberately.

    Every harvest arm and every later stage in `main` is wrapped in
    `except Exception` that turns a failure into a stage row reading `error`.
    A stop request travelling through those would be RECORDED AS THE ARM
    FAILING - the run would report "Harvest · Reddit · error" when nothing
    about Reddit went wrong, and the log is the only account anybody has of
    what a run did.

    Deriving from BaseException is the same choice the standard library makes
    for `KeyboardInterrupt`: this is not a fault in the code it passes
    through, so it passes through untouched. `with` blocks still run their
    `__exit__`, so the database connection and the HTTP client close normally.
    """


class Progress:
    """One run's per-stage log. Append-only JSONL the fetch view tails.

    THE FILE IS THE SURVIVOR AND THE TABLE IS THE SHARED VIEW. Every line is
    written to disk first and mirrored into `fetch_log` best-effort, because
    the whole reason this log is a file is that a run which dies BECAUSE THE
    DATABASE IS UNREACHABLE must still be able to say so. That is not
    hypothetical: it is how the 2026-09-09 and 2026-09-10 runs were diagnosed,
    the second of them while the shared database was down for a day. A log that
    needs the database to record the database being unreachable records
    nothing, exactly when it matters most.

    So the mirror never raises and never blocks: a failed insert costs the
    shared view of one line, not the line and not the run.
    """

    def __init__(self, run_id: str, model_version_id: str) -> None:
        FETCH_DIR.mkdir(parents=True, exist_ok=True)
        self.path = FETCH_DIR / f"{run_id}.jsonl"
        #: A STOP REQUEST IS A FILE, beside the log and for the same reason the
        #: log is one: it has to work when the database does not. `POST
        #: /fetch/stop` creates it, this process notices at its next stage
        #: boundary. No signal, no PID, nothing that breaks when the backend
        #: restarts between the request and the run noticing it.
        self.stop_path = FETCH_DIR / f"{run_id}.stop"
        #: RAISED AT MOST ONCE. `main`'s RunStopped handler writes a STOP stage
        #: row before it writes the end record, and that row goes through
        #: `stage()` like any other - so without this latch the handler's own
        #: line raised RunStopped again, escaped `main` entirely, and
        #: `prog.done()` never ran. The log then had no `end` record and the UI
        #: polled that run forever. Measured, not imagined.
        self._stop_raised = False
        self.run_id = run_id
        self.model_version_id = model_version_id
        #: When this run began, as a tz-aware UTC datetime. READ BY SELECTION,
        #: not only by the log: `build_thread_inputs` scopes the extraction to
        #: documents this run harvested, and `fetched_at >= started_at` is the
        #: only marker that identifies them - the harvest arms write
        #: `harvest_run_id=None`, so there is no id to join on.
        self.started_at = datetime.now(UTC)
        self._seq = 0
        #: BACK OFF AFTER A FAILURE, DO NOT STOP (2026-10-05). This used to stop
        #: mirroring for the rest of the run after one failed write, on the
        #: premise that "a database that is down stays down for the length of a
        #: run". Staging drops and comes back: two button runs on 2026-10-05
        #: mirrored 7 of 205 and 17 of 193 lines, never sent their `ok` end, and
        #: the reaper recorded both as `abandoned` 45 minutes later - so the
        #: scheduler still listed GPT-6 Luna as never fetched. A failure now
        #: pauses the mirror for MIRROR_BACKOFF_S (still no per-line timeout
        #: storm), and `done` re-sends the whole file if anything was missed.
        #: `_mirror` stays the on/off switch (tests set it False); the backoff
        #: and the missed flag sit beside it.
        self._mirror = True
        self._mirror_after = 0.0
        self._mirror_missed = False
        #: EVERY STAGE THAT REPORTED `error`, IN ORDER, DEDUPED. The end record
        #: is derived from this rather than from what the caller believes.
        #:
        #: WHY IT HAS TO BE HERE AND NOT IN `main`. Each stage in `main` is
        #: wrapped in its own `try/except` on purpose - a Reddit quota error
        #: must not throw away a GitHub harvest that already succeeded - and
        #: that per-stage isolation is right and stays. What was missing is the
        #: last step: nothing consulted whether any handler had fired before
        #: declaring the run `ok`. A flag kept by the object that writes the log
        #: cannot be forgotten by a future stage the way an `if` in `main` can.
        self._errored: list[str] = []
        #: TWO THREADS WRITE NOW, so `_seq` and the file append need one. The
        #: heartbeat below runs off the main thread on purpose — that is the
        #: whole point of it — and two unsynchronised appends would interleave a
        #: line and hand the same seq to both.
        self._lock = threading.Lock()
        self._stop_beating = threading.Event()
        #: WHAT THE RUN AMOUNTED TO, set by the stage that knows and written
        #: onto the `end` record. The end record carried a status and a
        #: sentence and nothing else, so neither the terminal, the UI nor a
        #: replay could say what a finished run had sent or got back - the
        #: numbers existed, in local variables, and died with the function.
        #:
        #: ON THE RECORD RATHER THAN PRINTED DIRECTLY, so all three readers
        #: get it from one place and a replay of an old log shows exactly what
        #: the terminal showed at the time.
        self._summary: dict = {}
        #: THE LAST LINE EACH HARVEST ARM WROTE, for the harvest half of the
        #: summary (`harvest_summary`). The last, not the first: an arm's own
        #: verdict can be followed by `main`'s error line when it raised.
        self._arms: dict[str, tuple[str, dict]] = {}
        #: ⚠ THE THIRD DESTINATION, AND THE ONE A PERSON READS. The file is the
        #: survivor and `fetch_log` is the shared view; both are for machines.
        #: A run started from the admin page was spawned with `stdout=DEVNULL`,
        #: so the console that started the backend saw nothing for forty
        #: minutes and then a board that had changed - and reading what
        #: happened meant opening the JSONL and decoding it by eye.
        #:
        #: WRITTEN LAST AND NEVER ALLOWED TO RAISE, for the same reason the
        #: database mirror is not: a closed pipe or a console that cannot
        #: encode a character must cost the line, not the run.
        self._console = os.getenv("FETCH_QUIET", "").strip().lower() not in {
            "1", "true", "yes",
        }
        self._write({"kind": "run", "run_id": run_id,
                     "model_version_id": model_version_id, "at": _now()})
        # THE TRANSCRIPT OPENS BEFORE THE HEADER, so the header is its first
        # line too: `self._say` writes through the module `_say`, which copies
        # every line to `logs/fetch-<run>.log`.
        _use_utf8_console()
        transcript = open_transcript(run_id)
        if self._console:
            self._say(fetch_console.header(
                run_id=run_id,
                model_version_id=model_version_id,
                records=str(self.path),
            ) + [f"  log     {transcript}" if transcript
                 else "  log     (logs/ could not be opened - terminal only)"])
        self._start_heartbeat()

    # ── the heartbeat ────────────────────────────────────────────────────────
    #
    # WHY A RUN HAS TO SAY IT IS ALIVE, SEPARATELY FROM SAYING WHAT IT IS DOING.
    #
    # The reaper marks a run abandoned when it has written nothing for 45
    # minutes, and that is the only signal available across machines: the
    # database is shared, the process is not, so "is it still running" cannot be
    # asked of a pid on somebody else's laptop.
    #
    # But silence and death are different things, and @anoojntglobal-sudo caught
    # the gap on #285: a run wedged inside one call is silent AND alive. Reaping
    # it would assert `abandoned` about a process still holding its connection
    # and still able to write threads 28+ if the call returned — a missing value
    # becoming a definite one, which is the exact shape the record was written to
    # avoid.
    #
    # A heartbeat off the main thread closes it. Stage lines say what a run is
    # DOING and stop when it wedges; this says it EXISTS and keeps going, so:
    #
    #     no heartbeat        the process is gone            -> reap
    #     heartbeat, no stage the process is wedged          -> a person looks
    #
    # The reaper needs no change: it keys on `max(at)` over every line, so a
    # heartbeat simply makes silence honest. And `collapseStages` in
    # FetchPanel.jsx skips anything that is not `kind: "stage"`, so these never
    # reach the page.
    HEARTBEAT_SECONDS = float(os.getenv("FETCH_HEARTBEAT_SECONDS", "60"))

    def _start_heartbeat(self) -> None:
        def beat() -> None:
            # `wait` rather than `sleep`: `done()` sets the event and the thread
            # leaves immediately instead of holding the process open for up to a
            # minute after the run has finished.
            while not self._stop_beating.wait(self.HEARTBEAT_SECONDS):
                with contextlib.suppress(Exception):
                    # NEVER RAISES. A heartbeat that could end a run would be a
                    # liveness check that kills the patient.
                    self._write({"kind": "alive", "at": _now()})

        self._heart = threading.Thread(
            target=beat, name=f"heartbeat-{self.run_id}", daemon=True
        )
        self._heart.start()

    def _write(self, rec: dict) -> None:
        with self._lock:
            seq = self._seq
            self._seq += 1
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            mirror = self._mirror and time.monotonic() >= self._mirror_after
            if self._mirror and not mirror:
                self._mirror_missed = True
        # OUTSIDE THE LOCK. The mirror opens a connection and can wait on the
        # network; holding the lock across it would let a slow database stall
        # the main thread behind a heartbeat, which is the opposite of what
        # this is for.
        if mirror and not _mirror_fetch_line(
            run_id=self.run_id, seq=seq, rec=rec,
            model_version_id=self.model_version_id,
        ):
            self._mirror_missed = True
            self._mirror_after = time.monotonic() + MIRROR_BACKOFF_S

    def thread(self, **fields) -> None:
        """One finished thread: what came back, and what the call cost.

        ⚠ ITS OWN RECORD KIND, NOT A STAGE. A stage is a transition and there
          are fifteen of them; these are one per thread and there can be
          twenty-five. Filing them as stages would bury the pipeline's shape
          in a column of `E5 running` lines, which is what the old
          `reading thread N/M` line already did.
        """
        self._write({"kind": "thread", "at": _now(), **fields})
        if self._console:
            self._say(fetch_console.render(
                {"kind": "thread", **fields},
                model_version_id=self.model_version_id))

    def harvest_summary(self) -> dict:
        """The harvest half of the end record, as fields rather than text.

        ⚠ "EMPTY" AND "ERRORED" WERE THE SAME RECORD. A run's end line said
          `fetch complete` or named its errored stages, and how many documents
          it appended lived only in each arm's detail string. So a run that
          found nothing and a run whose harvest failed looked alike to anything
          but a person reading every stage - and on 2026-09-28, 7 of the 29 runs
          that appended nothing were harvest errors rather than exhausted pools.
          A selection rule reading "empty" off the old record would have treated
          a broken harvest as a dry one.

        ABSENT IS UNKNOWN, NEVER 0 (rule 6). `documents_appended` sums only the
        arms that reported `documents_inserted`; if none did it is omitted, not
        written as 0. `harvest_arms` lists every arm that finished, so a reader
        can tell "no arm ran" from "arms ran and appended nothing".
        """
        if not self._arms:
            return {}
        counted = [f["documents_inserted"] for _, f in self._arms.values()
                   if isinstance(f.get("documents_inserted"), int)]
        http = [f["http_errors"] for _, f in self._arms.values()
                if isinstance(f.get("http_errors"), int)]
        def arms_that(status: str) -> list[str]:
            return sorted(a for a, (st, _) in self._arms.items() if st == status)

        out = {
            "harvest_arms": sorted(self._arms),
            "harvest_arms_errored": arms_that("error"),
            "harvest_arms_skipped": arms_that("skipped"),
            # The platform refused us (#602); never folded into `skipped`.
            "harvest_arms_throttled": arms_that("throttled"),
        }
        if counted:
            out["documents_appended"] = sum(counted)
        if http:
            out["harvest_http_errors"] = sum(http)
        return out

    def record_summary(self, **fields) -> None:
        """Totals for the closing box. Merged, so a later stage can add to an
        earlier one's without either having to know about the other."""
        self._summary.update({k: v for k, v in fields.items() if v is not None})

    def _say(self, lines: list[str]) -> None:
        """Print, and never let printing end a run.

        A Windows console in cp1252 raises `UnicodeEncodeError` on a character
        it cannot map, and that exception would unwind out of `stage()` - the
        run dying because it tried to describe itself. `errors="replace"` on
        the way out means an unmappable character costs a glyph.
        """
        # THROUGH THE MODULE `_say`, so every rendered line also reaches the
        # `logs/fetch-<run>.log` transcript. That writer never raises either,
        # and `_use_utf8_console` has already set `errors="replace"`.
        for line in lines or ():
            _say(line)

    def stop_requested(self) -> bool:
        """Has somebody asked this run to stop? Never raises."""
        try:
            return self.stop_path.exists()
        except OSError:
            # An unreadable var/ must not stop a run that was going fine.
            return False

    def checkpoint(self) -> None:
        """Raise `RunStopped` if a stop has been asked for.

        CALLED FROM `stage()`, WHICH IS WHY ONE CHECK COVERS EVERYTHING. Every
        transition in the pipeline goes through `stage()` - including the
        per-query updates inside the harvest arms - so the run notices a stop
        at the next thing it was going to report, rather than only between the
        big stages. A check placed in `main` instead would have sat behind
        whichever arm was running, and the arms are the slow part.
        """
        if self._stop_raised:
            # Already unwinding. Raising again would only break the recording
            # of the stop, which is the one thing that still has to happen.
            return
        if self.stop_requested():
            self._stop_raised = True
            raise RunStopped

    def stage(self, id_: str, name: str, status: str, _console: bool = True,
              **fields) -> None:
        # status: running | ok | skipped | error. Counts and detail ride along
        # so the log line is a finding, not just a heartbeat.
        #
        # `_console` SUPPRESSES THE TERMINAL RENDERING OF THIS LINE AND NOTHING
        # ELSE. It is a parameter rather than a field, so it never reaches the
        # JSONL, `fetch_log` or the page - the record is identical either way,
        # and only the second rendering of it is skipped. Used by E5's
        # per-thread line, which the console prints in a richer form (posts,
        # tokens, cost) immediately afterwards; printing both would say the same
        # thing twice with one of them missing the numbers.
        record = {"kind": "stage", "id": id_, "name": name,
                  "status": status, "at": _now(), **fields}
        self._write(record)
        if self._console and _console:
            self._say([""] + fetch_console.render(
                record, model_version_id=self.model_version_id))
        if status == "error" and id_ not in self._errored:
            self._errored.append(id_)
        if id_.startswith("E2") and status != "running":
            self._arms[id_] = (status, fields)
        # AFTER the write, never before: the stage that just finished is a real
        # finding and belongs in the log whether or not the run continues.
        self.checkpoint()

    def done(self, status: str, detail: str = "") -> str:
        """The run's last line. Returns the status actually written.

        NEVER CHECKPOINTS - this is how a stop is recorded, and a `done` that
        could raise `RunStopped` would leave the run with no end record and the
        UI polling a run that had finished.

        ⚠ `ok` IS EARNED, NOT ASSERTED. A caller passing `ok` is stating its
          own control flow reached the end, which is a different claim from
          "the run did what it was for". `main` calls every stage inside its
          own handler, so control flow reaches the end whatever happened, and
          10 of 16 local runs, 11 of 23 on the other machine and 12 of 50 in
          the shared `fetch_log` ended `ok` with at least one errored stage
          (#327). The worst had eleven. At the summary line - which is what the
          UI shows and what a person checks - those were indistinguishable from
          clean runs.

          Two of them were measured again on 2026-09-21 and are why this
          landed: both fetches reported `fetch complete`, and both had lost E5
          to a provider 504 and 502. E5 raising means E5c, E5b, E6 and E7 never
          ran, and E7 is what recomputes cells - so the runs read as complete
          while nothing they collected reached a page.

        ⚠ IT ONLY EVER DOWNGRADES `ok`. `stopped` stays `stopped` - a
          deliberate halt is not a failure and #327 is not a licence to call it
          one - and an explicit `error` keeps the detail its caller chose,
          which is more specific than anything derivable here.

        ⚠ AND IT SAYS WHICH STAGES, because "error" alone sends a reader back
          to the log to find out what the log already knew. Rule 4: a caused
          absence has to say it was caused.
        """
        if status == "ok" and self._errored:
            status = "error"
            detail = (
                f"{len(self._errored)} stage(s) errored and the run did not "
                f"complete: {', '.join(self._errored)}"
            )
        # THE HEARTBEAT STOPS FIRST. A beat written after the end record would
        # sort after it, and a run whose last line is `alive` reads as one that
        # came back from the dead.
        self._stop_beating.set()
        record = {"kind": "end", "status": status, "detail": detail,
                  "at": _now(), **self.harvest_summary(), **self._summary}
        self._write(record)
        if self._mirror and self._mirror_missed:
            # Every id is sha256(run_id|seq|payload), so re-sending lines that
            # did arrive inserts nothing; only the gaps fill. Best-effort like
            # the mirror itself - the file remains the survivor.
            #
            # ⚠ AND IT CLEARS `usage`'s OWN BACKOFF FIRST. A failed connection
            #   makes `telemetry_connection()` return None for
            #   TELEMETRY_RETRY_AFTER_SECONDS (30 s), so a replay started inside
            #   that window "sends" nothing and the end record is lost again.
            #   Found 2026-10-06 repairing a reaped run: three replays in a row
            #   stopped at the same 44 of 193 lines. Up to three attempts, 10 s
            #   apart, stopping once every line has gone - at most ~20 s added,
            #   and only to a run that already lost lines.
            #
            #   A replay that sends NOTHING stops at once: the database is
            #   unreachable (or the test guard refuses it), and waiting on a
            #   database that is not answering is the per-line timeout storm
            #   the backoff exists to prevent. Partial progress is what earns a
            #   retry.
            total = sum(1 for _ in self.path.open(encoding="utf-8"))
            for attempt in range(3):
                usage.reset_telemetry_backoff()
                sent = _replay_fetch_file(self.path, run_id=self.run_id,
                                          model_version_id=self.model_version_id)
                if sent >= total or sent == 0:
                    break
                if attempt < 2:
                    time.sleep(MIRROR_REPLAY_PAUSE_S)
            if sent < total:
                # SAID, NOT SILENT (review of #503): the reaper will record this
                # run `abandoned` in 45 minutes, and this line is what tells a
                # reader the run finished and the shared log is what fell short.
                log.warning(
                    "fetch_log replay incomplete for %s: %d of %d lines; the local "
                    "file %s holds the whole run - replay it when the database answers",
                    self.run_id, sent, total, self.path,
                )
        if self._console:
            self._say([""] + fetch_console.render(
                record, model_version_id=self.model_version_id))
        return status


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


#: Seconds the mirror waits after a failed write before trying again.
MIRROR_BACKOFF_S = 60.0
#: Pause between end-of-run replay attempts (see `Progress.done`).
MIRROR_REPLAY_PAUSE_S = 10.0


def _replay_fetch_file(path, *, run_id: str, model_version_id: str) -> int:
    """Re-send every line of a run's file to `fetch_log`. NEVER RAISES.

    `seq` is the line's position in the file, which is what `_write` assigned:
    it increments once per line appended. Returns how many lines were sent
    without error (inserted or already present - the ids make that the same).
    """
    sent = 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return 0
    for seq, raw in enumerate(lines):
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if _mirror_fetch_line(run_id=run_id, seq=seq, rec=rec,
                              model_version_id=model_version_id):
            sent += 1
    return sent


def _mirror_fetch_line(
    *, run_id: str, seq: int, rec: dict, model_version_id: str
) -> bool:
    """Copy one log line into `fetch_log`. Returns whether to keep mirroring.

    NEVER RAISES. See `Progress` — the file has already taken the line, and an
    exception here would mean the database going down takes the run's own
    account of it down too.

    The id hashes run and position, so replaying a run's file into the table is
    idempotent and the backfill of the 18 existing logs can be re-run freely.
    `seq` is stored because the log is a SEQUENCE: timestamps here are
    second-resolution and several stages share one, so ordering by time alone
    scrambles the order in which things actually happened.
    """
    try:
        payload = json.dumps(rec, sort_keys=True)
        line_id = "fl_" + hashlib.sha256(
            f"{run_id}|{seq}|{payload}".encode()
        ).hexdigest()[:24]
        # THE GUARDED CONNECTION, not `db.transaction()`. The latter reads
        # DATABASE_URL with no test guard and no short timeout, which is how
        # this mirror wrote fixture lines into the shared table during a suite
        # run — and `on conflict do nothing` kept the row count flat, so the
        # first check for it came back clean.
        conn = usage.telemetry_connection()
        if conn is None:
            return False
        try:
            with conn:
                conn.execute(
                    "insert into fetch_log "
                    "(id, run_id, seq, at, machine, payload, kind, model_version_id) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (id) do nothing",
                    (line_id, run_id, seq, rec.get("at"), usage.machine(),
                     payload, rec.get("kind"), model_version_id),
                )
        finally:
            conn.close()
        return True
    except Exception:
        return False


def _safe_rollback(conn) -> None:
    """Roll back if the connection still can. Never raise.

    THIS IS WHAT ENDED THE 2026-09-09 RUN. E3 raised `the connection is lost`,
    its handler called `conn.rollback()` to clean up, and the rollback raised
    the same error on the same dead socket - out of the handler, past E3b, E4
    and E5, into the outer catch. The log showed `? · fetch · error` and E3
    stuck on "running", so the one stage that failed was the one stage with no
    verdict, and the three that never ran left no trace at all.

    A recovery path that can fail is not a recovery path.
    """
    with contextlib.suppress(Exception):
        conn.rollback()


class _Db:
    """The run's connection, re-opened when the server drops it.

    A fetch holds ONE connection for its whole life, and the harvest phase is
    minutes of HTTP with no SQL in it. Cloud Postgres and the boxes in front of
    it reap idle sockets, so the connection that E1 read the registry on is not
    always the connection E3 needs - and libpq only finds out at the next query.

    Two halves to the fix and both are needed. `collect/db.py` now sets TCP
    keepalives, so an idle socket proves it is alive rather than hoping. This
    is the other half: before each stage the connection is PROVEN with a
    `SELECT 1`, and re-opened if that fails. Cheap - one round trip per stage
    against stages that take seconds to minutes.

    A reconnect is REPORTED as its own stage row rather than done quietly. A run
    that silently reconnected four times looks identical in the log to one that
    never lost the database, and those are different afternoons.
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._conn = connect(dsn)
        self.reconnects = 0

    @property
    def raw(self):
        """The connection as-is, unchecked. For use right after opening."""
        return self._conn

    def close(self) -> None:
        """Close the connection, whichever one a reconnect left in place."""
        with contextlib.suppress(Exception):
            self._conn.close()

    def live(self, prog: Progress | None = None):
        """The connection, proven live this instant.

        The rollback first is deliberate: a stage that failed may have left the
        transaction aborted, in which case every later query raises
        `InFailedSqlTransaction` and the connection looks dead when it is only
        dirty. Every stage here commits its own writes, so there is never
        anything at a stage boundary a rollback could throw away.
        """
        conn = self._conn
        try:
            if conn.closed:
                raise RuntimeError("connection is closed")
            conn.rollback()
            conn.execute("SELECT 1").fetchone()
            return conn
        except Exception as exc:
            with contextlib.suppress(Exception):
                conn.close()
            self._conn = connect(self._dsn)
            self.reconnects += 1
            if prog is not None:
                prog.stage("DB", "Database · reconnect", "ok",
                           reconnects=self.reconnects,
                           detail=f"the connection was gone ({str(exc).splitlines()[0][:80]}) "
                                  f"and was re-opened; reconnect #{self.reconnects} this run")
            return self._conn


def _variants_for(conn, model_version_id: str, canonical_id: str) -> list[str]:
    """Search variants for this model, from the append-only `model_alias` table.

    Falls back to the seed model's computed aliases when the model is one of the
    seeds and carries no alias rows yet. Read-only.
    """
    # `search_eligible` is a Python field on AliasRow, not a DB column. In the
    # table, a variant is searchable when it names a version or snapshot (a bare
    # `family` form like "sonnet" names a line, not a model) and is still
    # current.
    #
    # ⚠ "STILL CURRENT" IS NOT `valid_until IS NULL`, AND READING IT THAT WAY
    #   SILENTLY EMPTIED A MODEL'S SEARCH.
    #
    #   `seat` copies `model_version.retirement_date` into the alias's
    #   `valid_until`, which is right - a surface stops naming a model when the
    #   model retires. But `z-ai/glm-5.3` carries `retirement_date`
    #   **2098-12-31**, a sentinel the poll supplies, and the old predicate read
    #   a window closing in seventy-two years as one already shut. GLM 5.3 was
    #   seated with two alias rows on 2026-09-16 and a fetch against it still
    #   reported:
    #
    #       E1 Registry ok     resolved Z.ai: GLM 5.3 - 0 search-eligible name variant(s)
    #       E2 Harvest skipped no search variants for this model - nothing to search for
    #
    #   Measured the same day: 10 of 344 registry rows carry a retirement_date,
    #   and of the alias rows with a non-null `valid_until`, **4 are in the
    #   future and 0 are in the past**. So the old filter excluded four rows
    #   that should search and not one that should not - it was doing only
    #   harm, and would do more as the poll supplies more dates.
    #
    #   FR-4 append-only is still why `valid_until` exists: a closed window says
    #   a surface stopped meaning this model on a date. That is a claim about
    #   the PAST, so the comparison belongs against now(), not against NULL.
    rows = conn.execute(
        "SELECT variants FROM model_alias "
        "WHERE model_version_id = %s "
        "AND specificity IN ('version', 'snapshot') "
        "AND (valid_until IS NULL OR valid_until > now())",
        (model_version_id,),
    ).fetchall()
    variants: set[str] = set()
    for (vs,) in rows:
        for v in (vs or []):
            variants.add(v)
    if not variants:
        seed = next((m for m in seed_models() if m.canonical_id == canonical_id), None)
        if seed is not None:
            for r in alias_rows(seed):
                if r.search_eligible:
                    variants.update(r.variants)
    return _order_variants(variants)


def _order_variants(variants) -> list[str]:
    """DISTINCT SURFACES FIRST, then extra spellings of each.

    This was `sorted(variants)` and the caps made that expensive. Every platform
    arm searches only the first 1-3 variants - arXiv, X, dev.to and Hacker News
    take two - and alphabetical order put "Claude Fable 5.1" and
    "Claude-Fable-5.1" first: two spellings of ONE surface, spending the whole
    budget without ever trying "Fable 5.1", which is the form the corpus shows
    people actually write.

    So variants are grouped by their normalised key - one key IS one surface -
    and the shortest spelling of each key goes first, because the short form is
    what somebody types. Only once every distinct surface has had a query do the
    alternate spellings follow.

    Ordering matters MORE than breadth here: a wider alias list that never gets
    queried past position two is not wider at all.
    """
    from collect.registry.aliases import normalize

    by_key: dict[str, list[str]] = {}
    for v in variants:
        by_key.setdefault(normalize(v), []).append(v)
    def rendering_rank(spelling: str) -> tuple:
        """SPACED first, then hyphenated, then concatenated.

        Length was the wrong ranking and it chose the worst query: the shortest
        spelling of a key is the CONCATENATION - "fable51", "gpt6" - which is
        precisely what nobody types into a search box. A search API has no fuzzy
        operator, so the query has to be the form a human wrote, and that is the
        spaced one. The concatenation is kept as a later query because it does
        occasionally appear in a slug or a hashtag.
        """
        spaced = " " in spelling
        hyphenated = "-" in spelling
        tier = 0 if spaced else (1 if hyphenated else 2)
        return (tier, len(spelling), spelling)

    for spellings in by_key.values():
        spellings.sort(key=rendering_rank)
    # Keys ordered by their own BEST spelling, so both "Fable 5.1" and "Claude
    # Fable 5.1" get a query inside a two-query cap rather than two spellings of
    # one of them.
    keys = sorted(by_key, key=lambda k: rendering_rank(by_key[k][0]))
    ordered: list[str] = [by_key[k][0] for k in keys]          # one per surface
    for k in keys:                                            # then the rest
        ordered.extend(by_key[k][1:])
    return ordered


def _ensure_github_source(conn) -> None:
    """Make sure the `github` source row exists — WITHOUT touching it if it does.

    `ON CONFLICT DO NOTHING`, so a fetch on a database that already has the row
    (the shared one does) changes nothing; a fresh database gets it once.
    """
    from psycopg.types.json import Json

    contract = load_sources()
    gh = next(s for s in contract.platforms if s["id"] == "github")
    conn.execute(
        "INSERT INTO source (id, platform, endpoint, base_trust, tos_notes, provenance,"
        " terms_ruling, terms_checked_on, terms_evidence)"
        " VALUES ('github','github','https://api.github.com',0.95,%s,'seed',%s,%s,%s)"
        " ON CONFLICT (id) DO NOTHING",
        (gh["tos_notes"], gh["terms_ruling"], gh["terms_evidence"]["checked_on"],
         Json({k: str(v) for k, v in gh["terms_evidence"].items()})),
    )
    conn.commit()


#: The tracked kinds that are MEDIA (#602): searched and filtered by name, not by
#: text-model capability phrases. `decision` is not one - a decision model is
#: priced and discussed like a text model, so it keeps the text arms.
#: `agent` (#609-#611) takes the same name-only path: an agent post rarely carries
#: a text-model capability phrase, as test B measured on a local database.
MEDIA_KINDS = frozenset({"image", "video", "speech", "transcription", "agent"})

#: The fetched agent's own subreddits (contract/tracked_agents.yaml), set in `main`
#: for an agent and empty otherwise. Read by `harvest_reddit`'s name check.
AGENT_SUBREDDITS: set[str] = set()


def _tracked_agent(model_version_id: str, canonical_id: str):
    """The `TrackedAgent` being fetched, or None when this is not an agent."""
    from judge.config import tracked_agents

    ids = {model_version_id, canonical_id}
    return next((a for a in tracked_agents() if a.registry in ids), None)


def _with_search_terms(variants: list[str], terms: tuple[str, ...]) -> list[str]:
    """An agent's extra search terms, placed right after its primary spelling.

    SEARCH ONLY: they widen what is searched, and the resolver never sees them,
    so a hit naming just a bare short name is held, not filed (#610 decision 4).
    Second in line because each arm searches only its first few variants, and the
    concatenated and hyphenated spellings below them find the least.
    """
    extra = [t for t in terms if t and t not in variants]
    return variants[:1] + extra + variants[1:] if variants else variants


def _tracked_hf_repos(conn, model_version_id: str, canonical_id: str) -> tuple[str, ...]:
    """The model's curated Hugging Face repos; empty when none are listed."""
    from judge.config import tracked_models

    ids = {model_version_id, canonical_id}
    return next((t.hf_repos for t in tracked_models() if t.registry in ids), ())


def _tracked_kind(conn, model_version_id: str, canonical_id: str) -> str | None:
    """The tracked kind of the model being fetched, or None when it is not tracked.

    NOT DEFAULTED TO TEXT (#612 review, point 11). A registry-only seat such as
    Seedance 2.0 Fast, fetched by hand, was recorded as `model_kind="text"`; the
    caller now says the kind is unknown and which path it took instead.
    """
    from judge.tracked import all_tracked

    ids = {model_version_id, canonical_id}
    found = next((t.kind for t in all_tracked(conn) if t.registry in ids), None)
    if found is None and _tracked_agent(model_version_id, canonical_id) is not None:
        return "agent"  # contract/tracked_agents.yaml: the agent fetch's own list
    return found


def harvest_github(conn, prog: Progress, variants: list[str], *, fetch_cap: int,
                   kind: str = "text") -> int:
    """E2 harvest — live GitHub search for this model, appended to `document`.

    The terms gate runs first (the same one the nightly path runs), then the
    proven adapter loop: plan, harvest, `write_documents` (ON CONFLICT). Bounded
    by `fetch_cap` so an on-demand click cannot run away against the rate limit.
    Returns the number of documents newly inserted.
    """
    from datetime import UTC, datetime

    contract = load_sources()
    gh = next(s for s in contract.platforms if s["id"] == "github")
    assert_terms_reviewed([gh], rulings=contract.rulings,
                          observations={"github": {"access_path": "api"}},
                          today=datetime.now(UTC).date())

    # A MEDIA MODEL IS SEARCHED BY NAME IN ITS KIND'S REPOS (#602). The text
    # arm - name x capability phrase in five text-agent repos - spent 30 calls
    # on GPT Image 2.5 Sunburst on 2026-11-05 and found nothing.
    from collect.adapters.queries.github import load_media_repos, plan_mention_searches

    media_repos, media_cap = load_media_repos()
    if kind in media_repos:
        plan = plan_mention_searches(variants, media_repos[kind], max_requests=media_cap)
        prog.stage("E2", "Harvest", "running",
                   variants=len(variants), planned_requests=plan.request_count,
                   detail=f"GitHub issue search for a {kind} model: each name on its own "
                          f"in {len(media_repos[kind])} {kind} repo(s) "
                          f"(contract/media_github_repos.yaml), capped at {media_cap}")
    else:
        entries = [e for cap in CAPABILITIES for e in load_queries().for_capability(cap)]
        plan = plan_searches(entries, variants, scope=SCOPE)
        prog.stage("E2", "Harvest", "running",
                   variants=len(variants), planned_requests=plan.request_count,
                   detail=f"GitHub search for {len(variants)} name variants "
                          f"× {len(entries)} capability queries")

    client = build_client(timeout=30.0, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {settings().github_token}",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    harvester = GitHubHarvester(
        client=client, store=RawStore(Path(settings().raw_store_path)),
        max_pages=1, max_fetch_per_query=15,
    )
    _ensure_github_source(conn)
    # ISSUES ALREADY STORED ARE NOT FETCHED AGAIN (agreed on #602, 2026-11-09).
    # A re-write conflicts away, so a second fetch adds nothing and spends the
    # cap that new issues needed.
    harvester.already_stored = lambda ids: {r[0] for r in conn.execute(
        "SELECT external_id FROM document WHERE source = 'github' AND external_id = ANY(%s)",
        (list(ids),)).fetchall()}

    fetched = inserted = kept = candidates = already = 0
    refused_repos: list[str] = []
    for req in plan.requests:
        if fetched >= fetch_cap:
            prog.stage("E2", "Harvest", "running",
                       detail=f"fetch cap of {fetch_cap} issue-fetch call(s) reached, stopping")
            break
        # THE SEARCH CALLS, WHICH `fetch_cap` DOES NOT COUNT. It bounds
        # `rest_calls` - the per-issue fetches - and 48 searches went out
        # unbounded on 2026-09-09 against a 30-a-minute limit. Read from the
        # harvester's own ledger rather than recounted here, for the reason
        # github.py:375 gives: a total summed over what the caller happened to
        # keep under-reported its own failures once already.
        spent_searches = int(harvester.totals().get("search_calls") or 0)
        if spent_searches >= MAX_GITHUB_SEARCHES:
            prog.stage("E2", "Harvest", "running",
                       search_calls=spent_searches,
                       detail=f"search cap of {MAX_GITHUB_SEARCHES} reached after "
                              f"{spent_searches} search(es) — stopping before GitHub "
                              f"throttles and the platform reads as empty")
            break
        # NEVER PAST THE CAP (2026-11-09). The cap was checked only BETWEEN
        # searches and each may fetch up to 15 issues, so a Nano Banana 2 fetch
        # spent 27 against a cap of 20. Each search now takes at most what is left.
        harvester._max_fetch = min(15, fetch_cap - fetched)  # noqa: SLF001
        run = harvester.harvest(req)
        if getattr(run, "search_failed_status", None) == 422 and req.scope:
            # NAMED, NOT COUNTED (#602): a 422 on a `repo:` query is a renamed
            # or removed repo, and the fetch says so the first night it happens.
            refused_repos.extend(s.removeprefix("repo:") for s in req.scope)
        wrote = harvester.write_documents(conn, run)
        conn.commit()
        fetched += run.rest_calls
        already += getattr(run, "already_stored", 0)
        inserted += wrote["inserted"]
        kept += run.sieve_yield.kept
        candidates += run.sieve_yield.candidates

    # THE HARVESTER'S OWN LEDGER, NOT THE LOOP'S RUNNING TOTALS. The loop
    # counted `rest_calls` only - issue fetches - so a run whose 48 SEARCHES all
    # failed reported "0 requests spent" and signed off `ok`. The adapter keeps
    # `search_calls` and `http_errors` in a ledger precisely because summing
    # over what a caller happened to hold under-reported its own failures once
    # already (github.py:375). Read it here rather than recount.
    totals = harvester.totals()
    searches = int(totals.get("search_calls") or 0)
    errors = int(totals.get("http_errors") or 0)
    throttled = int(totals.get("rate_limited_queries") or 0)
    parts = [f"{inserted} new document(s) appended",
             f"{kept} of {candidates} passed the sieve",
             f"{searches} search + {fetched} fetch call(s)"]
    if already:
        parts.append(f"{already} issue(s) already stored, not fetched again")
    if errors:
        parts.append(f"{errors} HTTP error(s)")
    for repo in sorted(set(refused_repos)):
        parts.append(f"`{repo}`: 422, renamed or removed? "
                     f"(contract/media_github_repos.yaml)")
    if throttled:
        parts.append(f"{throttled} query(ies) throttled")
    # NOTHING CAME BACK AND REQUESTS FAILED: that is not a quiet platform, and
    # the two must not render alike. An empty result set with no errors stays
    # `ok` - GitHub genuinely may hold nothing about a model released last week.
    status = _harvest_verdict(errors, candidates, throttled=throttled)
    if status == "throttled":
        parts.append(THROTTLED_NOTE)
    prog.stage("E2", "Harvest", status,
               requests_spent=fetched, search_calls=searches, http_errors=errors,
               issues_already_stored=already,
               rate_limited_queries=throttled,
               sieve_kept=kept, sieve_candidates=candidates,
               documents_inserted=inserted,
               detail="; ".join(parts))
    return inserted


def harvest_github_discussions(conn, prog: Progress, variants: list[str]) -> int:
    """E2G harvest - GitHub Discussions naming this model, appended to `document`.

    The `github` terms gate first (same source, same API), then one GraphQL
    search per distinct spelling, sieved on every spelling, written through the
    issues arm's writer so a discussion is a document exactly as an issue is.
    Returns the number of documents newly inserted.
    """
    from datetime import UTC, datetime

    from collect.adapters.github import write_issue_documents
    from collect.adapters.github_discussions import DiscussionHarvester, discussion_query

    contract = load_sources()
    gh = next(s for s in contract.platforms if s["id"] == "github")
    assert_terms_reviewed([gh], rulings=contract.rulings,
                          observations={"github": {"access_path": "api"}},
                          today=datetime.now(UTC).date())

    # One search per distinct QUERY: two spellings can render to the same
    # one (`github_alias_form` hyphenates a trailing numeral).
    seen: dict[str, str] = {}
    for v in variants:
        seen.setdefault(discussion_query(v), v)
    planned = list(seen.values())[:MAX_DISCUSSION_SEARCHES]
    prog.stage("E2G", "Harvest · GitHub Discussions", "running",
               planned_requests=len(planned),
               detail=f"GraphQL discussion search for {len(planned)} spelling(s)"
                      + (f" of {len(seen)} (cap {MAX_DISCUSSION_SEARCHES})"
                         if len(seen) > len(planned) else ""))

    client = build_client(timeout=30.0, headers={
        "Authorization": f"Bearer {settings().github_token}",
    })
    harvester = DiscussionHarvester(client=client, store=RawStore(Path(settings().raw_store_path)),
                                    max_keep_per_query=DISCUSSIONS_KEPT_PER_SEARCH)
    _ensure_github_source(conn)

    inserted = 0
    for surface in planned:
        run = harvester.harvest(surface, variants)
        if run.stored:
            inserted += write_issue_documents(conn, run.stored)["inserted"]
            conn.commit()

    t = harvester.totals()
    parts = [f"{inserted} new document(s) appended",
             f"{t['stored']} of {t['retrieved']} named the model",
             f"{t['search_calls']} search call(s)"]
    if t["http_errors"]:
        parts.append(f"{t['http_errors']} error(s)")
    if t["rate_limited_queries"]:
        parts.append(f"{t['rate_limited_queries']} search(es) throttled")
    # Every search failing is not a quiet board, and must not read as one.
    status = "error" if t["http_errors"] and not t["retrieved"] else "ok"
    prog.stage("E2G", "Harvest · GitHub Discussions", status,
               search_calls=t["search_calls"], http_errors=t["http_errors"],
               retrieved=t["retrieved"], sieve_kept=t["stored"],
               documents_inserted=inserted, detail="; ".join(parts))
    return inserted


def _write_rapidapi_quota(remaining: int | None, limit: int | None, run_id: str,
                          *, read_on: str) -> None:
    """Persist the latest RapidAPI quota reading. Delegates to `collect.usage`.

    KEPT AS A THIN WRAPPER RATHER THAN DELETED. The adapters now record every
    metered response themselves, so by the time an arm finishes, the file
    already holds a reading at least as fresh as this one. This call adds the
    `run_id`, which the adapter does not know - it is what ties a reading to
    the run that spent it - and it is harmless when the adapter has already
    written a later value with a null run.

    Two writers, one file, and that is fine because both go through
    `record_rapidapi_quota`: the write is atomic and the last one wins, which
    for a monotonically-decreasing quota is the correct rule.
    """
    from collect.usage import record_rapidapi_quota

    # WHICH SUBSCRIPTION THIS READING IS OF, picked the way the arm that made
    # the request picks it. Reddit has one candidate; X falls back
    # X_RAPIDAPI_KEY -> RAPIDAPI_KEY, and `key_for()` is the only thing that
    # knows which one answered. Hashed inside `record_rapidapi_quota` and never
    # stored - see `collect/usage.py:key_fingerprint`.
    if read_on == "x":
        from collect.adapters.x import key_for
        api_key = key_for()[0]
    else:
        from collect.config import settings as _settings
        api_key = _settings().rapidapi_key

    record_rapidapi_quota(
        remaining=remaining, limit=limit, read_on=read_on,
        read_by="harvest", run_id=run_id, api_key=api_key,
    )


def _names_a_variant(text: str, variants: list[str]) -> bool:
    """Does `text` contain one of the model's spellings, as the sieve matches them?

    Separators folded (`names_folded`), as Anooj asked on #602: `mai voice 2.1`
    matches "MAI-Voice-2.1", and nothing matches a voicebank called "Mai".
    """
    from collect.adapters.queries.sieve import names_folded

    return any(names_folded(v, text) for v in variants if v)


def harvest_reddit(conn, prog: Progress, variants: list[str], *, max_searches: int,
                   max_threads: int) -> int:
    """E2 harvest — live Reddit search (RapidAPI) for this model, WITH comments.

    A post with no comments is refused by the assembler ("the blog shape, not a
    Reddit thread"), so posts-only harvesting produces nothing usable. This
    searches the top `max_searches` variants, then fetches the comment tree for
    the top posts up to `max_threads` — writing `[post, *comments]` so a real
    thread assembles. Bounded on BOTH axes because Reddit 429s at ~32 rapid
    calls: roughly max_searches + max_threads requests total. Append-only.
    """
    import httpx

    from collect.adapters.reddit import build_client, harvester_for_source
    from collect.adapters.reddit_write import write_documents as reddit_write
    from collect.ids import content_hash

    store = RawStore(Path(settings().raw_store_path))
    queries = variants[:max_searches]
    # SUBREDDITS THE SEARCH NEVER STORES (#602 fix 3), from contract/sources.yaml
    # `sweep_subreddits.search_excluded`, each with its reason. Lower-cased,
    # because Reddit's subreddit names are case-insensitive.
    excluded_subs = {
        str(e.get("id", "")).casefold()
        for e in (load_sources().sweep_subreddits or {}).get("search_excluded") or []
    }
    prog.stage("E2R", "Harvest · Reddit", "running", queries=len(queries),
               detail=f"RapidAPI search for {len(queries)} variant(s), then comments "
                      f"for up to {max_threads} thread(s)")

    # A STALE POST KEEPS ITS PLACE, NOT ITS COMMENTS REQUEST (2026-11-19, #610).
    # The search ranks by relevance, so it returns months-old threads; their
    # comments are fetched, stored, and then never read, because extraction
    # takes only threads with a post inside `extraction_window_days`. On
    # 2026-11-18 OpenClaw spent 4 of its 5 comment requests that way and its
    # extraction read none of them.
    #
    # A search hit carries the POST's date, not its newest comment's, so the
    # test is on the post, with a cutoff wider than the window. The cutoff and
    # its measurement are in contract/scheduler.yaml.
    #
    # NOT ON A FIRST FETCH, which reads the backlog without the window
    # (`FIRST_FETCH`), and an UNDATED post is not an old one (rule 6). Kept like
    # an unnamed post: a recorded skip of a cost, never a drop of evidence (rule 8).
    stale_after = None
    if not FIRST_FETCH.get("window_off"):
        from judge.scheduler import reddit_comments_max_post_age_days
        stale_after = datetime.now(UTC) - timedelta(days=reddit_comments_max_post_age_days())

    inserted = hits = threads = errors = adult = unnamed = excluded = already = stale = 0
    failures: list[str] = []
    q_remaining = q_limit = None  # latest RapidAPI quota header seen this fetch
    # NOT RUN IS NOT AN ERROR, which is what X already does (#327). A missing
    # RAPIDAPI_KEY or a terms refusal is a decision about this source, not a
    # fault of this run - and under #327 one `error` stage turns the whole run
    # red, so a source we chose not to run would have failed every run that did
    # not run it. Both now write `skipped` with the reason. Measured 2026-09-28:
    # all 5 E2R errors in the shared log since 2026-09-20 were the missing key.
    from collect.adapters.reddit import RedditConfigError

    try:
        client = build_client()
    except RedditConfigError as exc:
        prog.stage("E2R", "Harvest · Reddit", "skipped",
                   detail=str(exc).splitlines()[0][:180])
        return 0
    with client:
        searcher, why = _gated_harvester("reddit", harvester_for_source,
                                         client=client, store=store)
        if searcher is None:
            prog.stage("E2R", "Harvest · Reddit", "skipped", detail=why)
            return 0
        for variant in queries:
            if threads >= max_threads:
                break
            # ONE FAILED LOOKUP USED TO COST THE WHOLE PLATFORM. Reddit's `_get`
            # deliberately does not catch transport errors - it is the only
            # adapter that lets them out, which is the honest choice - so a
            # single `getaddrinfo` failure on the first variant propagated past
            # every remaining variant and ended the arm. Twice, on 2026-09-09.
            # Caught per QUERY: the failure is still counted and named, but the
            # other variants are still asked. The client also retries the
            # connection twice before it ever gets here (collect/http.py).
            try:
                run = searcher.search(variant)
            except httpx.HTTPError as exc:
                errors += 1
                failures.append(f"{variant}: {type(exc).__name__} {str(exc)[:60]}")
                continue
            if run.quota_remaining is not None:
                q_remaining = run.quota_remaining
            if run.quota_limit is not None:
                q_limit = run.quota_limit
            hits += len(run.posts)
            adult += run.adult_skipped
            for post in run.posts:
                if threads >= max_threads:
                    break
                # THE POST MUST NAME THE MODEL (#602). Reddit's search is loose:
                # all 5 threads fetched for "mai voice 2.1" on 2026-11-06 were
                # about a singing voicebank called "Mai", a generic "MAI", the
                # previous MAI-Voice-2 and a crack subreddit - and each still
                # cost a metered comment request. X has always sieved its hits;
                # this is the same test, on the post's own title and body.
                if str(getattr(post, "subreddit", "")).casefold() in excluded_subs:
                    excluded += 1
                    continue
                # AN AGENT'S OWN SUBREDDIT NAMES IT (#611): a post in r/openclaw is
                # about OpenClaw though it may never say so. Only for the agent
                # being fetched, and only its listed subreddits (tracked_agents.yaml).
                in_own_sub = (str(getattr(post, "subreddit", "")).casefold()
                              in AGENT_SUBREDDITS)
                is_unnamed = not in_own_sub and not _names_a_variant(post.sieve_text, variants)
                posted = getattr(post, "created_at", None)
                is_stale = (not is_unnamed and stale_after is not None
                            and posted is not None and posted < stale_after)
                if is_unnamed or is_stale:
                    # THE POST IS KEPT, ITS COMMENTS ARE NOT FETCHED (Anooj's
                    # condition on #602): a recorded skip of a cost, never a
                    # drop of evidence (rule 8). One payload, no request, and
                    # no comment slot used, so the slot goes to a fresher post.
                    if is_unnamed:
                        unnamed += 1
                    else:
                        stale += 1
                    blob = json.dumps(getattr(post, "raw", None) or {},
                                      ensure_ascii=False, sort_keys=True)
                    wrote = reddit_write(
                        conn, [post],
                        refs={post.external_id: (store.put(blob).ref, content_hash(blob))},
                        retrieval_provenance="not_recorded",
                    )
                    conn.commit()
                    inserted += int(wrote.get("documents_inserted", 0) or 0)
                    continue
                # ALREADY READ, NOTHING NEW (2026-11-09). Relevance ranks the same
                # top posts first on every fetch, so a model fetched every third
                # night re-read the same threads. Skipped without spending a
                # request, and the loop moves on to a thread it has not read.
                from collect.ops.sweep_reddit import _comments_already_read
                if _comments_already_read(conn, post):
                    already += 1
                    continue
                try:
                    fetch = searcher.fetch_comments(post)
                except httpx.HTTPError as exc:
                    errors += 1
                    failures.append(f"comments {post.external_id}: {type(exc).__name__}")
                    continue
                # A comment fetch is a metered call, so its quota reading is as
                # fresh as a search's — take the latest either reports.
                if getattr(fetch, "quota_remaining", None) is not None:
                    q_remaining = fetch.quota_remaining
                if getattr(fetch, "quota_limit", None) is not None:
                    q_limit = fetch.quota_limit
                if getattr(fetch, "not_a_thread", False) or not getattr(fetch, "comments", None):
                    continue  # a post with no comments will not assemble
                items = [post, *fetch.comments]
                # THE PAYLOAD, NOT THE PROSE. This stored `sieve_text` for the
                # post and `body` for each comment - already-flattened TEXT -
                # and Reddit is the only platform that did. Both readers parse
                # JSON: `collect/assemble/reddit.py` refuses a non-JSON payload
                # ("REFUSED reddit payload: not JSON") and
                # `collect/assemble/prose.py:reddit_prose` needs `title` /
                # `selftext` / `body` keys. The 2026-09-10 run lost 716 of 718
                # documents to it, and `assemble/reddit.py` had already written
                # down the remedy: "store the raw getPostComments payload".
                #
                # `.raw` is the original `data` dict, kept on both types on
                # purpose (`_comment_of` ends with `raw=inner`), so this is the
                # payload as the platform sent it - not an envelope rebuilt here.
                #
                # `content_hash` moves onto the same bytes, so the hash keeps
                # identifying what is stored rather than something adjacent.
                # `ensure_ascii=False` IS LOAD-BEARING, NOT COSMETIC. It is the
                # house spelling - `github.py:703`, `huggingface.py:710`,
                # `x.py:1044`, and both Reddit sweeps - and this call site was
                # the only one missing it. `json.dumps` escapes every non-ASCII
                # character to `\uXXXX` without it, so THE SAME POST fetched by
                # this arm and by `collect/ops/sweep_reddit.py` produced two
                # different byte strings, two hashes and two stored objects
                # whenever its text was not pure ASCII - which on a corpus of
                # people quoting model output is most of it.
                #
                # That is not just wasted bytes. The store is content-addressed,
                # and `scripts/restore_reddit_payload_refs.py` repairs a broken
                # row by finding the SAME post's payload under some other
                # sweep's hash. Two spellings mean two hashes mean a payload the
                # repair cannot recognise as the one it is looking for - so a
                # divergent spelling silently removes rows from the set that can
                # ever be repaired. 264 rows were recovered that way on
                # 2026-09-14 and this defect was upstream of all of them.
                #
                # Existing refs stay valid: their objects are still in the store
                # under the old hash. What changes is that a re-fetch from here
                # now lands on the same object the other writers produce.
                def _payload(obj) -> str:
                    return json.dumps(
                        getattr(obj, "raw", None) or {},
                        ensure_ascii=False,
                        sort_keys=True,
                    )

                refs = {}
                for obj in items:
                    blob = _payload(obj)
                    refs[obj.external_id] = (store.put(blob).ref, content_hash(blob))
                # This is the model-name SEARCH arm: a query was issued but no
                # harvest_run row was opened, so `not_recorded` is the honest
                # provenance — reddit_write.py:147 names this exact caller. The
                # argument became required when retrieval_provenance merged, and
                # this call site was not updated with it.
                wrote = reddit_write(
                    conn, items, refs=refs, retrieval_provenance="not_recorded"
                )
                conn.commit()
                inserted += int(wrote.get("documents_inserted", 0) or 0)
                threads += 1
    _write_rapidapi_quota(q_remaining, q_limit, prog.run_id, read_on="reddit")
    detail = (f"{threads} thread(s) with comments fetched, "
              f"{inserted} document(s) appended")
    if adult:
        detail += f" — {adult} adult-flagged post(s) skipped"
    if unnamed:
        detail += (f" — {unnamed} post(s) kept without their comments: the post does "
                   f"not name the model in any of its spellings")
    if stale:
        detail += (f" — {stale} post(s) kept without their comments: posted before "
                   f"{stale_after:%Y-%m-%d}, older than the comments cutoff "
                   f"(contract/scheduler.yaml reddit_comments_max_post_age_days)")
    if excluded:
        detail += (f" — {excluded} hit(s) from excluded subreddits not stored "
                   f"(contract/sources.yaml search_excluded)")
    if already:
        detail += (f" — {already} thread(s) already read and not grown since, "
                   f"skipped without a request")
    if errors:
        detail += f" — {errors} request(s) failed: " + "; ".join(failures[:3])
    prog.stage("E2R", "Harvest · Reddit", _harvest_verdict(errors, hits),
               search_hits=hits, search_hits_unnamed=unnamed, search_hits_stale=stale,
               search_hits_excluded=excluded, threads_already_read=already,
               threads_fetched=threads, documents_inserted=inserted,
               http_errors=errors, adult_skipped=adult,
               quota_remaining=q_remaining, quota_limit=q_limit,
               detail=detail)
    return inserted


def _gated_harvester(platform_id: str, factory, **kwargs):
    """Build a harvester through the adapter's OWN gate. Returns (h, why-not).

    EVERY ADAPTER PUBLISHES `harvester_for_source`, and it is the entry point
    anything that fetches must use. This lane learned that the expensive way:
    the Reddit path once had no such entry point, a 1,297-post corpus was
    gathered without the gate ever being asked, and the gate had been refusing
    Reddit correctly the whole time — nothing consulted it.

    So this does NOT call `assert_terms_reviewed` itself. It cannot: each ruling
    names its own live preconditions — `use_basis` for arXiv, and for X also
    `scraper_provider`, `credential_present` and an `access_path` of
    `rapidapi-reseller` — and only the adapter can observe them. A generic
    observation passed from here would be an observation NOBODY MADE wearing the
    costume of one that passed, which is precisely what rule 6 refuses.

    A platform absent from `contract/sources.yaml` is UNASSESSED, not refused,
    and the two must not render alike.
    """
    contract = load_sources()
    source = next((s for s in contract.platforms if s.get("id") == platform_id), None)
    if source is None:
        return None, (
            f"{platform_id} has no entry in contract/sources.yaml, so its terms have "
            "never been reviewed. Not refused — unassessed. Adding one is a contract "
            "change (two eyes), never something a fetch may assume for itself."
        )
    try:
        return factory(source, rulings=contract.rulings, **kwargs), ""
    except Exception as exc:
        return None, str(exc).splitlines()[0][:180]


#: Said on a stage the platform rate-limited. One string, so it reads the same
#: wherever it appears.
THROTTLED_NOTE = ("rate-limited by the platform (HTTP 429): not run this time, "
                  "not a failure - the next fetch asks again")


def _harvest_verdict(errors: int, produced: int, *, throttled: int = 0) -> str:
    """`error` when requests failed and nothing came back. Otherwise `ok`.

    EVERY ADAPTER HERE SWALLOWS `httpx.HTTPError` INTO A COUNTER and returns an
    empty run - which is right, because one failed query should not abandon the
    others. What was wrong was the stage above it: it reported `ok · 0 post(s)
    seen` whether the platform had been asked and answered nothing or asked and
    never connected. The 2026-09-09 log showed `E2X · ok · 0 post(s) seen` for
    two X queries that had failed to resolve DNS, one line below the Reddit arm
    reporting the same failure as an error.

    An empty result set with no errors stays `ok`, and that is not leniency: a
    model released last week genuinely has nothing written about it yet, and
    calling that a failure would make the log cry wolf on the normal case.

    A RATE LIMIT IS `throttled`, NOT `error` (#602, 2026-11-06). When every failed
    request was the platform throttling us (`throttled >= errors`) and nothing
    came back, the platform said "later", not "broken". arXiv answering 429 twice
    turned a MAI-Voice-2.1 run whose every stage ran into `error ... the run did
    not complete`, and an `error` run is not a success, so the scheduler would
    have made the model due again the next night.

    ITS OWN WORD, NOT `skipped` (Anooj, #602): `skipped` means WE chose not to
    run an arm (a `--sources` scope, a lapsed ruling); a throttle is the
    platform's refusal. Kept apart, they are counted apart -
    `harvest_arms_throttled` beside `harvest_arms_skipped` on the end record.
    A failure of any other kind still makes the stage `error`.
    """
    if errors and not produced:
        return "throttled" if throttled and throttled >= errors else "error"
    return "ok"


#: Papers fetched per arXiv query, newest first - five, as before 2026-10-07.
#: Each costs one request at arXiv's one-per-three-seconds rate, so two queries
#: of five is about thirty seconds a model.
ARXIV_PAPERS_PER_QUERY = 5

#: The arXiv failures that mean "later", not "broken" (2026-12-29): it asked us to
#: slow down, or it took the request and did not answer in time. The adapter has
#: already asked once more by then. arXiv mixes the two under load: of the 237
#: arXiv stages finished on the shared database on 20-28 Dec 2026, 3 failed (22
#: and 27 Dec), each on one ReadTimeout beside one 429, and the timeout alone
#: made the stage `error`, so the run was not a success and the model stayed due.
#: A connect failure is NOT here (that may be our own network), nor any other
#: status: those still make the stage `error`.
ARXIV_ASKED_US_TO_WAIT = frozenset({"HTTP 429", "ReadTimeout"})
ARXIV_LATER_NOTE = ("arXiv was too busy to answer (a timeout or HTTP 429): not a "
                    "failure - the next fetch asks again")


def harvest_arxiv(conn, prog: Progress, variants: list[str], *, max_queries: int) -> int:
    """E2 harvest — arXiv search for this model, appended to `document`.

    Papers are the one source here that is CITED rather than reported. An author
    writing about a model is not an engineer reporting their own run, so what
    lands extracts as `relayed-from-elsewhere` and is weighted accordingly. It is
    harvested anyway because a paper naming a measurement is exactly the figure
    the metric pages want, and it arrives with a citation attached.
    """
    from collections import Counter

    from collect.adapters.arxiv import harvester_for_source

    harvester, why = _gated_harvester(
        "arxiv", harvester_for_source,
        client=build_client(timeout=30.0),
        store=RawStore(Path(settings().raw_store_path)),
        max_pages=1,
    )
    if harvester is None:
        prog.stage("E2A", "Harvest · arXiv", "skipped", detail=why)
        return 0

    from collect.adapters.queries.arxiv import arxiv_query

    queries = variants[:max_queries]
    prog.stage("E2A", "Harvest · arXiv", "running", queries=len(queries),
               detail=f"arXiv search for {len(queries)} name variant(s)")
    inserted = papers = errors = found = retried = 0
    #: Queries arXiv never answered because it throttled them (#602) or timed out:
    #: said by count, so a `throttled` arm still states what it missed (rule 4).
    unanswered = 0
    failures: list[str] = []
    for variant in queries:
        # ⚠ TWO DEFECTS, FIXED 2026-10-07, that made every arXiv run store 0.
        #   1. The bare name went in as the search_query, which arXiv reads as
        #      separate words: 10,275 hits for "DeepSeek V4" against 169 for the
        #      phrase. `arxiv_query` searches the phrase in title or abstract.
        #   2. Papers were fetched with `fetch_paper` and its return value was
        #      dropped. Only `harvest()` adds a fetched paper to `run.stored`,
        #      and `write_documents` writes `run.stored` - so 57 runs fetched
        #      papers and wrote none. `harvest()` is the one path that keeps them.
        run = harvester.harvest(arxiv_query(variant), terms=None,
                                max_fetch=ARXIV_PAPERS_PER_QUERY)
        found += len(getattr(run, "papers", []) or [])
        papers += len(getattr(run, "stored", []) or [])
        errors += int(getattr(run, "http_errors", 0) or 0)
        retried += int(getattr(run, "retried", 0) or 0)
        run_failures = list(getattr(run, "failures", []) or [])
        failures += run_failures
        if (any(f in ARXIV_ASKED_US_TO_WAIT for f in run_failures)
                and not getattr(run, "papers", None)):
            unanswered += 1
        wrote = harvester.write_documents(conn, run, retrieval_provenance="not_recorded")
        conn.commit()
        inserted += int(getattr(wrote, "inserted", 0) or 0)
    detail = f"{papers} paper(s) stored, {inserted} document(s) appended"
    if errors:
        # WHICH KIND OF FAILURE (2026-10-30): "HTTP 503 x2" and "HTTP 403 x2"
        # need different repairs, and the count alone said neither.
        kinds = ", ".join(f"{k} x{n}" if n > 1 else k
                          for k, n in Counter(failures).most_common())
        detail += f" — {errors} request(s) failed" + (f" ({kinds})" if kinds else "")
    if retried:
        detail += f"; {retried} retried"
    later = sum(1 for f in failures if f in ARXIV_ASKED_US_TO_WAIT)
    verdict = _harvest_verdict(errors, found, throttled=later)
    if unanswered:
        detail += f" — {unanswered} of {len(queries)} query(ies) not answered by arXiv"
        # ON THE RUN'S RECORD, so the nightly summary can say it in counts.
        prog.record_summary(arxiv_queries_unanswered=unanswered)
    if verdict == "throttled":
        detail += f" — {ARXIV_LATER_NOTE}"
    prog.stage("E2A", "Harvest · arXiv", verdict,
               papers=papers, documents_inserted=inserted, http_errors=errors,
               failures=failures, retried=retried, detail=detail)
    return inserted


def harvest_x(conn, prog: Progress, variants: list[str], *, max_queries: int,
              kind: str = "text") -> int:
    """E2 harvest — X search for this model, appended to `document`.

    ONE REQUEST, ALL SURFACES, SINCE 2026-09-11. This issued one search PER
    VARIANT and took the first `max_queries` of them, so a model with five
    alias variants was searched on two and the other three were never asked.
    The surfaces are now clubbed into a single `"a" OR "b"` query.

    ⚠ IT DOES NOT SHARE REDDIT'S KEY OR QUOTA, and this docstring said it did.
      Measured 2026-09-10: two RapidAPI accounts, two meters, each 403 on the
      other's provider. X's ceiling is 100,000 a month against Reddit's
      1,000,000 - a TENTH, not a share - which is what makes the request
      saving below worth having rather than a tidy-up.

    MEASURED, NOT ASSUMED, on `opus 5`'s five variants
    (`docs/measurements/x-clubbed-surfaces.json`):

        today, 2 separate surfaces   2 requests -> 30 distinct   15.0 /request
        all 5 separate surfaces      5 requests -> 71 distinct   14.2 /request
        clubbed, 1 page              1 request  -> 20 distinct   20.0 /request

    Separate queries overlap and the platform charges for the duplicates - S1
    and S2 shared 10 of their 40 returns. A clubbed query cannot return the
    same post twice, so every one of its 20 is new. **Halving the requests
    per model while covering five surfaces instead of two.**

    WHAT IT COSTS, STATED BECAUSE THE SAVING IS NOT FREE. A page is 20 posts
    whatever the query, so one clubbed request retrieves 20 distinct where two
    separate ones retrieved 30. Depth is the lever if that matters: at the
    SAME 2-request budget, two clubbed pages returned 40 distinct against the
    old shape's 30. Left at one page here because page 1 is also the cleanest
    - 85% of its posts carried a variant literally, against 68% over three
    pages - and the sieve pays for the rest.

    `harvester_for_source` runs the ToS gate and THEN the credential, so a
    missing `RAPIDAPI_KEY` arrives here as a refusal to build rather than as a
    request that fails midway. Both are reported as `skipped` with the reason:
    neither is a fault of this run, and an error badge would say it was.

    IT STORED NOTHING, AND THE SIEVE WAS NOT WHY - THE SIEVE NEVER RAN
    ------------------------------------------------------------------
    Every X stage in the fetch log reads `20 post(s) seen, 0 document(s)
    appended`, and `document` held **zero rows with source='x'** on
    2026-09-14, across every run ever made. That looks like a filter set too
    tight. It was not a filter at all.

    This arm called `harvester.search(query)`, which is the retrieval HALF of
    `harvester.harvest(query, terms)`. `search` fills `run.posts`. `drafts()`
    iterates `run.stored`, and only `store_posts()` fills that - and
    `store_posts` is called only from `harvest`. So `drafts()` returned `[]`
    on a run holding 20 parsed posts, and `write_documents` faithfully
    inserted nothing. **More pages of that is still nothing**, which is why
    pagination had to wait for this line rather than ship beside it.

    WHY THE SIEVE IS RUN HERE RATHER THAN PASSED TO `harvest`
    ---------------------------------------------------------
    `harvest(query, terms)` takes ONE rendered term set. A post is relevant if
    it matches ANY capability query under ANY of this model surfaces, which is
    24 entries x the clubbed surfaces - so the loop is here and `store_posts`
    is called with what survives. This is the same shape
    `scripts/measure_signal_demotion_x.py` measured on 2026-09-14, so what
    ships is what was measured rather than a second implementation of it.

    WHAT TO EXPECT, WITH ITS POPULATION (rule 7). That measurement read **127
    posts captured by the two 2026-09-11 retrieval probes for five seeded
    Fable 5.1 surfaces** - not a sample of X, and no rate from it is an X
    retrieval rate. Of those, 72 named a seeded surface and **6 pass the sieve
    now that signal is a weight, against 0 under the old gate**: 8.3% of the
    72, 4.7% of the 127. So a three-page harvest of ~60 posts should append
    single digits, and appending 2 is not evidence of a broken sieve.

    THE DROPS ARE COUNTED AND NAMED ON THE STAGE LINE, never silent. A post
    dropped here is a document the board will never see, and a run that cannot
    say how many were dropped cannot tell a tight sieve from an empty search
    (rule 4).
    """
    from collect.adapters.x import club_surfaces, harvester_for_source

    harvester, why = _gated_harvester(
        "x", harvester_for_source,
        client=build_client(timeout=30.0),
        store=RawStore(Path(settings().raw_store_path)),
        # THREE PAGES, BECAUSE COUNT IS NOT A KNOB HERE. twitter241 ignores the
        # requested count and paginates by cursor, so a page is 20 posts
        # whatever is asked for and depth is the only lever there is. The
        # clubbed-surface measurement has the trade: at a 2-request budget, two
        # clubbed pages returned 40 distinct where the old shape returned 30 -
        # but page 1 is also the cleanest, 85% of its posts carrying a variant
        # literally against 68% over three pages. That dilution is the sieve
        # problem now that the sieve runs, and it is counted on the stage line.
        max_pages=X_PAGES_PER_MODEL,
    )
    if harvester is None:
        prog.stage("E2X", "Harvest · X", "skipped", detail=why)
        return 0

    # `max_queries` is now a SURFACE cap, not a request count: all of them go
    # into one request. Kept under its old name because the call site passes it
    # positionally by keyword and renaming it is a change to a signature two
    # other branches also call; what it bounds is named in the stage detail.
    clubbed = club_surfaces(variants, limit=max_queries)
    if not clubbed.query:
        prog.stage("E2X", "Harvest · X", "skipped",
                   detail="no usable search surface for this model")
        return 0
    detail = (f"one X search clubbing {len(clubbed.used)} surface(s) into "
              f"`{clubbed.query[:80]}`")
    if clubbed.dropped:
        # NAMED, NEVER SILENT. A dropped surface narrows the query, and a
        # narrower query reported as a wider one is a denominator that lies.
        detail += f" — {len(clubbed.dropped)} surface(s) did not fit: {list(clubbed.dropped)[:3]}"
    detail += f" — up to {X_PAGES_PER_MODEL} page(s) of 20"
    prog.stage("E2X", "Harvest · X", "running", queries=1, detail=detail)
    inserted = posts = errors = recovered = 0
    survived = pages = undated = 0
    failures: list[str] = []  # causes that stood (`XRun.failures`)
    recovered_causes: list[str] = []  # causes a retry got past (`XRun.recovered_failures`)
    q_remaining = q_limit = None  # latest RapidAPI quota header seen this fetch
    from collections import Counter

    from collect.adapters.queries.sieve import sieve as sieve_post
    from collect.adapters.x import NOT_OK_PAGE as X_NOT_OK_PAGE
    from collect.adapters.x import UNRECOGNISED_PAGE as X_UNRECOGNISED_PAGE
    from collect.adapters.x import shape_counts, shape_warnings

    # THE SCHEMA-MOVE DETECTORS (#717 review, point 1). They lived only in the
    # adapter's `counts()`, which this stage never called, so on 2026-12-04 X's
    # documents were written undated and this line said nothing about why.
    shape: Counter = Counter()
    entries = [e for e in load_queries().all_entries if not e.direction_from_extraction]
    for variant in [clubbed.query]:
        run = harvester.search(variant)
        shape.update(shape_counts(run))
        errors += int(getattr(run, "http_errors", 0) or 0)
        failures += list(getattr(run, "failures", None) or [])
        recovered_causes += list(getattr(run, "recovered_failures", None) or [])
        recovered += int(getattr(run, "recovered", 0) or 0)
        # THE X ARM SPENDS THE SHARED QUOTA, SO IT MUST ALSO RECORD IT. The
        # adapter has parsed these headers since it was written and nothing read
        # them, so an X-only fetch left the panel showing Reddit's older number
        # as though nothing had been spent.
        if getattr(run, "quota_remaining", None) is not None:
            q_remaining = run.quota_remaining
        if getattr(run, "quota_limit", None) is not None:
            q_limit = run.quota_limit
        posts += len(getattr(run, "posts", []) or [])
        pages += int(getattr(run, "pages_fetched", 0) or 0)
        # THE SIEVE, AND THEN THE STORE. See the docstring: `search` alone left
        # `run.stored` empty, so `drafts()` had nothing to draft and every run
        # in the log appended zero.
        survivors = []
        for post in run.posts:
            text = post.sieve_text
            if kind in MEDIA_KINDS:
                # A MEDIA MODEL'S POST IS KEPT FOR NAMING THE MODEL (#602). The
                # capability sieve below asks for a text-model topic or signal
                # phrase ("tool call", "didn't follow") beside the name, which a
                # media post almost never has: X kept 1 of 71 posts for Seedance
                # 2.0, 5 of 65 for Kling and 17 of 74 for MAI-Voice-2.1. The
                # same name-only test the media sweep and the Reddit check use.
                if _names_a_variant(text, variants):
                    survivors.append(post)
                continue
            if any(sieve_post(entry.terms.substitute(surface), text).passed
                   for surface in clubbed.used for entry in entries):
                survivors.append(post)
        harvester.store_posts(run, survivors)
        survived += len(survivors)
        wrote = harvester.write_documents(conn, run, retrieval_provenance="not_recorded")
        conn.commit()
        inserted += int(getattr(wrote, "inserted", 0) or 0)
        undated += int(getattr(wrote, "without_created_at", 0) or 0)
    _write_rapidapi_quota(q_remaining, q_limit, prog.run_id, read_on="x")
    # THE DENOMINATOR IS IN THE SENTENCE. "0 appended" out of 60 retrieved and
    # "0 appended" out of 0 retrieved are different failures, and they used to
    # render identically.
    dropped = posts - survived
    detail = (f"{posts} post(s) seen over {pages} page(s); sieve kept {survived}, "
              f"dropped {dropped}; {inserted} document(s) appended"
              + (f" — a {kind} model: kept for naming the model, no capability "
                 f"phrase required" if kind in MEDIA_KINDS else ""))
    if survived and not inserted:
        detail += " — every survivor was already stored (append-only)"
    if undated:
        # Said on the harvest line because this is where it starts: an undated
        # document's claims are skipped at E5 (2026-09-08 to 10-08, every one).
        detail += (f" — {undated} written with NO DATE (the platform date did not "
                   f"parse); their claims cannot reach the board")
    shape_lines = shape_warnings(dict(shape)) if shape else []
    if shape_lines:
        detail += " — " + "; ".join(shape_lines)
    if errors:
        # THE ONE THE LOG GOT WRONG. `_get` catches every `httpx.HTTPError`,
        # DNS failures included, and returns None - so two searches that never
        # reached the gateway rendered as `ok · 0 post(s) seen`, directly under
        # the Reddit arm reporting the identical failure as an error.
        #
        # AND IT NAMES THE CAUSE (2026-11-24). A bare count left 40 failed runs
        # over 21-23 Nov undiagnosable. Causes that STOOD and causes a retry got
        # past are named apart (#652 review), so a recovered 503 is said but
        # never listed as a failure.
        def named(causes: list[str]) -> str:
            text = ", ".join(f"{c} x{n}" if n > 1 else c
                             for c, n in Counter(causes).most_common())
            return f" ({text})" if text else ""

        parts = []
        if errors - recovered:
            parts.append(f"{errors - recovered} request(s) failed before returning "
                         f"anything{named(failures)}")
        if recovered:
            parts.append(f"{recovered} recovered when tried once more"
                         f"{named(recovered_causes)}")
        detail += " — " + "; ".join(parts)
    # A failure a retry recovered from is not a failed harvest: only the
    # attempts that stayed failed decide the verdict.
    # FOR THE PUBLIC SUMMARY'S X LINE (judge/scheduler.py `_x_line`): the posts
    # seen and the KIND of each failure that stood - never the cause itself,
    # which can carry the provider's own message. Not recorded on the skipped
    # paths above, so a run that never searched X is not counted as 0 posts.
    prog.record_summary(
        x_posts=posts,
        x_failures=sorted({x_failure_kind(c, unrecognised=X_UNRECOGNISED_PAGE,
                                          not_ok=X_NOT_OK_PAGE)
                           for c in failures}) or None)
    prog.stage("E2X", "Harvest · X", _harvest_verdict(errors - recovered, posts),
               posts=posts, pages=pages, sieve_kept=survived, sieve_dropped=dropped,
               documents_inserted=inserted, documents_undated=undated or None,
               http_errors=errors,
               quota_remaining=q_remaining, quota_limit=q_limit,
               **({f"x_{k}": n for k, n in shape.items() if n}),
               detail=detail)
    return inserted


#: The platforms that share one harvest shape: gate through
#: `harvester_for_source`, run `harvest(query, terms)` end to end, then
#: `write_documents`. Kept as data because the loop below is identical for each,
#: and three copies of one loop is three places to apply the next change twice.
#:
#: `stage` ids are distinct so the fetch log reads as a list of sources rather
#: than one repeated line, and `cap` is per-platform because their costs differ:
#: a Hugging Face harvest walks repos then discussions then comments, so it is
#: bounded hardest.
UNIFORM_PLATFORMS = (
    ("devto",       "E2D", "Harvest · dev.to",       2),
    ("hackernews",  "E2H", "Harvest · Hacker News",  2),
    ("huggingface", "E2F", "Harvest · Hugging Face", 1),
    ("bluesky",     "E2K", "Harvest · Bluesky",      3),
)

#: Every per-model harvest source, by the id `--sources` selects on. `blogs` is
#: not here: it is feed-based, never runs per model, and is always a named skip.
ALL_SOURCES = ("github", "reddit", "arxiv", "x", "devto", "hackernews", "huggingface",
               "bluesky")


def selected_sources(raw: str | None) -> set[str]:
    """The harvest sources a run should attempt. `None` -> all of them.

    An unknown name is refused rather than ignored: a typo in `--sources gihtub`
    that silently harvested everything, or nothing, is the shape rule 12 warns
    about - a permissive default that succeeds on a wrong input. A source NOT in
    the returned set is skipped-with-a-reason by the caller (the #491 path), so
    it reads as a decision rather than a fault.
    """
    if raw is None:
        return set(ALL_SOURCES)
    names = {s.strip().lower() for s in raw.split(",") if s.strip()}
    unknown = names - set(ALL_SOURCES)
    if unknown:
        raise SystemExit(
            f"--sources: unknown source(s) {sorted(unknown)}. "
            f"Known: {', '.join(ALL_SOURCES)}."
        )
    if not names:
        raise SystemExit("--sources was given but named no known source.")
    return names


def _harvester_factory(platform_id: str):
    """The adapter's own gate-and-build entry point, imported lazily.

    Lazy because importing every adapter costs a fetch that skips them nothing,
    and because an adapter that fails to import must not take the whole run down
    with it - it is one source, and the others are still readable.
    """
    if platform_id == "devto":
        from collect.adapters.devto import harvester_for_source
    elif platform_id == "hackernews":
        from collect.adapters.hackernews import harvester_for_source
    elif platform_id == "huggingface":
        from collect.adapters.huggingface import harvester_for_source
    elif platform_id == "bluesky":
        from collect.adapters.bluesky import harvester_for_source
    else:
        raise ValueError(f"no uniform factory for {platform_id!r}")
    return harvester_for_source


def harvest_uniform(conn, prog: Progress, variants: list[str], *,
                    platform_id: str, stage_id: str, stage_name: str,
                    max_queries: int, hf_repos: tuple[str, ...] = ()) -> int:
    """E2 harvest for one of the uniform platforms, appended to `document`.

    `hf_repos` (Hugging Face only, #602): the model's curated repos from
    `contract/tracked_models.yaml`. When given, one walk over exactly those
    replaces the name searches; empty means not curated, and the search runs.

    The terms gate is the ADAPTER'S, never this script's. Each ruling names its
    own live preconditions and only the adapter observes them; a guessed
    observation passed from here would be an observation nobody made wearing the
    costume of one that passed, which is what the check exists to refuse.

    A platform missing from `contract/sources.yaml` is UNASSESSED rather than
    refused, and says so - those are different states and must not render alike
    (rule 6).
    """
    harvester, why = _gated_harvester(
        platform_id, _harvester_factory(platform_id),
        client=build_client(timeout=30.0),
        store=RawStore(Path(settings().raw_store_path)),
    )
    if harvester is None:
        prog.stage(stage_id, stage_name, "skipped", detail=why)
        return 0

    queries = variants[:max_queries]
    curated = platform_id == "huggingface" and bool(hf_repos)
    if curated:
        queries = queries[:1]
    prog.stage(stage_id, stage_name, "running", queries=len(queries),
               detail=(f"{platform_id}: the model's curated repo(s) "
                       f"{', '.join(hf_repos)} (contract/tracked_models.yaml hf_repos)"
                       if curated else
                       f"{platform_id} search for {len(queries)} name variant(s)"))
    inserted = errors = items = 0
    failures: list[str] = []
    for variant in queries:
        run = (harvester.harvest(variant, repo_ids=list(hf_repos)) if curated
               else harvester.harvest(variant))
        errors += int(getattr(run, "http_errors", 0) or 0)
        failures += [str(f) for f in getattr(run, "failures", []) or []]
        # `items_fetched` where the adapter has it — what the platform actually
        # returned, which is the figure that separates "asked and empty" from
        # "never got through".
        items += int(getattr(run, "items_fetched", 0) or 0)
        wrote = harvester.write_documents(conn, run, retrieval_provenance="not_recorded")
        conn.commit()
        inserted += int(getattr(wrote, "inserted", 0) or 0)
    detail = f"{inserted} document(s) appended from {len(queries)} query(ies)"
    if errors:
        from collections import Counter

        # WHICH KIND (#602): "7 request(s) failed" could not tell a throttle
        # from a timeout. Named like the arXiv line: "HTTP 500 x4, ReadTimeout".
        kinds = ", ".join(f"{k} x{n}" if n > 1 else k
                          for k, n in Counter(failures).most_common())
        detail += f" — {errors} request(s) failed" + (f" ({kinds})" if kinds else "")
    # `items or inserted`: all three adapters expose `items_fetched` today, but
    # a fourth that does not must not be reported as failed for a harvest that
    # demonstrably wrote rows.
    prog.stage(stage_id, stage_name, _harvest_verdict(errors, items or inserted),
               documents_inserted=inserted, items_fetched=items, http_errors=errors,
               detail=detail)
    return inserted


def assemble_stage(conn, prog: Progress) -> None:
    """E3 — flatten this fetch's new documents into thread_context rows.

    Runs the collect assemblers over unassembled documents. Documents whose raw
    payload is not in THIS machine's store (anything harvested elsewhere) are
    skipped by the assemblers; the ones this fetch just harvested are local, so
    they are what actually get flattened. Append-only.
    """
    from collect.assemble.issue import assemble_github_documents
    from collect.assemble.platforms import PLATFORMS, assemble_platform_documents
    from collect.assemble.reddit import assemble_reddit_documents

    store = RawStore(Path(settings().raw_store_path))
    prog.stage("E3", "Assemble", "running", detail="flattening new documents into threads")
    notes = []
    # GitHub and Reddit keep their own drivers; the five newer platforms share
    # one. Without this the newer harvests wrote `document` rows that never
    # became a `thread_context`, so extraction never saw them and every stage
    # still reported success — the harvest cost requests and could not reach
    # the board.
    stages = [("github", assemble_github_documents), ("reddit", assemble_reddit_documents)]
    stages += [
        (src, (lambda conn_, *, store, limit=None, _s=src:
               assemble_platform_documents(conn_, source=_s, store=store, limit=limit)))
        for src in PLATFORMS
    ]
    from collect.assemble.ranking import ranking_config

    ran = failed = 0
    failed_names: list[str] = []
    selection_blocks: list[tuple[str, list]] = []
    for name, fn in stages:
        try:
            report = fn(conn, store=store, limit=200)
            conn.commit()
            ran += 1
            notes.append(f"{name}: {report.summary()}")
            if getattr(report, "selections", None):
                selection_blocks.append((name, report.selections))
        except Exception as exc:
            # `_safe_rollback`, not `conn.rollback()`: one assembler failing
            # because the connection died must not stop the other six from
            # being TRIED, and a bare rollback on a dead socket raises.
            _safe_rollback(conn)
            failed += 1
            failed_names.append(name)
            notes.append(f"{name}: FAILED ({str(exc).splitlines()[0][:80]})")

    # SEVEN FAILURES USED TO RENDER AS `ok`. Each assembler's exception became a
    # note and the stage signed off regardless, so a dead connection - which
    # fails all seven - looked the same in the log as a quiet corpus with
    # nothing to flatten. If none of them got through, the stage did not
    # succeed, and it now says so.
    if failed and not ran:
        prog.stage("E3", "Assemble", "error",
                   assemblers_failed=failed,
                   detail="every assembler failed · " + " · ".join(notes))
        return
    # HOW MUCH OF THE CORPUS E4 HAS NEVER JUDGED. Reported here and not used as
    # a filter: assembly gates on `status`, so an unjudged document is still
    # assembled. The number matters anyway, because every survival figure this
    # project quotes is computed over judged rows, and a large unjudged
    # remainder means those figures describe a fraction of the corpus (rule 7 -
    # a figure travels with its denominator).
    unjudged = conn.execute(
        "SELECT count(*) FROM document WHERE triage_verdict IS NULL"
    ).fetchone()[0]
    if unjudged:
        notes.append(f"{unjudged} document(s) still carry no triage verdict")
    prog.stage("E3", "Assemble", "ok", unjudged_documents=unjudged,
               assemblers_ran=ran, assemblers_failed=failed,
               # THE FAILED ONES BY NAME. "1 of 9 assembler(s) failed" was
               # followed by the first note, so a Reddit failure read as GitHub
               # failing whenever GitHub's summary happened to come first.
               detail=(f"{failed} of {ran + failed} assembler(s) failed "
                       f"({', '.join(failed_names)}) · " if failed else "")
                      + " · ".join(notes))
    _say_selections(selection_blocks, ranking_config())


def _say_selections(blocks, config) -> None:
    """WHICH COMMENTS EACH THREAD KEPT, AND WHY - printed in full, not in `detail`.

    The stage's `detail` is truncated for the page, and this block is the only
    place the child ranking is visible at all: the score of every kept child
    split into its four terms, and how the whole thread split by relevance tier.
    A lexical tier that misfires ("flash" in "flash attention") is caught by
    reading these lines, which is why they are printed rather than summarised.
    """
    if not blocks:
        return
    from collect.assemble.ranking import selection_lines

    rel = " ".join(f"{t} {w:+.2f}" for t, w in config.relevance.items())
    _say("  child ranking (E3): score = specificity"
         f" + {config.engagement_weight:g} x log1p(votes)"
         f" + first-hand {config.first_hand_bonus:g} + relevance [{rel}]"
         f" | keep top {config.max_children}")
    for source, selections in blocks:
        _say(f"  {source}: {len(selections)} ranked thread(s)")
        for thread_id, selection in selections:
            for line in selection_lines(thread_id, selection):
                _say(line)


#: Characters that may sit between the tokens of a surface in running text:
#: `GPT-5.6 Sol`, `gpt 5.6 sol`, `gpt-5.6-sol` and `gpt56sol` are one name.
_SURFACE_GAP = r"[\s\-_./]*"


def _surface_pattern(surface: str) -> str | None:
    """A regex for one surface in raw lowercased text, bounded at both ends.

    ⚠ THE RIGHT BOUNDARY REFUSES A FOLLOWING `.digit` OR `-digit`, because a
      plain word boundary does not: `opus 5` followed by `.5` is Opus 5.5, and
      `claude-fable-5` followed by `-1` is Fable 5.1, and `\b` sits happily
      between the `5` and either. That is the case the normalised key could not
      see at all - it joined "Opus 5 / 5.5" into one string.
    """
    import re

    tokens = re.findall(r"[a-z0-9]+", surface.casefold())
    if not tokens:
        return None
    body = _SURFACE_GAP.join(re.escape(t) for t in tokens)
    # `.0` alone is the SAME version, as the finder's `_SAME_VERSION` rule has it
    # ("Sonnet 5.0 is another disaster" names Sonnet 5): measured 2026-09-28,
    # refusing it dropped 3 of 4 threads from Opus 5 that said "Opus 5.0".
    return rf"(?<![a-z0-9]){body}(?![a-z0-9])(?![.,\-_](?:[1-9]|0\d))"


def _compile_surfaces(surfaces):
    import re

    parts = [p for p in (_surface_pattern(x) for x in surfaces) if p]
    return re.compile("|".join(parts)) if parts else None


def names_the_model(text: str, own, longer) -> bool:
    """Does `text` name the model, with the longer registry names subtracted?

    `own` and `longer` are compiled by `_compile_surfaces`. A match of the
    model's own surface COUNTS unless it lies inside a match of a longer name
    that another registry model owns - `gemini 2.5 flash` inside
    `gemini 2.5 flash lite`. One surviving match is enough: a thread naming both
    Flash and Flash Lite names Flash.

    ⚠ THIS IS NOT THE FINDER'S RULE, ON PURPOSE (#456). #341's rule, which the
      finder implements, refuses a match only when a DIGIT follows it, and treats
      a word suffix as naming the base model - `GPT-5.2-Codex` names `GPT-5.2`,
      and `test_the_finder_does_not_match_inside_a_longer_name` pins that. That
      is right for attribution. This is an ORDERING key for the run's cap, where
      the question is narrower: which threads are about THIS model. So the
      subtraction lives here and the finder is untouched.
    """
    if own is None or not text:
        return False
    hay = text.casefold()
    spans = [m.span() for m in longer.finditer(hay)] if longer is not None else []
    for m in own.finditer(hay):
        a, b = m.span()
        if not any(la <= a and b <= lb for la, lb in spans):
            return True
    return False


def longer_registry_surfaces(conn, model_version_id: str | None, surfaces) -> list[str]:
    """Other models' registry names that CONTAIN one of this model's surfaces.

    Every alias surface and variant, plus each model's display name, for every
    OTHER `model_version` - retired rows included, because a thread naming a
    retired longer model is still not about this one. Filtered to names whose
    normalised form contains one of `surfaces`' and is longer, since only those
    can contain a match.

    ⚠ A DISPLAY NAME COUNTS WITHOUT ITS VENDOR PREFIX TOO. `Z.ai: GLM 5.3 Flash`
      is how the registry spells a model with no alias rows, and no thread
      writes the `Z.ai:` - so, measured 2026-09-28, GLM 5.3 and GPT-5.6 Luna
      subtracted nothing until the part after `: ` was added.
    """
    from collect.registry.aliases import normalize

    keys = {normalize(x) for x in surfaces if x and len(normalize(x)) >= 4}
    if not keys:
        return []
    #: ⚠ A NAME THIS MODEL ANSWERS TO IS NEVER "LONGER", even when another row
    #:   also carries it. Measured 2026-09-28: `claude fable 5` sits in another
    #:   model's alias row, is longer than Fable 5's own `fable 5`, and without
    #:   this line subtracted Fable 5 from its own threads.
    own = {normalize(x) for x in surfaces if x}
    rows = conn.execute(
        "SELECT a.surface, a.variants FROM model_alias a "
        "WHERE a.model_version_id IS DISTINCT FROM %s",
        (model_version_id,),
    ).fetchall()
    names = conn.execute(
        "SELECT display_name FROM model_version WHERE id IS DISTINCT FROM %s "
        "AND display_name IS NOT NULL",
        (model_version_id,),
    ).fetchall()
    candidates: set[str] = set()
    for surface, variants in rows:
        candidates.add(surface)
        candidates.update(variants or [])
    for (name,) in names:
        candidates.add(name)
        if ": " in name:
            candidates.add(name.split(": ", 1)[1])
    out = []
    for c in candidates:
        n = normalize(c or "")
        if n in own:
            continue
        if any(k in n and len(n) > len(k) for k in keys):
            out.append(c)
    return sorted(out)


#: FRESH EVIDENCE ONLY (2026-10-26): a thread is a candidate only if one of its
#: posts is dated inside `contract/scheduler.yaml` `extraction_window_days`.
#: The same clause in both selections below, so an old thread cannot come in
#: through the other one. `%s` is the window in days.
FRESH_THREAD_SQL = (
    "  AND EXISTS (SELECT 1 FROM document dw "
    "              WHERE dw.id = ANY(tc.member_document_ids) "
    "                AND dw.created_at >= now() - make_interval(days => %s)) "
)


def extraction_window_days() -> int:
    """The window, from the contract; a missing or bad value refuses (rule 12)."""
    from judge.scheduler import policy

    return policy().extraction_window_days


#: THE FIRST FETCH READS ITS BACKLOG ONCE (agreed on #602, 2026-11-09). A model
#: with no earlier completed fetch has only old threads to read - an ElevenLabs
#: v3 fetch appended 121 documents and read 7 threads, the rest being older than
#: the window. Its first fetch takes older threads too, under the usual thread
#: cap and budget; every later fetch keeps the window. Set once per run in main.
FIRST_FETCH = {"window_off": False}

#: The span a first fetch searches in place of the window: no thread is older.
FIRST_FETCH_WINDOW_DAYS = 36500


def window_for_this_run() -> int:
    """The freshness window this run applies, in days."""
    return FIRST_FETCH_WINDOW_DAYS if FIRST_FETCH["window_off"] else extraction_window_days()


def _is_first_fetch(conn, model_version_id: str) -> bool | None:
    """True when no earlier fetch of this model ended ok; None when unknowable."""
    try:
        row = conn.execute(
            "SELECT 1 FROM fetch_log r "
            "JOIN fetch_log e ON e.run_id = r.run_id AND e.kind = 'end' "
            "WHERE r.kind = 'run' AND r.model_version_id = %s "
            "  AND (e.payload->>'status') = 'ok' LIMIT 1",
            (model_version_id,),
        ).fetchone()
    except Exception:  # noqa: BLE001 - no fetch_log here: keep the window, say so
        _safe_rollback(conn)
        return None
    return row is None


def threads_naming_the_model(
    conn, store, surfaces, *, longer=(), counts: dict | None = None
) -> tuple[set[str], int]:
    """Unread thread ids whose flattened text literally names one of `surfaces`,
    and how many unread threads were scanned - the denominator for the first.

    WHY A TIMESTAMP COULD NOT ANSWER THIS, MEASURED RATHER THAN ARGUED
    -------------------------------------------------------------------
    Selection first scoped to "documents THIS run fetched" (`fetched_at >= run
    start`), which is right for a model's first fetch and empty for its second.
    Measured on the 2026-09-14 re-fetch of `minimax/minimax-m3`, 40 minutes
    after the first one:

        own harvest 0, backlog 50 of 50

    The model's evidence had been harvested by the PREVIOUS run, so it was
    backlog, and the run would have spent its whole cap on dev.to threads again
    - the exact failure the scope was added to stop, wearing a different hat.
    Documents are append-only with `ON CONFLICT DO NOTHING`, so a re-harvest
    that retrieves the same 16 posts inserts 6 and updates no timestamp on the
    other 10: the rows that ARE this model's evidence are invisible to any
    `fetched_at` test.

    `WriteReport` carries counts and not ids, so "the documents this harvest
    touched" cannot be asked either without changing every adapter's write
    path. That is the durable fix and it is somebody's whole change; this is the
    question those ids would have been a proxy for, asked directly.

    NO MODEL PARTICIPATES, AND IT IS NOT A GATE. A normalised substring test
    over text already on disk, and its result is an ORDERING key - a thread that
    does not name the model sorts after one that does and is still reachable by
    this run and every later one (rule 8).

    WHAT IT COSTS, AND BOTH NUMBERS, BECAUSE ONE OF THEM ALONE MISLEADS. One
    local read per unread candidate, measured 2026-09-14 over 3,965 unread
    threads (3,837 readable here, 128 on another machine):

        cold page cache   23.6s
        warm page cache    1-2s

    Quoting 23.6s alone overstates what a run after the first one pays; quoting
    1-2s alone understates the first. Either way it is a small fraction of a
    50-thread extraction (~28 min expected), paid once per run, and it is why
    the expensive per-candidate work below still runs over a bounded pool
    rather than over everything.

    A surface that is absent from the whole corpus returns an empty set, which
    is a real answer - "nothing stored names this model" - and the caller says
    so rather than silently falling back (rule 4).

    ⚠ IT WAS A NORMALISED SUBSTRING TEST, AND A KEY MATCHED INSIDE ANY LONGER
      NAME (#456). `gemini25flash` inside `gemini25flashlite` put 302 threads
      first against 208 on a boundary check (#441). Now: raw lowercased text, a
      boundary at both ends, and `longer` - other models' names containing this
      one's - subtracted. See `names_the_model`.
    """
    from collect.registry.aliases import normalize
    from judge.store.extractions import PIPELINE_VERSION

    #: 4 characters is the floor the resolver already uses for a surface to be
    #: worth matching. Below it a normalised key reaches inside unrelated words -
    #: the `free` inside "freeze" finding, one layer up.
    kept = [x for x in surfaces if x and len(normalize(x)) >= 4]
    own = _compile_surfaces(kept)
    if own is None:
        return set(), 0
    longer_rx = _compile_surfaces(longer)
    window = window_for_this_run()
    unread = (
        "FROM thread_context tc "
        "WHERE EXISTS (SELECT 1 FROM document d "
        "              WHERE d.id = ANY(tc.member_document_ids) AND d.status = 'kept') "
        "  AND NOT EXISTS (SELECT 1 FROM thread_extraction te "
        "                  WHERE te.thread_context_id = tc.id "
        "                    AND te.pipeline_version = %s "
        "                    AND te.content_fingerprint IS NOT NULL) "
    )
    rows = conn.execute(
        "SELECT tc.id, tc.flattened_text_ref " + unread + FRESH_THREAD_SQL,
        (PIPELINE_VERSION, window),
    ).fetchall()
    if counts is not None:
        # WHAT THE WINDOW LEFT, COUNTED: unread threads outside it, and those
        # with no dated post at all. Said on the stage line, never silent.
        left = conn.execute(
            "SELECT count(*) FILTER (WHERE newest IS NOT NULL), "
            "       count(*) FILTER (WHERE newest IS NULL) "
            "FROM (SELECT (SELECT max(d.created_at) FROM document d "
            "              WHERE d.id = ANY(tc.member_document_ids)) AS newest "
            + unread + ") t "
            "WHERE newest IS NULL OR newest < now() - make_interval(days => %s)",
            (PIPELINE_VERSION, window),
        ).fetchone()
        counts["outside_window"], counts["undated"] = left
        counts["window_days"] = window
    # END THE READS' TRANSACTION BEFORE THE PAYLOAD LOOP (2026-11-26): on a runner
    # every `get_text` is a round trip to the shared raw store on its own connection,
    # thousands of them, and this connection would sit idle in its transaction for all
    # of it (the shared database closes one idle for 15 minutes, #678). Reads only.
    conn.commit()
    naming = set()
    unreadable = 0
    for tc_id, ref in rows:
        try:
            text = store.get_text(ref)
        except Exception:
            # Payload not on this machine (or the shared bucket). COUNTED, since
            # 2026-10-06: the first scheduled Action could read none of 6,087
            # and reported "no unread thread anywhere in the corpus names this
            # model" - an absence it caused, stated as one it found (rule 4).
            unreadable += 1
            continue
        if names_the_model(text, own, longer_rx):
            naming.add(tc_id)
    if counts is not None:
        counts["unreadable"] = unreadable
    return naming, len(rows)


def _known_model_finder(conn):
    """Every model the board knows by name: the registry AND the catalogue.

    For the E4b weight (#602). Built fresh per run - never read from a stored
    `triage_verdict`, which goes stale when a model is seated later. The
    catalogue is included so a thread about a model OpenRouter lists but nobody
    has seated yet is NOT ordered last: its claims are held in
    `unresolved_entry`. Returns (finder, None), or (registry-only finder, why)
    when the catalogue cannot be read - said, never silently narrowed (rule 6).
    """
    from collect.surface_resolver import RegistrySurfaceFinder
    from collect.triage.entity import build_population

    rows = conn.execute("SELECT canonical_id, display_name FROM model_version").fetchall()
    why = None
    try:
        rows += conn.execute(
            "SELECT canonical_id, name FROM model_catalog "
            "WHERE canonical_id NOT LIKE '~%%' AND canonical_id NOT LIKE '%%:%%'"
        ).fetchall()
    except Exception as exc:  # noqa: BLE001 - an unmigrated database is a state
        _safe_rollback(conn)
        why = f"model_catalog unreadable ({type(exc).__name__}); registry names only"
    # "Nano Banana 2 (Gemini 3.1 Flash Image)" is written as either half, never
    # with the brackets: each half is a known name too (2026-11-06). Ordering
    # only - the finder decides which threads are read last, not where a claim files.
    from collect.adapters.queries.sieve import name_forms

    named = [(r[0], form) for r in rows if r[1] for form in name_forms(r[1])]
    # COUNTED, NOT SILENT (#612 review, point 13): models whose every name form
    # was dropped (too short, or one word with no digit: "o3", "Sonar") are
    # unknown to this ordering, and the E4b line says how many.
    without = len({r[0] for r in rows if r[1]} - {cid for cid, _ in named})
    return RegistrySurfaceFinder(build_population(named)), why, without


def build_thread_inputs(conn, seen, *, limit: int, since=None, naming=(),
                        include_backlog: bool = True, report: dict | None = None):
    """ThreadInputs for threads this fetch can actually read — the E5 input.

    This is the composition-root stand-in for the deferred RawTextResolver (#6):
    the store reader lives in collect/, judge/ may not import it, but a script
    outside both lanes may. A thread whose flattened payload is not in the local
    store (harvested elsewhere) raises on read and is skipped — so this naturally
    scopes to the threads this fetch just harvested and assembled.

    `include_backlog=False` keeps only threads that name the model (`naming`) or
    hold a document this run harvested (`since`); the rest of the unread pool
    is left for a later reader, not marked. See `FETCH_BACKLOG`.

    THE E4b WEIGHT (#602, agreed as a weight, not a gate). A thread whose text
    names no model the registry or the catalogue knows - computed fresh, here -
    is ORDERED LAST: read only once every naming thread has had its place
    under `limit`. Nothing is skipped. `report`, when given, receives
    `no_known_model` (set aside), `no_known_model_read` (still read, the cap had
    room), and `known_model_scope` (None, or why the catalogue was not used).
    Promoting this to a gate needs a measurement first: the fresh check run
    over threads that DID produce claims, with zero false skips.
    """
    from judge.extract.runner import ThreadInput
    from judge.extract.verify import OffsetMapping
    from judge.store.extractions import PIPELINE_VERSION, ExtractionLedger

    store = RawStore(Path(settings().raw_store_path))
    # ── THE TRIAGE VERDICT HAS TO BITE HERE OR IT IS DECORATIVE ──────────────
    # This query used to read every thread_context regardless of what E4 decided,
    # so a document could be gated as a bot post, a bare link or too short, have
    # its verdict written to `document.status`, and still be handed to the LLM.
    # The gates ran and changed nothing.
    #
    # A thread survives if ANY member survived. Per-MEMBER exclusion - dropping
    # one filtered comment and keeping the thread - is deliberately not done
    # here: the offset_map is built over the whole flattening, so removing a
    # member means rebuilding it, and a stale map silently resolves quotes to the
    # wrong document. That is the same refinement the pre-LLM screen defers, and
    # it must be done in the assembler or not at all.
    rows = conn.execute(
        "SELECT tc.id, tc.flattened_text_ref, tc.offset_map, tc.member_document_ids "
        "FROM thread_context tc "
        "WHERE EXISTS (SELECT 1 FROM document d "
        "              WHERE d.id = ANY(tc.member_document_ids) AND d.status = 'kept') "
        # OVER-FETCH, BECAUSE THE FILTERS RUN AFTER THIS. The oversized-thread
        # ceiling and the payload-readability checks are applied in Python
        # below, so a bare `LIMIT limit` spends its slots on candidates that are
        # then discarded. Measured on the 2026-09-10 run: 25 selected, 19 over
        # the 30,000-char ceiling, 6 reached the model - a cap of 25 delivering
        # 6. Fetching a wider pool and taking the first `limit` USABLE threads
        # makes the cap mean what it says.
        #
        # `ORDER BY assembled_at DESC` is kept and is the other half of that
        # run's story: dev.to assembled 37 minutes before Hacker News, so all
        # 38 of its threads fell outside a 25-row window and none was ever
        # considered. A wider pool reaches them.
        #
        # ── THE EXCLUSION IS IN THE QUERY, AND THAT IS THE WHOLE FIX ─────────
        # `seen` was applied in Python AFTER this LIMIT, so the pool was the
        # newest N by `assembled_at` regardless of what had been read. Measured
        # on the shared database 2026-09-14: 3,904 thread_contexts have a kept
        # member and 50 were read at e5.4, so 3,854 are unread - and a 200-row
        # pool could only ever offer the newest 200 of those. At a cap of 75
        # that drains in three runs and then yields nothing, permanently, while
        # ~3,650 older contexts stay unreachable. No cap fixes it: a pool
        # filtered after its own LIMIT cannot reach past its first page.
        #
        # `NOT EXISTS` against the ledger rather than shipping 3,854 ids as a
        # parameter, and it cannot go stale between two statements.
        #
        # `content_fingerprint IS NOT NULL` is load-bearing and is the ledger's
        # own ruling, not a tidy-up. `already_extracted` returns
        # {id: fingerprint} and `should_skip` treats a NULL as "we do not know,
        # RE-READ" - so excluding those here would be this query overriding the
        # ledger. They stay in the pool and `should_skip` decides them below,
        # against the text, which is the only place the text is in hand.
        "  AND NOT EXISTS (SELECT 1 FROM thread_extraction te "
        "                  WHERE te.thread_context_id = tc.id "
        "                    AND te.pipeline_version = %s "
        "                    AND te.content_fingerprint IS NOT NULL) "
        #
        # ── WHAT ORDERS IT. THE FIRST KEY IS A SCOPE, AND IT IS THE POINT ───
        #
        # THIS WAS MEASURED WRONG ONCE, IN THIS FUNCTION, TODAY. The ordering
        # was changed to "newest kept member document" on the argument that
        # `assembled_at` is a fact about the pipeline's schedule rather than
        # about the evidence. That argument is true and the change was still a
        # regression, because `assembled_at DESC` was doing a SECOND job nobody
        # had written down: the threads this fetch just assembled are the
        # newest-assembled rows, so it front-loaded the run's OWN harvest.
        #
        # Measured on the live pool, 2026-09-14, over the 3,965 unread threads,
        # asking how many of the first 75 hold a document that run harvested:
        #
        #     ORDER BY assembled_at DESC          75 of 75   (100%)
        #     ORDER BY newest member created_at    2 of 75   (3%)
        #
        # dev.to articles carry recent publication dates, so 63 of those 75
        # were dev.to threads from earlier in the week and NONE of the 13 X
        # documents the run had just harvested was reached. A per-model fetch
        # would have spent an hour of LLM calls on other models.
        #
        # So the scope is now EXPLICIT rather than a side effect of a sort key.
        # `own_harvest` is the first ordering key: threads holding a document
        # this run fetched come first, and the rest of the unread pool fills
        # whatever the cap leaves. That keeps both properties - the run reads
        # its own evidence, and the cap is not wasted when the harvest is thin -
        # and neither depends on a timestamp meaning something it does not say.
        #
        # `fetched_at >= since` is the marker because there is no better one:
        # every harvest arm passes `harvest_run_id=None`, so no id links a
        # document to the run that fetched it. Worth fixing at the source; not
        # fixed here, because it is a change to every arm's write call.
        #
        # WITHIN each tier, the newest kept member document - a property of what
        # people said rather than of when we flattened it. NOT
        # `document.specificity_score`, though it is computed on every row and
        # nothing reads it: `contract/column_states.yaml` declares it
        # `write_only` with its intended reader named (E3 child ranking,
        # blocked), and `contract/harvest.yaml` forbids this exact use in terms
        # - the composite is "COMPARABLE WITHIN A SOURCE ONLY", measured at
        # github 0.527 against blogs 0.286, so "a cross-channel sort by
        # specificity_score is a sort by `is this GitHub` with extra steps". It
        # would trade an accidental platform bias for a stable one and demote
        # blogs, the only positive-evidence channel. An unread column is not a
        # free one; this is the reader it must not have.
        #
        # `NULLS LAST` is stated rather than relied on - `document.created_at`
        # is non-null on all 9,532 rows today, and if that changes an undated
        # thread goes last instead of silently sorting as old (rule 6).
        #
        # Nothing is EXCLUDED by any of this: with the exclusion in the query,
        # whatever this run does not reach a later run does, which is what keeps
        # it a weight and not a gate (rule 8).
        # EXISTS, NOT `count(*) > 0`, and the difference is not style. The
        # gated-out query is distinguished from this one by counting, so a
        # `count(*)` in this ORDER BY makes the two indistinguishable to
        # anything matching on the SQL - which is exactly what
        # tests/test_fetch_model.py's `_Conn` does, and it caught this.
        # THE FIRST KEY IS "DOES THIS THREAD NAME THE MODEL WE WERE ASKED
        # ABOUT". See `threads_naming_the_model` for why a timestamp cannot
        # answer that on a re-fetch. The second key keeps this run's own fresh
        # harvest ahead of the rest when both are unnamed - a thread harvested
        # now for this model that happens not to spell a seated surface is
        # still likelier to be its evidence than a week-old dev.to article.
        #
        # ── FRESH EVIDENCE ONLY (2026-10-26). The window that scopes
        # `threads_naming_the_model`, here too, so neither the run's own
        # harvest nor the backlog brings back a thread older than it.
        + FRESH_THREAD_SQL +
        "ORDER BY (tc.id = ANY(%s)) DESC, "
        "         EXISTS (SELECT 1 FROM document d "
        "                 WHERE d.id = ANY(tc.member_document_ids) "
        "                   AND d.fetched_at >= %s) DESC, "
        "         (SELECT max(d.created_at) FROM document d "
        "          WHERE d.id = ANY(tc.member_document_ids) AND d.status = 'kept') "
        "         DESC NULLS LAST, tc.assembled_at DESC, tc.id "
        "LIMIT %s",
        # 8x the cap, floored at 200 so a small cap still sees a real pool.
        # Bounded rather than unbounded: this reads a payload per candidate, and
        # an unbounded pool would read the whole corpus off disk to fill 25
        # slots. It is an over-fetch of UNREAD rows now, which is what makes it
        # drain rather than re-offer the same page.
        # `since` absent means nothing to scope on - every row scores 0 on the
        # first key and the ordering degrades to the within-tier one, rather
        # than the query refusing or silently scoping to "since the epoch".
        (PIPELINE_VERSION, window_for_this_run(), list(naming) or [""],
         since or datetime.max.replace(tzinfo=UTC),
         max(limit * 8, 200)),
    ).fetchall()
    # What the verdict cost, counted rather than inferred: a thread with no
    # surviving member is one E4 removed, and a run that cannot say how many did
    # not survive cannot tell a strict gate from an empty harvest.
    gated_out = conn.execute(
        "SELECT count(*) FROM thread_context tc "
        "WHERE NOT EXISTS (SELECT 1 FROM document d "
        "                  WHERE d.id = ANY(tc.member_document_ids) AND d.status = 'kept')"
    ).fetchone()[0]

    #: How many of the selected threads hold a document THIS run harvested.
    #: Counted rather than inferred: "75 threads read" is the same sentence
    #: whether they were this model's evidence or the backlog's, and only one
    #: of those is what a per-model fetch was asked for.
    own_ids = {
        r[0] for r in conn.execute(
            "SELECT tc.id FROM thread_context tc "
            "WHERE EXISTS (SELECT 1 FROM document d "
            "              WHERE d.id = ANY(tc.member_document_ids) "
            "                AND d.fetched_at >= %s)",
            (since or datetime.max.replace(tzinfo=UTC),),
        ).fetchall()
    } if since is not None else set()
    inputs = []
    doc_ids: set[str] = set()
    #: Threads skipped for size. Returned rather than counted, so the caller can
    #: name them - "held back" is only honest if somebody can see WHICH
    #: threads are waiting, and nothing scheduled reads them (#304).
    oversized: list[str] = []
    naming_set = set(naming)
    known_model, known_scope, models_without_a_name = _known_model_finder(conn)
    #: Threads naming no known model, held until every naming thread is placed.
    last: list[tuple] = []
    #: Threads whose flattened payload this machine could not read (#303).
    #:
    #: ⚠ COUNTED, BECAUSE SKIPPING THEM SILENTLY NARROWS THE RUN'S OWN INPUT.
    #:   `continue` here is right - a payload harvested on another machine is
    #:   genuinely not this fetch's thread - but it left NO TRACE in a run
    #:   log, so a fetch that skipped a third of its candidates reported the
    #:   same way as one that skipped none. That is rule 4 at the selection
    #:   step: an absence this run caused, invisible in what the run says.
    #:
    #:   Measured 2026-09-15: 151 of 4,144 `thread_context` rows (3.6%) had
    #:   unreadable flattened text on one laptop - hackernews 58, devto 56,
    #:   reddit 25, huggingface 10, blog 1. And 4 of the 20 threads behind the
    #:   `cost.*` claims are in that set, so a re-extraction for #300 would
    #:   have skipped them without saying so.
    #:
    #:   NOT an error and not a repair: the store cannot tell a lost blob from
    #:   one written elsewhere and never synced, and neither can this. The
    #:   count says what happened here, which is all either of them knows.
    unreadable: list[str] = []
    for tc_id, flat_ref, omap, members in rows:
        if not include_backlog and tc_id not in naming_set and tc_id not in own_ids:
            # Backlog. Skipped BEFORE the payload read, so a fetch that does
            # not want it does not pay the disk for it either.
            continue
        try:
            flattened = store.get_text(flat_ref)
        except Exception:
            unreadable.append(tc_id)
            continue  # payload not on this machine — not this fetch's thread
        # THE LEDGER DECIDES, AGAINST THE TEXT. The query excluded the threads
        # read at this version WITH a fingerprint recorded; what reaches here
        # carrying a ledger row has a NULL one, which `should_skip` reads as
        # "we do not know" and re-reads. The old `tc_id in seen` above could
        # not tell that state from a match and skipped it, so a thread whose
        # fingerprint was never recorded was never read again.
        if ExtractionLedger.should_skip(seen, tc_id, flattened):
            continue
        offset_map = tuple(OffsetMapping(**span) for span in (omap or ()))
        # THE DOCUMENT'S PROSE, NOT ITS PAYLOAD, AND THE OFFSET MAP DECIDES THAT.
        #
        # `verify()` step 3 renders `raw_text_of[document_id][raw_start:raw_end]`
        # and that string is what `claim.quote` stores and the board publishes.
        # The offsets come from `thread_context.offset_map`, whose raw side is
        # built by `collect/assemble/flatten.py` against the text the assembler
        # was given - and `collect/assemble/platforms.py` gives it
        # `prose.for_source(source)(payload)`. So the artifact indexed by
        # `raw_start`/`raw_end` is the PROSE, and nothing else.
        #
        # THIS READ `store.get_text(tref)` FROM 2026-08-27 UNTIL 2026-09-14 AND
        # WAS CORRECT WHEN WRITTEN. `document.text_ref` pointed at prose then.
        # The ruling of 2026-08-28 17:55 made it point at the PAYLOAD - "the
        # bytes the platform gave us" - and every writer was corrected while
        # this reader, two stages away, kept the old meaning. The result is a
        # slice of a JSON envelope rendered as somebody's sentence, on a claim
        # whose `quote_verified` is true, because verification checked the
        # MODEL's quote against the flattened prose and step 3 then substituted
        # a different string from a different artifact.
        #
        # It was invisible for the ordinary reason: the payload is LONGER than
        # the prose, so `raw_end > len(raw)` never trips and the slice lands
        # silently in the wrong place. Ten of ten claims on the 2026-09-14 run.
        #
        # A payload that will not yield prose is SKIPPED AND NAMED, not passed
        # through. Falling back to the payload is the defect this comment exists
        # to describe.
        raw_text_of = {}
        unreadable: list[str] = []
        drows = conn.execute(
            "SELECT id, text_ref, source FROM document WHERE id = ANY(%s)",
            (list(members),),
        ).fetchall()
        for did, tref, dsource in drows:
            if not tref:
                continue
            try:
                payload = store.get_text(tref)
            except Exception:  # noqa: BLE001 - payload not on this machine
                continue
            extract_prose = prose.for_source(dsource)
            if extract_prose is None:
                unreadable.append(f"{did}: no prose extractor for source {dsource!r}")
                continue
            try:
                raw_text_of[did] = extract_prose(payload)
            except Exception as exc:  # noqa: BLE001 - NotAPayload and friends
                unreadable.append(f"{did}: {type(exc).__name__}: {str(exc)[:80]}")
        # ── THE ARTIFACT GUARD, AND IT RUNS BEFORE ANY MODEL CALL ────────────
        #
        # Pointing `raw_text_of` at the prose fixes the artifact. It does not
        # PROVE the artifact, and this defect was invisible for exactly that
        # reason: `verify()` step 3 slices `raw[raw_start:raw_end]` and its only
        # check is `raw_end > len(raw)`. The payload is LONGER than the prose it
        # wraps, so every offset fitted and the slice landed silently in the
        # wrong place. Had the wrong artifact been the smaller one this would
        # have failed loudly on the first claim.
        #
        # So the check is on the artifact rather than on the quote: the offset
        # map already records how long each member's text was when the assembler
        # flattened it, and comparing that to what we just loaded costs one
        # subtraction per member. On the row that started this:
        #
        #     offset_map says hackernews:49682189 is   749 chars
        #     prose(payload)                           749   PASS
        #     payload (what this used to load)       1,988   FAIL
        #
        # A MEMBER THAT FAILS IS DROPPED, NOT THE WHOLE THREAD. The other
        # members' offsets are still good, and a quote attributed to a dropped
        # member comes back from `verify()` as RAW_TEXT_MISSING - a named
        # rejection rather than a wrong quote. If that empties `raw_text_of` the
        # existing guard below skips the thread.
        #
        # WHY A TOLERANCE AND NOT EQUALITY, measured over 4,525 documents:
        #
        #     drift +0   3,202 documents
        #     drift +2   1,285 documents   all github - `github_issue_prose`
        #                                  joins title and body with a separator
        #                                  the assembled text did not carry
        #     drift +1       4 documents
        #     large -ve      6 documents   hackernews; the map does not describe
        #                                  this text at all, and these SHOULD be
        #                                  refused
        #
        # So equality would refuse 1,289 good documents. 8 is four times the
        # largest benign drift and two orders of magnitude below the smallest
        # real failure (+1,239 on the row above). The github +2 is a real if
        # small inconsistency - prose() today is not byte-identical to what the
        # assembler flattened - and it is named here rather than fixed here.
        for did, text in list(raw_text_of.items()):
            spans = [s.raw_end for s in offset_map if s.document_id == did]
            if not spans:
                continue                      # no segment claims this member
            expected = max(spans)
            drift = len(text) - expected
            if abs(drift) > _MAX_PROSE_DRIFT:
                unreadable.append(
                    f"{did}: offset_map describes {expected} chars, the prose is "
                    f"{len(text)} ({drift:+d}); dropped rather than sliced"
                )
                del raw_text_of[did]
        if unreadable:
            log.warning(
                "thread %s: %d member(s) yielded no usable prose, so their quotes "
                "could not be rendered: %s",
                tc_id, len(unreadable), "; ".join(unreadable[:3]),
            )
        if not raw_text_of:
            continue  # step 3 renders the raw span; without it, unrenderable
        # THE OVERSIZED CEILING, APPLIED HERE rather than in the caller. It used
        # to run after selection, so an oversized thread consumed one of the
        # cap's slots and was then dropped - 19 of 25 on the 2026-09-10 run.
        # Skipping them during selection means `limit` counts threads the model
        # will actually read.
        if len(flattened) > MAX_FETCH_THREAD_CHARS:
            oversized.append(tc_id)
            continue
        thread = ThreadInput(
            thread_context_id=tc_id, flattened_text=flattened,
            offset_map=offset_map, raw_text_of=raw_text_of,
        )
        # A THREAD ABOUT THE FETCHED MODEL IS NEVER ORDERED LAST (#612 review,
        # point 3). It is in `naming_set` because its text names this model by a
        # search variant; the known-name test can still miss it when every form
        # of the model's name is dropped as too short or too ordinary.
        if tc_id not in naming_set and not known_model(flattened):
            last.append((thread, members))
            continue
        inputs.append(thread)
        doc_ids.update(members)
        if len(inputs) >= limit:
            break
    # ORDERED LAST, NOT DROPPED: the remaining room under `limit` goes to them.
    read_last = 0
    for thread, members in last:
        if len(inputs) >= limit:
            break
        inputs.append(thread)
        doc_ids.update(members)
        read_last += 1
    if report is not None:
        report.update(no_known_model=len(last), no_known_model_read=read_last,
                      known_model_scope=known_scope,
                      models_without_a_name=models_without_a_name)
    named = sum(1 for t in inputs if t.thread_context_id in naming_set)
    from_own_harvest = sum(
        1 for t in inputs
        if t.thread_context_id in own_ids and t.thread_context_id not in naming_set
    )
    return inputs, doc_ids, gated_out, oversized, unreadable, (named, from_own_harvest)


def _thread_latest_dates(conn, thread_ids: list[str]) -> dict:
    """thread_context_id -> the newest document date in it. For the release gate."""
    if not thread_ids:
        return {}
    rows = conn.execute(
        "SELECT tc.id, max(d.created_at) "
        "FROM thread_context tc JOIN document d ON d.id = ANY(tc.member_document_ids) "
        "WHERE tc.id = ANY(%s) GROUP BY tc.id",
        (thread_ids,),
    ).fetchall()
    return {tc_id: latest for tc_id, latest in rows}


def dedupe_stage(conn, prog: Progress) -> None:
    """E3d — cluster near-duplicates, so a syndicated copy stops being a voice.

    WIRED 2026-09-11. `collect/assemble/dedupe.py` and `signature.py` were both
    complete and neither had a caller: `collect/ops/chain.py` declared
    `Stage("assemble-dedupe", run=None)` and the four columns were populated on
    0 of 7,479 documents. `judge/vet/reject.py:check` already TOOK
    `dedup_cluster_id` and `is_canonical_in_cluster` and defaulted to
    "canonical", so every syndicated copy counted as an independent voice - the
    condition the publication gate exists to test, inverted.

    AFTER ASSEMBLE, NOT BEFORE. Clustering signs PROSE, and prose comes from the
    same extractors the assembler uses; running it first would sign whatever the
    adapter stored, which on 2026-09-10 was a JSON envelope every document of a
    platform shares.

    NEVER FATAL. A clustering failure must not lose an assembled corpus: the
    documents are stored, the threads are built, and a missing grouping costs
    precision on voice counts rather than the run.
    """
    from collect.assemble.dedupe_write import run as run_dedupe

    store = RawStore(Path(settings().raw_store_path))
    prog.stage("E3d", "Dedupe · count people, not posts", "running",
               detail="clustering near-duplicates so a syndicated copy is reach, not weight")
    try:
        reports = run_dedupe(conn, store=store, sources=DEDUPE_SOURCES, limit=500)
        conn.commit()
    except Exception as exc:
        _safe_rollback(conn)
        prog.stage("E3d", "Dedupe · count people, not posts", "error",
                   detail=str(exc).splitlines()[0][:200])
        return

    clusters = sum(r.clusters_written for r in reports)
    amps = sum(r.amplifications for r in reports)
    signed = sum(r.signed for r in reports)
    unreadable = sum(r.unreadable for r in reports)
    refused = sum(r.refused for r in reports)
    # A ZERO HERE IS A FINDING, NOT A FAILURE. Most comments are below the
    # measured 200-token floor, so no signature is computed for them at all -
    # `signature.py` found neither method separates duplicates from strangers
    # below it. Saying "0 clusters" beside "how many could even be compared" is
    # the difference between "nothing was duplicated" and "nothing was checked".
    prog.stage("E3d", "Dedupe · count people, not posts", "ok",
               clusters=clusters, amplifications=amps, signed=signed,
               unreadable=unreadable, refused=refused,
               detail=(f"{clusters} cluster(s), {amps} amplification(s) from "
                       f"{signed} signable document(s); {unreadable} payload(s) not on "
                       f"this machine, {refused} unsignable"))


def score_stage(conn, prog: Progress) -> None:
    """E3b — the six document signals, without which weighting refuses.

    `collect/adapters/documents.py` writes NULL into `has_numbers`,
    `has_error_strings`, `has_code`, `has_conditions`, `names_version` and
    `specificity_score` on purpose: `score_document` needs the version-alias
    population, and building it in five adapters is five chances to diverge.
    The columns are filled here instead, once, from one registry read.

    NOT OPTIONAL, AND THE FIRST REAL RUN PROVED IT. Without this stage
    `document.has_conditions` stays NULL, `_document_facts` reads NULL, and
    `weight.compute()` refuses - "a weighting input may not have a silent
    default". That refusal is correct: an absent condition is not a stated
    absence, and defaulting it to False would price every unscored document as
    though somebody had checked and found nothing.

    BETWEEN ASSEMBLE AND TRIAGE, forced from both sides. Scoring reads the prose
    a payload yields, so flatten must already have proven the payload readable.
    And triage's `has_artifact` gate reads `has_error_strings` and `has_code`,
    two of the six columns written here - gating before scoring would gate on
    NULLs and drop documents for lacking a signal nobody had computed.
    """
    from collect.triage.store import score_unscored

    store = RawStore(Path(settings().raw_store_path))
    prog.stage("E3b", "Score · document signals", "running",
               detail="filling the six signal columns weighting and triage read")
    run = score_unscored(conn, store, dry_run=False)
    conn.commit()

    # The real ScoreRun fields: eligible, scored, written, unreadable,
    # unreadable_by_source, true_counts.
    parts = [f"{run.scored} of {run.eligible} scored", f"{run.written} written"]
    # COULD-NOT-READ IS NOT SCORED-AS-ABSENT. A payload this host cannot read
    # was never scored, so its six columns stay NULL and weighting will refuse
    # its claims later. Naming it here beats letting it surface three stages on
    # as an unexplained refusal - and it is per-source, because a whole platform
    # being unreadable is a different problem from a few missing payloads.
    if run.unreadable:
        by = ", ".join(f"{k} {v}" for k, v in sorted(run.unreadable_by_source.items()))
        parts.append(f"{run.unreadable} unreadable ({by})" if by
                     else f"{run.unreadable} unreadable")
    # WHICH signals came back true, which is the only way to see a scorer that
    # ran and found nothing versus one that never ran.
    if run.true_counts:
        parts.append("true: " + ", ".join(
            f"{k} {v}" for k, v in sorted(run.true_counts.items())))
    prog.stage("E3b", "Score · document signals", "ok",
               eligible=run.eligible, scored=run.scored, written=run.written,
               unreadable=run.unreadable, true_counts=dict(run.true_counts),
               detail="; ".join(parts))


def triage_stage(conn, prog: Progress) -> None:
    """E4 — the hard gates, over every platform this fetch harvested.

    THIS USED TO BE A NO-OP AND THAT WAS THE EXPENSIVE KIND. Every document went
    to the extractor whatever it was: a bot post, a bare link with no commentary,
    a forty-character "same here", a thread written before the model existed. The
    gates were built and tested and simply never asked, so nothing failed - the
    LLM read junk, and junk that survives extraction reaches the board carrying a
    verified quote, which is exactly the shape nobody catches downstream.

    All eight platforms are gated, not the original three: `_prose_by_source()`
    maps arXiv, dev.to, Hacker News, Hugging Face and X to their own prose
    extractors. That matters more than it looks - the alternative to a real
    extractor is flattening a raw payload, and a payload flattened verbatim lets
    a quote verify against a JSON FIELD VALUE while `quote_verified` says true.

    `dry_run=False`, said explicitly. The default is True because triage writes a
    verdict over thousands of rows on a shared database and the convention is
    that a caller wanting the write asks for it. A per-model fetch is scoped and
    user-initiated, so it asks.

    A GATE THAT COULD NOT RUN IS REPORTED AS UNAVAILABLE, never as a pass.
    `wrong_language` has no detector installed and `known_bot` needs a curated
    list; both come back UNAVAILABLE rather than silently counting as clean, and
    the stage line says which, because "no bots found" and "we cannot look for
    bots" are different facts about the corpus.
    """
    from collect.triage.run import gate_availability, triage_stored

    store = RawStore(Path(settings().raw_store_path))
    prog.stage("E4", "Triage", "running",
               detail="running the hard gates over every unjudged document")
    run = triage_stored(conn, store, dry_run=False)
    conn.commit()

    # The REAL fields off TriageStoreRun, and the denominators with them. A
    # triage that reports "412 dropped" without saying by which gate is a number
    # nobody can act on, and the usual cause of a sudden drop is a broken parser
    # rather than a quiet corpus.
    detail = f"{run.triaged} of {run.eligible} judged; {run.kept} kept, {run.dropped} dropped"
    if run.by_reason:
        detail += " - " + ", ".join(f"{n} {g}" for g, n in sorted(run.by_reason.items()))
    # COULD-NOT-READ IS NOT COULD-NOT-PASS. A payload that did not resolve, or
    # that its extractor refused as not-prose, was never gated at all - counting
    # those as clean would be the silent-absence failure one stage earlier.
    unread = run.unreadable + run.not_prose + run.unmapped_source
    if unread:
        detail += (f" | {unread} never gated ({run.unreadable} unreadable, "
                   f"{run.not_prose} not prose, {run.unmapped_source} unmapped source)")
    # A GATE THAT COULD NOT RUN REPORTS UNAVAILABLE, NEVER A PASS. `wrong_language`
    # has no detector installed and `known_bot` needs a curated list; "no bots
    # found" and "we cannot look for bots" are different facts about the corpus.
    if run.never_ran:
        detail += " | unavailable: " + ", ".join(sorted(run.never_ran))
    # PER SOURCE, in the detail line and not only in an object field the panel
    # cannot render. This is the number that says whether the gates are tuned for
    # a platform or merely running on it: `too_short` was calibrated on Reddit
    # comments, and an arXiv abstract or a Hugging Face model card is a different
    # shape entirely. A single corpus-wide "5888 dropped" hides which source paid.
    if run.by_source:
        per = []
        for src in sorted(run.by_source):
            counts = run.by_source[src] or {}
            kept, triaged = counts.get("kept", 0), counts.get("triaged", 0)
            # kept / TRIAGED, which is the survival rate the triage module itself
            # reports. kept/(kept+dropped) would silently exclude the rows that
            # were never gated at all, and those are the ones worth seeing on a
            # platform whose prose extractor is new.
            per.append(f"{src} {kept}/{triaged}" if triaged else f"{src} none gated")
        detail += " | survived by source: " + ", ".join(per)
    prog.stage("E4", "Triage", "ok", eligible=run.eligible, triaged=run.triaged,
               kept=run.kept, dropped=run.dropped, written=run.written,
               by_reason=dict(run.by_reason), by_source=dict(run.by_source),
               never_ran=dict(run.never_ran), not_prose=run.not_prose,
               unreadable=run.unreadable, availability=gate_availability(run),
               detail=detail)


def _subject_ids(conn, given: str) -> frozenset[str]:
    """Every id shape that means "the model this run is for".

    The CLI is invoked with either form - `model_page` accepts both and
    the UI passes the canonical id - and `board_entry.model_version_id`
    stores both. Returning the pair is what lets `model_scope` be
    correct regardless of which route an entry arrived by. A lookup
    that finds nothing yields just what was given: labelling on one
    known form beats refusing to label at all.
    """
    ids = {given}
    row = conn.execute(
        "SELECT id, canonical_id FROM model_version WHERE id = %s OR canonical_id = %s",
        (given, given),
    ).fetchone()
    if row:
        ids.update(x for x in row if x)
    return frozenset(ids)


#: Sources whose prose drops or shortens a post's links, so E6's affiliate rule
#: needs them from the payload: Hacker News strips the `<a>` tags (only the link
#: text stays), Bluesky and X show a shortened display form. Every other source's
#: prose is markdown, which keeps `[text](url)` whole.
LINKS_FROM_PAYLOAD = ("hackernews", "bluesky", "x")


def payload_links(source: str, payload: dict) -> list[str]:
    """The full URLs a post links to, read from its stored payload."""
    import html as html_module

    if source == "hackernews":
        body = html_module.unescape(payload.get("text") or "")
        return re.findall(r'href="([^"]+)"', body)
    if source == "bluesky":
        record = payload.get("record") or {}
        urls = [f.get("uri") for facet in record.get("facets") or []
                for f in facet.get("features") or []
                if str(f.get("$type", "")).endswith("#link")]
        for embed in (record.get("embed"), payload.get("embed")):
            urls.append(((embed or {}).get("external") or {}).get("uri"))
        return [u for u in urls if u]
    if source == "x":
        legacy = payload.get("legacy") or {}
        # The flat page of 2026-12-16 sends full URLs as strings under `tags.links`
        # (collect/adapters/x.py, module docstring); legacy entities where sent.
        flat = [u for u in (payload.get("tags") or {}).get("links") or []
                if isinstance(u, str) and u]
        return [u.get("expanded_url") for u in (legacy.get("entities") or {}).get("urls") or []
                if u.get("expanded_url")] + flat
    return []


def _payload_links(conn, doc_ids) -> dict[str, list[str]]:
    """{document_id: links} for the documents whose prose loses their links.
    A payload not on this machine, or one that will not parse, contributes none:
    its text links still reach E6."""
    if not doc_ids:
        return {}
    rows = conn.execute(
        "SELECT id, source, text_ref FROM document WHERE id = ANY(%s) AND source = ANY(%s)",
        (list(doc_ids), list(LINKS_FROM_PAYLOAD)),
    ).fetchall()
    store = RawStore(Path(settings().raw_store_path))
    out: dict[str, list[str]] = {}
    for doc_id, source, text_ref in rows:
        if not text_ref:
            continue
        try:
            links = payload_links(source, json.loads(store.get_text(text_ref)))
        except Exception:  # noqa: BLE001 - not on this machine, or not JSON
            continue
        if links:
            out[doc_id] = links
    return out


def _vet_facts(conn, threads, doc_ids):
    """`DocumentFacts` with what E6 reads: each document's text, from the threads
    (the substrate every quote was verified against), and its links - from the
    text, and from the stored payload where the prose loses them (#608 review)."""
    from judge.cli import _document_facts

    doc_text = {
        doc_id: text
        for thread in threads
        for doc_id, text in thread.raw_text_of.items()
    }
    return _document_facts(conn, doc_ids, doc_text, _payload_links(conn, doc_ids))


def extract_and_curate(conn, prog: Progress, *, release_date=None,
                       surfaces=(), model_version_id=None) -> None:
    """E5–E7 — extract claims from this fetch's threads, vet, and curate cells.

    Spends (capped) OpenRouter money and writes claims + cells. Scoped to the
    threads this fetch produced (build_thread_inputs skips anything not local).
    The surface resolver is wired here — the composition root's job — so a
    claim's SURFACE ("fable 5.1") maps to a model_version. Curation is the
    pipeline's own step; it runs inside one transaction, so it is atomic.

    `release_date` is the fetched model's release date. On a model-name harvest
    the model IS known, so the release gate (reject.py rule 5) runs here rather
    than in the generic text screen: a thread whose newest document predates the
    model cannot be about it — a coincidental name match or a fabrication.
    """
    from collect.surface_resolver import RegistrySurfaceResolver
    from judge import spend_ledger
    from judge.cli import _model_version_map
    from judge.config import capabilities
    from judge.curate.labels import Driver
    from judge.extract.budget import Budget, cost_basis
    from judge.extract.client import OpenRouterClient
    from judge.pipeline import Pipeline
    from judge.store.extractions import ExtractionLedger

    ledger = ExtractionLedger(conn)
    seen = ledger.already_extracted()
    store = RawStore(Path(settings().raw_store_path))
    prog.stage("E5", "Extract", "running",
               detail="scanning unread threads for this model's surfaces "
                      "(local reads, no network)")
    scan: dict = {}
    naming, unread_total = threads_naming_the_model(
        conn, store, surfaces,
        longer=longer_registry_surfaces(conn, model_version_id, surfaces), counts=scan)
    scan_unreadable = scan.get("unreadable", 0)
    # Carried to the end record so the scheduler's summary can show it: a run
    # that read nothing because nothing was readable must not look like a run
    # that found nothing to read.
    prog.record_summary(threads_unreadable_here=scan_unreadable)
    # FRESH EVIDENCE ONLY: what the window left, said rather than implied - a
    # run that skipped 300 old threads must not read as a corpus with nothing
    # to read (rule 4). Counts over every unread thread, not this model's.
    prog.record_summary(threads_outside_window=scan.get("outside_window"),
                        threads_undated=scan.get("undated"))
    if FIRST_FETCH["window_off"]:
        # SAID ON THE LINE, so a big first run is not read as a jump in volume.
        prog.stage("E5", "Extract", "running",
                   window_days=None, first_fetch=True,
                   threads_undated=scan.get("undated"),
                   detail="first fetch: window not applied - older threads are "
                          "candidates this once, under the usual thread cap and "
                          f"budget; later fetches keep the {extraction_window_days()}-day "
                          "window (contract/scheduler.yaml)")
    else:
        prog.stage("E5", "Extract", "running",
                   window_days=scan.get("window_days"),
                   threads_outside_window=scan.get("outside_window"),
                   threads_undated=scan.get("undated"),
                   detail=f"fresh evidence only: threads with a post in the last "
                          f"{scan.get('window_days')} days are candidates; "
                          f"{scan.get('outside_window', 0):,} older and "
                          f"{scan.get('undated', 0):,} undated unread thread(s) are left, "
                          f"stored and unread (contract/scheduler.yaml)")
    weight: dict = {}
    threads, doc_ids, gated_out, oversized, unreadable, (named, own) = build_thread_inputs(
        conn, seen, limit=MAX_FETCH_THREADS, since=prog.started_at, naming=naming,
        include_backlog=FETCH_BACKLOG, report=weight)
    # SAID, NOT IMPLIED. A run that reads 50 threads of which 2 name the model
    # whose page was clicked has done almost nothing for it, and "50 thread(s)
    # to read" is the same sentence either way. Three tiers because they are
    # three different claims: this model's evidence, this run's fresh harvest,
    # and the backlog the cap had room for.
    backlog = len(threads) - named - own
    # ⚠ THE CAP IS REPORTED, AND SO IS WHETHER IT BOUND. The progress line below
    # this one reads `reading thread N/25`, and until now 25 could mean either
    # "the cap stopped us" or "that is all there was" — two different facts about
    # the world, rendered identically. Somebody who raises FETCH_MAX_THREADS and
    # still sees /25 has no way to tell whether the variable failed to arrive or
    # the corpus simply held 25 threads.
    #
    # `len(threads) == cap` is the discriminator: selection takes the first
    # `limit` rows, so landing exactly on it means there was more to read.
    # Rule 4 — a caused absence must say it was caused.
    cap_bound = len(threads) >= MAX_FETCH_THREADS
    # ⚠ THREADS THIS MACHINE COULD NOT READ, ON THE LINE THAT REPORTS WHAT WAS
    #   SELECTED (#303). Skipping them is correct — a payload harvested
    #   elsewhere is not this fetch's thread — but it left no trace, so a run
    #   that skipped a third of its candidates reported identically to one
    #   that skipped none. Said only when it happened; a permanent "0
    #   unreadable" is furniture.
    #
    #   Deliberately NOT called corruption. The store cannot tell a lost blob
    #   from one written on another machine and never synced, and neither can
    #   this line.
    unreadable_note = (
        f" {len(unreadable)} more were not readable on this machine and were "
        f"skipped — their payloads were harvested elsewhere, or are lost; "
        f"nothing here can tell which (#303)."
        if unreadable else ""
    )
    prog.stage("E5", "Extract", "running",
               threads_naming_the_model=named, threads_from_own_harvest=own,
               threads_from_backlog=backlog, unread_naming_the_model=len(naming),
               threads_unreadable_here=len(unreadable),
               thread_cap=MAX_FETCH_THREADS, cap_reached=cap_bound,
               detail=f"{len(threads)} thread(s) selected — {named} name this model "
                      f"(of {len(naming)} unread that do), {own} from this run's own "
                      f"harvest, {backlog} from the backlog.{unreadable_note} "
                      + (f"THE CAP OF {MAX_FETCH_THREADS} STOPPED THIS — there is more "
                         f"to read, and clicking Fetch again continues from here "
                         f"(FETCH_MAX_THREADS raises it)."
                         if cap_bound else
                         f"The cap of {MAX_FETCH_THREADS} did not bind: this is every "
                         + ("thread there was to read." if FETCH_BACKLOG else
                            "unread thread for this model and this run's harvest.")))
    if not FETCH_BACKLOG:
        # SAID, because a 2-thread run must not read as a model with 2 threads
        # of evidence in the world when it is a run that chose not to read the
        # rest (rule 4). The denominator is the unread pool the scan covered.
        prog.stage("E5", "Extract", "running",
                   backlog_read=False, unread_threads=unread_total,
                   threads_unreadable_here=scan_unreadable,
                   detail=f"backlog NOT read by this fetch: of {unread_total:,} unread "
                          f"thread(s) scanned, {scan_unreadable:,} could not be read on "
                          f"this machine and {len(naming)} of the rest name this model; "
                          f"the others stay unread: {NO_SCHEDULED_READER}, so "
                          f"FETCH_BACKLOG=on is the only reader (#304)")
    if not naming:
        # Rule 4: an empty scan is a finding, not a fallback to be silent about -
        # and it is only a finding about the threads this machine could READ.
        if unread_total and scan_unreadable >= unread_total:
            found = (f"none of the {unread_total:,} unread thread(s) could be read on "
                     f"this machine - their payloads are on other machines, so this "
                     f"is NOT evidence that none names the model")
        elif scan_unreadable:
            found = (f"no readable unread thread names this model's seated surfaces; "
                     f"{scan_unreadable:,} of {unread_total:,} could not be read here")
        else:
            found = "no unread thread anywhere in the corpus names this model's seated surfaces"
        prog.stage("E5", "Extract", "running",
                   threads_unreadable_here=scan_unreadable,
                   detail=found + " — "
                          + ("everything below is backlog" if FETCH_BACKLOG else
                             "only this run's own harvest can be read"))
    if gated_out:
        # Said, not implied. A smaller corpus reaching the LLM because the gates
        # worked reads identically to a smaller corpus because the harvest was
        # thin, and only one of those is good news.
        prog.stage("E4b", "Vet · pre-LLM (same rules, thread level)", "running",
                   threads_gated_out=gated_out,
                   detail=f"{gated_out} thread(s) held back by E4 - no member survived "
                          "the hard gates, so they never reach the model")

    # The size ceiling now runs INSIDE selection (see build_thread_inputs), so
    # `threads` already excludes oversized ones and `MAX_FETCH_THREADS` counts
    # threads the model will actually read. Filtering here as well was what made
    # a cap of 25 deliver 6.
    if oversized:
        prog.stage("E5", "Extract", "running",
                   detail=f"{len(oversized)} oversized thread(s) held back "
                          f"(> {MAX_FETCH_THREAD_CHARS:,} chars, too slow on demand); "
                          f"{NO_SCHEDULED_READER} (#304)")

    # PRE-LLM HARD GATES. The model reads only what survives them, so a
    # promotional/placeholder/too-short thread never costs a token. Reuses the
    # vet rules (judge/screen.py) on text the fetch already has - the funnel's
    # "gates before the LLM". Coarse by design: a thread drops if its flattened
    # text triggers a rule; per-DOCUMENT granularity (drop one comment, keep the
    # thread) would need to rewrite the assembled offset_map and is a later
    # refinement. Every drop is named on the stage line, not silent.
    from collections import Counter

    from judge.screen import screen as pre_llm_screen

    verdicts = [(t, pre_llm_screen(text=t.flattened_text)) for t in threads]
    dropped = [(t.thread_context_id, v.trigger) for t, v in verdicts if v.dropped]
    threads = [t for t, v in verdicts if not v.dropped]

    # RELEASE-DATE GATE (reject.py rule 5), here because the model is known: a
    # thread whose newest document predates the model's release cannot be about
    # it. Compared against the newest document so a thread that CONTINUED after
    # release is kept; only wholly-pre-release threads drop. Skipped when the
    # model has no release date on record (rule 6: absent is not "predates").
    if release_date is not None and threads:
        latest = _thread_latest_dates(conn, [t.thread_context_id for t in threads])
        predates = []
        kept = []
        for t in threads:
            newest = latest.get(t.thread_context_id)
            if newest is not None and newest.date() < release_date:
                predates.append(t.thread_context_id)
            else:
                kept.append(t)
        threads = kept
        dropped.extend((tc, "predates_model") for tc in predates)

    # THE E4b WEIGHT, SAID ON ITS OWN LINE (#602): ordered last, never skipped.
    if weight.get("no_known_model"):
        n, got = weight["no_known_model"], weight["no_known_model_read"]
        prog.stage("E4b", "Vet · pre-LLM (same rules, thread level)", "running",
                   no_known_model=n, no_known_model_read=got,
                   detail=f"{n} thread(s) named no known model; ordered last - "
                          f"{got} still read (the cap had room), {n - got} not reached"
                          + (f" ({weight['known_model_scope']})"
                             if weight.get("known_model_scope") else "")
                          + (f"; {weight['models_without_a_name']} model(s) have no name "
                             f"long or specific enough to look for (\"o3\", \"Sonar\")"
                             if weight.get("models_without_a_name") else ""))
    if dropped:
        by_trigger = Counter(trig for _, trig in dropped)
        summary = ", ".join(f"{n} {trig}" for trig, n in by_trigger.most_common())
        prog.stage("E4b", "Vet · pre-LLM (same rules, thread level)", "ok", dropped=len(dropped),
                   by_trigger=dict(by_trigger),
                   detail=f"{len(dropped)} thread(s) dropped before the LLM ({summary}); "
                          f"{len(threads)} pass to extract")
    else:
        prog.stage("E4b", "Vet · pre-LLM (same rules, thread level)", "ok",
                   detail=f"all {len(threads)} thread(s) passed the pre-LLM screen")

    prog.stage("E5", "Extract", "running",
               detail=f"{len(threads)} new thread(s) to read (LLM; capped spend)")
    if not threads:
        prog.stage("E5", "Extract", "skipped",
                   detail="no new readable threads to read now — "
                          "nothing local, or all deferred as oversized")
        from judge.legacy import legacy_cells_enabled
        stages = [("E6", "Vet")] + ([("E7", "Curate")] if legacy_cells_enabled() else [])
        for id_, name in stages:
            prog.stage(id_, name, "skipped", detail="no claims to curate")
        return

    budget = Budget.from_env()
    # ⚠ `spent_usd` IS SEEDED WITH TODAY'S TOTAL, NOT THIS RUN'S, because the
    #   cap is a DAILY one. So this run's own spend is the delta, and the
    #   baseline has to be taken before a single call is made - reporting
    #   `spent_usd` as the run's cost would charge this run for every fetch
    #   since midnight.
    spent_before = 0.0
    # The charge counters, taken at the same moment, so the end record's
    # `cost_basis` describes this run's charges only (#617 review, point 1).
    basis_before = (0, 0, 0)
    # This process's spend rows the shared table did not get, before the stage
    # runs - the stage line reports the delta (#393).
    unmirrored_before = spend_ledger.unmirrored_count()
    if budget is not None:
        budget.spent_usd = spend_ledger.spent_today()
        spent_before = budget.spent_usd
        basis_before = (budget.billed_charges, budget.token_charges, budget.partly_billed)
        # TWO FETCHES AT ONCE (2026-10-15): every cap check re-reads today's
        # total, so a run started beside this one spends from the same cap.
        budget.shared_today = spend_ledger.spent_today
    # `undatable` WAS DISCARDED HERE (`facts, _ = ...`). A document with no
    # `created_at` has no facts, so the pipeline skips every claim from it with
    # one log line each - and every X document was undated from 2026-09-08 to
    # 2026-10-08 (X's date format was never parsed), so X produced 0 board
    # entries from 233 threads read while this stage said nothing. Kept now and
    # counted on the E5 line below (rule 4: an absence this run caused).
    # E6 NEEDS THE TEXT, AND THIS PATH NEVER PASSED IT (2026-11-06, #602).
    # `_document_facts` takes the document text as `text_of` - the substrate
    # every quote was verified against, which the database cannot supply - and
    # `run_extraction_batched.py` and `judge/cli.py` pass it. The Fetch path did
    # not, so `pipeline._vet` found `text is None` for EVERY document and
    # recorded them all `unvetted`: promotional, affiliate and pre-release
    # claims reached the board unchecked while the E6 line said "hard rejection
    # ran over every document". The threads already hold the text.
    facts, undatable = _vet_facts(conn, threads, doc_ids)
    mvo = _model_version_map(conn)
    resolver = RegistrySurfaceResolver.from_connection(conn)

    # Per-thread progress, so a slow E5 shows movement instead of looking hung -
    # the whole reason E6/E7 seemed never to arrive was E5 running in silence.
    total = len(threads)
    counter = {"n": 0}

    #: `extractor_model()` on main reads EXTRACTOR_MODEL with its own default;
    #: read once so every line of this run names the same model.
    model_name = extractor_model()

    # WHAT IS ABOUT TO BE SENT, COUNTED IN POSTS AND NOT ONLY IN THREADS.
    #
    # A thread is what the model reads; a POST is what somebody wrote, and the
    # two differ by an order of magnitude. "8 threads" and "8 threads holding 47
    # posts" are different statements about how much evidence this call is worth,
    # and only the second one can be compared with the harvest lines above it.
    # `raw_text_of` is document id -> text, so its length IS the post count.
    posts_of = {t.thread_context_id: len(t.raw_text_of) for t in threads}
    # WHAT THE THREAD IS ABOUT, NOT ONLY WHICH ROW IT IS. A line reading
    # `thread_context_3845c1e30b51815d  3 post(s)` identifies the row and tells a
    # reader nothing about what was just paid for - and the id is the ONE thing
    # about a thread they cannot look up without a database.
    #
    # The title is the flattened text's first line by construction: `prose.py`
    # builds every document as `title + TITLE_SEPARATOR + body`, so the first
    # line IS the root post's title on every platform. Derived rather than
    # queried - E5 must not open a connection to write a log line.
    titles_of = {t.thread_context_id: _title_of(t) for t in threads}
    # `hackernews:49746163` -> `hackernews`. Which platform a thread came from
    # is the other thing the id hides, and it is already in the document keys.
    sources_of = {
        t.thread_context_id: (next(iter(t.raw_text_of), "") or "").split(":")[0] or "?"
        for t in threads
    }
    chars_of = {t.thread_context_id: len(t.flattened_text) for t in threads}
    #: Only populated when FETCH_LOG_TEXT is on - holding every thread's full
    #: text for a run that will not print it is megabytes kept for nothing.
    text_of = {t.thread_context_id: t.flattened_text for t in threads} if LOG_SENT_TEXT else {}
    _rule()
    _say(f"  LLM     {model_name}")
    _say(f"  sending {_n(total)} thread(s) - {_n(sum(posts_of.values()))} post(s), "
         f"{_n(sum(len(t.flattened_text) for t in threads))} chars")
    from judge.scheduler import extract_concurrency

    concurrency = extract_concurrency()
    _say(f"          one call per thread, up to {concurrency} at once; tokens and cost "
         "are printed per thread below, in thread order")
    _rule()

    def _on_thread(tc_id: str) -> None:
        counter["n"] += 1
        # `_console=False`: the terminal gets the richer line below instead, with
        # the post count on it. The RECORD is unchanged and the fetch panel still
        # shows this exactly as before.
        prog.stage("E5", "Extract", "running", _console=False,
                   detail=f"reading thread {counter['n']}/{total} (LLM) — {tc_id}")
        _say("")
        _say(f"  -> [{counter['n']}/{total}] {titles_of.get(tc_id, '?')}")
        _say(f"     sent  {sources_of.get(tc_id, '?')} | "
             f"{_n(posts_of.get(tc_id, 0))} post(s) | "
             f"{_n(chars_of.get(tc_id, 0))} chars | {tc_id}")
        if LOG_SENT_TEXT:
            # EXACTLY WHAT THE MODEL IS SHOWN, fenced the way the request fences
            # it. Printing our own paraphrase of the input would defeat the one
            # reason to turn this on.
            _say("     --- flattened text begins " + "-" * 40)
            for line in (text_of.get(tc_id) or "").splitlines():
                _say("     | " + line)
            _say("     --- flattened text ends " + "-" * 42)

    from judge.legacy import legacy_cells_enabled

    legacy_on = legacy_cells_enabled()

    def _entry_line(e) -> str:
        """One board entry as the board will file it: section, heading, slug.

        `Metrics  Time to first token (time-to-first-token) = 300ms [reported]`.
        The heading is the model's `name` - what the page renders - and the slug
        is the grouping key, printed beside it because two headings that share
        a slug land in ONE section and that is the thing worth seeing here.
        """
        label = BOARD_SECTION_LABELS.get(e.section, e.section)
        line = f"{label:<12}  {e.name} ({e.slug})"
        if e.section == "metric":
            line += f" = {e.value_verbatim} {e.unit} [{e.basis}]"
        return line

    def _print_claims(result) -> None:
        """The quotes behind one thread's counts, and where each one is filed.

        UNDER `fetch_console.thread`, which prints the counts, tokens, cost and
        truncation for the same thread. This adds only what that block leaves
        out on purpose - the claim text - so nothing is said twice.

        ⚠ `fetch_console` DECLINES TO PRINT QUOTES, and this file prints them.
          Its reason is real: a terminal line carries a harvested quote with no
          ruling and no way to decline it. These lines exist because a person
          running a fetch checks WHAT was filed where, which counts cannot show.
          They are local output only - terminal and `logs/` - never a page.
          `FETCH_QUOTES=0` turns them off.
        """
        if not SHOW_QUOTES:
            return
        run = result.extraction
        if run.verified:
            # Tallied by SECTION, in the board's order, zeros included: "no
            # metric" is a finding about this thread, not a line to leave out.
            per_section = Counter(e.section for claim, _q in run.verified
                                  for e in claim.board_entries)
            _say("        " + ", ".join(
                f"{label} x{per_section.get(key, 0)}"
                for key, label in BOARD_SECTION_LABELS.items()))
            # Every quote printed here has already passed verification: the
            # span was found byte for byte in the text the model was shown.
            # Truncated for width only, and the cut is marked.
            for i, (claim, _q) in enumerate(run.verified, 1):
                quote = " ".join((claim.quote or "").split())
                if len(quote) > CONSOLE_QUOTE_CHARS:
                    quote = quote[:CONSOLE_QUOTE_CHARS - 3] + "..."
                _say(f"        claim {i} [{claim.polarity}]"
                     + (f"  legacy key {claim.legacy_score_key}"
                        if legacy_on and claim.legacy_score_key else ""))
                _say(f"          \"{quote}\"")
                for e in claim.board_entries:
                    _say(f"          -> {_entry_line(e)}")
        reasoning = getattr(run, "reasoning_tokens", None)
        if run.truncated and reasoning and run.output_tokens:
            # WHICH KIND OF CEILING HIT. Reasoning counts against `max_tokens`,
            # so a truncation that is mostly reasoning is the model thinking
            # itself out of room, not a long answer - and the fix differs.
            _say(f"        {reasoning * 100 // run.output_tokens}% of the output "
                 f"was reasoning ({_n(reasoning)} of {_n(run.output_tokens)} tokens)")

    def _unsalvaged_shapes(lost) -> dict:
        """`{}` when nothing was lost, so the key is absent rather than empty.

        An empty dict on every healthy thread would put `unsalvaged_by_error:
        {}` on twenty lines out of twenty and bury the two that matter.
        """
        if not lost:
            return {}
        from judge.extract.runner import unsalvaged_shapes

        shapes, overflow = unsalvaged_shapes(lost)
        out = {"unsalvaged_by_error": shapes}
        if overflow:
            # NAMED, because a capped list that does not say it was capped
            # reads as the whole list (rule 4).
            out["unsalvaged_other"] = overflow
        return out

    def _dropped_entries(dropped) -> dict:
        """Board entries dropped from claims that were kept (#411). Absent when
        none were, for the same reason as `_unsalvaged_shapes`.

        COUNTED, NOT SILENT (rule 4): "3 entries stored" and "3 stored, 1
        dropped for a missing basis" are different facts.
        """
        if not dropped:
            return {}
        from judge.extract.runner import dropped_entry_shapes

        shapes, overflow = dropped_entry_shapes(dropped)
        out = {"entries_dropped": len(dropped), "dropped_entries_by_error": shapes}
        if overflow:
            out["dropped_entries_other"] = overflow
        return out

    def _retried_on(errors) -> dict:
        """What attempt 1 failed on when a retry ran (#411 b). Absent when no
        retry ran, for the same reason as `_unsalvaged_shapes`."""
        if not errors:
            return {}
        from judge.extract.runner import error_shapes

        shapes, overflow = error_shapes(errors)
        out = {"retried_on_by_error": shapes}
        if overflow:
            out["retried_on_other"] = overflow
        return out

    def _on_result(result, *, tokens_in, tokens_out, usd, posts, index, total):
        """What came back from one thread, as it lands.

        ⚠ COUNTS AND KEYS, NEVER THE CLAIM TEXT. A verified claim carries a
          quote from a harvested document, and a terminal line is the one place
          it would be printed with no ruling, no model attribution and no way
          to decline it. The capability keys are ours; the quotes are not.
        """
        run = result.extraction
        keys: dict[str, int] = {}
        for claim, _quote in run.verified:
            key = getattr(claim, "capability", None) or getattr(
                claim, "legacy_score_key", None)
            if key:
                keys[str(key)] = keys.get(str(key), 0) + 1
        prog.thread(
            index=index, total=total,
            thread_context_id=run.thread_context_id,
            posts=posts,
            verified=len(run.verified),
            rejected=len(run.rejected),
            unsalvaged=len(run.unsalvaged),
            # ⚠ WHY 97 CLAIMS DIED, NOT JUST THAT THEY DID (#409). Measured on
            #   the ElevenLabs v3 run of 2026-09-23: 158 proposed, 97
            #   unsalvaged, and five threads that retried once and stored
            #   nothing. The reasons existed on `Unsalvaged.errors` and were
            #   never written down, so the log said `97` and the two cases that
            #   want opposite fixes - one defect repeated, or twenty different
            #   ones - were indistinguishable afterwards.
            **_unsalvaged_shapes(run.unsalvaged),
            **_dropped_entries(getattr(run, "dropped_entries", None)),
            # ⚠ WHAT THE RETRY WAS ASKED TO FIX (#411 b). `unsalvaged_by_error`
            #   is the answer salvaged from, so a retry that rescued a thread
            #   left no record of what it rescued it from.
            **_retried_on(getattr(run, "first_attempt_errors", ())),
            unclassified=len(run.unclassified),
            proposed=len(run.proposed_capabilities),
            keys=keys or None,
            no_claim_reason=run.no_claim_reason,
            schema_retries=run.schema_retries or None,
            truncated=run.truncated or None,
            tokens_in=tokens_in, tokens_out=tokens_out,
            usd=round(usd, 6) if usd is not None else None,
            # WHO SERVED IT, per call (#397, #381). A failed attempt never
            # reaches here - its upstream is in the ExtractorUnavailable
            # message the retry loop logs - so these are the calls that
            # returned an answer, which is the half the log could not show.
            upstreams=run.upstreams or None,
            generation_ids=run.generation_ids or None,
            reported_costs=run.reported_costs or None,
            # The attempts `reported_costs` cannot hold: retried after
            # ExtractorUnavailable, so never a Completion. See
            # `PipelineResult.failed_attempts`.
            failed_attempts=result.failed_attempts or None,
        )
        # WRAPPED: the thread is stored and paid for by now, so a format error
        # in a log line must not be what ends the run.
        try:
            _print_claims(result)
        except Exception:  # noqa: BLE001
            log.warning("could not render the claims for %s",
                        run.thread_context_id, exc_info=True)

    # THE STOP BUTTON REACHES INSIDE A THREAD, WHICH IT DID NOT.
    #
    # `checkpoint()` is called from `stage()`, so during E5 the next check is the
    # progress line for the NEXT thread. A call that hangs never gets there.
    # Measured 2026-09-14: `POST /fetch/stop` returned `stop_requested: true,
    # was_running: true` — both true, the note accurate — and the run carried on
    # for 39 minutes until it was killed by pid. The button reported success and
    # did nothing, in the one situation anybody presses it.
    #
    # The client calls this about once a second while a response is arriving. It
    # does not know what it is calling; `checkpoint` raises `RunStopped`, which
    # unwinds to the same handler that records any other stop.
    extractor = OpenRouterClient.from_env()
    extractor.on_progress = prog.checkpoint

    # BOUND RATHER THAN CHAINED, so the counters it keeps - threads retried,
    # threads it could not read - survive the call and can be reported.
    pipeline = Pipeline(
        conn,
        client=extractor,
        capability_keys=list(capabilities().keys()),
        extractor_model=model_name,
        # BOTH ID SHAPES for this run's subject. `board_entry.model_version_id`
        # holds the canonical id when a run names its own model and the
        # internal `mv_` key when the entry came out of a thread, so a single
        # form would mislabel the searched model's own rows as `mentioned`.
        searched_model_version_id=_subject_ids(conn, prog.model_version_id),
    )
    # END THE READS' TRANSACTION BEFORE THE FIRST MODEL CALL (2026-11-26). Everything
    # above only reads, and the first statement after this is thread 0's store, which
    # waits for its call: measured calls reach 917s and a call can be retried, so the
    # transaction sat idle past the shared database's 15-minute
    # idle_in_transaction_session_timeout (set 2026-11-26, #678) and the server closed
    # it under the run. A failed or refused thread sends no statement, so after this
    # commit no transaction is open while a call is waited on.
    conn.commit()
    results = pipeline.run_all(
        threads, facts=facts, model_version_of=mvo, budget=budget,
        already_extracted=seen, driver=Driver("new-evidence"), resolve_surface=resolver,
        on_thread=_on_thread,
        on_result=_on_result,
        # UP TO `extract_concurrency` MODEL CALLS AT ONCE (contract/scheduler.yaml,
        # 2026-11-13): E5 was most of every fetch's time. Only the calls overlap;
        # storing, the ledger and the commit below stay one thread at a time.
        concurrency=concurrency,
        # COMMIT EACH THREAD AS IT LANDS. This batch used to commit once, after
        # every thread, so a run that was stopped or died at thread 20 of 24
        # discarded all 19 that had finished — measured E5 durations reach 13.8
        # minutes, and the model calls behind them are already paid for and
        # cannot be refunded. Nothing recorded that either, so the loss was
        # invisible as well as total.
        #
        # The Stop button made this reachable on purpose rather than by
        # accident: it exists so a person can halt a run they can see going
        # wrong, and until now using it threw away everything the run had
        # correctly extracted.
        after_thread=conn.commit,
    )
    # Still needed, and not redundant: the whole-board cell rebuild happens
    # after the loop and belongs to no thread, so it has nothing to ride on.
    conn.commit()

    verified = sum(len(r.extraction.verified) for r in results)
    # ROWS, NOT UPSERTS (#444). `len(stored_claim_ids)` counts writes, and
    # two claims hashing to one id are two writes and one row - 35-49% of
    # them on today's batch, because e5.5 leaves `capability_key` empty and
    # it is part of the hash. `merged` is the difference, reported rather
    # than hidden: which of two colliding claims survives depends on
    # extraction order.
    stored = sum(r.stored_claims for r in results)
    merged = sum(r.merged_claims for r in results)
    cells = sum(len(r.cells) for r in results)
    # THREADS WE CUT OFF, NAMED ON THE LINE THAT REPORTS THE HARVEST.
    #
    # `max_tokens` bounds a degenerate call, and the price of a bound is that
    # some reads end early. A truncated thread is an absence THIS PIPELINE
    # created, so reporting "N claims verified" without it is rule 4 at the
    # stage line: the run would look like a complete reading of the batch.
    #
    # Counted off `extraction.truncated` rather than off `zero_kind`, because a
    # truncated thread can still have produced claims - and those are the ones
    # that most look like a finished read.
    truncated = [r.extraction.thread_context_id for r in results
                 if r.extraction.truncated]
    board_stored = sum(r.board_entries_stored or 0 for r in results)
    # WHO THE STORED ROWS ARE ABOUT (2026-10-15). A thread about this model
    # names others, and their rows go to THEIR pages. The total alone, beside a
    # model page showing a handful of quotes, read as a lost write - it is how
    # "166 stored" against 7 quotes on Nano Banana 2 was reported as a defect.
    by_scope: dict[str, int] = {}
    for r in results:
        for k, n in (getattr(r, "board_entries_by_scope", None) or {}).items():
            by_scope[k] = by_scope.get(k, 0) + n
    about = by_scope.get("searched", 0)
    others = by_scope.get("mentioned", 0)
    unlabelled = by_scope.get("unlabelled", 0)
    detail = (f"{verified} claim(s) verified, {board_stored} board entr(ies) stored"
              + (f" ({about} about this model, {others} about other models named in the"
                 f" same threads" + (f", {unlabelled} unlabelled" if unlabelled else "")
                 + ")" if board_stored else "")
              + (f", {stored} legacy claim row(s)" if legacy_on else ""))
    # CLAIMS ABOUT A MODEL THE REGISTRY DOES NOT HOLD, NAMED ON THIS LINE (#602).
    # They were dropped with nothing in the log: a 2026-11-05 run read "50
    # claim(s) verified, 3 board entr(ies) stored" and the other 47 were simply
    # gone. Their entries are now held in `unresolved_entry`, and this says how
    # many and under which names, so "nobody discussed it" and "we could not
    # name the model" read differently (rule 4).
    unresolved = Counter(s for r in results for s in r.unresolved_surfaces)
    held = sum(r.unresolved_held for r in results)
    held_unavailable = next((r.unresolved_held_unavailable for r in results
                             if getattr(r, "unresolved_held_unavailable", None)), None)
    if unresolved:
        detail += (f"; {sum(unresolved.values())} verified claim(s) name a model the "
                   f"registry does not hold - {held} entr(ies) held for when it is "
                   f"seated: " + ", ".join(f"{s!r} x{n}" for s, n in unresolved.most_common(8)))
        if held_unavailable:
            detail += f" - NOT HELD: {held_unavailable}; the board rows above were written"
    # THE DIFFERENCE BETWEEN WRITES AND ROWS, ON THE LINE THAT REPORTS THE
    # ROWS (#444). Said only when it happened.
    if merged:
        dup = sum(r.merged_duplicate_claims for r in results)
        dis = sum(r.merged_distinct_claims for r in results)
        detached = sum(r.board_entries_detached_on_merge for r in results)
        detail += (f", {merged} merged ({dup} duplicate, {dis} distinct and not "
                   f"written; {detached} board entr(ies) detached)")
    # VERIFIED CLAIMS DROPPED FOR A MISSING DATE, said only when it happened.
    # Their quotes passed; the pipeline skipped them because the document has
    # no `created_at` (see `undatable` above), so the board never saw them.
    undated_docs = {q.document_id for r in results for _c, q in r.extraction.verified
                    if q.document_id in undatable}
    if undated_docs:
        undated_claims = sum(1 for r in results for _c, q in r.extraction.verified
                             if q.document_id in undated_docs)
        detail += (
            f"; {undated_claims} VERIFIED CLAIM(S) DROPPED from {len(undated_docs)} "
            f"document(s) with no created_at - the platform date did not parse, "
            f"so these never reached the board"
        )
    if truncated:
        detail += (
            f"; {len(truncated)} of {len(results)} thread(s) STOPPED AT THE "
            f"TOKEN CEILING and were not read to the end — their claims are "
            f"partial or absent, not a finding about the thread"
        )
    # ⚠ RULE 4 AGAIN, ONE LEVEL DOWN FROM #327. A run that read 20 of 23
    #   threads and one that read 23 must not report the same sentence. A
    #   thread the provider would not answer for is an absence THIS RUN
    #   created - it is not a thread that was read and said nothing - and it
    #   stays unread in the ledger so the next run tries it again.
    unread = list(getattr(pipeline, "unread_threads", []) or [])
    retried = int(getattr(pipeline, "retried_threads", 0) or 0)
    if retried:
        detail += f"; {retried} thread(s) needed a second attempt"
    if unread:
        detail += (
            f"; {len(unread)} thread(s) COULD NOT BE READ - the provider did "
            f"not answer for them after {EXTRACT_ATTEMPTS} attempt(s). They are "
            f"not recorded as read, so the next run tries them again"
        )
    # SPEND THE SHARED TABLE NEVER GOT (#393), said only when it happened. The
    # rows are in this machine's ledger file; every OTHER machine's cap is
    # short by them until the backfill runs.
    # ONE PATIENT ATTEMPT FIRST (2026-10-26): a slow connection mid-run skips
    # the shared table, so the calls it missed are sent here before counting.
    spend_ledger.flush_unmirrored()
    unmirrored = spend_ledger.unmirrored_count() - unmirrored_before
    if unmirrored:
        detail += (
            f"; {unmirrored} spend row(s) DID NOT REACH THE SHARED LEDGER - they "
            f"are in {spend_ledger.ledger_path()}, and `python "
            f"scripts/backfill_telemetry.py --apply` sends them"
        )
    prog.stage("E5", "Extract", "ok", truncated=len(truncated),
               truncated_threads=truncated[:10],
               retried_threads=retried or None,
               unread_threads=len(unread) or None,
               undated_documents=len(undated_docs) or None,
               detail=detail)

    # ── WHAT THE RUN AMOUNTED TO, for the closing box ────────────────────
    #
    # Every one of these was already computed and then dropped on the floor:
    # `threads` is the batch that was sent, `results` is what came back, and
    # `budget` has been counting tokens and dollars all along. The end record
    # carried a status and a sentence, so a finished run could not say what it
    # had sent or got back - and the terminal, the UI and a replay all read
    # that same record.
    #
    # ⚠ `cost` SAYS WHAT IT IS MADE OF, via `cost_basis` (#381 step 2, #617).
    #   Since #617 a call is charged OpenRouter's billed figure when it reports
    #   one and tokens x a configured rate when it does not, so `cost_usd` can
    #   be either - or both. The renderer labels the line from `cost_basis`:
    #   printing it unlabelled would be the "looks measured and is not" rule 3
    #   is about, and a billed figure labelled as an estimate is the same
    #   defect the other way round.
    prog.record_summary(
        llm=extractor_model(),
        sent_threads=len(threads),
        # WHAT CAME BACK, beside what was sent. A thread the provider never
        # answered is sent and not read, and the next run tries it again.
        threads_read=len(results),
        sent_posts=sum(len(t.raw_text_of) for t in threads),
        sent_chars=sum(len(t.flattened_text) for t in threads),
        claims_verified=verified,
        claims_stored=stored,
        # BY OPENROUTER PROVIDER (#671): the same threads and quotes, split by who
        # served each thread's final call, so a provider that stops returning
        # quotes shows in the nightly summary the night it starts. Its threads sum
        # to `threads_read`. `retried_from` counts each provider's first answers
        # that failed the schema and were retried (#677 review). Read by
        # judge/scheduler.py `_provider_line`.
        threads_by_provider=count_by_provider(
            (r.extraction.upstreams, len(r.extraction.verified)) for r in results
        ) or None,
        # Board entries, the rows a model page reads, split by who they are
        # about. Only `entries_about_model` lands on this model's page.
        entries_stored=board_stored,
        entries_about_model=about,
        entries_about_others=others,
        claims_unresolved=sum(unresolved.values()),
        # PER NAME (#602): an unseated model's held count is what tells us when
        # to seat it - against `seating_bar` in contract/tracked_models.yaml.
        held_by_surface=dict(unresolved.most_common(20)) or None,
        entries_held_unresolved=held,
        cells_written=cells,
        **({
            "tokens_in": budget.input_tokens,
            "tokens_out": budget.output_tokens,
            "cost_usd": round(budget.spent_usd - spent_before, 6),
            "cost_basis": cost_basis(
                budget.billed_charges - basis_before[0],
                budget.token_charges - basis_before[1],
                budget.partly_billed - basis_before[2],
            ),
            # A provider that stops reporting usage silently disables the cap,
            # and the symptom is a total that looks like good news.
            "unmetered_calls": budget.unmetered_calls,
        } if budget is not None else {}),
    )

    # CAPABILITY DISCOVERY. Proposals the extractor made for keys none of the 12
    # named. They used to be appended to `capability_candidate` for an admin to
    # rule on; nothing stores them now (#434, see E5b below). Still counted,
    # because how many the extractor proposes is a fact about the run whether
    # or not anybody files them.
    proposals = [p for r in results for p in r.extraction.proposed_capabilities]

    # WHAT THE BOARD ACTUALLY DISCOVERED, counted by section and reported FIRST.
    #
    # This is the discovery that matters and it had no line in the log. E5b
    # reported `capability_candidate` proposals - the narrow, legacy thing:
    # candidate keys against the ratified twelve, which exist only to feed the
    # cell score. So the log read as though the fetch were discovering
    # capabilities from a list of twelve, when what it was actually doing is
    # naming three OPEN vocabularies from the evidence with no seed list at all.
    from collections import Counter as _Counter

    _sections = _Counter(
        e.section
        for r in results
        for claim, _q in r.extraction.verified
        for e in claim.board_entries
    )
    _slugs = {
        (e.section, e.slug)
        for r in results
        for claim, _q in r.extraction.verified
        for e in claim.board_entries
    }
    _stored_entries = sum(r.board_entries_stored for r in results)

    # ⚠ THE MEASUREMENT #370 IS WAITING ON, PRINTED WHERE A PERSON WILL SEE IT.
    #
    #   A metric figure needs four things true together and only two are
    #   checkable today: that it is a quantity, and that it is in its own quote.
    #   The other two - which axis, which model - are asked for and never shown,
    #   which is how nine benchmarks ended up under one `swe-bench` slug and one
    #   model collected eight figures that were not its own (#368).
    #
    #   The proposed fix is to make the extractor COPY both out of the quote, so
    #   code can check them the way it checks the figure. This line answers the
    #   question that decides whether that is worth a shared-schema migration:
    #   asked for them, does the extractor actually produce them?
    #
    #   Nothing is stored and nothing is refused on it. `board_entry` has no
    #   column for either, and gating on a signal nobody has measured is rule 8
    #   backwards.
    _support: dict[str, int] = {}
    _examples: list[dict] = []
    for r in results:
        for k, v in (r.metric_support or {}).items():
            _support[k] = _support.get(k, 0) + v
        _examples.extend(r.metric_examples or [])
    # Worst first across the whole run rather than per thread: somebody checking
    # this wants every `unsupported` the run found before any that passed.
    _examples.sort(key=lambda e: 0 if e["state"] == "unsupported" else 1)
    _examples = _examples[:8]
    if _support.get("metrics"):
        n = _support["metrics"]
        prog.stage(
            "E5d", "Metric evidence (measured, nothing stored)", "ok",
            # ⚠ THE EVIDENCE FOR THE COUNTS. Nothing new is stored this round,
            # so the metric pages look identical after a run - which would leave
            # the counts certifying themselves.
            examples=_examples,
            metrics=n,
            axis_quoted=_support["axis_quoted"],
            axis_absent=_support["axis_absent"],
            axis_unsupported=_support["axis_unsupported"],
            # THE SPLIT #370 ASKED FOR. These sum to `axis_quoted`: did the
            # extractor copy the whole benchmark name, or a prefix of it? The
            # prefix is the bucket-forming move, and this number is what decides
            # whether `quoted` should require exactness.
            axis_exact=_support["axis_exact"],
            axis_partial=_support["axis_partial"],
            subject_quoted=_support["subject_quoted"],
            subject_absent=_support["subject_absent"],
            subject_unsupported=_support["subject_unsupported"],
            detail=(
                f"{n} metric figure(s). "
                f"AXIS: {_support['axis_quoted']} quoted the benchmark from the "
                f"evidence, {_support['axis_absent']} named none, "
                f"{_support['axis_unsupported']} named one the quote does not "
                f"contain — and of the {_support['axis_quoted']} quoted, "
                f"{_support['axis_exact']} copied the whole benchmark name and "
                f"{_support['axis_partial']} copied a prefix of one the quote "
                f"spells out more fully. "
                f"SUBJECT: {_support['subject_quoted']} quoted the model, "
                f"{_support['subject_absent']} named none, "
                f"{_support['subject_unsupported']} named one the quote does not "
                f"contain. "
                f"Measured only - no column exists for either and nothing was "
                f"refused on this. `unsupported` is the one to watch: a named "
                f"axis that is not in the quote is the defect #368 reports, "
                f"caught at the source instead of on a page, and now REFUSED "
                f"rather than filed under the name it invented. A verified axis "
                f"also becomes the slug, so each benchmark gets its own page "
                f"instead of nine sharing one."
                + (
                    " Worst cases - the figure, what the extractor named, and "
                    "the quote it was checked against: "
                    + " | ".join(
                        f"{e['figure']} -> {e['property']} {e['claimed']!r} "
                        f"[{e['state']}] in {e['quote'][:70]!r}"
                        for e in _examples[:3]
                    )
                    if _examples else ""
                )
            ),
        )

    if _slugs:
        prog.stage(
            "E5c", "Board sections discovered", "ok",
            best_for=_sections.get("best_for", 0),
            capability=_sections.get("capability", 0),
            metric=_sections.get("metric", 0),
            distinct_slugs=len(_slugs),
            rows_stored=_stored_entries,
            detail=(
                f"{len(_slugs)} distinct section(s) named across "
                f"{sum(_sections.values())} entr(ies): "
                f"{_sections.get('best_for', 0)} best-for, "
                f"{_sections.get('capability', 0)} capability, "
                f"{_sections.get('metric', 0)} metric. "
                f"{_stored_entries} row(s) appended to board_entry - discovered "
                f"from the evidence, not chosen from a list. Duplicates are "
                f"merged by a person at /admin/board-entries, never here."
            ),
        )
        # EVERY SECTION NAMED, by category, with how many verified claims were
        # filed under it. Printed in full rather than in `detail`, which is cut
        # at three lines - this list is the answer to "what did the board learn".
        _names: dict[tuple[str, str], str] = {}
        _per_slug = _Counter()
        for r in results:
            for claim, _q in r.extraction.verified:
                for e in claim.board_entries:
                    _names.setdefault((e.section, e.slug), e.name)
                    _per_slug[(e.section, e.slug)] += 1
        for key, label in BOARD_SECTION_LABELS.items():
            rows = sorted(((n, slug) for (sec, slug), n in _per_slug.items() if sec == key),
                          key=lambda t: (-t[0], t[1]))
            _say(f"    {label} ({len(rows)} section(s))")
            if not rows:
                _say("      none named this run")
            for n, slug in rows:
                _say(f"      {n:>3} x  {_names[(key, slug)]} ({slug})")
    else:
        # NOT THE SAME AS "no capabilities proposed", which is what this used to
        # say. Nothing was named on ANY of the three sections.
        prog.stage(
            "E5c", "Board sections discovered", "ok",
            detail=("no section named on any of the three surfaces - the quotes "
                    "that verified described no job, no behaviour and no figure"),
        )
    # WHAT E6 ACTUALLY DID, COUNTED. The E6 line was a fixed sentence, "hard
    # rejection ran over every document", printed whether or not a single
    # document had reached the check - which it had not, on this path.
    _rejected = {d: v for r in results for d, v in r.rejected_documents.items()}
    _unvetted = sorted({d for r in results for d in r.unvetted_documents})
    _vetted = {q.document_id for r in results for _c, q in r.extraction.verified}
    _by = Counter(trigger for trigger, _detail in _rejected.values())
    e6_line = dict(
        # `{}` when E6 ran and rejected nothing: a definite zero (rule 6).
        rejected=len(_rejected), unvetted=len(_unvetted), rejected_by=dict(_by),
        detail=(f"hard rejection ran over {len(_vetted) - len(_unvetted)} of "
                f"{len(_vetted)} document(s) with verified claims: "
                f"{len(_rejected)} rejected"
                + (f" ({', '.join(f'{k} x{n}' for k, n in _by.most_common())})"
                   if _by else "")
                + (f"; {len(_unvetted)} UNVETTED - no text reached the check, "
                   f"so those claims were not vetted" if _unvetted else "")))
    # ON THE END RECORD TOO (#608 review), so the nightly summary shows E6: the
    # stage line alone is how "every document unvetted" stayed hidden for weeks.
    prog.record_summary(e6_rejected=len(_rejected), e6_unvetted=len(_unvetted))
    if not legacy_on:
        # The capability-card stages (E5b proposals, E7 cells) print nothing
        # with the legacy path off: they did not run, and `judge/legacy.py` is
        # where that is said. E6's hard rejection still runs for the board.
        prog.stage("E6", "Vet", "ok", **e6_line)
        return
    # ⚠ NOTHING IS STORED HERE ANY MORE (#434). `capability_candidate` was the
    #   queue behind the Capability candidates admin panel, and that panel was
    #   removed 2026-09-24 when capabilities stopped getting a review surface
    #   the other board sections do not have. The queue outlived its reader by
    #   four days and kept filling.
    #
    #   Measured on staging 2026-09-24, which is why it is a queue and not a
    #   record:
    #
    #       capability_candidate     223 rows, 0 EVER RULED ON
    #       of e5.5's 53 keys         24 already exist as a board slug
    #                                    metric.osworld      beside  osworld
    #                                    capability.computer_use beside computer-use
    #                                 the rest mostly benchmark NAMES, which is
    #                                 what a `metric` entry is already for
    #
    #   One observation written into two vocabularies, and only the open one
    #   renders. `capability_key` is the CLOSED twelve and feeds the legacy
    #   cell score; `board_entry.slug` is open and needs no ruling.
    #
    # ⚠ THE 223 ROWS STAY. 17 of the 28 keys with no matching board slug came
    #   from a document that produced NO board entry, so those observations
    #   exist in exactly one place — safety.instruction-manipulation,
    #   alignment.concealment and the rest. Stopping the writer does not touch
    #   them, and deleting them was explicitly asked against.
    #
    # ⚠ AND THE EXTRACTOR IS STILL ASKED FOR THEM, which is the half this does
    #   not fix. `proposed_capabilities` is still in the schema and still in
    #   the prompt, so the tokens are still spent and the answer is now
    #   discarded rather than filed. Removing the field changes what the model
    #   is asked to produce — a prompt change and a provenance change, not a
    #   constant edit — so it is a separate decision and stays on #434.
    #
    # RULE 4: A CAUSED ABSENCE SAYS IT WAS CAUSED. The stage still reports,
    # because a stage that vanishes reads as a stage that found nothing.
    prog.stage("E5b", "Capability keys (legacy cell score)", "ok",
               proposed=len(proposals),
               keys=sorted({p.proposed_key for p in proposals})[:8],
               detail=(f"{len(proposals)} proposal(s) against the ratified twelve, "
                       f"NOT STORED — the panel that ruled on them was removed "
                       f"(#434) and the queue was filling with nothing reading it. "
                       f"The board's own sections, discovered above without a "
                       f"list, are unaffected"))

    prog.stage("E6", "Vet", "ok", **{
        **e6_line,
        "detail": e6_line["detail"] + ". The WEIGHTING half (tier, n_eff) prices "
                  "cells only - the board counts reports instead of scoring them"})
    prog.stage("E7", "Curate", "ok",
               detail=f"{cells} cell(s) computed for the legacy capability cards. The board "
                      f"is NOT curated here: its sections render from board_entry as soon as "
                      f"one report exists, with the count shown and no publication gate")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model_version_id")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--fetch-cap", type=int, default=20,
                        help="max GitHub REST calls this fetch may spend (default 20)")
    parser.add_argument(
        "--sources", default=None,
        help="comma-separated harvest sources to run; the rest are SKIPPED with a "
             f"reason, never errored. Default: all ({','.join(ALL_SOURCES)}). "
             "`--sources github` is the one scope that harvests nothing routed "
             "through the internal-development-only undertaking, so it is the "
             "safe end-to-end test while that basis is being made honest.",
    )
    parser.add_argument(
        "--development-write", action="store_true",
        help="replace judge/writeguard.py's ENVIRONMENT proxy with the check it "
             "stands in for: refuse if THIS model_version is a seeded "
             "(build-fixture) row. Same shape as run_extraction_batched.py's "
             "flag (#383). A caller who does not pass it gets the writeguard "
             "unchanged.",
    )
    args = parser.parse_args(argv)

    # NO SLASH IN THE ID (2026-10-26). It names the log file under var/fetch,
    # and a canonical id like `deepseek/deepseek-v4-flash` made a directory
    # nobody created: a hand run died before it started. The scheduler (#563)
    # and the Admin button already replace it; this was the third path.
    run_id = args.run_id or (
        f"{args.model_version_id.replace('/', '_')}-{uuid.uuid4().hex[:8]}")
    # THE BACKEND DOES NOT READ THIS, AND THE COMMENT SAYING SO WAS WRONG.
    #
    # A bare `print(run_id)` stood here under "the backend reads this to know
    # which log to poll". `start_fetch` GENERATES the run id and passes it in
    # with `--run-id`; it never reads a byte of this process's stdout. The line
    # was a leftover from a design where the child chose the id.
    #
    # ⚠ "NOTHING ELSE INVOKES THIS SCRIPT" STOOD HERE AND WAS WRONG:
    #   `scripts/run_scheduled_fetches.py` did, and read the id from the first
    #   stdout line - so removing the print broke every scheduled summary.
    #   It now passes `--run-id` like the button (2026-10-05). Every caller
    #   names the run; none parses this process's output.
    #
    # It goes rather than moves because `Progress.__init__` has just printed the
    # id in the header - and while it was harmless when both streams went to
    # DEVNULL, it now lands on stdout while the header lands on stderr, so the
    # two interleave and the id appears twice in the wrong order.
    prog = Progress(run_id, args.model_version_id)

    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        prog.stage("E1", "Registry", "error", detail="DATABASE_URL not set")
        prog.done("error", "no database configured")
        return 1

    # ⚠ THE WRITEGUARD, BEFORE ANYTHING OPENS A CONNECTION (#328). This script
    #   runs E5-E7 in process and writes `claim`, `board_entry` and `cell` to
    #   whatever DATABASE_URL names — and it did not pass the guard at all,
    #   because the guard sits in `judge/cli.py`'s connection helper and this
    #   file composes the pipeline itself through a lazy in-function import.
    #
    #   THE COVERAGE WAS INVERTED WITH RESPECT TO RISK. `judge rebuild-cells`
    #   was refused: it derives `cell` from claims already stored, adds no new
    #   information, and spends nothing. This path ORIGINATES the claims, pays
    #   a model to do it, and was not checked. A guard that stops the
    #   recomputation and permits the origination is calibrated to nothing.
    #
    #   The four runs that wrote before this existed were not wrong to write —
    #   their rows are derived evidence, not `seed` or `hand_curated`, so the
    #   contamination the guard exists to stop did not occur. The defect was
    #   that nothing checked, for a structural reason rather than a judgement
    #   anybody made per run.
    #
    #   Refused HERE rather than at each write site: a refusal that arrives
    #   after E2 has harvested and E5 has paid for extraction is a refusal
    #   that costs money to deliver.
    # ⚠ AND `--development-write` IS WHY THIS IS A BRANCH RATHER THAN A CALL.
    #   `check()` refuses ENVIRONMENT=development against a remote database,
    #   which is how every fetch against staging is run today - all five runs
    #   of #432, and the admin page's Fetch button with the backend local. A
    #   bare guard here would leave exactly one way through, the
    #   `ENVIRONMENT=staging` edit the refusal message itself disowns, and that
    #   edit is invisible: nothing records that somebody made it.
    #
    #   So the flag swaps the PROXY for the CONDITION it stands in for, per
    #   run, and prints itself into the run log. Same shape as
    #   `run_extraction_batched.py`'s (#383, ruled on #328). The condition for
    #   this path is narrow and exact: a fetch writes derived evidence about
    #   ONE model, so the only fixture exposure it can have is that model being
    #   a seeded row. Checked below, once the registry row is in hand and still
    #   before E2 harvests anything.
    from judge.writeguard import UnsafeWriteRefused, fixture_check_required
    from judge.writeguard import check as writeguard_check

    # WHETHER THE SEEDED-MODEL CHECK BELOW RUNS: always against a shared
    # database, and under the flag even against a local one. It used to run only
    # under the flag, so ENVIRONMENT=production on a container ran NO fixture
    # check - `fixture_check_required`'s docstring has the six hostnames.
    fixture_reason = fixture_check_required(dsn, development_write=args.development_write)

    if not args.development_write:
        try:
            writeguard_check(dsn, command=f"fetch_model {args.model_version_id}")
        except UnsafeWriteRefused as refusal:
            prog.stage("E1", "Registry", "error", detail=str(refusal).splitlines()[0])
            prog.done("error", "refused: unsafe write target")
            print(refusal, file=sys.stderr)
            return 1
    else:
        print("write gate  : --development-write, so judge/writeguard.py's "
              "ENVIRONMENT proxy is replaced by the seeded-model check below "
              "(#328, #383)", file=sys.stderr)
    if fixture_reason and not args.development_write:
        print(f"fixture gate: the seeded-model check runs - {fixture_reason}",
              file=sys.stderr)

    db = None
    try:
        db = _Db(dsn)  # NO drop, NO disposability wipe — append-only
        conn = db.raw
        row = conn.execute(
            "SELECT canonical_id, display_name, release_date, provenance "
            "FROM model_version WHERE id = %s",
            (args.model_version_id,),
        ).fetchone()
        if row is None:
            prog.stage("E1", "Registry", "error",
                       detail=f"{args.model_version_id} is not in the registry")
            prog.done("error", "unknown model")
            return 1
        canonical_id, display_name, release_date, provenance = row
        # THE MODEL'S KIND, ON THE RUN'S RECORD (#602 item 8). The nightly cap
        # is shared, so media's share of a night is summed from these records:
        # `model_kind` beside the run's own `cost_usd` and `threads_read`.
        tracked_kind = _tracked_kind(conn, args.model_version_id, canonical_id)
        # The search path needs a kind; an untracked model takes the text path,
        # SAID on the log and recorded as unknown rather than as text (rule 12).
        model_kind = tracked_kind or "text"
        prog.record_summary(model_kind=tracked_kind or "unknown")
        if tracked_kind is None:
            _say("  kind    unknown - not on the tracked list, so the text search path is used")
        first = _is_first_fetch(conn, args.model_version_id)
        FIRST_FETCH["window_off"] = bool(first)
        prog.record_summary(first_fetch=first)
        if first is None:
            _say("  window  fetch history unreadable here, so the freshness window applies")

        # ── THE FIXTURE-EXPOSURE CHECK, on any shared target or under the flag ─
        # BEFORE E2, because a harvest already run is a harvest already paid
        # for in rate limit, and before E5, which costs money. Refuses by
        # naming the model, so the answer is actionable.
        #
        # ⚠ NARROWER THAN THE RUN. This checks the model being fetched. E5 also
        #   reads backlog threads that name OTHER models (`build_thread_inputs`'
        #   third tier), and a backlog thread naming a seeded model is not
        #   checked here. With no seeded rows today it cannot fire; it is
        #   recorded rather than fixed because the ruling on this path (#328)
        #   scoped the check to the one model.
        #
        # The database is NOT fixture-clean, which is why this is live rather
        # than theoretical: `model_version` rows carry provenance='seed' with
        # claims and cells already pointing at them (#382).
        if fixture_reason and provenance == "seed":
            detail = (
                f"refusing: {display_name or canonical_id} is a seeded "
                f"(build-fixture) model_version, and this check runs because "
                f"{fixture_reason}"
            )
            prog.stage("E1", "Registry", "error", detail=detail)
            prog.done("error", "refused: seeded model")
            print(detail, file=sys.stderr)
            return 1
        variants = _variants_for(conn, args.model_version_id, canonical_id)
        # AN AGENT'S EXTRA SEARCH TERMS AND OWN SUBREDDITS (contract/tracked_agents.yaml).
        # Search-only: they widen the harvest and never reach the resolver.
        agent = _tracked_agent(args.model_version_id, canonical_id)
        AGENT_SUBREDDITS.clear()
        if agent is not None:
            variants = _with_search_terms(variants, agent.search_terms)
            AGENT_SUBREDDITS.update(agent.subreddits)
            _say(f"  agent   {agent.name}: {len(agent.search_terms)} extra search term(s), "
                 f"{len(agent.subreddits)} own subreddit(s)")
        prog.stage("E1", "Registry", "ok",
                   model=display_name or canonical_id, variants=len(variants),
                   detail=f"resolved {display_name or canonical_id} — "
                          f"{len(variants)} search-eligible name variant(s)")
        renamed = name_transcript(run_id, canonical_id)
        if renamed is not None:
            _say(f"  log     {renamed}")
        if not variants:
            prog.stage("E2", "Harvest", "skipped",
                       detail="no search variants for this model — nothing to search for")
            prog.done("ok", "nothing to harvest")
            return 0

        # Each platform in its own guard: a Reddit quota error or a stale terms
        # ruling must not throw away a GitHub harvest that already succeeded.
        # WHICH SOURCES THIS RUN ATTEMPTS. A source outside `--sources` is a
        # decision, not a fault, so it is `skipped` with a reason (the #491
        # shape) rather than left absent. `--sources github` is how the pipeline
        # is tested end to end without harvesting anything routed through the
        # internal-development-only undertaking.
        sources = selected_sources(args.sources)
        scope_skip = "not in this run's --sources scope"

        if "github" in sources:
            try:
                harvest_github(db.live(prog), prog, variants, fetch_cap=args.fetch_cap,
                               kind=model_kind)
            except Exception as exc:
                prog.stage("E2", "Harvest", "error", detail=str(exc).splitlines()[0][:200])
            # Discussions ride the `github` scope: same terms, same API, same
            # document shape (collect/adapters/github_discussions.py).
            try:
                harvest_github_discussions(db.live(prog), prog, variants)
            except Exception as exc:
                prog.stage("E2G", "Harvest · GitHub Discussions", "error",
                           detail=str(exc).splitlines()[0][:200])
        else:
            prog.stage("E2", "Harvest", "skipped", detail=scope_skip)
            prog.stage("E2G", "Harvest · GitHub Discussions", "skipped", detail=scope_skip)

        if "reddit" in sources:
            try:
                harvest_reddit(db.live(prog), prog, variants, max_searches=3,
                               max_threads=REDDIT_THREADS_PER_FETCH)
            except Exception as exc:
                prog.stage("E2R", "Harvest · Reddit", "error",
                           detail=str(exc).splitlines()[0][:200])
        else:
            prog.stage("E2R", "Harvest · Reddit", "skipped", detail=scope_skip)

        if "arxiv" in sources:
            try:
                harvest_arxiv(db.live(prog), prog, variants, max_queries=2)
            except Exception as exc:
                prog.stage("E2A", "Harvest · arXiv", "error", detail=str(exc).splitlines()[0][:200])
        else:
            prog.stage("E2A", "Harvest · arXiv", "skipped", detail=scope_skip)

        if "x" in sources:
            try:
                # ALL the surfaces, in ONE request - `max_queries` bounds how many
                # are clubbed, not how many requests are spent. 6 is the adapter's
                # MAX_CLUBBED_SURFACES and covers every alias set in seed_models.
                harvest_x(db.live(prog), prog, variants, max_queries=6, kind=model_kind)
            except Exception as exc:
                prog.stage("E2X", "Harvest · X", "error", detail=str(exc).splitlines()[0][:200])
        else:
            prog.stage("E2X", "Harvest · X", "skipped", detail=scope_skip)

        # Blogs have no per-model search — they are RSS/feed-based, harvested
        # wholesale, so a model-name query cannot target them (rule 7: say what
        # the run did NOT do rather than let its absence read as coverage).
        # Since 2026-10-26 the scheduled workflow harvests every seated blog and
        # newsletter feed once a night, before the models; E5 reads those
        # threads like any other unread thread that names this model.
        prog.stage("E2B", "Harvest · Blogs", "skipped",
                   detail="blogs and newsletters are feed-based — no per-model search; "
                          "harvested once a night for every model by "
                          "scripts/harvest_blogs.py (scheduled-fetches workflow)")

        # dev.to, Hacker News and Hugging Face. Ruled on 2026-09-09, so they run
        # now; each still gates itself, and a ruling that lapses or whose
        # preconditions stop holding turns the arm back into a named skip rather
        # than a silent absence.
        for _pid, _sid, _sname, _cap in UNIFORM_PLATFORMS:
            if _pid not in sources:
                prog.stage(_sid, _sname, "skipped", detail=scope_skip)
                continue
            try:
                harvest_uniform(db.live(prog), prog, variants, platform_id=_pid,
                                stage_id=_sid, stage_name=_sname, max_queries=_cap,
                                hf_repos=_tracked_hf_repos(
                                    conn, args.model_version_id, canonical_id))
            except Exception as exc:
                prog.stage(_sid, _sname, "error", detail=str(exc).splitlines()[0][:200])

        # ── ASSEMBLE THEN TRIAGE, matching the nightly chain ─────────────────
        # I had these the other way round, reasoning that a stage should only
        # receive what the previous one passed. That is right in general and
        # wrong here, for two reasons the chain states outright.
        #
        # `collect/ops/chain.py` records that triage NEEDS the flatten stage:
        # it reads the prose a payload yields, and flatten is what proves that
        # payload is assemblable. The dependency is about the corpus being
        # coherent rather than about a column.
        #
        # And triage is NOT A GATE. It writes `triage_verdict` as a RECORDED
        # FIELD, because two of its six checks cannot run and its error rate has
        # never been measured - rule 8. So there is nothing for assembly to
        # receive from it, and ordering triage first bought nothing while
        # breaking the dependency.
        # EVERY DB STAGE STARTS ON A PROVEN CONNECTION, and every handler rolls
        # back through `_safe_rollback`. Both halves come from the same run: the
        # socket died during harvest, E3 found out, and its cleanup rollback
        # raised on the dead socket and took E3b, E4 and E5 down with it.
        try:
            assemble_stage(db.live(prog), prog)
        except Exception as exc:
            _safe_rollback(db.raw)
            prog.stage("E3", "Assemble", "error", detail=str(exc).splitlines()[0][:200])

        # E3b BEFORE E4. Triage's `has_artifact` gate reads two of the six
        # columns this writes, so gating first would gate on NULLs.
        try:
            dedupe_stage(db.live(prog), prog)
        except Exception as exc:
            _safe_rollback(db.raw)
            prog.stage("E3d", "Dedupe · count people, not posts", "error",
                       detail=str(exc).splitlines()[0][:200])

        try:
            score_stage(db.live(prog), prog)
        except Exception as exc:
            _safe_rollback(db.raw)
            prog.stage("E3b", "Score · document signals", "error",
                       detail=str(exc).splitlines()[0][:200])

        try:
            triage_stage(db.live(prog), prog)
        except Exception as exc:
            _safe_rollback(db.raw)
            prog.stage("E4", "Triage", "error", detail=str(exc).splitlines()[0][:200])

        if not FETCH_EXTRACT:
            # On the end record, so the scheduler counts a clean harvest as a
            # fetch and its summary says "collect-only" rather than "read 0".
            prog.record_summary(extract_skipped=True)
            prog.stage("E5", "Extract", "skipped",
                       detail="collect-only run (FETCH_EXTRACT=off): the documents "
                              "harvested above are stored and stay unread until an "
                              "extracting run reads them; no model was called")
        else:
            try:
                extract_and_curate(db.live(prog), prog, release_date=release_date,
                                   surfaces=variants, model_version_id=args.model_version_id)
            except Exception as exc:
                _safe_rollback(db.raw)
                prog.stage("E5", "Extract", "error", detail=str(exc).splitlines()[0][:200])

        # THE EXIT CODE IS THE SAME CLAIM IN THE OTHER CHANNEL. A run that
        # reports `error` in its log and 0 to its caller has only moved the
        # defect: the nightly chain reads the code, not the JSONL.
        return 0 if prog.done("ok", "fetch complete") == "ok" else 1
    except RunStopped:
        # A DELIBERATE HALT IS NOT A FAILURE, and the log must not call it one.
        # `stopped` is its own end status so the history reads "stopped" rather
        # than "error", which is the difference between "we chose to abandon
        # this run" and "something broke" - and rule 4 says a caused absence
        # has to say it was caused. Whatever did not run is genuinely absent,
        # not empty.
        prog.stage("STOP", "Stopped by request", "skipped",
                   detail="no further stage was started; rows already written "
                          "are kept, because every write in this pipeline is "
                          "an append")
        prog.done("stopped", "stopped by request")
        return 2
    except Exception as exc:  # a failed stage is a finding, logged, not a silent crash
        prog.stage("?", "fetch", "error", detail=str(exc).splitlines()[0][:200])
        prog.done("error", traceback.format_exc().splitlines()[-1][:200])
        return 1
    finally:
        # CLOSED HERE, NOT LEFT TO THE GARBAGE COLLECTOR (2026-11-06). A query
        # with list parameters (`ANY(%s)`) makes psycopg's adapters point back
        # at the connection, so it is freed only by the cycle collector, and
        # until then it sits idle in a transaction holding its locks. In the
        # test suite that blocked the next test's schema reset forever.
        if db is not None:
            db.close()
        # One run's first-fetch decision never outlives the run.
        FIRST_FETCH["window_off"] = False


if __name__ == "__main__":
    sys.exit(main())
