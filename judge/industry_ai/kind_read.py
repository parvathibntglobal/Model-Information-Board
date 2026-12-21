"""STAGE 7 (iai-17, Parvathi 2026-12-09; DECIDES since 2026-12-21): "what kind of post is
this?", asked of a decision model for each kept AI Watch post.

Code drops plain junk well; what it lets through needs reading (contract
industry_ai.yaml `kind_read` gives the measured case). So one question per kept
post, with one answer from a fixed list: news, research, tool or product,
how-to, use case, opinion, question, selling, not about AI.

IT WAS SHADOW FROM 2026-12-09 AND DECIDES SINCE 2026-12-21 (Parvathi: Jev is a decision
model, CLAUDE.md rule 2 binds only the model fetch; Anooj's four conditions, #760).
With `kind_read.affects_labels: true` AI Watch's list LEAVES OUT a kept post the hide
rule names (`would_hide_sql`: an answered read of a `hide.kinds` kind at
`hide.min_confidence` or more), says how many it hid, and the "Jev says: Hidden"
filter and Admin -> AI in industries list them. It drops nothing, changes no label,
flag, show-bar point or total, and the public readers (Community trends, the News
page, the Analysis and industry-blog writers) do not read it. The answer is stored in
`iai_kind_read`, read by scripts/measure_iai_kind_read.py and the Info view's counts.
`decides` is the one question every reader asks, so no page re-reads the flag.

THE MODEL PROPOSES, CODE CHECKS (CLAUDE.md rule 2; the entry for this caller goes
with its PR): an answer counts as `answered` only when OpenRouter says the model
asked for served it and the choice is one of the contract's keys. Anything else
is stored with its reason (`refusal`, `invalid`, `failed`), never corrected. A
refusal or an off-list answer is final. A post that got NO answer for a reason that
can pass (`RETRY_STATES`: a failed call, the cap, the budget, a stopped run) is asked
again by each scheduled run while it is under `retry_days` old (see `candidates`);
`scripts/run_industry_ai.py --kind-read RUN_ID` asks one run's posts again by hand.

WHAT IT READS: the post's title and body and the text the platform sent with its
media (`media_text`). Never `ocr_text`, which is itself in shadow.

SPEND: every call that returns usage is a `spend_ledger` row of stage `iai_kind`,
recorded BEFORE the answer is judged (an unusable answer is still billed), at
the cost OpenRouter reports - unreported is unpriced, never free (rule 6). No
call once today's recorded spend for the stage reaches `daily_budget_usd`, or
once any call today went unpriced, since the cap can no longer be checked
(judge/news_report_pictures.py does the same). Outside the extraction cap.

Lives in judge/, not collect/: collect/ never calls a model and never imports
judge/ (tests/test_lane_boundary.py), and the spend ledger is judge's. It writes
its own table and never writes `iai_item`; collect/ never reads it back.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contract" / "industry_ai.yaml"

STATES = ("answered", "refusal", "invalid", "failed", "over_cap", "over_budget", "stopped")
#: NO ANSWER FOR A REASON THAT CAN PASS (2026-12-10): asked again by a later scheduled
#: run (`candidates`, `retry_days`). `refusal` and `invalid` are the model's answer and
#: are never asked again - paying twice for the same refusal measures nothing new.
RETRY_STATES = ("failed", "over_cap", "over_budget", "stopped")
#: The one question asked, keyed as the Decisions API keys questions.
QUESTION = "kind"
#: A key the Decisions API accepts for every model it lists (its docs, 2026-12-09).
_KEY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_KEYS = {"enabled", "affects_labels", "model", "endpoint", "daily_budget_usd",
         "max_per_run", "max_chars", "timeout_seconds", "stop_after_failures",
         "max_minutes", "retry_days", "instructions", "kinds", "hide"}
_HIDE_KEYS = {"kinds", "min_confidence"}
_DETAIL_CHARS = 300
#: Answers are committed in batches of this many (see `run`).
COMMIT_EVERY = 50
#: THE RUN LOG (2026-12-09, Parvathi): one JSON line per `run`, on EVERY machine that
#: runs it - a local branch run as much as the scheduled one - whatever happened (off,
#: no table, ran). The scheduled run's line also rides in `iai_run.counts.kind_read`,
#: which the Info view lists; this file is the record of runs that table never sees.
LOG_PATH_ENV = "IAI_KIND_LOG_PATH"
DEFAULT_LOG_PATH = Path("var") / "iai-kind-read-runs.jsonl"


class KindReadConfigError(ValueError):
    """`kind_read` in contract/industry_ai.yaml is missing, unknown or wrong."""


#: path -> ((mtime_ns, size), parsed). See `read_contract`.
_PARSED: dict[Path, tuple[tuple[int, int], Any]] = {}


def read_contract(path: Path | None = None) -> Any:
    """contract/industry_ai.yaml, parsed once per change of the file (2026-12-10).
    A parse takes about 0.24 s (measured 2026-12-09, this file at ~1,600 lines) and
    one AI Watch request read it up to three times. Keyed on the file's modification
    time and size, so an edited contract is read again on the next call; a copy is
    returned, so a caller that changes it cannot change the next caller's."""
    p = path or CONTRACT
    st = p.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _PARSED.get(p)
    if hit is None or hit[0] != stamp:
        hit = (stamp, yaml.safe_load(p.read_text(encoding="utf-8")))
        _PARSED[p] = hit
    return copy.deepcopy(hit[1])


