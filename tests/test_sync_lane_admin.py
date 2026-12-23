"""scripts/sync_lane_admin.py (2026-12-14, PROPOSED): what one copy reads from the
lane's admin, what it leaves out, and that a copy after a run never fails the run.
The lane's admin is a stand-in here; no database is needed.
"""
from __future__ import annotations

import pathlib
import sys
import types

import pytest
from fastapi import HTTPException

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import sync_lane_admin as sla  # noqa: E402
from scripts import sync_yt_video_articles as syva  # noqa: E402


@pytest.fixture(autouse=True)
def no_repo_env(monkeypatch, tmp_path):
    """main() reads the repository's .env into the environment, and nothing can
    undo that: so no test here reads the real one, which on a developer's
    machine could carry a shared database's address into later tests."""
    monkeypatch.setattr(sla, "REPO_ENV", tmp_path / "no-such.env")


def fake_lane(feeds_dir: bool = True):
    la = types.SimpleNamespace(FEED_PLATFORMS=("x", "reddit"))
    la.overview = lambda: {"totals": {"videos": 2}}
    la.videos = lambda **k: {"total": 2, "items": [{"yt_video_id": "a"}, {"yt_video_id": "b"}]}
    la.trust_list = lambda: {"channels": [{"channel_id": "N", "kind": "news"},
                                          {"channel_id": "A", "kind": "creator"}]}
    la.channels = lambda **k: {"total": 2,
                               "items": [{"yt_channel_id": "A"}, {"yt_channel_id": "N"}],
                               "trust_tags": {"trusted": 1}, "news_hidden": 0}
    la.articles = lambda **k: {"items": [{"article_id": 1}]}
    la.article_texts = lambda: {"1": {"summary": "s", "key_takeaways": None, "tags": None,
                                      "body": "b"}}

    def feeds_root():
        if not feeds_dir:
            raise HTTPException(503, "BROWSER_FEEDS_DIR is not set for the lane (.env)")
        return pathlib.Path("C:/somewhere/feeds")

    la._feeds_root = feeds_root
    la.browser_status = lambda root, profile: {"root": str(root), "lock": None, "platforms": []}
    la.feeds = lambda: {"root": "C:/somewhere/feeds", "platforms": []}
    la.feed_posts = lambda **k: {"platform": k["platform"], "counts": {}, "total": 1,
                                 "sessions": [{"session_id": "s1"}], "items": [{"post_id": 1}]}
    return la


def test_every_section_is_read_unfiltered_and_without_the_lanes_folders(monkeypatch):
    seen = {}
    la = fake_lane()
    videos, channels = la.videos, la.channels
    la.videos = lambda **k: (seen.__setitem__("videos", k), videos(**k))[1]
    la.channels = lambda **k: (seen.__setitem__("channels", k), channels(**k))[1]
    # the accounts come from the feeds' own code over the feeds folder, not the lane's
    # admin; stubbed here so the test does not read this machine's seed lists
    monkeypatch.setattr(sla, "feed_accounts",
                        lambda root: (seen.__setitem__("accounts", root), {"x": {}})[1])
    got, skipped = sla.read_sections(la)
    assert set(got) == {"overview", "videos", "channels", "trust_list", "articles", "browser",
                        "feeds", "feed_posts", "feed_accounts"} and skipped == {}
    assert seen["accounts"] == pathlib.Path("C:/somewhere/feeds")
    assert seen["videos"]["status"] is None and seen["videos"]["limit"] >= 1_000_000
    assert seen["channels"]["hide_news"] is False   # the board hides news itself, from news_ids
    assert got["channels"]["news_ids"] == ["N"]
    assert "root" not in got["browser"] and "root" not in got["feeds"]
    # the block as the lane returns it, plus exactly what feed_quota adds (#764): the
    # rule, and each post's mark. No session records sit under this stand-in root, so
    # no post is in a weekly quota.
    from collect.browser_feeds import config as feeds_config
    from collect.browser_feeds import sample

    rule = feeds_config.load().review.quota
    assert got["feed_posts"]["x"] == {
        "items": [{"post_id": 1, "in_quota": False}],
        "sessions": [{"session_id": "s1"}],
        "quota": {"method": sample.QUOTA_METHOD, "selected": rule.selected,
                  "skipped": rule.skipped}}
    # the texts ride with the articles so the board can show one before a decision
    assert got["articles"]["texts"]["1"]["body"] == "b"


def test_without_the_feeds_folder_those_sections_are_named_and_not_copied():
    got, skipped = sla.read_sections(fake_lane(feeds_dir=False))
    assert set(skipped) == {"browser", "feeds", "feed_posts", "feed_accounts"}
    assert "BROWSER_FEEDS_DIR" in skipped["browser"]
    assert "browser" not in got and "videos" in got


def test_a_write_takes_the_write_guard(monkeypatch, capsys):
    """#756: ENVIRONMENT=development pointed at a shared database is refused before
    anything is read or written; after a run that is reported, never a failure."""
    monkeypatch.setenv(syva.BOARD_DSN_KEY, "postgresql://u:p@db.example.net:5432/board")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(sla, "_lane_env", lambda: (_ for _ in ()).throw(AssertionError("read")))
    assert sla.main(["--write"]) == 1
    assert "refusing `sync_lane_admin --write`" in capsys.readouterr().err
    assert sla.main(["--write", "--after-run"]) == 0


