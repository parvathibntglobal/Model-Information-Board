"""A call no model answered because of our own limits leaves its videos WAITING
(src/services/llm_waiting.py; #795 review, point 4).

For each place the team's code asks for a selection: refuse the call (the gate
at its cap, or by hand with no reply), check that nothing is written for the
video and that it is listed; then run again and check that the video is picked
up, decided by the model, and taken off the list. A model ERROR keeps the
team's own fallback.

No database and no network. The Home and multi-signal tests run the team's
real run functions against fakes for the database and the model. The
Subscriptions first round and the keyword search need a browser or RapidAPI to
run whole, so their two pieces are tested here, the shared chunk loop
(`ask_in_chunks`) and the rejoin query (`still_new`), and a source check pins
that both collectors use them under their own step names.
"""

import contextlib
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from src.services import llm_waiting

CAP = "lane model gate: today's 400 calls have reached LANE_LLM_MAX_CALLS_PER_DAY 400"
LANE = Path(__file__).resolve().parents[2]


@pytest.fixture
def waiting(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_waiting, "WAIT_DIR", tmp_path / "llm_waiting")
    return llm_waiting


def _refused(*_args, **_kw):
    """What a model call does when the gate refuses it: notes, then fails."""
    llm_waiting.note_not_answered(CAP)
    raise RuntimeError("LLM returned 503")


# --- the list ---------------------------------------------------------------


def test_listed_until_decided_never_dropped(waiting):
    assert waiting.add("home", ["a", "b"], CAP) == 2
    waiting.add("home", ["a"], CAP)
    assert waiting.ids("home") == ["a", "b"]
    data = waiting._read()["home"]
    assert data["a"]["times"] == 2 and data["b"]["times"] == 1 and data["a"]["why"] == CAP
    assert waiting.done("home", ["a"]) == 1
    assert waiting.ids("home") == ["b"]
    assert waiting.counts() == {"home": 1, "subscriptions": 0, "multi_signal": 0, "keywords": 0}


def test_an_unknown_step_is_refused(waiting):
    with pytest.raises(ValueError):
        waiting.add("homepage", ["a"], CAP)


@pytest.mark.parametrize("text", ["{not json", "[]", '{"home": ["a"]}', '{"home": {"a": 1}}'])
def test_a_damaged_list_is_never_read_as_empty(waiting, text):
    waiting.WAIT_DIR.mkdir(parents=True)
    path = waiting.WAIT_DIR / "waiting.json"
    path.write_text(text, encoding="utf-8")
    for read in (lambda: waiting.ids("home"), waiting.counts,
                 lambda: waiting.add("home", ["b"], CAP), lambda: waiting.done("home", ["a"])):
        with pytest.raises(waiting.WaitingListDamaged):
            read()
    assert path.read_text(encoding="utf-8") == text  # left where it is, not overwritten
    assert "list damaged" in waiting.summary_line()


def test_the_run_moves_a_damaged_list_aside_and_stops(waiting, capsys):
    import port.run_job as run_job

    assert run_job.waiting_list_check() is True  # no list yet: go ahead
    waiting.WAIT_DIR.mkdir(parents=True)
    (waiting.WAIT_DIR / "waiting.json").write_text("{not json", encoding="utf-8")
    assert run_job.waiting_list_check() is False
    aside = list(waiting.WAIT_DIR.glob("waiting.damaged-*.json"))
    assert len(aside) == 1 and aside[0].read_text(encoding="utf-8") == "{not json"
    out = capsys.readouterr().out
    assert "WAITING LIST DAMAGED" in out and str(aside[0]) in out
    assert run_job.waiting_list_check() is True  # the next run starts an empty list
    assert waiting.ids("home") == []


def test_every_run_prints_the_waiting_counts_by_step(waiting, capsys):
    import port.run_job as run_job

    waiting.add("home", ["a", "b"], CAP)
    waiting.add("keywords", ["c"], CAP)
    run_job.print_waiting()
    assert capsys.readouterr().out.strip() == (
        "waiting for a model: 3 videos (home 2, subscriptions 0, multi_signal 0, keywords 1)")
    source = (LANE / "port" / "run_job.py").read_text(encoding="utf-8")
    assert source.rstrip().endswith("print_waiting()\n    sys.exit(rc)")