def load(path: Path | None = None) -> dict[str, Any]:
    """The `kind_read` block, checked. No default for any key (rule 12)."""
    raw = read_contract(path)
    block = raw.get("kind_read") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        raise KindReadConfigError("contract/industry_ai.yaml needs a `kind_read` block")
    if set(block) != _KEYS:
        missing, unknown = sorted(_KEYS - set(block)), sorted(set(block) - _KEYS)
        raise KindReadConfigError(f"kind_read: missing {missing}, unknown {unknown}")
    for key in ("enabled", "affects_labels"):
        if not isinstance(block[key], bool):
            raise KindReadConfigError(f"kind_read.{key} must be true or false")
    # `affects_labels: true` is allowed since 2026-12-21 (Parvathi; Anooj's condition 4):
    # the hide rule below must then be COMPLETE, and its threshold is the contract's,
    # never a code default. Every key below is required with it off as well, so an
    # off block cannot be switched on by deleting a line.
    for key in ("model", "endpoint", "instructions"):
        if not isinstance(block[key], str) or not block[key].strip():
            raise KindReadConfigError(f"kind_read.{key} must be a non-empty string")
    if not block["endpoint"].startswith("https://"):
        raise KindReadConfigError("kind_read.endpoint must be an https URL")
    budget = block["daily_budget_usd"]
    # FINITE (review 2026-12-11): `.nan` passed `<= 0` and then no spend ever reached it.
    if (isinstance(budget, bool) or not isinstance(budget, (int, float))
            or not math.isfinite(budget) or budget <= 0):
        raise KindReadConfigError("kind_read.daily_budget_usd must be a positive number")
    for key in ("max_per_run", "max_chars", "timeout_seconds", "stop_after_failures",
                "max_minutes", "retry_days"):
        v = block[key]
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
            raise KindReadConfigError(f"kind_read.{key} must be a positive whole number")
    kinds = block["kinds"]
    if not isinstance(kinds, dict) or len(kinds) < 2:
        raise KindReadConfigError("kind_read.kinds needs at least two kinds")
    for k, v in kinds.items():
        if not isinstance(k, str) or not _KEY.match(k):
            raise KindReadConfigError(f"kind_read.kinds: {k!r} is not a 1-64 character key")
        if not isinstance(v, str) or not v.strip():
            raise KindReadConfigError(f"kind_read.kinds.{k} needs its meaning")
    hide = block["hide"]
    if not isinstance(hide, dict) or set(hide) != _HIDE_KEYS:
        raise KindReadConfigError(f"kind_read.hide must name exactly {sorted(_HIDE_KEYS)}")
    if (not isinstance(hide["kinds"], list) or not hide["kinds"]
            or any(not isinstance(k, str) or k not in kinds for k in hide["kinds"])):
        raise KindReadConfigError("kind_read.hide.kinds must list kinds from kind_read.kinds")
    floor = hide["min_confidence"]
    if isinstance(floor, bool) or not isinstance(floor, (int, float)) or not 0 < floor <= 1:
        raise KindReadConfigError("kind_read.hide.min_confidence must be above 0, at most 1")
    return block


