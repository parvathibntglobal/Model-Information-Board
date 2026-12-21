"""Admin -> Browser sources -> To do (2026-12-15, PROPOSED, feat/browser-sources-admin).

Everything that waits on a person across the browser sources, the platforms
taking turns, built from the board's copy (judge/lane_admin_copy.py todo). A feed
post's verdict is stored on the board (lane_decision) and the lane records it at
its next copy (scripts/sync_lane_admin.py, through collect/browser_feeds/
verdicts.py). These tests pin which items wait, the order the platforms take,
what the board refuses, and that the sync closes a decision only on the feeds'
own record of it.
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import re
import sys
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from starlette.requests import Request

from judge import gate
from judge import lane_admin_copy as lc

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261214T1800_lane_admin_copy.sql", "20261215T1200_lane_article_decision.sql",
    "20261215T1600_lane_decision.sql", "20261215T1700_lane_admin_copy_feed_accounts.sql",
    "20261216T0900_lane_trust_decision.sql")]
COPY = {"read_at": "2026-12-15T06:00:00+00:00", "copied_at": "2026-12-15T06:00:05+00:00"}
NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
FRESH = "2026-12-14T09:00:00+05:30"
OLD = "2026-10-01T09:00:00+05:30"

from scripts import sync_lane_admin as sla  # noqa: E402


def got(payload: dict) -> dict:
    return {"payload": payload, "copy": COPY}


def post(session, pid, status="SELECTED", started=FRESH, verdict=None, pos=1, in_quota=True):
    """A copied post as the lane's copy marks it (scripts/sync_lane_admin.py feed_quota)."""
    return {"session_id": session, "post_id": pid, "position": pos, "status": status,
            "started_at": started, "text": f"text {pid}", "author": "a", "verdict": verdict,
            "in_quota": in_quota}


RULE = {"method": "browser_feeds.quota/1", "selected": 10, "skipped": 5}


ARTICLES = got({"items": [
    {"article_id": 1, "status": "waiting", "title": "One", "created_at": "2026-12-12"},
    {"article_id": 2, "status": "waiting", "title": "Two", "created_at": "2026-12-11"},
    {"article_id": 3, "status": "approved", "title": "Three", "created_at": "2026-12-10"},
]})
POSTS = got({
    "x": {"items": [post("x-1", "a"), post("x-1", "b", pos=2), post("x-1", "c", "SKIPPED"),
                    post("x-1", "d", verdict={"verdict": "useful"}),
                    post("x-0", "e", started=OLD)], "quota": RULE},
    "reddit": {"items": [post("reddit-1", "r")], "quota": RULE},
})


def todo(**kw):
    kw.setdefault("article_decisions", {})
    kw.setdefault("item_decisions", {})
    return lc.todo(ARTICLES, POSTS, None, now=NOW, days=30, **kw)


# ------------------------------------------------------------- the queue


def test_the_platforms_take_turns_and_the_oldest_article_comes_first():
    keys = [i["key"] for i in todo()["items"]]
    assert keys == ["article:2", "post:x:x-1|a", "post:reddit:reddit-1|r",
                    "article:1", "post:x:x-1|c", "post:x:x-1|b"]


def test_an_article_to_approve_carries_its_format_label_and_none_stays_none():
    # #813 review: the home page orders by the label, so the person approving sees it
    arts = got({"items": [
        {"article_id": 7, "status": "waiting", "title": "Pod", "created_at": "2026-12-12",
         "video_format": "podcast"},
        {"article_id": 8, "status": "waiting", "title": "None", "created_at": "2026-12-13"},
    ]})
    items = {i["article_id"]: i for i in lc.todo(arts, POSTS, None, article_decisions={},
                                                 item_decisions={}, now=NOW, days=30)["items"]
             if i["kind"] == "article"}
    assert items[7]["video_format"] == "podcast"
    assert items[8]["video_format"] is None