# --- the signal -------------------------------------------------------------


def test_the_signal_is_per_thread(waiting):
    m = waiting.mark()
    t = threading.Thread(target=waiting.note_not_answered, args=("other thread",))
    t.start()
    t.join()
    assert waiting.not_answered_since(m) is None
    waiting.note_not_answered(CAP)
    assert waiting.not_answered_since(m) == CAP


def test_the_gate_s_refusal_and_by_hand_s_no_reply_both_signal(waiting, tmp_path, monkeypatch):
    from src.services import llm_by_hand, llm_gate

    monkeypatch.setattr(llm_gate, "LOG_DIR", tmp_path / "gate")
    m = waiting.mark()
    llm_gate.record_refused("m", "c", "cap")
    assert "lane model gate" in waiting.not_answered_since(m)

    monkeypatch.setattr(llm_by_hand, "ACTIVE", True)
    monkeypatch.setattr(llm_by_hand, "PACK", tmp_path / "pack")
    monkeypatch.setenv("LLM_BY_HAND_WAIT_SECONDS", "0")
    m = waiting.mark()
    status, _ = llm_by_hand._answer(
        "POST", "https://openrouter.ai/api/v1/chat/completions",
        b'{"model": "claude-code-by-hand", "messages": [{"role": "user", "content": "x"}]}', "")
    assert status == 503 and "no reply" in waiting.not_answered_since(m)


# --- the shared chunk loop (Subscriptions round 1, keyword search) -----------


def test_ask_in_chunks_waits_on_a_refusal_and_keeps_the_team_s_path_on_an_error(waiting):
    items = [{"videoId": v} for v in ("a", "b", "c", "d", "e", "f")]
    errors = []

    def ask(chunk):
        first = chunk[0]["videoId"]
        if first == "a":
            return [{"videoId": "a", "status": "SELECTED"}, {"videoId": "b", "status": "SKIPPED"}]
        if first == "c":
            _refused()
        raise ValueError("a bad answer from the model")

    decisions, wait = waiting.ask_in_chunks(ask, items, 2, on_error=lambda n, e: errors.append(n))
    assert [d["videoId"] for d in decisions] == ["a", "b"]
    assert wait == {"c": CAP, "d": CAP}  # refused: waiting
    # both failures logged, as the team's loop did; "e", "f" are not waiting
    assert errors == [1, 2]


class _Cursor:
    def __init__(self, rows, cols):
        self.rows, self.description = rows, [(c,) for c in cols]

    def execute(self, sql, params):
        self.params = params

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def __init__(self, rows, cols):
        self.cur = _Cursor(rows, cols)

    def cursor(self, **_kw):
        return self.cur


def test_still_new_rejoins_the_waiting_and_drops_the_decided(waiting):
    waiting.add("keywords", ["new", "decided", "old"], CAP)
    # list "old" a day earlier, so "oldest first" is tested, not the id tie-break
    data = waiting._read()
    data["keywords"]["old"]["since"] = "2026-12-16T00:00:00+00:00"
    waiting._write(data)
    cols = ["yt_video_id", "title", "description", "duration_sec", "view_count", "watch_url"]
    conn = _Conn([("new", "N", "", 900, 5, None), ("old", "O", "", 1200, 9, None)], cols)
    rows = waiting.still_new(conn, "keywords", exclude=["seen-this-run"])
    assert [r["yt_video_id"] for r in rows] == ["old", "new"]  # oldest first
    assert conn.cur.params == (["old", "decided", "new"],)  # oldest, then ties by id
    assert waiting.ids("keywords") == ["old", "new"]  # "decided" is no longer NEW: off the list


def test_subscriptions_and_keywords_use_the_loop_and_the_rejoin():
    subs = (LANE / "src" / "subscription_feed_collector.py").read_text(encoding="utf-8")
    kw = (LANE / "src" / "services" / "rapidapi_search_client.py").read_text(encoding="utf-8")
    for src, step in ((subs, "subscriptions"), (kw, "keywords")):
        assert "ask_in_chunks(" in src
        assert 'still_new(' in src and f'"{step}"' in src
        assert f'add("{step}"' in src and f'done("{step}"' in src


# --- multi-signal (Subscriptions round 3): the team's real run function -----