def decides(block: dict[str, Any]) -> bool:
    """Whether Jev's answer decides what AI Watch's list shows: `kind_read.enabled`
    AND `kind_read.affects_labels`. `enabled: false` stops every call, so no answer is
    read while it is off (the stored answers are old, never silently trusted)."""
    return bool(block["enabled"] and block["affects_labels"])


def would_hide_sql(block: dict[str, Any], item_id: str = "id") -> tuple[str, dict[str, Any]]:
    """THE HIDE RULE AS SQL (2026-12-09): the posts `kind_read.hide` names - an
    answered read of one of its kinds at `min_confidence` or more - as a predicate on
    `item_id`, with its parameters. When `decides(block)` AI Watch's list leaves these
    posts out and counts them; otherwise (shadow) it only lists them. The Info view and
    Admin count and list them in both states. Needs `iai_kind_read`; the caller
    checks the table exists."""
    if not re.fullmatch(r"[a-z_.]+", item_id):
        raise ValueError(f"not a column: {item_id!r}")
    return (
        f"EXISTS (SELECT 1 FROM iai_kind_read k WHERE k.item_id = {item_id} "
        "AND k.state = 'answered' AND k.kind = ANY(%(hide_kinds)s) "
        "AND k.confidence >= %(hide_floor)s)",
        {"hide_kinds": list(block["hide"]["kinds"]),
         "hide_floor": float(block["hide"]["min_confidence"])},
    )


@dataclass(frozen=True)
class Read:
    state: str
    kind: str | None = None
    confidence: float | None = None
    model: str | None = None
    detail: str | None = None
    #: What OpenRouter reported for the call; None when no call was billed or the
    #: response said nothing (rule 6: unreported is not 0). Logged, never stored.
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: Tokens served from a prompt cache (`usage.input_tokens_details.cached_tokens`).
    #: Jev 1.14 has no cache price and no implicit caching on OpenRouter (checked
    #: 2026-12-09), and none of the first 201 calls reported any; logged so a cache
    #: that starts working shows in the run log.
    cached_tokens: int | None = None


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def post_text(title: str, body: str, media_text: str | None, max_chars: int) -> str:
    """What the model is shown: the post's own words, then the text that came with
    its media, cut to `max_chars`. Never the picture text read by OCR."""
    parts = [p.strip() for p in (title or "", body or "") if p and p.strip()]
    if media_text and media_text.strip():
        parts.append("Text that came with its media: " + media_text.strip())
    return "\n\n".join(parts)[:max_chars]


def _cost(usage: dict) -> float | None:
    cost = usage.get("cost")
    return float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None


def request_body(block: dict, text: str) -> dict:
    """THE WHOLE PROMPT: exactly what is sent for one post. The question and its
    kinds are the same on every call; only `state` (the post) changes. The Info
    view shows this, built by this same function, so it cannot drift from the call.

    NO PROMPT CACHE (checked 2026-12-09): OpenRouter lists no cache price and no
    implicit caching for Jev 1.14, the Decisions API has no cache field, and one
    request carries one post. The fixed part is paid on every call: on 2026-12-09 a
    127-character post cost 597 input tokens, against ~740 a post on the 200-post
    pool, so roughly 560 of each call is the fixed part. The lever on cost is how
    long `instructions` and `kinds` are - and changing them changes what was measured."""
    return {
        "model": block["model"],
        "state": text,
        "questions": {QUESTION: {
            "type": "choice",
            "instructions": block["instructions"],
            "criteria": dict(block["kinds"]),
        }},
    }