def test_only_unjudged_readable_posts_in_the_quota_wait_and_cleared_ones_are_counted():
    out = todo()
    x = next(p for p in out["platforms"] if p["platform"] == "x")
    # a and b SELECTED, c SKIPPED: all inside the quota (10 and 5 a week);
    # d has a verdict, e's text was cleared (its session is past 30 days)
    assert (x["waiting"], x["cleared"], x["outside_quota"]) == (3, 1, 0)
    assert [p["platform"] for p in out["platforms"]] == list(lc.TODO_PLATFORMS)
    assert next(p for p in out["platforms"] if p["platform"] == "github")["waiting"] == 0
    assert out["quota"] == {"selected": 10, "skipped": 5}


def _x(items):
    posts = got({"x": {"items": items, "quota": RULE}})
    out = lc.todo(ARTICLES, posts, None, article_decisions={}, item_decisions={}, now=NOW,
                  days=30)
    return out, next(p for p in out["platforms"] if p["platform"] == "x")


def test_a_post_outside_its_weeks_quota_is_counted_not_queued_and_shows_no_status():
    out, x = _x([post("x-1", "a"), post("x-1", "b", pos=2, in_quota=False),
                 post("x-1", "c", "SKIPPED")])
    queued = [i for i in out["items"] if i["platform"] == "x"]
    assert {i["target"] for i in queued} == {"x-1|a", "x-1|c"}
    assert (x["waiting"], x["outside_quota"], x["judged_outside"]) == (2, 1, 0)
    for it in queued:   # nothing that would steer the verdict that measures selection
        assert not {"status", "reason", "answered_by", "in_quota"} & set(it)


def test_a_verdict_outside_the_quota_is_counted_as_set_aside():
    """#764 review, point 2: a post judged and then pushed out of the quota, or
    judged on its Select stage, is counted, never silently gone."""
    _, x = _x([post("x-1", "a", verdict={"verdict": "useful"}, in_quota=False),
               post("x-1", "b", verdict={"verdict": "useful"})])
    assert (x["judged_outside"], x["outside_quota"], x["waiting"]) == (1, 0, 0)


def test_a_copy_made_before_the_lane_marked_the_quota_queues_nothing_and_says_so():
    """Rule 12: no mark is not "in the quota". The page says the copy names no quota."""
    unmarked = [{k: v for k, v in post("x-1", pid).items() if k != "in_quota"}
                for pid in ("a", "b")]
    posts = got({"x": {"items": unmarked}})
    out = lc.todo(ARTICLES, posts, None, article_decisions={}, item_decisions={}, now=NOW,
                  days=30)
    x = next(p for p in out["platforms"] if p["platform"] == "x")
    assert (x["waiting"], x["unmarked"], out["quota"]) == (0, 2, None)


def test_copies_naming_two_different_quota_rules_are_refused():
    posts = got({"x": {"items": [], "quota": RULE},
                 "reddit": {"items": [], "quota": {**RULE, "selected": 3}}})
    with pytest.raises(lc.QuotaMismatch, match="different quota rules"):
        lc.todo(ARTICLES, posts, None, article_decisions={}, item_decisions={}, now=NOW,
                days=30)


def test_a_decision_waiting_for_the_lane_leaves_the_queue_and_an_error_brings_it_back():
    waiting = {"decision": "useful", "waiting": True, "decided_at": "2026-12-15T07:00:00+00:00"}
    failed = {"decision": "approve", "waiting": False, "apply_error": "gone",
              "decided_at": "2026-12-15T07:00:00+00:00"}
    out = todo(item_decisions={("post_verdict", "x", "x-1|a"): waiting},
               article_decisions={2: failed})
    keys = [i["key"] for i in out["items"]]
    assert "post:x:x-1|a" not in keys and keys[0] == "article:2"
    assert [i["key"] for i in out["decided"]] == ["post:x:x-1|a"]
    x = next(p for p in out["platforms"] if p["platform"] == "x")
    assert (x["waiting"], x["waiting_lane"]) == (2, 1)


