"""Stage 7, shadow (judge/industry_ai/kind_read.py; iai-17, 2026-12-09/10): Jev's "what
kind of post is this?" for kept AI Watch posts.

No call leaves the machine: `ask` gets a fake `post`, `run` a fake `ask_one`, and the
spend ledger is replaced, so nothing is billed or written to a real ledger. What they pin:
  * the contract block is checked with no defaults, and `affects_labels: true` is refused;
  * one call's answer counts only when the model asked for served it and the choice is
    on the list; anything else is stored with its reason, and spend is recorded first;
  * WHICH POSTS: kept AI Watch posts (`view.WATCH_ARM`) the run stored first
    (`first_seen_at`), never the backlog nor an older post found again; then retries
    of posts with no answer that can pass, while under `retry_days` old; never a post
    answered, refused or off-list;
  * the run stops asking after `stop_after_failures` failed calls in a row or
    `max_minutes`, storing the rest `stopped`; the cap and the budget hold;
  * spend rows reach the shared table in batches, and are sent even when the run raises.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from collect.industry_ai.rules import Item
from judge.industry_ai import kind_read

NOW = datetime.now(UTC)
WATCH_KEY = "watch:reddit:r/ClaudeAI"
KEYWORD_KEY = "iai:marketing:reddit:q"


# --- the contract block ----------------------------------------------------------------

def _contract_with(tmp_path: Path, **changes) -> Path:
    raw = yaml.safe_load(kind_read.CONTRACT.read_text(encoding="utf-8"))
    for key, value in changes.items():
        if value is ...:
            del raw["kind_read"][key]
        else:
            raw["kind_read"][key] = value
    p = tmp_path / "industry_ai.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return p


def test_the_shipped_block_loads():
    block = kind_read.load()
    # IT DECIDES since 2026-12-21 (Parvathi; Anooj's four conditions, #760). If this
    # fails, the contract was switched back to shadow: the hide rule only lists then.
    assert block["affects_labels"] is True and kind_read.decides(block)
    assert block["hide"]["min_confidence"] == 0.9 and block["hide"]["kinds"] == ["selling"]
    assert block["stop_after_failures"] > 0 and block["max_minutes"] > 0
    assert block["retry_days"] > 0
    assert set(block["hide"]["kinds"]) <= set(block["kinds"])


@pytest.mark.parametrize("changes, words", [
    ({"affects_labels": "yes"}, "true or false"),
    # THE THRESHOLD IS THE CONTRACT'S, WITH NO DEFAULT IN CODE (Anooj's condition 4): a
    # block without a complete hide rule is refused, with `affects_labels` on or off.
    ({"hide": ...}, "missing"),
    ({"affects_labels": False, "hide": ...}, "missing"),
    ({"hide": {"kinds": ["selling"]}}, "must name exactly"),
    ({"affects_labels": True, "hide": {"kinds": ["selling"]}}, "must name exactly"),
    ({"hide": {"kinds": ["selling"], "min_confidence": 0}}, "min_confidence"),
    ({"retry_days": ...}, "missing"),
    ({"stop_after_failures": 0}, "positive whole number"),
    ({"max_minutes": True}, "positive whole number"),
    ({"hide": {"kinds": ["no_such_kind"], "min_confidence": 0.9}}, "hide.kinds"),
    ({"hide": {"kinds": ["selling"], "min_confidence": 1.5}}, "min_confidence"),
    ({"endpoint": "http://openrouter.ai/x"}, "https"),
    ({"daily_budget_usd": float("nan")}, "positive number"),
    ({"daily_budget_usd": float("inf")}, "positive number"),
    ({"hide": {"kinds": [["selling"]], "min_confidence": 0.9}}, "hide.kinds"),
])
def test_a_wrong_block_is_refused(tmp_path, changes, words):
    with pytest.raises(kind_read.KindReadConfigError, match=words):
        kind_read.load(_contract_with(tmp_path, **changes))


@pytest.mark.parametrize("changes, decides", [
    ({}, True),
    ({"affects_labels": False}, False),
    # `enabled: false` stops every call, so no stored answer is read as a decision.
    ({"enabled": False}, False),
    ({"enabled": False, "affects_labels": False}, False),
])
def test_jev_decides_only_when_it_is_on_and_allowed_to(tmp_path, changes, decides):
    assert kind_read.decides(kind_read.load(_contract_with(tmp_path, **changes))) is decides


def test_the_parsed_contract_is_a_copy_and_rereads_an_edit(tmp_path):
    p = _contract_with(tmp_path)
    first = kind_read.read_contract(p)
    first["kind_read"]["model"] = "changed by a caller"
    assert kind_read.read_contract(p)["kind_read"]["model"] != "changed by a caller"
    edited = _contract_with(tmp_path, max_per_run=7)
    assert kind_read.load(edited)["max_per_run"] == 7


# --- one call ----------------------------------------------------------------------------

class _Resp:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


@pytest.fixture
def ledger(monkeypatch):
    """Every spend row `ask` records, instead of a real ledger."""
    from judge import spend_ledger

    rows: list[dict] = []
    monkeypatch.setattr(spend_ledger, "record", lambda **kw: rows.append(kw) or kw)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    return rows


def _answer(block, choice="news", *, model=None, cost=0.00003, status=200, kind="choice"):
    usage = {"input_tokens": 700, "output_tokens": 5}
    if cost is not None:
        usage["cost"] = cost
    answer = {"type": kind, "choice": choice, "confidence": 0.93} if kind == "choice" \
        else {"type": "refusal", "reason": "cannot tell"}
    return _Resp(status, {"model": model or block["model"], "usage": usage,
                          "answers": {kind_read.QUESTION: answer}})


def test_an_answer_on_the_list_counts_and_its_spend_is_recorded(ledger):
    block = kind_read.load()
    read, cost = kind_read.ask("post", block, run_id="r1", post=lambda *a, **k: _answer(block))
    assert (read.state, read.kind, read.confidence, cost) == ("answered", "news", 0.93, 0.00003)
    assert ledger and ledger[0]["reported_usd"] == 0.00003 and ledger[0]["to_database"] is True


@pytest.mark.parametrize("resp, state", [
    (lambda b: _answer(b, model="someone/else-1"), "invalid"),
    (lambda b: _answer(b, choice="not_a_kind"), "invalid"),
    (lambda b: _answer(b, kind="refusal"), "refusal"),
    (lambda b: _answer(b, status=500), "failed"),
])
def test_anything_else_is_stored_with_its_reason_and_still_billed(ledger, resp, state):
    block = kind_read.load()
    read, _ = kind_read.ask("post", block, run_id="r1", post=lambda *a, **k: resp(block))
    assert read.state == state and read.kind is None and read.detail
    assert len(ledger) == 1  # usage came back, so the call is a spend row


def test_no_key_asks_nothing(monkeypatch, ledger):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    called = []
    read, cost = kind_read.ask("post", kind_read.load(), run_id="r1",
                               post=lambda *a, **k: called.append(1))
    assert (read.state, cost, called, ledger) == ("failed", None, [], [])


def test_a_pending_list_holds_the_row_for_a_batch(ledger):
    block = kind_read.load()
    pending: list = []
    kind_read.ask("post", block, run_id="r1", post=lambda *a, **k: _answer(block),
                  pending=pending)
    assert ledger[0]["to_database"] is False and len(pending) == 1


def test_the_model_never_sees_picture_text():
    text = kind_read.post_text("Title", "Body", "caption", 2000)
    assert "Title" in text and "caption" in text
    assert "ocr" not in kind_read.post_text.__code__.co_varnames


# --- which posts, and the run --------------------------------------------------------------

@pytest.fixture
def conn(test_dsn):
    from collect.db import apply_schema, connect
    from tests.conftest import assert_disposable, assert_safe_target

    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        from collect.industry_ai import store

        store.start_run(connection, "iai-test", mode="harvest", domains=[],
                        platforms=["reddit"], pipeline_version="test")
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _store(conn, iid, keys, *, seen_days_ago=0, verdict="kept", flags=()):
    from collect.industry_ai import store

    platform, external = iid.split(":", 1)
    store.upsert_items(conn, [Item(
        id=iid, platform=platform, external_id=external, url=f"https://e.x/{iid}",
        title="", body=f"A post about ChatGPT ({iid}).", created_at=NOW - timedelta(days=1),
        author_id=f"a-{iid}", query_keys=set(keys))], run_id="iai-test")
    seen = NOW - timedelta(days=seen_days_ago)
    stage, reason = (None, None) if verdict == "kept" else ("filter", "spam")
    conn.execute("UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, "
                 "flags = %s, content_type = 'discussion', first_seen_at = %s, "
                 "last_seen_at = %s WHERE id = %s",
                 (verdict, stage, reason, list(flags), seen, seen, iid))


def _read(conn, iid, state, *, days_ago=0):
    kind = "news" if state == "answered" else None
    conn.execute("INSERT INTO iai_kind_read (item_id, state, kind, pipeline_version, run_id, "
                 "read_at) VALUES (%s, %s, %s, 'test', 'earlier', %s)",
                 (iid, state, kind, NOW - timedelta(days=days_ago)))


def _ids(rows):
    return [r[0] for r in rows]


@pytest.fixture
def run_start():
    return NOW - timedelta(hours=1)


def test_only_ai_watch_posts_this_run_harvested(conn, run_start):
    _store(conn, "reddit:t3_new", [WATCH_KEY])
    # A keyword query found it too: an AI Watch post since iai-20, flag or not.
    _store(conn, "reddit:t3_kw", [KEYWORD_KEY, WATCH_KEY])
    _store(conn, "reddit:t3_gen", [KEYWORD_KEY, WATCH_KEY], flags=["general_ai"])
    _store(conn, "reddit:t3_kwonly", [KEYWORD_KEY])  # the old keyword search's archive
    _store(conn, "reddit:t3_old", [WATCH_KEY], seen_days_ago=20)  # the backlog
    _store(conn, "reddit:t3_drop", [WATCH_KEY], verdict="dropped")
    got = _ids(kind_read.candidates(conn, since=run_start))
    assert sorted(got) == ["reddit:t3_gen", "reddit:t3_kw", "reddit:t3_new"]


def test_a_post_stored_earlier_and_found_again_is_not_this_runs(conn, run_start):
    # 2026-12-14: an older post a watch list returns again is not fresh, and was
    # never asked (stored before stage 7, or by the keyword run): Jev leaves it.
    _store(conn, "reddit:t3_refound", [WATCH_KEY], seen_days_ago=20)
    conn.execute("UPDATE iai_item SET last_seen_at = now() WHERE id = 'reddit:t3_refound'")
    assert _ids(kind_read.candidates(conn, since=run_start)) == []
    assert _ids(kind_read.candidates(conn, since=run_start,
                                     retry_since=NOW - timedelta(days=7))) == []


def test_an_answer_or_a_refusal_is_never_asked_again(conn, run_start):
    for iid, state in (("reddit:t3_a", "answered"), ("reddit:t3_r", "refusal"),
                       ("reddit:t3_i", "invalid"), ("reddit:t3_f", "failed")):
        _store(conn, iid, [WATCH_KEY])
        _read(conn, iid, state)
    assert _ids(kind_read.candidates(conn, since=run_start)) == ["reddit:t3_f"]


def test_retries_come_after_the_runs_own_posts_and_age_out(conn, run_start):
    _store(conn, "reddit:t3_mine", [WATCH_KEY])
    _store(conn, "reddit:t3_stopped", [WATCH_KEY], seen_days_ago=3)
    _read(conn, "reddit:t3_stopped", "stopped", days_ago=3)
    _store(conn, "reddit:t3_too_old", [WATCH_KEY], seen_days_ago=10)
    _read(conn, "reddit:t3_too_old", "failed", days_ago=1)
    # Stored before stage 7 first answered (3 days ago) and never asked: the backlog.
    _store(conn, "reddit:t3_never", [WATCH_KEY], seen_days_ago=5)
    # Stored after it and never asked (a run stopped part-way): asked again.
    _store(conn, "reddit:t3_missed", [WATCH_KEY], seen_days_ago=2)
    rows = kind_read.candidates(conn, since=run_start, retry_since=NOW - timedelta(days=7))
    assert sorted((r[0], r[5]) for r in rows) == [("reddit:t3_mine", False),
                                                  ("reddit:t3_missed", True),
                                                  ("reddit:t3_stopped", True)]


def test_a_post_its_own_runs_stage_7_passed_over_is_not_retried(conn, run_start):
    # 2026-12-14 review: dropped at its run (so not asked), kept by a later --relabel.
    # Its run's stage 7 ran and wrote a row for every post it was to ask, so this one
    # was not its to ask: Jev leaves it. A run whose stage 7 did not run still retries.
    from collect.industry_ai import store

    _store(conn, "reddit:t3_seed", [WATCH_KEY], seen_days_ago=6)
    _read(conn, "reddit:t3_seed", "answered", days_ago=6)  # stage 7 began 6 days ago
    store.start_run(conn, "iai-ran", mode="harvest", domains=[], platforms=["reddit"],
                    pipeline_version="t")
    conn.execute("""UPDATE iai_run SET counts = '{"kind_read": {"status": "ran"}}' """
                 "WHERE id = 'iai-ran'")
    _store(conn, "reddit:t3_passed_over", [WATCH_KEY], seen_days_ago=2)
    conn.execute("UPDATE iai_item SET first_run_id = 'iai-ran' "
                 "WHERE id = 'reddit:t3_passed_over'")
    _store(conn, "reddit:t3_crashed_run", [WATCH_KEY], seen_days_ago=2)
    rows = kind_read.candidates(conn, since=run_start, retry_since=NOW - timedelta(days=7))
    assert _ids(rows) == ["reddit:t3_crashed_run"]


def test_a_finished_runs_window_is_bounded(conn):
    _store(conn, "reddit:t3_in", [WATCH_KEY], seen_days_ago=2)
    _store(conn, "reddit:t3_after", [WATCH_KEY])
    rows = kind_read.candidates(conn, since=NOW - timedelta(days=3),
                                until=NOW - timedelta(days=1))
    assert _ids(rows) == ["reddit:t3_in"]


@pytest.fixture
def quiet(monkeypatch):
    """No ledger reads or writes; the batches `run` sends are collected instead."""
    from judge import spend_ledger

    sent: list[list] = []
    monkeypatch.setattr(kind_read, "_today", lambda now: (0.0, 0, True))
    monkeypatch.setattr(spend_ledger, "append_to_database", lambda calls: sent.append(calls))
    return sent


def _posts(conn, n):
    for i in range(n):
        _store(conn, f"reddit:t3_p{i:02d}", [WATCH_KEY])


def _states(conn):
    return dict(conn.execute("SELECT state, count(*) FROM iai_kind_read GROUP BY 1").fetchall())


def _block(**changes):
    return {**kind_read.load(), **changes}


def test_the_run_stops_after_failures_in_a_row(conn, quiet, run_start):
    _posts(conn, 12)
    calls = []

    def down(text, block, *, run_id, pending=None):
        calls.append(1)
        return kind_read.Read("failed", detail="HTTP 503"), None

    s = kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                      block=_block(stop_after_failures=3), ask_one=down, log=False)
    assert len(calls) == 3 and _states(conn) == {"failed": 3, "stopped": 9}
    assert "in a row failed" in s["stopped"]


def test_one_success_resets_the_failure_count(conn, quiet, run_start):
    _posts(conn, 6)
    answers = iter(["failed", "failed", "answered", "failed", "failed", "answered"])

    def flaky(text, block, *, run_id, pending=None):
        st = next(answers)
        return (kind_read.Read(st, kind="news" if st == "answered" else None,
                               model=block["model"]), 0.0)

    kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                  block=_block(stop_after_failures=3), ask_one=flaky, log=False)
    assert "stopped" not in _states(conn)


def test_the_run_stops_after_max_minutes(conn, quiet, run_start):
    _posts(conn, 5)
    ticks = iter(range(0, 10_000, 60))  # a minute a call
    ok = lambda text, block, *, run_id, pending=None: (  # noqa: E731
        kind_read.Read("answered", kind="news", model=block["model"]), 0.0)
    s = kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                      block=_block(max_minutes=2), ask_one=ok, log=False,
                      clock=lambda: next(ticks))
    # The clock is read at the start and before each post: 60 s, then 120 s = the limit.
    assert _states(conn) == {"answered": 1, "stopped": 4} and "minutes" in s["stopped"]


def test_the_cap_and_an_unpriced_call_hold(conn, quiet, run_start):
    _posts(conn, 5)
    unpriced = lambda text, block, *, run_id, pending=None: (  # noqa: E731
        kind_read.Read("answered", kind="news", model=block["model"]), None)
    kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                  block=_block(max_per_run=4), ask_one=unpriced, log=False)
    # One answer, then no call once it went unpriced; the fifth is over the cap.
    assert _states(conn) == {"answered": 1, "over_budget": 3, "over_cap": 1}


def test_the_run_says_how_many_of_its_answers_the_hide_rule_names(conn, quiet, run_start):
    """Anooj's review of #820: the run's note says how many answers the rule hides, so a
    person reading it knows when Admin has new posts. Of this run's own answers, at the
    floor or above, of a hide kind; `decides` says hidden or only listed."""
    _posts(conn, 4)
    answers = iter([("selling", 0.95), ("selling", 0.9), ("selling", 0.85), ("news", 0.99)])

    def ask(text, block, *, run_id, pending=None):
        kind, conf = next(answers)
        return kind_read.Read("answered", kind=kind, confidence=conf, model=block["model"]), 0.0

    s = kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start, ask_one=ask,
                      log=False)
    assert (s["answered"], s["hidden"], s["decides"]) == (4, 2, True)
    off = kind_read.run(conn, run_id="r2", pipeline_version="t", since=run_start,
                        block=_block(affects_labels=False), ask_one=ask, log=False)
    assert off["hidden"] == 0 and off["decides"] is False


def test_a_billed_failure_with_no_price_stops_spending(conn, quiet, run_start):
    _posts(conn, 3)
    billed = lambda text, block, *, run_id, pending=None: (  # noqa: E731
        kind_read.Read("failed", detail="HTTP 500", input_tokens=700), None)
    kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                  ask_one=billed, log=False)
    assert _states(conn) == {"failed": 1, "over_budget": 2}


def test_spend_rows_go_in_batches_and_survive_a_crash(conn, quiet, run_start, monkeypatch):
    _posts(conn, 3)
    monkeypatch.setattr(kind_read, "COMMIT_EVERY", 2)
    seen = []

    def billed(text, block, *, run_id, pending=None):
        seen.append(1)
        if len(seen) == 3:
            pending.append("row-3")
            raise RuntimeError("network fell over")
        pending.append(f"row-{len(seen)}")
        return kind_read.Read("answered", kind="news", model=block["model"]), 0.0

    with pytest.raises(RuntimeError):
        kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                      ask_one=billed, log=False)
    assert quiet == [["row-1", "row-2"], ["row-3"]]


def test_switched_off_asks_and_writes_nothing(conn, quiet, run_start):
    _posts(conn, 2)
    s = kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                      block=_block(enabled=False), ask_one=None, log=False)
    assert s["status"] == "off" and _states(conn) == {}



def test_a_billed_answer_with_no_usage_still_leaves_an_unpriced_row(ledger):
    block = kind_read.load()
    body = {"model": block["model"],
            "answers": {kind_read.QUESTION: {"type": "choice", "choice": "news"}}}
    read, cost = kind_read.ask("a post", block, run_id="r",
                               post=lambda *a, **k: _Resp(200, body))
    assert read.state == "answered" and cost is None
    assert len(ledger) == 1 and ledger[0]["reported_usd"] is None


def test_malformed_usage_never_raises_after_the_call_was_paid(ledger):
    block = kind_read.load()
    body = {"model": block["model"], "usage": {"input_tokens": "12.0", "cost": 0.00002},
            "answers": {kind_read.QUESTION: {"type": "choice", "choice": "news"}}}
    read, cost = kind_read.ask("a post", block, run_id="r",
                               post=lambda *a, **k: _Resp(200, body))
    assert read.state == "answered" and cost == 0.00002
    assert ledger[0]["input_tokens"] == 0


def test_an_unreadable_spend_table_asks_nothing(conn, quiet, run_start, monkeypatch):
    _posts(conn, 3)
    monkeypatch.setattr(kind_read, "_today", lambda now: (0.0, 0, False))
    calls = []

    def never(text, block, *, run_id, pending=None):
        calls.append(1)
        return kind_read.Read("answered", kind="news", model=block["model"]), 0.0

    kind_read.run(conn, run_id="r", pipeline_version="t", since=run_start,
                  ask_one=never, log=False)
    assert not calls and _states(conn) == {"over_budget": 3}


def test_a_failed_read_is_not_asked_again_once_too_old(conn, run_start):
    _store(conn, "reddit:t3_old_fail", [WATCH_KEY], seen_days_ago=10)
    _read(conn, "reddit:t3_old_fail", "failed", days_ago=1)
    # Found again by this run's harvest, but older than retry_days: not asked.
    conn.execute("UPDATE iai_item SET last_seen_at = now() WHERE id = 'reddit:t3_old_fail'")
    rows = kind_read.candidates(conn, since=run_start, retry_since=NOW - timedelta(days=7))
    assert _ids(rows) == []


def test_an_answer_of_exactly_the_floor_is_listed(conn):
    block = kind_read.load()
    _store(conn, "reddit:t3_floor", [WATCH_KEY])
    floor = float(block["hide"]["min_confidence"])
    conn.execute("INSERT INTO iai_kind_read (item_id, state, kind, confidence, "
                 "pipeline_version) VALUES ('reddit:t3_floor', 'answered', %s, %s, 't')",
                 (block["hide"]["kinds"][0], floor))
    pred, params = kind_read.would_hide_sql(block, "i.id")
    hit = conn.execute(f"SELECT count(*) FROM iai_item i WHERE {pred}", params).fetchone()[0]
    assert hit == 1