def ask(text: str, block: dict, *, run_id: str, post=httpx.post,
        pending: list | None = None) -> tuple[Read, float | None]:
    """One call. `(the read, the cost OpenRouter reported or None)`. Spend is
    recorded before the answer is judged. `post` is replaceable for tests.

    `pending` (2026-12-10): the spend row is written to this machine's ledger file at
    once and, instead of opening a database connection per call, appended here for
    the caller to send to the shared table in one batch (`run` does at each commit).
    Without it, the row goes to the table at once, as before."""
    from judge import spend_ledger

    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return Read("failed", detail="OPENROUTER_API_KEY is not set"), None
    try:
        r = post(
            block["endpoint"],
            headers={"Authorization": f"Bearer {key}"},
            json=request_body(block, text),
            timeout=httpx.Timeout(float(block["timeout_seconds"]), connect=10.0),
        )
    except httpx.HTTPError as e:
        return Read("failed", detail=f"OpenRouter could not be reached: {type(e).__name__}"), None
    try:
        body = r.json()
    except ValueError:
        body = None
    usage = (body or {}).get("usage") if isinstance(body, dict) else None
    cost = None
    tokens: dict[str, int | None] = {}
    if isinstance(usage, dict):
        details = usage.get("input_tokens_details")
        tokens = {"input_tokens": _int(usage.get("input_tokens")),
                  "output_tokens": _int(usage.get("output_tokens")),
                  "cached_tokens": _int(details.get("cached_tokens"))
                  if isinstance(details, dict) else None}
        cost = _cost(usage)
    # A SPEND ROW FOR EVERY CALL THAT MAY HAVE BEEN BILLED (review 2026-12-11): any
    # answer carrying usage, and every HTTP 200 - with no usage it is UNPRICED (rule 6),
    # so the cap counts it on every machine, not only in this run. Tokens come from the
    # checked values: a malformed count ("12.0") is 0 here and never raises after the
    # call was paid for.
    if isinstance(usage, dict) or r.status_code == 200:
        model = body.get("model") if isinstance(body, dict) else None
        call = spend_ledger.record(
            stage=spend_ledger.STAGE_IAI_KIND,
            model=str(model or block["model"]),
            input_tokens=tokens.get("input_tokens") or 0,
            output_tokens=tokens.get("output_tokens") or 0,
            reported=True,
            reported_usd=cost,
            run_id=run_id,
            to_database=pending is None,
        )
        if pending is not None:
            pending.append(call)
    if r.status_code != 200 or not isinstance(body, dict):
        return Read(**tokens, state="failed",
                    detail=f"HTTP {r.status_code}: {r.text[:_DETAIL_CHARS]}"), cost
    served = body.get("model") if isinstance(body.get("model"), str) else None
    if not served or not served.startswith(block["model"]):
        # A substituted model is a different proposer than the contract names.
        return Read(**tokens, state="invalid", model=served,
                    detail=f"asked for {block['model']}, served {served!r}"), cost
    answer = (body.get("answers") or {}).get(QUESTION)
    if not isinstance(answer, dict):
        return Read(**tokens, state="invalid", model=served,
                    detail="no answer to the question"), cost
    if answer.get("type") == "refusal":
        return Read(**tokens, state="refusal", model=served,
                    detail=str(answer.get("reason") or answer)[:_DETAIL_CHARS]), cost
    choice = answer.get("choice")
    if answer.get("type") != "choice" or choice not in block["kinds"]:
        return Read(**tokens, state="invalid", model=served,
                    detail=f"not one of the kinds: {str(answer)[:_DETAIL_CHARS]}"), cost
    conf = answer.get("confidence")
    conf = float(conf) if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None
    return Read(**tokens, state="answered", kind=choice, confidence=conf, model=served), cost


def _today(now: datetime) -> tuple[float, int, bool]:
    """(dollars recorded today for this stage, calls today OpenRouter did not price,
    whether the shared table could be read), over EVERY machine's rows: the shared
    table and this machine's file, merged (`spend_ledger.read_everywhere`). The file
    alone starts empty on each fresh GitHub runner, so a second run the same day would
    see $0 and spend the cap again: an unreadable table means the cap CANNOT BE
    CHECKED, and `run` asks nothing (review 2026-12-11; it was read as $0)."""
    from judge import spend_ledger

    start = spend_ledger.day_start(now)
    rows, readable = spend_ledger.read_everywhere()
    calls = [c for c in rows if c.stage == spend_ledger.STAGE_IAI_KIND and c.at >= start]
    return sum(c.usd for c in calls), sum(1 for c in calls if c.unpriced), readable


