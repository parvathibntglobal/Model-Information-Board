"""Admin -> Browser sources -> <feed> -> Accounts (2026-12-15, PROPOSED,
feat/browser-sources-admin).

Whom a feed follows (its seed list) and a person's decision to follow or unfollow
an account. The board stores the decision (lane_decision, kind `account`); the
lane records it at its next copy (collect/browser_feeds/accounts.py, via "board");
a PERSON follows it in the signed-in browser and names it on the seed list
(`seed-add`), and until then the account reads "by hand". These tests pin each
step, and that nothing here follows anyone.
"""
from __future__ import annotations

import contextlib
import json
import pathlib
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import psycopg
import pytest

from collect.browser_feeds import accounts
from collect.browser_feeds.state import StateError
from judge import lane_admin_copy as lc

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261214T1800_lane_admin_copy.sql", "20261215T1200_lane_article_decision.sql",
    "20261215T1600_lane_decision.sql", "20261215T1700_lane_admin_copy_feed_accounts.sql",
    "20261216T0900_lane_trust_decision.sql")]
COPY = {"read_at": "2026-12-15T06:00:00+00:00", "copied_at": "2026-12-15T06:00:05+00:00"}
NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)

from scripts import sync_lane_admin as sla  # noqa: E402

RULE = {"promote_above": 0.7, "demote_below": 0.3, "min_evaluated": 20, "jev_useful_at": 0.5}


def row(account, followed=False, tag="too_few", verdicts=(1, 2)):
    return {"account": account, "followed": followed, "seen": 3, "verdicts": list(verdicts),
            "jev": [0, 3], "tag_verdicts": tag, "tag_jev": "too_few"}


ACCOUNTS = {"payload": {
    "x": {"rule": RULE, "followed": ["@kept", "@quiet"],
          "rows": [row("@kept", True, "demote", (2, 20)),
                   row("@new", tag="promote", verdicts=(18, 20)),
                   row("@seen"), row("@quiet", True, verdicts=(0, 0))],
          "decided": [{"account": "@later", "decision": "follow", "at": "2026-12-14T10:00:00+05:30",
                       "via": "board"}],
          "waiting": ["@later"]},
    "reddit": {"rule": RULE, "followed": None, "rows": [row("r/one")], "decided": [],
               "waiting": []},
}, "copy": COPY}


def got(payload):
    return {"payload": payload, "copy": COPY}


# ------------------------------------------------------------- the lane's records


@pytest.fixture
def seed(tmp_path):
    p = tmp_path / "seed-x.txt"
    p.write_text("# followed by hand\n@Kept  # day 1\n@quiet\n", encoding="utf-8")
    return SimpleNamespace(key="x", seed_list=str(p)), p


def test_the_latest_decision_counts_and_waiting_is_what_the_seed_list_does_not_say(tmp_path):
    accounts.record(tmp_path, "x", "@New", "follow", None, via="board", board_decision_id=4)
    accounts.record(tmp_path, "x", "@kept", "unfollow", "noise", via="command")
    accounts.record(tmp_path, "x", "@gone", "follow", None, via="board")
    accounts.record(tmp_path, "x", "@gone", "unfollow", None, via="board")
    decided = accounts.load(tmp_path, "x")
    assert decided["@new"]["board_decision_id"] == 4 and decided["@gone"]["decision"] == "unfollow"
    todo = accounts.waiting(decided, {"@kept", "@quiet"})
    assert sorted(e["account"] for e in todo) == ["@kept", "@new"]
    # no seed list: nothing can be compared, so every decision is listed (rule 6)
    assert len(accounts.waiting(decided, None)) == 3


@pytest.mark.parametrize("account, decision, via, match", [
    ("@a", "mute", "board", "decision"), ("@a", "follow", "page", "via"),
    ("", "follow", "board", "not an account"), ("two words", "follow", "board", "not an account"),
])
def test_record_refuses_what_it_cannot_mean(tmp_path, account, decision, via, match):
    with pytest.raises(StateError, match=match):
        accounts.record(tmp_path, "x", account, decision, None, via=via)
    assert not accounts.decisions_path(tmp_path, "x").exists()


