"""The harvest is saved before it is labelled (#659 review, 2026-11-24).

A run spends its RapidAPI requests before it writes anything, and used to write the
posts and their labels in one transaction: a labelling failure rolled the posts back
too, so the requests were spent for nothing. Now the new posts are committed first and
a labelling failure leaves them as 'pending' for the next run or a --relabel. These
drive scripts/run_industry_ai.py's main() against the disposable test database, with
the harvest faked (no network) and labelling made to fail.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from collect.industry_ai.rules import Item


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


def _item(iid):
    return Item(id=f"reddit:{iid}", platform="reddit", external_id=iid,
                url=f"https://www.reddit.com/{iid}", title=f"title {iid}",
                body="Our accounting team uses ChatGPT to draft month-end close notes.",
                created_at=datetime.now(UTC) - timedelta(days=2), author_id="t2_a",
                domain_hints={"marketing"}, query_keys={"iai:marketing:reddit:q"})


@pytest.fixture
def wired(monkeypatch, conn, test_dsn, tmp_path):
    """main() with the test database, no network, no registry and no bot list."""
    import collect.industry_ai.harvest as harvest_mod
    import judge.writeguard as writeguard
    import scripts.run_industry_ai as script

    monkeypatch.setattr(script, "settings", lambda: SimpleNamespace(
        database_url=test_dsn, raw_store_path=str(tmp_path)))
    monkeypatch.setattr(writeguard, "check", lambda dsn, command: None)
    monkeypatch.setattr(script, "_registry_names", lambda dsn: ())
    monkeypatch.setattr(script, "_bot_check", lambda: (lambda item: False))
    items = {i.id: i for i in (_item("a1"), _item("a2"))}
    monkeypatch.setattr(harvest_mod, "harvest", lambda cfg, **kw: SimpleNamespace(
        notes=[], requests={"reddit": 2}, quota={}, queries=[], items=items,
        adapter_counts={}))
    return script


def test_no_transaction_is_held_while_labelling(wired, conn, monkeypatch):
    """2026-11-27 to 29: labelling the whole collection took ~24 minutes inside the
    read transaction `load_items` opened, past the shared database's 15-minute
    `idle_in_transaction_session_timeout`, so every run lost its connection at
    `write_labels`. While `evaluate` runs, no session of the run may sit idle in a
    transaction."""
    import collect.industry_ai.pipeline as pipeline

    real, seen = pipeline.evaluate, []

    def watched(*a, **k):
        seen.append(conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND state = 'idle in transaction' AND pid <> pg_backend_pid()").fetchone()[0])
        conn.rollback()
        return real(*a, **k)

    monkeypatch.setattr(pipeline, "evaluate", watched)
    assert wired.main(["--no-watch", "--domains", "marketing", "--platforms", "reddit"]) == 0
    assert seen == [0], "a session sat idle in a transaction while labelling ran"
    conn.rollback()
    assert {s for _, s in _rows(conn)} != {"pending"}, "the labels were written"


def _rows(conn):
    return conn.execute(
        "SELECT id, drop_stage FROM iai_item ORDER BY id").fetchall()


def test_a_labelling_failure_keeps_the_harvest_and_says_so(wired, conn, monkeypatch):
    from collect.industry_ai import store

    def boom(*a, **k):
        raise RuntimeError("labelling broke")

    monkeypatch.setattr(store, "write_labels", boom)
    with pytest.raises(RuntimeError, match="labelling broke"):
        wired.main(["--no-watch", "--domains", "marketing", "--platforms", "reddit"])
    conn.rollback()
    assert _rows(conn) == [("reddit:a1", "pending"), ("reddit:a2", "pending")]
    status, detail = conn.execute(
        "SELECT status, detail FROM iai_run ORDER BY started_at DESC LIMIT 1").fetchone()
    assert status == "error"
    assert detail.startswith("2 new item(s) SAVED before the error")
    assert "labelling broke" in detail

    # THE PAGE: the two unjudged posts are waiting, not "filtered out" (#663 review).
    from judge.industry_ai.view import industry_ai_view

    page = industry_ai_view(conn)
    assert page["pending"] == 2
    assert page["dropped"] == []
    assert page["kept"] == 0
    assert page["collected"] == page["kept"] + page["pending"] + sum(
        r["items"] for r in page["dropped"])


def test_an_unmigrated_database_refuses_before_any_request(wired, conn, monkeypatch):
    """#676 review: the store comes after the harvest, so a run against a database
    missing a column spent its requests and then failed. It now refuses first, with
    no request made and no run row written."""
    import collect.industry_ai.harvest as harvest_mod
    from collect.industry_ai import store

    assert store.missing_columns(conn) == []
    conn.execute("ALTER TABLE iai_item DROP COLUMN media_kind")
    conn.commit()
    assert store.missing_columns(conn) == ["media_kind"]
    monkeypatch.setattr(harvest_mod, "harvest",
                        lambda *a, **k: pytest.fail("requested before the column check"))
    with pytest.raises(SystemExit, match=r"media_kind.*db migrate.*Nothing was requested"):
        wired.main(["--no-watch", "--domains", "marketing", "--platforms", "reddit"])
    conn.rollback()
    assert conn.execute("SELECT count(*) FROM iai_run").fetchone()[0] == 0


def test_a_missing_table_is_every_column_missing(conn):
    from collect.industry_ai import store

    conn.execute("DROP TABLE iai_item CASCADE")
    conn.commit()
    # The picture-text columns too (#679 step 3): written by their own reader, not the
    # upsert, and a run must still refuse before any request when they are missing. And
    # `score_signals` (iai-16), written by write_labels only.
    assert store.missing_columns(conn) == [*store._COLUMNS, *store.OCR_COLUMNS,
                                           *store.LABEL_COLUMNS]


def test_a_relabel_never_deletes_and_a_harvest_does(wired, conn, monkeypatch):
    """#720 review, point 2: a relabel tests a rules change against what is stored,
    so a contract typo that over-drops must not delete posts in the same step."""
    from collect.industry_ai import store

    calls = []
    monkeypatch.setattr(store, "delete_dropped", lambda c, r: calls.append(r) or None)
    assert wired.main(["--no-watch", "--domains", "marketing", "--platforms", "reddit"]) == 0
    assert len(calls) == 1, "a harvest asks the store to delete"
    assert wired.main(["--relabel"]) == 0
    assert len(calls) == 1, "--relabel deleted"


def test_a_clean_run_labels_and_records_its_times(wired, conn):
    assert wired.main(["--no-watch", "--domains", "marketing", "--platforms", "reddit"]) == 0
    conn.rollback()
    assert all(stage != "pending" for _, stage in _rows(conn))
    status, detail = conn.execute(
        "SELECT status, detail FROM iai_run ORDER BY started_at DESC LIMIT 1").fetchone()
    assert status == "ok"
    assert "2 new item(s)" in detail and "store " in detail and "label " in detail


def test_a_writing_run_of_both_arms_is_refused(wired, conn):
    """#760 re-review, point 1: with the watch lists on in the contract, a run with
    neither --watch-only nor --no-watch would harvest both and label its AI Watch
    posts beside the keyword archive. It is refused before anything is stored; a
    dry run, which writes nothing, is not."""
    before = conn.execute("SELECT count(*) FROM iai_item").fetchone()[0]
    with pytest.raises(SystemExit, match="refused: this run would harvest the watch lists AND"):
        wired.main(["--domains", "marketing", "--platforms", "reddit"])
    assert conn.execute("SELECT count(*) FROM iai_item").fetchone()[0] == before