def candidates(conn, *, since: datetime, until: datetime | None = None,
               retry_since: datetime | None = None) -> list[tuple]:
    """Kept AI Watch posts, text not cleared, to ask: `(id, title, body, media_text,
    content_type, retry)`. This run's posts first, newest first; then the retries.

    THE RUN'S OWN NEW POSTS, NEVER THE BACKLOG (Parvathi, 2026-12-09; 2026-12-14):
    posts this run STORED FIRST - `first_seen_at` at or after `since`. A post an
    earlier run stored and this run's overlapping read (`watch.lookback_days`) or a
    slow subreddit's newest page returns again is NOT this run's: between 2026-12-10
    and 2026-12-14 it was (`last_seen_at`, so a post first stored by the keyword run
    was asked), and on the shared database that would have asked every older post a
    watch list returned again, stored long before stage 7 existed. The keyword run is
    off now (#747), so nothing it covered is lost. With `until`, the window of a
    finished run: stored in it first. A post not
    asked yet or asked without an answer that can pass (`RETRY_STATES`); never one
    answered, refused or answered off-list. `since` has no default (rule 12): a
    missing window must not quietly become "everything".

    AI WATCH'S OWN DEFINITION (2026-12-10): the posts `judge/industry_ai/view.py`
    `WATCH_ARM` puts on AI Watch. Since iai-20 (2026-12-15) that is any post a watch
    list found, whether or not a keyword query found it too: AI Watch is the only post
    pipeline, and the keyword search saves no posts. (From 2026-12-10 until then it was
    General AI or found by watch lists only.)

    RETRIES (`retry_since`, 2026-12-10): a post asked before with no answer for a
    reason that can pass, first stored at or after `retry_since`, whether or not this
    run saw it. Bounded by the post's age, not by when it was asked, so a post that
    fails every time stops being asked once it is `retry_days` old."""
    from judge.industry_ai.view import WATCH_ARM

    params: dict[str, Any] = {"since": since, "until": until, "retry_since": retry_since,
                              "retry": list(RETRY_STATES)}
    if until is None:
        this_run = "i.first_seen_at >= %(since)s"
    else:
        this_run = "(i.first_seen_at >= %(since)s AND i.first_seen_at <= %(until)s)"
    if retry_since is not None:
        # A POST ASKED BEFORE WITHOUT AN ANSWER is asked again only while it is under
        # `retry_days` old, even when a watched source keeps returning it (review
        # 2026-12-11: it was asked, and billed, every run until the watch window
        # dropped it).
        this_run = f"({this_run} AND (k.state IS NULL OR i.first_seen_at >= %(retry_since)s))"
        # A POST NEVER ASKED - stage 7 stopped part-way, was off, or had no table yet -
        # is a retry too, under the same age limit (review 2026-12-11: it was asked
        # only while still in its own run's window, so a crash lost every post after
        # it). Only posts first stored after stage 7 first answered: never the backlog.
        # AND ONLY WHEN THE RUN THAT STORED IT DID NOT FINISH STAGE 7 (2026-12-14
        # review): a run whose stage 7 `ran` wrote a row for every post it was to ask,
        # so a post with none was not its to ask - dropped then, or off AI Watch - and
        # a later `--relabel` that keeps it must not make Jev ask an older post.
        retry = ("i.first_seen_at >= %(retry_since)s AND (k.state IS NOT NULL OR "
                 "(i.first_seen_at >= (SELECT min(read_at) FROM iai_kind_read) "
                 "AND NOT EXISTS (SELECT 1 FROM iai_run r WHERE r.id = i.first_run_id "
                 "AND r.counts -> 'kind_read' ->> 'status' = 'ran')))")
    else:
        retry = "false"
    return conn.execute(
        "SELECT i.id, i.title, i.body, i.media_text, i.content_type, "
        f"NOT coalesce({this_run}, false) AS retry "
        "FROM iai_item i LEFT JOIN iai_kind_read k ON k.item_id = i.id "
        "WHERE i.verdict = 'kept' AND i.text_cleared_at IS NULL "
        f"AND {WATCH_ARM} "
        "AND (k.state IS NULL OR k.state = ANY(%(retry)s)) "
        f"AND ({this_run} OR {retry}) "
        "ORDER BY retry, i.created_at DESC NULLS LAST, i.id",
        params,
    ).fetchall()