def test_seed_add_and_remove_change_only_that_account(seed):
    plat, p = seed
    assert accounts.seed_add(plat, "@New", "followed 15 Dec") is True
    assert accounts.seed_add(plat, "@kept", None) is False       # case folded, never twice
    assert accounts.seed_remove(plat, "@KEPT") == 1
    lines = p.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# followed by hand" and "@quiet" in lines
    assert lines[-1].startswith("@new  # ") and lines[-1].endswith("followed 15 Dec")
    with pytest.raises(StateError, match="not on"):
        accounts.seed_remove(plat, "@kept")


# ------------------------------------------------------------- the board's view


def test_the_view_joins_the_rule_the_board_and_the_lane():
    idec = {("account", "x", "@seen"): {"decision": "follow", "waiting": True},
            ("account", "x", "@quiet"): {"decision": "unfollow", "waiting": False,
                                        "apply_error": "StateError: x"}}
    out = lc.feed_accounts(ACCOUNTS, platform="x", item_decisions=idec)
    by = {r["account"]: r for r in out["rows"]}
    assert (by["@new"]["suggests"], by["@kept"]["suggests"], by["@seen"]["suggests"]) == (
        "follow", "unfollow", None)
    assert (by["@seen"]["state"], by["@quiet"]["state"], by["@new"]["state"]) == (
        "decided", "error", None)
    assert out["followed"] == 2 and out["counts"] == {
        "all": 4, "followed": 2, "not_followed": 2, "suggested": 2, "found": 0, "open": 2}
    assert [r["account"] for r in lc.feed_accounts(ACCOUNTS, platform="x", item_decisions={},
                                                   show="suggested")["rows"]] == ["@kept", "@new"]


def test_no_seed_list_is_not_following_nobody_and_no_copy_is_not_an_empty_one():
    assert lc.feed_accounts(ACCOUNTS, platform="reddit", item_decisions={})["followed"] is None
    out = lc.feed_accounts(ACCOUNTS, platform="github", item_decisions={})
    assert (out["rows"], out["counts"]) == ([], None)


def test_an_account_the_lane_recorded_reads_by_hand_until_the_seed_list_agrees():
    payload = {"x": {**ACCOUNTS["payload"]["x"], "rows": [row("@later")]}}
    (r,) = lc.feed_accounts(got(payload), platform="x", item_decisions={})["rows"]
    assert r["state"] == "by_hand" and r["lane_decision"]["decision"] == "follow"


def test_only_a_suggestion_nobody_decided_waits_in_to_do():
    arts, posts = got({"items": []}), got({})
    idec = {("account", "x", "@kept"): {"decision": "unfollow", "waiting": True,
                                       "decided_at": "2026-12-15T07:00:00+00:00"}}
    out = lc.todo(arts, posts, None, article_decisions={}, item_decisions=idec,
                  accounts_got=ACCOUNTS, now=NOW, days=30)
    assert [i["key"] for i in out["items"]] == ["account:x:@new"]
    assert [i["key"] for i in out["decided"]] == ["account:x:@kept"]
    x = next(p for p in out["platforms"] if p["platform"] == "x")
    assert (x["accounts"], x["by_hand"], x["waiting_lane"]) == (1, 1, 1)
    # without the accounts copy, the counts are unknown, not zero (rule 6)
    out = lc.todo(arts, posts, None, article_decisions={}, item_decisions={}, now=NOW, days=30)
    x = next(p for p in out["platforms"] if p["platform"] == "x")
    assert (x["accounts"], x["by_hand"]) == (None, None)