def test_a_database_without_the_tables_says_it_cannot_decide_not_that_nothing_was():
    out = lc.todo(ARTICLES, POSTS, None, article_decisions=None, item_decisions=None,
                  now=NOW, days=30)
    assert out["decides"] == {"article": False, "post_verdict": False, "account": False,
                              "channel": False}
    assert len(out["items"]) == 6                    # the work still shows
    assert all(p["state"] is None for p in out["platforms"])   # no browser copy: unknown


def test_a_platform_state_comes_from_the_browser_copy():
    browser = got({"platforms": [{"platform": "medium", "state": "paused",
                                  "paused": {"reason": "sign-in wall"}}]})
    out = lc.todo(ARTICLES, POSTS, browser, article_decisions={}, item_decisions={},
                  now=NOW, days=30)
    medium = next(p for p in out["platforms"] if p["platform"] == "medium")
    assert (medium["state"], medium["paused_reason"]) == ("paused", "sign-in wall")


def test_an_applied_decision_stays_under_decided_for_a_week_only():
    def applied(days_ago):
        t = (NOW - timedelta(days=days_ago)).isoformat()
        return {"decision": "approve", "waiting": False, "decided_at": t}
    assert [i["key"] for i in todo(article_decisions={3: applied(2)})["decided"]] == ["article:3"]
    assert todo(article_decisions={3: applied(lc.DECIDED_DAYS + 1)})["decided"] == []


# ------------------------------------------------------------- refusals


@pytest.mark.parametrize("kind, platform, target, decision, by, known, match", [
    ("follow", "x", "x-1|a", "useful", "A", {"x-1|a"}, "kind must be"),
    ("post_verdict", "x", "x-1|a", "approve", "A", {"x-1|a"}, "decision must be"),
    ("post_verdict", "youtube", "x-1|a", "useful", "A", {"x-1|a"}, "unknown platform"),
    ("post_verdict", "x", "x-1|a", "useful", " ", {"x-1|a"}, "your name"),
    ("post_verdict", "x", "x-1|z", "useful", "A", {"x-1|a"}, "not in the board's copy"),
    ("post_verdict", "x", "x-1|a", "useful", "A", None, "not in the board's copy"),
])
def test_decide_item_refuses_before_touching_the_database(kind, platform, target, decision,
                                                          by, known, match):
    class NoConn:
        def execute(self, *a):
            raise AssertionError("written")
    with pytest.raises(lc.DecisionRefused, match=match):
        lc.decide_item(NoConn(), kind, platform, target, decision, by=by, note=None, known=known)


def test_the_copy_names_each_post_once_and_split_reads_it_back():
    assert lc.post_targets(POSTS, "x") == {"x-1|a", "x-1|b", "x-1|c", "x-1|d", "x-0|e"}
    assert lc.split_target("x-1|id|with|bars") == ("x-1", "id|with|bars")


def test_every_kind_has_an_applier_and_the_table_allows_exactly_those():
    assert set(sla.APPLIERS) == set(lc.ITEM_DECISIONS)
    sql = (ROOT / "contract" / "migrations" / "20261215T1600_lane_decision.sql").read_text(
        encoding="utf-8")
    kinds = re.search(r"kind\s+text NOT NULL CHECK \(kind IN \(([^)]*)\)\)", sql).group(1)
    assert {k.strip(" '") for k in kinds.split(",")} == set(lc.ITEM_DECISIONS)
    for kind, words in lc.ITEM_DECISIONS.items():
        allowed = re.search(rf"kind <> '{kind}' OR decision IN \(([^)]*)\)", sql).group(1)
        assert {w.strip(" '") for w in allowed.split(",")} == set(words)
    platforms = re.search(r"CHECK \(platform IN \(([^)]*)\)\)", sql).group(1)
    assert {p.strip(" '") for p in platforms.split(",")} == set(lc.FEED_PLATFORMS)


