"""A person's decisions on discovered accounts and communities, against a real
database (#854 review, 16). Requires a database.

The two paths most likely to go wrong: a decision that moves the wrong row, and an
audit reading that moves anything at all. Before this file, `decide` was untested and
`decide_community` was tested against a fake connection only.
"""

from __future__ import annotations

import json

import pytest

from collect.db import apply_schema, connect
from judge.industry_ai import discovery_view as dv
from tests.conftest import assert_disposable, assert_safe_target


@pytest.fixture
def conn(test_dsn):
    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _account(conn, account_id, status, industry="legal"):
    conn.execute(
        "INSERT INTO iai_candidate (platform, account_id, status, industry, industry_from, "
        "first_seen_run, last_seen_run, machine) VALUES ('x', %s, %s, %s, 'model', 'r1', "
        "'r1', 'm')",
        (account_id, status, industry),
    )


def _set_aside(conn, account_id, *, audit):
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, step, reasons, run_id, final, "
        "audit) VALUES ('x', %s, 'enough', ARRAY['few_industry_posts'], 'r1', true, %s)",
        (account_id, audit),
    )


def _community(conn, name, status, *, audit):
    counts = {"tier": 1, **({"audit": {"run": "r1", "step": "s2"}} if audit else {})}
    conn.execute(
        "INSERT INTO iai_community (platform, name, status, on_list, industry, reasons, "
        "counts, first_seen_run, last_seen_run) VALUES ('reddit', %s, %s, %s, %s, %s, %s, "
        "'r1', 'r1')",
        (
            name,
            status,
            "industry" if status == "to_review" else None,
            "legal" if status == "to_review" else None,
            ["under_subscriber_floor"] if status == "set_aside" else [],
            json.dumps(counts),
        ),
    )


def _status(conn, account_id):
    return conn.execute(
        "SELECT status FROM iai_candidate WHERE account_id = %s", (account_id,)
    ).fetchone()[0]


def test_verifying_an_account_on_to_review_moves_that_account_only(conn):
    _account(conn, "a1", "to_review")
    _account(conn, "a2", "to_review")
    conn.commit()
    got = dv.decide(conn, platform="x", account_id="a1", action="verify", by="p")
    assert got == {"ok": True, "decision": "verified", "industry": "legal"}
    assert _status(conn, "a1") == "verified" and _status(conn, "a2") == "to_review"
    rows = conn.execute("SELECT account_id, decision, decided_by FROM iai_decision").fetchall()
    assert rows == [("a1", "verified", "p")]


def test_a_set_aside_account_cannot_be_verified(conn):
    _account(conn, "a1", "set_aside")
    conn.commit()
    with pytest.raises(dv.DecisionRefused, match="not one a person decides"):
        dv.decide(conn, platform="x", account_id="a1", action="verify", by="p")
    conn.rollback()
    assert _status(conn, "a1") == "set_aside"
    assert conn.execute("SELECT count(*) FROM iai_decision").fetchone()[0] == 0


def test_an_audit_reading_of_an_account_moves_nothing_and_counts_once(conn):
    _account(conn, "a1", "set_aside")
    _set_aside(conn, "a1", audit=True)
    conn.commit()
    for action in ("audit_agree", "audit_keep"):
        got = dv.decide(conn, platform="x", account_id="a1", action=action, by="p")
        assert got == {"ok": True, "decision": action}
    assert _status(conn, "a1") == "set_aside"
    # Two readings of one set-aside: the newest counts, once (#854 review, 21).
    assert dv.runs_view(conn)["audit_read"] == {"keep": 1, "agree": 0}


def test_an_audit_reading_of_a_community_moves_nothing(conn):
    _community(conn, "lawtech", "set_aside", audit=True)
    conn.commit()
    dv.decide_community(conn, name="lawtech", action="audit_keep", by="p", reason="real")
    row = conn.execute("SELECT status FROM iai_community WHERE name = 'lawtech'").fetchone()
    assert row == ("set_aside",)
    got = conn.execute("SELECT decision FROM iai_community_decision").fetchall()
    assert got == [("audit_keep",)]


def test_an_audit_reading_is_refused_on_a_community_no_longer_set_aside(conn):
    _community(conn, "lawtech", "to_review", audit=True)
    conn.commit()
    with pytest.raises(dv.DecisionRefused, match="no longer set aside"):
        dv.decide_community(conn, name="lawtech", action="audit_agree", by="p")
    conn.rollback()
    assert conn.execute("SELECT count(*) FROM iai_community_decision").fetchone()[0] == 0