@pytest.fixture
def multi_signal(waiting, monkeypatch):
    from src.agents import lane_rules
    from src.agents import multi_signal_selection_agent as ms
    from src.scoring import user_interest, virality

    db = {}
    def unscored(limit, status_filter, recent_hours, video_ids):
        return [dict(db[v], yt_video_id=v) for v in (video_ids or []) if v in db][:limit]

    monkeypatch.setattr(ms, "fetch_unscored_videos", unscored)
    monkeypatch.setattr(ms, "build_llm_payload",
                        lambda chunk, pre: [{"videoId": v["yt_video_id"]} for v in chunk])
    monkeypatch.setattr(ms, "_load_prompt", lambda: "prompt")
    written = []
    monkeypatch.setattr(ms, "persist_scores", lambda results: written.extend(results))
    monkeypatch.setattr(virality, "score_video_row", lambda v: 0.0)
    monkeypatch.setattr(user_interest, "score_video_row", lambda v, interests=None: 0.0)
    monkeypatch.setattr(user_interest, "get_cached_interests", lambda: [])
    monkeypatch.setattr(user_interest, "clear_cache", lambda: None)
    monkeypatch.setattr(lane_rules, "apply_age_decay", lambda r, m: 0)
    monkeypatch.setattr(lane_rules, "skip_news_channels", lambda r, m: 0)
    monkeypatch.setattr(lane_rules, "home_needs_ai", lambda r, m: {"skipped": 0, "unknown": 0})
    monkeypatch.setattr(lane_rules, "apply_podcast_priority",
                        lambda r, m: {"raised": 0, "unknown": 0})
    monkeypatch.setattr(lane_rules, "run_duplicate_resolution", lambda: {"groups": 0, "dropped": 0})
    return ms, db, written


def _row(**kw):
    base = {"title": "t", "status": "SELECTED", "selection_status": "SELECTED",
            "channel_trust_tag": "unknown", "channel_score": 0, "published_at": None}
    return {**base, **kw}


def test_multi_signal_refused_writes_nothing_then_the_next_run_scores_it(multi_signal, monkeypatch):
    ms, db, written = multi_signal
    db["v1"] = _row()
    db["v2"] = _row()

    monkeypatch.setattr(ms, "call_llm", _refused)
    out = ms.run_multi_signal_selection(limit=1, video_ids=["v1"], recent_hours=0)
    assert written == [] and out["waiting"] == 1  # no score, no status
    assert llm_waiting.ids("multi_signal") == ["v1"]

    def answer(prompt, payload):
        return [{"videoId": p["videoId"], "status": "SKIPPED", "scores": {"ai_relevance": 2},
                 "reason": "not about AI", "rationale": "model", "format": "other"}
                for p in payload]

    monkeypatch.setattr(ms, "call_llm", answer)
    ms.run_multi_signal_selection(limit=1, video_ids=["v2"], recent_hours=0)
    assert sorted(r["yt_video_id"] for r in written) == ["v1", "v2"]  # v1 rejoined
    assert all(r["rationale"] == "model" for r in written)
    assert llm_waiting.ids("multi_signal") == []


def test_multi_signal_model_error_keeps_the_team_s_fallback(multi_signal, monkeypatch):
    ms, db, written = multi_signal
    db["v1"] = _row()

    def broken(prompt, payload):
        raise RuntimeError("LLM returned 500")

    monkeypatch.setattr(ms, "call_llm", broken)
    monkeypatch.setattr("src.scoring.importance.compute_importance_score",
                        lambda v, user_interests=None: {"status_recommendation": "SKIPPED",
                                                        "importance_score": 10.0, "reason": "code"})
    ms.run_multi_signal_selection(limit=1, video_ids=["v1"], recent_hours=0)
    assert [r["final_status"] for r in written] == ["SKIPPED"]
    assert llm_waiting.ids("multi_signal") == []


# --- Home: the team's real run function ---------------------------------------


class _HomeCursor:
    def __init__(self, db):
        self.db, self.rows = db, []

    def execute(self, sql, params=None):
        from src.agents import home_recommendation_selection_agent as home

        self.rows = []
        if sql == home.WAITING_HOME_ROWS_SQL:
            self.rows = [dict(self.db[v], yt_video_id=v) for v in params[0]
                         if v in self.db and self.db[v]["current_status"] == "NEW"]

    def fetchone(self):
        return None

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _HomeConn:
    def __init__(self, db):
        self.db = db

    def cursor(self, **_kw):
        return _HomeCursor(self.db)