def _write(conn, item_id: str, read: Read, code_type: str | None, *,
           pipeline_version: str, run_id: str) -> None:
    conn.execute(
        "INSERT INTO iai_kind_read (item_id, state, kind, confidence, model, detail, "
        "code_type, pipeline_version, run_id, read_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now()) "
        "ON CONFLICT (item_id) DO UPDATE SET state = EXCLUDED.state, kind = EXCLUDED.kind, "
        "confidence = EXCLUDED.confidence, model = EXCLUDED.model, detail = EXCLUDED.detail, "
        "code_type = EXCLUDED.code_type, pipeline_version = EXCLUDED.pipeline_version, "
        "run_id = EXCLUDED.run_id, read_at = now() "
        "WHERE iai_kind_read.state <> 'answered'",
        (item_id, read.state, read.kind, read.confidence, read.model, read.detail,
         code_type, pipeline_version, run_id))


def log_path() -> Path:
    raw = os.getenv(LOG_PATH_ENV)
    return Path(raw) if raw and raw.strip() else DEFAULT_LOG_PATH


def write_log(summary: dict) -> None:
    """Append one run's summary to the run log. A write failure is swallowed, as the
    spend ledger's is: losing a log line must not lose a run whose answers are stored."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(summary, sort_keys=True) + "\n")
    except OSError:
        pass


def read_log(limit: int = 20) -> list[dict]:
    """This machine's run log, newest first."""
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
        if len(out) >= limit:
            break
    return out


def _sum(values) -> int | None:
    """A total of reported counts; None when NONE was reported (rule 6), never 0."""
    got = [v for v in values if v is not None]
    return sum(got) if got else None


def _flush(conn, pending: list) -> None:
    """Commit the answers, then send the batch's spend rows to the shared table in one
    connection (they are already in this machine's ledger file)."""
    from judge import spend_ledger

    conn.commit()
    if pending:
        spend_ledger.append_to_database(list(pending))
        pending.clear()