def _without_environment(monkeypatch):
    # set, then delete: monkeypatch then restores the original state, present or
    # absent, even though load_dotenv writes the variable back meanwhile
    monkeypatch.setenv("ENVIRONMENT", "placeholder")
    monkeypatch.delenv("ENVIRONMENT")


def test_a_hand_run_reads_the_repos_env_as_a_feed_run_does(monkeypatch, tmp_path, capsys):
    """2026-12-22: run by hand, the copy saw ENVIRONMENT=development on a machine
    whose .env says staging, and was refused where the same copy started by a
    feed run (which has read that .env) was not."""
    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.setattr(sla, "REPO_ENV", env)
    monkeypatch.setenv(syva.BOARD_DSN_KEY, "postgresql://u:p@db.example.net:5432/board")
    _without_environment(monkeypatch)
    monkeypatch.setattr(sla, "_lane_env", lambda: (_ for _ in ()).throw(AssertionError("read")))
    assert sla.main(["--write"]) == 1          # past the guard: it went on to read the lane
    err = capsys.readouterr().err
    assert "refusing" not in err and "AssertionError: read" in err


def test_an_environment_set_in_the_shell_still_wins_over_the_env_file(monkeypatch, tmp_path,
                                                                        capsys):
    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.setattr(sla, "REPO_ENV", env)
    monkeypatch.setenv(syva.BOARD_DSN_KEY, "postgresql://u:p@db.example.net:5432/board")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(sla, "_lane_env", lambda: (_ for _ in ()).throw(AssertionError("read")))
    assert sla.main(["--write"]) == 1
    assert "refusing `sync_lane_admin --write`" in capsys.readouterr().err


def test_clearing_old_text_takes_the_write_guard_and_needs_no_lane(monkeypatch, capsys):
    """#756 review: the nightly clear writes the board's row, so it is guarded like
    --write; it reads nothing from the lane (the runner has no lane)."""
    monkeypatch.setenv(syva.BOARD_DSN_KEY, "postgresql://u:p@db.example.net:5432/board")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setattr(sla, "_lane_env", lambda: (_ for _ in ()).throw(AssertionError("read")))
    assert sla.main(["--clear-old-text"]) == 1
    assert "refusing `sync_lane_admin --clear-old-text`" in capsys.readouterr().err


def test_a_copy_after_a_run_never_fails_the_run(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(syva.BOARD_DSN_KEY, raising=False)
    monkeypatch.setattr(syva, "BOARD_ENV", tmp_path / ".env")   # no board address anywhere
    assert sla.main(["--write", "--after-run"]) == 0
    assert "FAILED" in capsys.readouterr().err
    assert sla.main(["--write"]) == 1   # by hand, a failure is a failure


# The publish sync (scripts/sync_yt_video_articles.py) had the same gap: a run's
# publish passed the guard and a hand run was refused (2026-12-22). It takes only
# ENVIRONMENT from the repository's .env, never over the shell's.
SHARED_BOARD = "postgresql://u:p@db.example.net:5432/board"


def test_a_hand_publish_reads_environment_from_the_repos_env(monkeypatch, tmp_path):
    from judge import writeguard

    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\nSOME_OTHER_KEY=x\n", encoding="utf-8")
    monkeypatch.setattr(syva, "BOARD_ENV", env)
    _without_environment(monkeypatch)
    monkeypatch.delenv("SOME_OTHER_KEY", raising=False)
    syva._environment_from_repo_env()
    assert syva.os.environ["ENVIRONMENT"] == "staging"
    assert "SOME_OTHER_KEY" not in syva.os.environ      # only ENVIRONMENT is taken
    writeguard.check(SHARED_BOARD, command="sync_yt_video_articles --write")   # passes


def test_a_publish_still_refuses_development_from_the_shell_or_the_env(monkeypatch, tmp_path):
    from judge import writeguard

    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.setattr(syva, "BOARD_ENV", env)
    monkeypatch.setenv("ENVIRONMENT", "development")    # the shell wins over the file
    syva._environment_from_repo_env()
    with pytest.raises(writeguard.UnsafeWriteRefused):
        writeguard.check(SHARED_BOARD, command="sync_yt_video_articles --write")

    env.write_text("ENVIRONMENT=development\n", encoding="utf-8")
    _without_environment(monkeypatch)
    syva._environment_from_repo_env()                   # a .env saying development
    with pytest.raises(writeguard.UnsafeWriteRefused):
        writeguard.check(SHARED_BOARD, command="sync_yt_video_articles --write")


def test_the_publish_reads_environment_before_anything_else(monkeypatch):
    """main() takes ENVIRONMENT first, so --withdraw (which writes at once through
    the same guard) sees it too."""
    monkeypatch.setattr(syva, "_environment_from_repo_env",
                        lambda: (_ for _ in ()).throw(AssertionError("environment first")))
    monkeypatch.setattr(syva, "_board_dsn",
                        lambda: (_ for _ in ()).throw(AssertionError("board read first")))
    with pytest.raises(AssertionError, match="environment first"):
        syva.main(["--withdraw", "1", "--reason", "test"])