def test_the_verdict_words_are_the_ones_the_feeds_record():
    from collect.browser_feeds import verdicts
    assert set(lc.ITEM_DECISIONS["post_verdict"]) == set(verdicts.VERDICTS)
    assert "board" in verdicts.VIA


def test_the_routes_are_signed_in():
    for method, path in (("GET", "/admin/lane/todo"), ("POST", "/admin/lane/decisions"),
                         ("DELETE", "/admin/lane/decisions")):
        req = Request({"type": "http", "method": method, "path": path, "query_string": b"",
                       "headers": []})
        assert gate.is_public_read(req) is False and gate.is_public_write(req) is False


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


def decide(conn, target="x-1|a", decision="useful", by="A", note=None):
    return lc.decide_item(conn, "post_verdict", "x", target, decision, by=by, note=note,
                          known={"x-1|a", "x-1|b"})


def test_deciding_again_before_the_lane_applies_replaces_the_open_one(conn):
    decide(conn)
    decide(conn, decision="not_useful", by="B", note="thin")
    conn.commit()
    (d,) = lc.open_items(conn)
    assert (d["decision"], d["decided_by"], d["note"], d["waiting"]) == (
        "not_useful", "B", "thin", True)
    assert lc.items_by_target(conn)[("post_verdict", "x", "x-1|a")]["decision"] == "not_useful"


def test_an_applied_decision_is_history_and_cannot_be_taken_back(conn):
    d = decide(conn)
    lc.mark_item_applied(conn, d["decision_id"], status="useful")
    lc.mark_item_applied(conn, d["decision_id"], error="late")      # closed: left alone
    assert lc.withdraw_item(conn, "post_verdict", "x", "x-1|a") is False
    decide(conn, decision="not_useful")
    assert conn.execute("SELECT count(*) FROM lane_decision").fetchone()[0] == 2
    with pytest.raises(ValueError):
        lc.mark_item_applied(conn, d["decision_id"])


def test_the_table_refuses_a_decision_its_kind_does_not_take(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO lane_decision (kind, platform, target, decision, decided_by) "
                     "VALUES ('post_verdict', 'x', 'x-1|a', 'approve', 'A')")


# ------------------------------------------------------------- the sync


@pytest.fixture
def feeds(tmp_path):
    d = tmp_path / "sessions" / "2026-12-14"
    d.mkdir(parents=True)
    rec = {"session_id": "x-1", "platform": "x", "selection": {"selected": 1},
           "posts": [{"position": 1, "post_id": "a"}, {"position": 2, "post_id": "b"}]}
    (d / "x-1.json").write_text(json.dumps(rec), encoding="utf-8")
    return tmp_path


