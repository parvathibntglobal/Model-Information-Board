"""Approval step.

New articles are written 'pending', and an article of any status counts as existing. No DB.
"""

import inspect

import pytest
import src.agents.article_generation_agent as aga


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    monkeypatch.setattr(aga, "get_setting_value", lambda *a, **k: None)
    monkeypatch.delenv("ARTICLE_INITIAL_STATUS", raising=False)


def test_default_is_pending():
    assert aga._initial_article_status() == "pending"


@pytest.mark.parametrize("raw,expected", [("completed", "completed"), (" Pending ", "pending")])
def test_setting_is_read(monkeypatch, raw, expected):
    monkeypatch.setattr(aga, "get_setting_value", lambda *a, **k: raw)
    assert aga._initial_article_status() == expected


def test_env_used_when_no_setting(monkeypatch):
    monkeypatch.setenv("ARTICLE_INITIAL_STATUS", "completed")
    assert aga._initial_article_status() == "completed"


def test_unknown_status_refused(monkeypatch):
    monkeypatch.setenv("ARTICLE_INITIAL_STATUS", "approved")
    with pytest.raises(ValueError):
        aga._initial_article_status()


class _Cur:
    def __init__(self):
        self.sql, self.params = None, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self.sql, self.params = sql, params


class _Conn:
    def __init__(self):
        self.cur = _Cur()

    def cursor(self, *a, **k):
        return self.cur

    def commit(self):
        pass


def test_persist_writes_the_initial_status_on_insert_and_on_rewrite():
    conn = _Conn()
    aga._persist_article(conn, "vid", {"title": "t", "body": "b"}, source="srt")
    assert "'completed'" not in conn.cur.sql
    assert "status = EXCLUDED.status" in conn.cur.sql
    assert conn.cur.params[-2:] == ("pending", "srt")


@pytest.mark.parametrize(
    "module,fn",
    [
        ("src.agents.article_generation_agent", "generate_article_for_video"),
        ("src.agents.srt_article_generation_agent", "generate_srt_article_for_video"),
        ("src.jobs.srt_backfill_cron", "_select_articleless_candidates"),
    ],
)
def test_existence_checks_count_any_status(module, fn):
    """A pending or rejected article must not be written again on the next run."""
    import importlib

    src = inspect.getsource(getattr(importlib.import_module(module), fn))
    assert "status = 'completed'" not in src
    assert "status='completed'" not in src
