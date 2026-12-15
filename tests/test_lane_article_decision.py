"""Approving and rejecting the YouTube lane's articles in the deployed Admin
(2026-12-15, PROPOSED, feat/lane-article-approvals).

A person's click is stored on the board (lane_article_decision), the lane applies
it at its next copy (scripts/sync_lane_admin.py, through port/article_review.py),
and the decision is closed with the article's new status or the error that
stopped it. These tests pin what the board refuses, what the page is told while
a decision waits, and that the sync closes each decision only on the lane's own
record of the change.
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import sys
from datetime import UTC, datetime

import psycopg
import pytest
from starlette.requests import Request

from judge import gate
from judge import lane_admin_copy as lc

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261214T1800_lane_admin_copy.sql", "20261215T1200_lane_article_decision.sql")]
COPY = {"read_at": "2026-12-15T06:00:00+00:00", "copied_at": "2026-12-15T06:00:05+00:00"}

from scripts import sync_lane_admin as sla  # noqa: E402


def got(payload: dict) -> dict:
    return {"payload": payload, "copy": COPY}


ARTICLES = got({
    "items": [{"article_id": 1, "status": "waiting", "title": "One", "yt_video_id": "a" * 11},
              {"article_id": 2, "status": "approved", "title": "Two", "yt_video_id": "b" * 11}],
    "texts": {"1": {"summary": "s", "key_takeaways": ["k"], "tags": None, "body": "## b"}},
})


# ------------------------------------------------------------- pure views


def test_the_list_carries_each_articles_decision_and_no_texts():
    out = lc.articles(ARTICLES, decisions={1: {"decision": "approve", "waiting": True}})
    assert [a["decision"] for a in out["items"]] == [{"decision": "approve", "waiting": True}, None]
    assert "texts" not in out


def test_one_article_comes_with_its_text():
    out = lc.article(ARTICLES, 1)
    assert out["item"]["title"] == "One" and out["text"]["body"] == "## b"


def test_an_article_the_copy_has_no_text_for_says_so_not_empty():
    # rule 4: an article copied without its text is "no text in this copy", never ""
    assert lc.article(ARTICLES, 2)["text"] is None
    assert lc.article(got({"items": [{"article_id": 3}]}), 3)["text"] is None


def test_an_article_not_in_the_copy_is_not_found():
    with pytest.raises(lc.NoCopy):
        lc.article(ARTICLES, 99)


@pytest.mark.parametrize("decision, by, note, known, match", [
    ("publish", "A", None, {1}, "decision must be"),
    ("approve", "  ", None, {1}, "your name"),
    ("approve", "A", "x" * (lc.NOTE_MAX + 1), {1}, "at most"),
    ("approve", "A", None, {2}, "not in the board's copy"),
    ("approve", "A", None, None, "not in the board's copy"),
])
def test_decide_refuses_before_touching_the_database(decision, by, note, known, match):
    class NoConn:
        def execute(self, *a):
            raise AssertionError("written")
    with pytest.raises(lc.DecisionRefused, match=match):
        lc.decide(NoConn(), 1, decision, by=by, note=note, known_ids=known)


def test_the_decision_route_is_signed_in():
    for method, path in (("POST", "/admin/lane/articles/1/decide"),
                         ("GET", "/admin/lane/articles/1")):
        req = Request({"type": "http", "method": method, "path": path, "query_string": b"",
                       "headers": []})
        assert gate.is_public_read(req) is False and gate.is_public_write(req) is False


def test_the_decision_words_are_the_ones_article_review_takes():
    src = (ROOT / "youtube_lane" / "port" / "article_review.py").read_text(encoding="utf-8")
    for decision, status in lc.DECISION_STATUS.items():
        assert f'"{decision}"' in src and f'"{status}"' in src


# ------------------------------------------------------------- the database


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_deciding_again_before_the_lane_applies_replaces_the_open_decision(conn):
    lc.decide(conn, 1, "approve", by="A", note=None, known_ids={1})
    lc.decide(conn, 1, "reject", by="B", note="thin", known_ids={1})
    conn.commit()
    (d,) = lc.open_decisions(conn)
    assert (d["decision"], d["decided_by"], d["note"], d["waiting"]) == (
        "reject", "B", "thin", True)


def test_an_applied_decision_is_history_and_a_new_one_opens_beside_it(conn):
    d = lc.decide(conn, 1, "approve", by="A", note=None, known_ids={1})
    lc.mark_applied(conn, d["decision_id"], status="completed")
    lc.mark_applied(conn, d["decision_id"], error="late")     # already closed: left alone
    assert lc.open_decisions(conn) == []
    assert lc.withdraw(conn, 1) is False                       # nothing open to take back
    lc.decide(conn, 1, "reject", by="B", note=None, known_ids={1})
    latest = lc.decisions_by_article(conn)[1]
    assert (latest["decision"], latest["waiting"]) == ("reject", True)
    assert conn.execute("SELECT count(*) FROM lane_article_decision").fetchone()[0] == 2
    closed = conn.execute("SELECT applied_status, apply_error FROM lane_article_decision "
                          "WHERE decision_id = %s", (d["decision_id"],)).fetchone()
    assert closed == ("completed", None)


def test_mark_applied_takes_exactly_one_outcome(conn):
    d = lc.decide(conn, 1, "approve", by="A", note=None, known_ids={1})
    for kw in ({}, {"status": "completed", "error": "x"}):
        with pytest.raises(ValueError):
            lc.mark_applied(conn, d["decision_id"], **kw)


def test_the_table_refuses_a_closed_row_with_no_outcome(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO lane_article_decision (article_id, decision, decided_by, "
                     "applied_at) VALUES (1, 'approve', 'A', now())")


# ------------------------------------------------------------- the sync


def _runner(answers):
    calls = []

    def run(cmd):
        calls.append(cmd)
        return answers[cmd[1]]
    return run, calls


def test_the_sync_closes_a_decision_only_on_the_lanes_record(conn, monkeypatch):
    monkeypatch.setattr(sla, "LANE_PYTHON", pathlib.Path(__file__))   # any existing file
    for aid in (1, 2, 3):
        lc.decide(conn, aid, "approve" if aid != 2 else "reject", by="A",
                  note="ok" if aid == 1 else None, known_ids={1, 2, 3})
    conn.commit()
    rec = {"article_id": 1, "status_after": "completed"}
    run, calls = _runner({
        "1": (0, "log line\n" + json.dumps(rec) + "\n", ""),
        "2": (1, "", "Traceback ...\nHTTP 404: article not found\n"),
        "3": (0, json.dumps({"status_after": "failed"}), ""),    # the lane did something else
    })
    done = sla.apply_decisions(conn, run=run)
    assert calls[0] == ["approve", "1", "--note", "A (board Admin): ok"]
    assert [x.get("status") or x["error"] for x in done] == [
        "completed", "HTTP 404: article not found",
        "the lane answered status 'failed', not 'completed'"]
    assert lc.open_decisions(conn) == []
    rows = conn.execute("SELECT article_id, applied_status, apply_error IS NOT NULL "
                        "FROM lane_article_decision ORDER BY article_id").fetchall()
    assert rows == [(1, "completed", False), (2, None, True), (3, None, True)]


# --- the apply window (Parvathi, #759 review): a decision changed or taken back
# while the lane is applying it


@pytest.fixture
def person(test_dsn):
    """A second connection: the person in the deployed Admin while the lane applies."""
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        yield c


def test_a_decision_changed_during_its_apply_is_refused_and_the_lane_records_what_it_did(
        conn, person, monkeypatch):
    monkeypatch.setattr(sla, "LANE_PYTHON", pathlib.Path(__file__))
    lc.decide(conn, 1, "approve", by="A", note=None, known_ids={1})
    conn.commit()
    seen = {}

    def run(cmd):                       # the lane, mid-apply: the person presses Reject
        with pytest.raises(lc.DecisionBusy):
            lc.decide(person, 1, "reject", by="B", note=None, known_ids={1})
        person.rollback()
        with pytest.raises(lc.DecisionBusy):
            lc.withdraw(person, 1)
        person.rollback()
        seen["cmd"] = cmd
        return 0, json.dumps({"status_after": "completed"}), ""
    (done,) = sla.apply_decisions(conn, run=run)
    assert seen["cmd"][0] == "approve" and done["status"] == "completed"
    row = conn.execute("SELECT decision, applied_status FROM lane_article_decision").fetchone()
    assert row == ("approve", "completed")             # history matches what the lane did
    # once closed, the person's Reject opens a new decision for the next copy
    lc.decide(person, 1, "reject", by="B", note=None, known_ids={1})
    person.commit()
    assert [d["decision"] for d in lc.open_decisions(conn)] == ["reject"]


def test_a_decision_changed_or_taken_back_before_the_lock_is_applied_as_it_now_reads(
        conn, person, monkeypatch):
    monkeypatch.setattr(sla, "LANE_PYTHON", pathlib.Path(__file__))
    for aid in (1, 2):
        lc.decide(conn, aid, "approve", by="A", note=None, known_ids={1, 2})
    conn.commit()
    real = lc.open_decisions
    calls = []

    def listed(c):                      # the list is read, then the person acts
        rows = real(c)
        lc.decide(person, 1, "reject", by="B", note=None, known_ids={1, 2})
        lc.withdraw(person, 2)
        person.commit()
        return rows
    monkeypatch.setattr(lc, "open_decisions", listed)

    def run(cmd):
        calls.append(cmd[:2])
        return 0, json.dumps({"status_after": "failed"}), ""
    done = sla.apply_decisions(conn, run=run)
    assert calls == [["reject", "1"]]                  # 2 was taken back: never applied
    assert [(d["article_id"], d["decision"], d["status"]) for d in done] == [
        (1, "reject", "failed")]


def test_the_routes_answer_409_while_the_lane_applies(client, conn, test_dsn):
    client.post("/admin/lane/articles/1/decide", json={"decision": "approve", "by": "A"})
    with psycopg.connect(test_dsn, connect_timeout=10) as lane:
        (did,) = [d["decision_id"] for d in lc.open_decisions(lane)]
        assert lc.lock_open(lane, did)["decision"] == "approve"
        r = client.post("/admin/lane/articles/1/decide", json={"decision": "reject", "by": "B"})
        conn.rollback()                 # the routes' real connection rolls back on refusal
        assert r.status_code == 409 and "applying" in r.json()["detail"]
        assert client.delete("/admin/lane/articles/1/decide").status_code == 409
        conn.rollback()
        lane.rollback()
    assert client.delete("/admin/lane/articles/1/decide").status_code == 200


def test_the_sync_refuses_without_the_lanes_interpreter(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(sla, "LANE_PYTHON", tmp_path / "missing" / "python.exe")
    monkeypatch.setattr(sla, "ROOT", tmp_path)
    lc.decide(conn, 1, "approve", by="A", note=None, known_ids={1})
    conn.commit()
    with pytest.raises(SystemExit, match="interpreter"):
        sla.apply_decisions(conn, run=lambda cmd: (_ for _ in ()).throw(AssertionError("ran")))
    assert len(lc.open_decisions(conn)) == 1                 # left open for the next copy


def test_the_lanes_command_never_inherits_the_boards_address(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setenv("VIDEO_ARTICLES_DATABASE_URL", "postgresql://board")
    monkeypatch.setenv("STAGING_DATABASE_URL", "postgresql://staging")
    monkeypatch.setattr("subprocess.run", fake_run)
    sla._review(["approve", "1"])
    assert not set(sla.BOARD_KEYS) & set(seen["env"])
    assert pathlib.Path(seen["cwd"]).name == "youtube_lane"


# ------------------------------------------------------------- the routes


@pytest.fixture
def client(conn, monkeypatch):
    from fastapi.testclient import TestClient

    from judge import app as appmod

    @contextlib.contextmanager
    def one():
        yield conn
        conn.commit()
    monkeypatch.setattr(appmod, "_conn", one)
    lc.store(conn, "articles", ARTICLES["payload"], datetime.now(UTC))
    conn.commit()
    return TestClient(appmod.app)


def test_a_click_is_stored_waiting_and_shown_on_the_list(client):
    r = client.post("/admin/lane/articles/1/decide", json={"decision": "approve", "by": "A"})
    assert r.status_code == 200 and r.json()["waiting"] is True
    items = client.get("/admin/lane/articles").json()
    assert items["decisions"] is True
    first = items["items"][0]
    assert first["status"] == "waiting" and first["decision"]["decision"] == "approve"
    one = client.get("/admin/lane/articles/1").json()
    assert one["decision"]["waiting"] is True and one["text"]["summary"] == "s"
    assert client.delete("/admin/lane/articles/1/decide").status_code == 200
    assert client.delete("/admin/lane/articles/1/decide").status_code == 404


def test_the_route_refuses_what_decide_refuses(client):
    r = client.post("/admin/lane/articles/1/decide", json={"decision": "approve", "by": ""})
    assert r.status_code == 400 and "name" in r.json()["detail"]
    r = client.post("/admin/lane/articles/77/decide", json={"decision": "approve", "by": "A"})
    assert r.status_code == 400


def test_without_the_decision_table_the_list_shows_and_says_why(client, conn):
    conn.execute("DROP TABLE lane_article_decision")
    conn.commit()
    out = client.get("/admin/lane/articles").json()
    assert out["decisions"] is False and "20261215T1200" in out["decisions_reason"]
    assert [a["decision"] for a in out["items"]] == [None, None]
    r = client.post("/admin/lane/articles/1/decide", json={"decision": "approve", "by": "A"})
    assert r.status_code == 503