def test_the_sync_records_the_verdict_through_the_feeds_own_code(conn, feeds):
    decide(conn, note="good detail")
    decide(conn, target="x-1|b", decision="not_useful")
    conn.commit()
    done = sla.apply_item_decisions(conn, feeds)
    assert [x.get("status") for x in done] == ["useful", "not_useful"]
    assert lc.open_items(conn) == []
    lines = [json.loads(x) for x in
             (feeds / "state" / "x-verdicts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(e["position"], e["post_id"], e["verdict"], e["via"]) for e in lines] == [
        (1, "a", "useful", "board"), (2, "b", "not_useful", "board")]
    assert lines[0]["note"] == "A (board Admin): good detail"
    assert lines[1]["note"] == "A (board Admin)"


def test_a_decision_is_locked_for_its_apply_and_read_as_it_now_is(conn, feeds, test_dsn):
    """#759 review point 2, for item decisions: during the apply a change or a take-back
    is refused; just before the lock, a change is applied as it now reads and a
    take-back is skipped."""
    decide(conn)
    decide(conn, target="x-1|b")
    conn.commit()
    real = lc.open_items
    with psycopg.connect(test_dsn, connect_timeout=10) as person:
        def listed(c):
            rows = real(c)
            decide(person, decision="not_useful")              # x-1|a changed
            lc.withdraw_item(person, "post_verdict", "x", "x-1|b")
            person.commit()
            return rows

        def during(root, d):
            with pytest.raises(lc.DecisionBusy):
                decide(person, decision="useful")
            person.rollback()
            with pytest.raises(lc.DecisionBusy):
                lc.withdraw_item(person, "post_verdict", "x", d["target"])
            person.rollback()
            return d["decision"]
        lc.open_items = listed
        try:
            done = sla.apply_item_decisions(conn, feeds, appliers={"post_verdict": during})
        finally:
            lc.open_items = real
    assert [(x["target"], x["decision"], x["status"]) for x in done] == [
        ("x-1|a", "not_useful", "not_useful")]


def test_a_post_this_machine_cannot_find_closes_with_its_error(conn, feeds):
    lc.decide_item(conn, "post_verdict", "x", "x-9|a", "useful", by="A", note=None,
                   known={"x-9|a"})
    lc.decide_item(conn, "post_verdict", "x", "x-1|zz", "useful", by="A", note=None,
                   known={"x-1|zz"})
    conn.commit()
    done = sla.apply_item_decisions(conn, feeds)
    assert [x["error"] for x in done] == [
        "StateError: 0 session records named x-9 on this machine",
        "StateError: x-1 holds post zz 0 times, not once"]
    assert not (feeds / "state" / "x-verdicts.jsonl").exists()
    assert lc.open_items(conn) == []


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
    fresh = {p: {**b, "items": [{**i, "started_at": datetime.now(UTC).isoformat()}
                                for i in b["items"]]} for p, b in POSTS["payload"].items()}
    lc.store(conn, "feed_posts", fresh, datetime.now(UTC))
    conn.commit()
    return TestClient(appmod.app)


def test_a_verdict_is_stored_waiting_and_leaves_the_queue(client):
    before = client.get("/admin/lane/todo").json()
    assert before["decides"] == {"article": True, "post_verdict": True, "account": True,
                                 "channel": True}
    assert before["decides_reason"] is None and before["browser_copy"] is None
    body = {"kind": "post_verdict", "platform": "x", "target": "x-1|a",
            "decision": "useful", "by": "A"}
    r = client.post("/admin/lane/decisions", json=body)
    assert r.status_code == 200 and r.json()["waiting"] is True
    after = client.get("/admin/lane/todo").json()
    assert "post:x:x-1|a" not in [i["key"] for i in after["items"]]
    assert after["decided"][0]["key"] == "post:x:x-1|a"
    q = {"kind": "post_verdict", "platform": "x", "target": "x-1|a"}
    assert client.delete("/admin/lane/decisions", params=q).status_code == 200
    assert client.delete("/admin/lane/decisions", params=q).status_code == 404


def test_the_route_refuses_what_decide_item_refuses(client):
    body = {"kind": "post_verdict", "platform": "x", "target": "x-1|nope",
            "decision": "useful", "by": "A"}
    assert client.post("/admin/lane/decisions", json=body).status_code == 400


def test_copies_naming_two_quota_rules_answer_409_with_the_way_out(client, conn):
    """#764 review: a half-updated copy reads as a named problem, not an error page."""
    posts = {"x": {"items": [], "quota": RULE},
             "reddit": {"items": [], "quota": {**RULE, "selected": 3}}}
    lc.store(conn, "feed_posts", posts, datetime.now(UTC))
    conn.commit()
    r = client.get("/admin/lane/todo")
    assert r.status_code == 409 and "copy again from one checkout" in r.json()["detail"]


def test_without_the_table_the_queue_shows_and_says_why(client, conn):
    conn.execute("DROP TABLE lane_decision")
    conn.commit()
    out = client.get("/admin/lane/todo").json()
    assert out["decides"] == {"article": True, "post_verdict": False, "account": False,
                              "channel": True}
    assert "20261215T1600" in out["decides_reason"]
    body = {"kind": "post_verdict", "platform": "x", "target": "x-1|a",
            "decision": "useful", "by": "A"}
    assert client.post("/admin/lane/decisions", json=body).status_code == 503