@pytest.fixture
def home(waiting, monkeypatch):
    from src.agents import home_recommendation_selection_agent as home

    db = {}
    new_this_run = []
    updates = []

    class _Storage:
        def __init__(self, *_a):
            pass

        def update_video_selection_with_score(self, rows, record_selection=True):
            updates.append((list(rows), record_selection))

        def close(self):
            pass

    monkeypatch.setenv("CURRENT_JOB_ID", "00000000-0000-0000-0000-000000000001")
    monkeypatch.setattr(home, "POSTGRES_URL", "postgresql://example_user@example.invalid/lane")
    monkeypatch.setattr(home, "get_bg_connection", lambda: contextlib.nullcontext(_HomeConn(db)))
    monkeypatch.setattr(home, "fetch_new_home_run_items_for_job_by_created_at",
                        lambda conn, run_id, started:
                            [dict(db[v], yt_video_id=v) for v in new_this_run])
    monkeypatch.setattr(home, "fetch_home_run_items_for_job_since",
                        lambda conn, run_id, started: [])
    monkeypatch.setattr(home, "get_setting_value", lambda key, default=None: default)
    monkeypatch.setattr(home, "_get_openrouter_key", lambda: "key")
    monkeypatch.setattr(home, "OPENROUTER_MODEL", "deepseek/deepseek-v4-flash")
    monkeypatch.setattr(home, "load_prompt", lambda: "prompt")
    monkeypatch.setattr(home, "_log_discovery_jsonl", lambda *a, **k: None)
    monkeypatch.setattr(home, "log_agent_io", lambda *a, **k: None)
    monkeypatch.setattr(home, "PostgresStorage", _Storage)
    return home, db, new_this_run, updates


def _home_row():
    return {"rank_position": 1, "title": "An AI talk", "description": "", "language": "en",
            "duration_sec": 1800, "yt_channel_id": "UC1", "view_count": 100, "like_count": 1,
            "comment_count": 0, "published_at": datetime(2026, 12, 16, tzinfo=UTC),
            "current_status": "NEW", "context": {}, "raw_payload": {}, "watch_url": None,
            "channel_type": "unknown"}


def test_home_refused_writes_nothing_then_the_next_run_decides_it(home, monkeypatch):
    mod, db, new_this_run, updates = home
    db["vidA0000000"] = _home_row()
    new_this_run.append("vidA0000000")
    calls = []

    def refused(prompt, chunk):
        calls.append(len(chunk))
        _refused()

    monkeypatch.setattr(mod, "call_llm", refused)
    mod.run_home_selection_agent(None)
    assert updates == []  # no fallback, no force-fill: nothing written
    assert calls == [1]  # not split and retried, not asked again in the coverage retry
    assert llm_waiting.ids("home") == ["vidA0000000"]

    # next run: Home does not show the video again; it rejoins from the list
    new_this_run.clear()
    monkeypatch.setattr(mod, "call_llm", lambda prompt, chunk: [
        {"videoId": c["videoId"], "status": "SKIPPED", "skip_reason": "Not about AI.",
         "relevanceScore": 2, "rationale": "the model's reason"} for c in chunk])
    mod.run_home_selection_agent(None)
    (rows, recorded), = updates
    assert [(r[0], r[1]) for r in rows] == [("vidA0000000", "SKIPPED")]
    assert rows[0][5] == "the model's reason" and recorded is True  # the model's, recorded
    assert llm_waiting.ids("home") == []


def test_home_model_error_keeps_the_team_s_fallback(home, monkeypatch):
    mod, db, new_this_run, updates = home
    db["vidB0000000"] = _home_row()
    new_this_run.append("vidB0000000")

    def broken(prompt, chunk):
        raise RuntimeError("500 Server Error")

    monkeypatch.setattr(mod, "call_llm", broken)
    mod.run_home_selection_agent(None)
    (rows, recorded), = updates
    assert rows[0][0] == "vidB0000000" and recorded is False  # the team's fallback, not recorded
    assert llm_waiting.ids("home") == []