def test_the_targets_that_may_be_decided_are_the_ones_the_copy_names():
    assert lc.account_targets(ACCOUNTS, "x") == {"@kept", "@new", "@seen", "@quiet"}
    assert lc.account_targets(ACCOUNTS, "github") == set()


# ------------------------------------------------------------- the database and the sync


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_the_table_takes_an_account_and_refuses_a_post_shaped_one(conn):
    lc.decide_item(conn, "account", "x", "@new", "follow", by="A", note=None, known={"@new"})
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO lane_decision (kind, platform, target, decision, decided_by) "
                     "VALUES ('account', 'x', 'x-1|a', 'follow', 'A')")


def test_the_sync_records_the_follow_and_says_it_is_by_hand(conn, tmp_path):
    lc.decide_item(conn, "account", "x", "@new", "follow", by="A", note="good threads",
                   known={"@new"})
    conn.commit()
    (done,) = sla.apply_item_decisions(conn, tmp_path)
    assert done["status"] == "to follow by hand"
    e = accounts.load(tmp_path, "x")["@new"]
    assert (e["decision"], e["via"], e["note"]) == (
        "follow", "board", "A (board Admin): good threads")
    assert e["board_decision_id"] == done["decision_id"]


def test_the_copy_table_takes_the_accounts_section(conn):
    lc.store(conn, "feed_accounts", ACCOUNTS["payload"], datetime.now(UTC))
    assert lc.load(conn, "feed_accounts")["payload"]["x"]["followed"] == ["@kept", "@quiet"]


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
    lc.store(conn, "feed_accounts", ACCOUNTS["payload"], datetime.now(UTC))
    conn.commit()
    return TestClient(appmod.app)


def test_a_follow_is_checked_against_the_copy_and_shows_as_waiting(client):
    body = {"kind": "account", "platform": "x", "target": "@new", "decision": "follow", "by": "A"}
    assert client.post("/admin/lane/decisions", json=body).status_code == 200
    nobody = {**body, "target": "@nobody"}
    assert client.post("/admin/lane/decisions", json=nobody).status_code == 400
    out = client.get("/admin/lane/accounts", params={"platform": "x", "show": "open"}).json()
    assert [(r["account"], r["state"]) for r in out["rows"]] == [("@new", "decided")]
    assert out["decides_reason"] is None
    assert client.get("/admin/lane/accounts", params={"platform": "youtube"}).status_code == 404
    assert client.get("/admin/lane/accounts",
                      params={"platform": "x", "show": "best"}).status_code == 400


def test_the_accounts_route_is_signed_in():
    from starlette.requests import Request

    from judge import gate
    req = Request({"type": "http", "method": "GET", "path": "/admin/lane/accounts",
                   "query_string": b"", "headers": []})
    assert gate.is_public_read(req) is False


def test_the_feeds_payload_is_what_the_board_reads(tmp_path, monkeypatch):
    """board_payload on a feeds folder with one session: the shape feed_accounts reads."""
    from collect.browser_feeds import config as feeds_config

    cfg = feeds_config.load()
    seed_file = tmp_path / "seed-x.txt"
    seed_file.write_text("@kept\n", encoding="utf-8")
    plat = SimpleNamespace(**{**cfg.platforms["x"].__dict__, "seed_list": str(seed_file)})
    d = tmp_path / "sessions" / "2026-12-14"
    d.mkdir(parents=True)
    rec = {"session_id": "x-1", "platform": "x",
           "posts": [{"position": 1, "post_id": "a", "author": "Kept"},
                     {"position": 2, "post_id": "b", "author": "other"}]}
    (d / "x-1.json").write_text(json.dumps(rec), encoding="utf-8")
    out = accounts.board_payload(cfg, plat, tmp_path)
    assert out["followed"] == ["@kept"] and out["rule"]["min_evaluated"] == cfg.trust.min_evaluated
    assert {r["account"] for r in out["rows"]} >= {"@kept"}
    assert lc.feed_accounts(got({"x": out}), platform="x", item_decisions={})["followed"] == 1