def run(conn, *, run_id: str, pipeline_version: str, since: datetime,
        until: datetime | None = None, retry: bool = True, block: dict | None = None,
        now: datetime | None = None, ask_one=ask, log: bool = True,
        clock=time.monotonic) -> dict[str, Any]:
    """Ask every candidate, within the cap, the budget and the run's limits, and
    return the run's summary - which is also appended to the run log. `status` says
    what happened: `off` (`kind_read.enabled` is false: nothing asked, nothing
    written), `no_table` (its migration is not applied: nothing asked) or `ran`.

    `retry` adds the posts asked before without an answer that can pass, up to
    `retry_days` old (the scheduled run; `--kind-read RUN_ID` reads one run only).

    THE RUN STOPS ASKING (2026-12-10) after `stop_after_failures` failed calls in a
    row - an outage would otherwise wait `timeout_seconds` on every post left, past
    the job's time limit - or after `max_minutes`. Each post it did not ask is stored
    as `stopped` with the reason, never skipped silently, and the next run asks it."""
    block = block or load()
    now = now or datetime.now(UTC)
    summary: dict[str, Any] = {
        "run_id": run_id, "started_at": now.isoformat(), "model": block["model"],
        "pipeline_version": pipeline_version, "status": "off", "states": {},
        # WHICH POSTS (2026-12-09): those this run harvested, plus retries.
        "since": since.isoformat(), "until": until.isoformat() if until else None,
    }
    if not block["enabled"]:
        if log:
            write_log({**summary, "finished_at": datetime.now(UTC).isoformat()})
        return summary
    if conn.execute("SELECT to_regclass('iai_kind_read')").fetchone()[0] is None:
        # SWITCHED ON BEFORE ITS MIGRATION RAN (20261209T1300_iai_kind_read.sql): ask
        # nothing, rather than pay for answers there is nowhere to store.
        summary["status"] = "no_table"
        if log:
            write_log({**summary, "finished_at": datetime.now(UTC).isoformat()})
        return summary
    spent_before, unpriced, readable = _today(now)
    budget_unreadable = (None if readable else
                         "the shared spend table could not be read, so the cap cannot "
                         "be checked")
    spent = spent_before
    counts = dict.fromkeys(STATES, 0)
    reads: list[Read] = []
    costs: list[float | None] = []
    pending: list = []
    budget_stop = budget_unreadable
    halt = None
    failures_in_a_row = 0
    started = clock()
    retry_since = (now - timedelta(days=block["retry_days"])) if retry else None
    todo = candidates(conn, since=since, until=until, retry_since=retry_since)
    try:
        for n, (item_id, title, body, media_text, code_type, _retry) in enumerate(todo):
            if halt is None and failures_in_a_row >= block["stop_after_failures"]:
                halt = (f"{failures_in_a_row} calls in a row failed "
                        f"(kind_read.stop_after_failures)")
            if halt is None and clock() - started >= block["max_minutes"] * 60:
                halt = f"ran {block['max_minutes']} minutes (kind_read.max_minutes)"
            if n >= block["max_per_run"]:
                read = Read("over_cap",
                            detail=f"over kind_read.max_per_run ({block['max_per_run']})")
            elif halt:
                read = Read("stopped", detail=f"not asked: {halt}")
            elif budget_stop or unpriced or spent >= block["daily_budget_usd"]:
                budget_stop = budget_stop or (
                    "a call today was unpriced, so the cap cannot be checked" if unpriced
                    else f"today's spend ${spent:.4f} reached ${block['daily_budget_usd']}")
                read = Read("over_budget", detail=budget_stop)
            else:
                read, cost = ask_one(post_text(title, body, media_text, block["max_chars"]),
                                     block, run_id=run_id, pending=pending)
                reads.append(read)
                costs.append(cost)
                # UNPRICED: a call billed (usage came back) with no cost, or an answer
                # with no usage at all (rule 6). A failed call that returned nothing
                # was never billed.
                if cost is None and (read.state != "failed" or read.input_tokens is not None):
                    unpriced += 1
                spent += cost or 0.0
                failures_in_a_row = failures_in_a_row + 1 if read.state == "failed" else 0
            _write(conn, item_id, read, code_type, pipeline_version=pipeline_version,
                   run_id=run_id)
            counts[read.state] += 1
            if (n + 1) % COMMIT_EVERY == 0:
                # A long run of network calls in one transaction loses every answer to
                # one failure; committed in batches, an answer already paid for is kept.
                _flush(conn, pending)
        _flush(conn, pending)
    finally:
        # Spend is never left unsent because the run raised: the rows are already in
        # the ledger file, and this puts them in the shared table every cap reads.
        if pending:
            from judge import spend_ledger

            spend_ledger.append_to_database(list(pending))
            pending.clear()
    priced = [c for c in costs if c is not None]
    summary.update(
        status="ran",
        finished_at=datetime.now(UTC).isoformat(),
        candidates=len(todo),
        retried=sum(1 for row in todo if row[5]),
        calls=len(reads),
        states={k: v for k, v in counts.items() if v},
        kinds={k: sum(1 for r in reads if r.kind == k) for k in block["kinds"]
               if any(r.kind == k for r in reads)},
        input_tokens=_sum(r.input_tokens for r in reads),
        output_tokens=_sum(r.output_tokens for r in reads),
        cached_tokens=_sum(r.cached_tokens for r in reads),
        # What OpenRouter reported for this run's calls; `unpriced_calls` says how many
        # reported nothing, so the figure is a floor when that is above 0 (rule 6).
        usd=round(sum(priced), 8),
        unpriced_calls=len(costs) - len(priced),
        spent_today_before=round(spent_before, 8),
        daily_budget_usd=block["daily_budget_usd"],
        stopped="; ".join(x for x in (halt, budget_stop) if x) or None,
        # HOW MANY OF THIS RUN'S ANSWERS THE HIDE RULE NAMES (Anooj's review of #820):
        # the person reading the run's note learns when Admin has new posts to read. Of
        # `answered` (this run's own answers); `decides` says hidden or only listed.
        answered=sum(1 for r in reads if r.state == "answered"),
        hidden=sum(1 for r in reads if r.state == "answered"
                   and r.kind in block["hide"]["kinds"]
                   and r.confidence is not None
                   and r.confidence >= float(block["hide"]["min_confidence"])),
        decides=decides(block),
    )
    if log:
        write_log(summary)
    return summary
