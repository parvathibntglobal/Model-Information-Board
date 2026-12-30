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


def _set_aside(conn, account_id, *, audit, step="enough", reason="few_industry_posts"):
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, step, reasons, run_id, final, "
        "audit) VALUES ('x', %s, %s, ARRAY[%s], 'r1', true, %s)",
        (account_id, step, reason, audit),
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


def test_an_account_set_aside_by_a_code_check_cannot_be_verified(conn):
    _account(conn, "a1", "set_aside")
    _set_aside(conn, "a1", audit=False)
    conn.commit()
    with pytest.raises(dv.DecisionRefused, match="not one a person decides"):
        dv.decide(conn, platform="x", account_id="a1", action="verify", by="p")
    conn.rollback()
    assert _status(conn, "a1") == "set_aside"
    assert conn.execute("SELECT count(*) FROM iai_decision").fetchone()[0] == 0


def test_an_account_set_aside_on_codes_rating_can_still_be_verified(conn):
    # Rule 2's entry for the account model: a final low rating stays on the Rated
    # list, where a person may verify it (#854 review, round 2).
    _account(conn, "a1", "set_aside")
    _set_aside(conn, "a1", audit=False, step="model", reason="low_rating")
    conn.commit()
    got = dv.decide(conn, platform="x", account_id="a1", action="verify", by="p")
    assert got == {"ok": True, "decision": "verified", "industry": "legal"}
    assert _status(conn, "a1") == "verified"
    assert conn.execute("SELECT count(*) FROM iai_set_aside").fetchone()[0] == 0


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


def _matcher():
    from collect.industry_ai import community_discovery as cd
    from collect.industry_ai import config as iai_config

    cfg = iai_config.load()
    ccfg = cd.load(cfg=cfg)
    return cd.Matcher(cfg, ccfg), ccfg


def test_a_community_found_again_is_written_again(conn):
    # #854 review, 26: the reopen UPDATE once had 7 placeholders and 6 values, and no
    # test reached it. Found twice, as a candidate and as an S2 set-aside.
    from scripts import community_branch as cb

    m, ccfg = _matcher()
    meta = {
        "name": "legaltechai",
        "title": "Legal AI",
        "public_description": "AI for lawyers",
        "subscribers": 5000,
        "over18": False,
        "subreddit_type": "public",
        "lang": "en",
    }
    small = {**meta, "name": "tinylawai", "subscribers": 10}
    found = {
        "legaltechai": {"meta": meta, "hits": {"AI legal": {"legal": "ai_pair"}}},
        "tinylawai": {"meta": small, "hits": {"AI legal": {"legal": "ai_pair"}}},
    }
    first = cb.record_found(conn, found, "r1", m, ccfg, set())
    conn.commit()
    assert first["new"] == 2
    again = {k: {**v, "hits": {"legal AI": {"legal": "ai_pair"}}} for k, v in found.items()}
    second = cb.record_found(conn, again, "r2", m, ccfg, set())
    conn.commit()
    assert second["seen_before"] == 2
    rows = dict(conn.execute("SELECT name, status FROM iai_community ORDER BY name").fetchall())
    assert rows == {"legaltechai": "candidate", "tinylawai": "set_aside"}
    kw = conn.execute(
        "SELECT found->'search'->'keywords', last_seen_run FROM iai_community "
        "WHERE name = 'legaltechai'"
    ).fetchone()
    assert kw == (["AI legal", "legal AI"], "r2")


def test_clear_text_clears_post_openings_and_bios_and_marks_them(conn):
    # #854 review, round 2 (5): the Industry AI lane's clear_text_after_days.
    from datetime import UTC, datetime, timedelta

    from scripts.run_account_discovery import clear_text

    now = datetime.now(UTC)
    old, new = now - timedelta(days=40), now - timedelta(days=5)
    profile = json.dumps({"profile": {"bio": "AI for law firms", "followers": 900}})
    for aid, at in (("old", old), ("new", new)):
        _account(conn, aid, "to_review")
        conn.execute(
            "UPDATE iai_candidate SET counts = %s, looked_up_at = %s WHERE account_id = %s",
            (profile, at, aid),
        )
        conn.execute(
            "INSERT INTO iai_discovery_rating (platform, account_id, run_id, state, rating, "
            "evidence, rated_at) VALUES ('x', %s, 'r1', 'answered', 4, %s, %s)",
            (
                aid,
                json.dumps([{"text": "We use a model to draft", "url": "u", "industry": "legal"}]),
                at,
            ),
        )
    conn.commit()
    got = clear_text(conn, now, 30)
    assert got["openings_cleared"] == 1 and got["bios_cleared"] == 1
    ev = dict(conn.execute("SELECT account_id, evidence FROM iai_discovery_rating").fetchall())
    assert ev["old"] == [{"url": "u", "industry": "legal", "text_cleared": True}]
    assert ev["new"][0]["text"] == "We use a model to draft"
    prof = dict(conn.execute("SELECT account_id, counts->'profile' FROM iai_candidate").fetchall())
    assert prof["old"] == {"followers": 900, "bio_cleared": True}
    assert prof["new"]["bio"] == "AI for law firms"
    # A second pass clears nothing more.
    again = clear_text(conn, now, 30)
    assert again["openings_cleared"] == 0 and again["bios_cleared"] == 0


