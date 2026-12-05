"""Filtered-out posts are not stored (anooj, 2026-12-05; contract `retention.
delete_dropped`, `keep_dropped_stages`), on the disposable test database.

What these pin:
  * `store.delete_dropped` deletes every labelled dropped row except the kept stages
    (dedupe copies, not readable) and rows nobody labelled (`pending`), and returns
    what it deleted by agent and by stage and reason;
  * `delete_dropped: false` deletes nothing and says so (None, never {});
  * its agent split is the views' KEYWORD_ARM / WATCH_ARM, row for row;
  * the views read the runs' records: no "since" before a run has deleted, then the
    first deleting run's start, the latest run's figures for THIS agent, and "found
    by its searches" withheld because it would count only what is stored.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai import store
from collect.industry_ai.rules import Item

NOW = datetime.now(UTC)
KEEP = {"delete_dropped": True, "keep_dropped_stages": ("dedupe", "unread")}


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
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _item(iid, keys):
    platform, external = iid.split(":", 1)
    return Item(id=iid, platform=platform, external_id=external, url=f"https://e.x/{iid}",
                title="t", body="b", created_at=NOW - timedelta(days=1), author_id=f"a-{iid}",
                domain_hints={"marketing"}, query_keys=set(keys))


KW = ("iai:marketing:reddit:q",)
WATCH = ("watch:reddit:r/ChatGPT",)
#: id -> (query keys, verdict, drop_stage, drop_reason, flags)
ROWS = {
    "reddit:kept": (KW, "kept", None, None, []),
    "reddit:sieve": (KW, "dropped", "sieve", "no_ai_term", []),
    "reddit:filter": (KW, "dropped", "filter", "spam", []),
    "reddit:aged": (KW, "dropped", "window", "outside_window", []),
    "reddit:copy": (KW, "dropped", "dedupe", "repeat_post", []),
    "reddit:unread": (KW, "dropped", "unread", "media_unread", []),
    "reddit:pending": (KW, "dropped", "pending", "not_labelled", []),
    "reddit:w_sieve": (WATCH, "dropped", "sieve", "no_ai_term", []),
    # General AI from a keyword query: the watch page's (WATCH_ARM), not the keyword's.
    "reddit:general": (KW, "dropped", "filter", "bot", ["general_ai"]),
}


@pytest.fixture
def stored(conn):
    store.start_run(conn, "iai-k", mode="harvest", domains=["marketing"], platforms=["reddit"],
                    pipeline_version="test")
    store.upsert_items(conn, [_item(i, k) for i, (k, *_rest) in ROWS.items()], run_id="iai-k")
    for iid, (_k, verdict, stage, reason, flags) in ROWS.items():
        conn.execute("UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, "
                     "flags = %s, domains = %s WHERE id = %s",
                     (verdict, stage, reason, flags,
                      ["marketing"] if verdict == "kept" else [], iid))
    conn.commit()
    return conn


def _ids(conn):
    return {r[0] for r in conn.execute("SELECT id FROM iai_item").fetchall()}


def test_filtered_out_rows_go_and_the_kept_stages_stay(stored):
    gone = store.delete_dropped(stored, KEEP)
    assert _ids(stored) == {"reddit:kept", "reddit:copy", "reddit:unread", "reddit:pending"}
    assert gone == {
        "keyword": {"filter:spam": 1, "sieve:no_ai_term": 1, "window:outside_window": 1},
        "watch": {"filter:bot": 1, "sieve:no_ai_term": 1},
    }


def test_an_empty_keep_list_deletes_every_judged_drop_but_never_a_pending_row(stored):
    store.delete_dropped(stored, {"delete_dropped": True, "keep_dropped_stages": ()})
    assert _ids(stored) == {"reddit:kept", "reddit:pending"}


def test_switched_off_it_deletes_nothing_and_says_none(stored):
    before = _ids(stored)
    assert store.delete_dropped(stored, {**KEEP, "delete_dropped": False}) is None
    assert _ids(stored) == before


def test_its_agent_split_is_the_views_row_for_row(stored):
    from judge.industry_ai.view import KEYWORD_ARM, WATCH_ARM

    def ids(where):
        return {r[0] for r in stored.execute(f"SELECT id FROM iai_item WHERE {where}").fetchall()}

    assert ids(f"{store.ARM_OF_ROW} = 'keyword'") == ids(KEYWORD_ARM)
    assert ids(f"{store.ARM_OF_ROW} = 'watch'") == ids(WATCH_ARM)


# ── what the pages read ──────────────────────────────────────────────────────


def _contract():
    from judge.industry_ai.view import _contract as c

    return copy.deepcopy(c())


def test_before_any_run_deletes_nothing_is_said_to_be_gone(stored):
    from judge.industry_ai.view import _filtered_storage

    s = _filtered_storage(stored, "keyword", _contract())
    assert s["deleting"] is True and s["kept_stages"] == ["dedupe", "unread"]
    assert s["since"] is None and s["last"] is None


def test_the_pages_read_the_runs_record_for_their_own_agent(stored):
    from judge.industry_ai.view import _filtered_storage, industry_ai_view

    gone = store.delete_dropped(stored, KEEP)
    store.finish_run(stored, "iai-k", status="ok", requests={}, quota={}, queries=[],
                     counts={"items": 9, "kept": 1, "deleted": gone}, detail=None)
    stored.commit()

    kw = _filtered_storage(stored, "keyword", _contract())
    assert kw["since"] is not None
    assert kw["last"]["deleted"] == 3
    assert {(r["stage"], r["reason"], r["items"]) for r in kw["last"]["by_reason"]} == {
        ("filter", "spam", 1), ("sieve", "no_ai_term", 1), ("window", "outside_window", 1)}
    assert _filtered_storage(stored, "watch", _contract())["last"]["deleted"] == 2

    # "Found by its searches" would now count only what is stored: withheld (rule 6).
    view = industry_ai_view(stored)
    assert view["filtered_storage"]["since"] == kw["since"]
    card = {d["key"]: d for d in view["domains"]}["marketing"]
    assert card["found"] is None


def test_an_agent_the_run_deleted_nothing_of_reads_zero(stored):
    from judge.industry_ai.view import _filtered_storage

    deleted = {"keyword": {"sieve:no_ai_term": 4}}
    store.finish_run(stored, "iai-k", status="ok", requests={}, quota={}, queries=[],
                     counts={"items": 1, "kept": 1, "deleted": deleted}, detail=None)
    stored.commit()
    w = _filtered_storage(stored, "watch", _contract())
    assert w["last"] == {"finished_at": w["last"]["finished_at"], "deleted": 0, "by_reason": []}


def test_a_failed_run_is_not_read_as_a_deletion(stored):
    from judge.industry_ai.view import _filtered_storage

    store.finish_run(stored, "iai-k", status="error", requests={}, quota={}, queries=[],
                     counts={"deleted": {"keyword": {"sieve:no_ai_term": 4}}}, detail="x")
    stored.commit()
    assert _filtered_storage(stored, "keyword", _contract())["since"] is None