def _rating(conn, account_id, rating):
    conn.execute(
        "INSERT INTO iai_discovery_rating (platform, account_id, run_id, state, rating, "
        "listed, main_industry) VALUES ('x', %s, 'r1', 'answered', %s, %s, 'legal')",
        (account_id, rating, json.dumps([{"n": 1, "kind": "own_use", "industry": "legal"}])),
    )


def test_no_rating_reaches_the_audit_list_or_the_set_aside_counts(conn):
    # #854 review, 27: older rows carry `rated_N` and the rating in their counts.
    _account(conn, "a1", "set_aside")
    conn.execute(
        "INSERT INTO iai_set_aside (platform, account_id, step, reasons, counts, run_id, "
        "final, audit) VALUES ('x', 'a1', 'model', ARRAY['rated_2'], %s, 'r1', true, true)",
        (json.dumps({"rating": 2, "category": "practitioner", "listed": 1}),),
    )
    conn.commit()
    view = dv.accounts_view(conn)
    (row,) = view["audit"]
    assert row["reasons"] == ["under_keep_rating"]
    assert "rating" not in row["step_counts"] and row["step_counts"]["listed"] == 1
    reasons = {(s["step"], s["reason"]) for s in dv.runs_view(conn)["set_aside"]}
    assert reasons == {("model", "under_keep_rating")}
    assert "rated_2" not in json.dumps(view) and '"rating"' not in json.dumps(view)


def test_the_rated_list_says_which_accounts_a_person_may_decide(conn):
    # #854 review, 28: the same check as `decide`.
    for aid, status in (("m", "set_aside"), ("e", "set_aside"), ("q", "queued")):
        _account(conn, aid, status)
        _rating(conn, aid, 3)
    _set_aside(conn, "m", audit=False, step="model", reason="under_keep_rating")
    _set_aside(conn, "e", audit=False)
    conn.commit()
    can = {a["account_id"]: a["can_decide"] for a in dv.accounts_view(conn)["rated"]}
    assert can == {"m": True, "e": False, "q": False}
    for aid in ("e", "q"):
        with pytest.raises(dv.DecisionRefused):
            dv.decide(conn, platform="x", account_id=aid, action="verify", by="p")
        conn.rollback()


@pytest.mark.parametrize(
    ("action", "reading"), [("verify", "audit_keep"), ("reject", "audit_agree")]
)
def test_deciding_an_unread_audit_draw_records_the_reading(conn, action, reading):
    # #854 review, 29: the measured error must not come out too low (rule 8).
    _account(conn, "a1", "set_aside")
    _set_aside(conn, "a1", audit=True, step="model", reason="under_keep_rating")
    conn.commit()
    dv.decide(conn, platform="x", account_id="a1", action=action, by="p", reason="read it")
    got = conn.execute(
        "SELECT decision FROM iai_decision WHERE account_id = 'a1' ORDER BY id"
    ).fetchall()
    assert [g[0] for g in got] == [reading, "verified" if action == "verify" else "rejected"]
    read = dv.runs_view(conn)["audit_read"]
    assert read == ({"keep": 1, "agree": 0} if action == "verify" else {"keep": 0, "agree": 1})


def test_deciding_an_audit_draw_already_read_records_no_second_reading(conn):
    _account(conn, "a1", "set_aside")
    _set_aside(conn, "a1", audit=True, step="model", reason="under_keep_rating")
    conn.commit()
    dv.decide(conn, platform="x", account_id="a1", action="audit_agree", by="p")
    dv.decide(conn, platform="x", account_id="a1", action="verify", by="p")
    got = [g[0] for g in conn.execute("SELECT decision FROM iai_decision ORDER BY id")]
    assert got == ["audit_agree", "verified"]


def test_accounts_rated_alike_are_ordered_by_the_counts_the_page_shows(conn):
    # #854 review: between equal ratings, posts listed in the row's industry, then in all.
    for aid, per in (("a", {"legal": 1}), ("b", {"legal": 3}), ("c", {"legal": 1, "tax": 2})):
        _account(conn, aid, "to_review")
        conn.execute(
            "UPDATE iai_candidate SET industries = %s WHERE account_id = %s",
            (json.dumps(per), aid),
        )
        _rating(conn, aid, 4)
    conn.commit()
    got = [a["account_id"] for a in dv.accounts_view(conn)["accounts"]]
    assert got == ["b", "c", "a"]


def test_idle_closes_the_transaction_a_read_opened(conn):
    from psycopg.pq import TransactionStatus

    from scripts.run_account_discovery import idle

    conn.execute("SELECT 1").fetchone()
    assert conn.info.transaction_status == TransactionStatus.INTRANS
    idle(conn)
    assert conn.info.transaction_status == TransactionStatus.IDLE


def test_a_later_weekly_slot_stands_down_once_this_part_finished(conn):
    # #861 review, 5: three Sunday slots, the first to finish does the week's run.
    from datetime import UTC, datetime

    from scripts.run_account_discovery import done_this_week

    sunday = datetime(2026, 12, 27, 20, 0, tzinfo=UTC)
    for rid, status, mode, plats, at in (
        ("r-dry", "finished", "dry_run", ["x", "bluesky"], "2026-12-27T05:00Z"),
        ("r-fail", "failed", "run", ["x", "bluesky"], "2026-12-27T06:00Z"),
        ("r-old", "finished", "run", ["reddit"], "2026-12-26T10:00Z"),
        ("r-ok", "finished", "run", ["x", "bluesky"], "2026-12-27T10:00Z"),
    ):
        conn.execute(
            "INSERT INTO iai_discovery_run (id, status, mode, pipeline_version, machine, "
            "detail, started_at) VALUES (%s, %s, %s, 'v', 'm', %s, %s)",
            (rid, status, mode, json.dumps({"platforms": plats}), at),
        )
    conn.commit()
    assert done_this_week(conn, ("x", "bluesky"), sunday) == "r-ok"
    # Reddit's last finished run was on Saturday, last week: not this week's.
    assert done_this_week(conn, ("reddit",), sunday) is None


def test_a_run_whose_x_search_stopped_is_not_the_weeks_run(conn):
    # #861 review: X skipped or stopped on provider failures still ends `finished`.
    from datetime import UTC, datetime

    from scripts.run_account_discovery import done_this_week

    conn.execute(
        "INSERT INTO iai_discovery_run (id, status, mode, pipeline_version, machine, "
        "detail, counts, started_at) VALUES ('r-stop', 'finished', 'run', 'v', 'm', %s, "
        "%s, '2026-12-27T05:00Z')",
        (
            json.dumps({"platforms": ["x", "bluesky"]}),
            json.dumps({"search": {"stopped": {"x": "5 provider failures in a row"}}}),
        ),
    )
    conn.commit()
    sunday = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    assert done_this_week(conn, ("x", "bluesky"), sunday) is None


def test_a_reddit_run_that_stopped_part_way_is_not_the_weeks_run(conn):
    # Three keywords in a row failed and the rest were not asked: it still ends
    # `finished`, and says so in counts.communities.search.not_asked.
    from datetime import UTC, datetime

    from scripts.run_account_discovery import done_this_week

    sunday = datetime(2026, 12, 27, 20, 0, tzinfo=UTC)

    def ran(rid, search):
        conn.execute(
            "INSERT INTO iai_discovery_run (id, status, mode, pipeline_version, machine, "
            "detail, counts, started_at) VALUES (%s, 'finished', 'run', 'v', 'm', %s, %s, %s)",
            (
                rid,
                json.dumps({"platforms": ["reddit"]}),
                json.dumps({"communities": {"search": search}}),
                "2026-12-27T05:00Z",
            ),
        )
        conn.commit()

    ran("r-stopped", {"ok": 10, "failed": 3, "not_asked": 47})
    assert done_this_week(conn, ("reddit",), sunday) is None
    ran("r-whole", {"ok": 60})
    assert done_this_week(conn, ("reddit",), sunday) == "r-whole"
