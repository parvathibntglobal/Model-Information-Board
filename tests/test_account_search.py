"""New accounts for a feed from keyword searches (2026-12-15, PROPOSED,
feat/browser-sources-admin; collect/browser_feeds/account_search.py).

The lane searches its keywords on X's, Reddit's and GitHub's APIs and records the
account behind each post that came back, with the keyword and the post's link and
nothing of its text. A person decides on the Accounts tab. These tests pin what is
recorded, that a failed call is recorded as one and never as "found nobody", that
nothing found is dropped, and that the board lists and lets a person decide on the
finds the way it does an account the feed showed. No network: the searchers are
stand-ins.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import yaml

from collect.browser_feeds import account_search as acs
from collect.browser_feeds import accounts
from collect.browser_feeds import config as feeds_config
from collect.browser_feeds.state import StateError
from judge import lane_admin_copy as lc

COPY = {"read_at": "2026-12-15T06:00:00+00:00", "copied_at": "2026-12-15T06:00:05+00:00"}


def clock_from(start="2026-12-15T09:00:00+05:30"):
    t = [datetime.fromisoformat(start)]

    def tick():
        t[0] += timedelta(minutes=1)
        return t[0]
    return tick


# ------------------------------------------------------------------ the contract


def raw_contract():
    return yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))


def test_the_contract_searches_three_platforms_by_hand_only():
    cfg = feeds_config.load()
    s = cfg.account_search
    assert s.after_each_run is False, "searching after every run is a decision, not a default"
    assert set(s.platforms) == {"x", "reddit", "github"}
    assert {k: p.source for k, p in s.platforms.items()} == {
        "x": "x", "reddit": "reddit", "github": "github"}


@pytest.mark.parametrize("change, problem", [
    (lambda a: a["platforms"].update(substack={"source": "substack", "pages": 1}),
     "platforms.substack: no search adapter"),
    (lambda a: a["platforms"]["x"].update(pages=0), "platforms.x.pages: must be at least 1"),
    (lambda a: a["platforms"]["x"].update(source=" "), "platforms.x.source: must not be empty"),
    (lambda a: a.pop("after_each_run"), "account_search.after_each_run: missing"),
    (lambda a: a.update(keywords=["x"]), "account_search: unknown keys ['keywords']"),
])
def test_the_contract_section_is_refused_when_it_cannot_mean_anything(change, problem):
    raw = copy.deepcopy(raw_contract())
    change(raw["account_search"])
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert any(problem in p for p in e.value.problems), e.value.problems


# ------------------------------------------------------------- what a find names


def test_each_platform_names_the_account_its_seed_list_would():
    x = [SimpleNamespace(author_handle="SomeOne", url="https://x.com/SomeOne/status/1",
                         created_at="2026-12-14"),
         SimpleNamespace(author_handle=None, url="https://x.com/i/status/2", created_at=None)]
    assert acs.finds_x(x) == [{"account": "@someone", "link": "https://x.com/SomeOne/status/1",
                               "posted_at": "2026-12-14"}]
    r = [SimpleNamespace(subreddit="LocalLLaMA", url="https://www.reddit.com/r/LocalLLaMA/c/1",
                         created_at=None)]
    assert acs.finds_reddit(r)[0]["account"] == "r/localllama"
    gh = {"items": [{"owner": {"login": "Simonw"}, "html_url": "https://github.com/simonw/llm",
                     "created_at": "2023-04-01T00:00:00Z"},
                    {"owner": None, "html_url": "https://github.com/x/y"}]}
    assert acs.finds_github(gh) == [{"account": "@simonw", "link": "https://github.com/simonw/llm",
                                     "posted_at": "2023-04-01T00:00:00Z"}]
    # The seed list's own folding agrees, so a find and a followed account meet.
    assert accounts.fold("@SomeOne") == "@someone"
    assert accounts.fold("r/LocalLLaMA") == "r/localllama"


# --------------------------------------------------------- running and recording


def fake(results):
    """A searcher: keyword -> list of (account, link), or an exception to raise."""
    def run(kw):
        r = results[kw]
        if isinstance(r, Exception):
            raise r
        return [{"account": a, "link": u, "posted_at": p} for a, u, p in r], 1
    return run


def test_every_keyword_is_one_line_and_a_failed_call_is_not_found_nobody(tmp_path):
    lines = acs.search(tmp_path, "x", ["agents", " evals ", "", "agents"], fake({
        "agents": [("@a", "https://x.com/a/status/1", "2026-12-10")],
        "evals": RuntimeError("429 from the provider"),
    }), source="x", clock=clock_from())
    assert [e["keyword"] for e in lines] == ["agents", "evals"]
    ok, failed = lines
    assert ok["error"] is None and ok["calls"] == 1 and ok["finds"][0]["account"] == "@a"
    assert failed["finds"] == [] and failed["calls"] is None
    assert "429 from the provider" in failed["error"]
    stored = acs.load(tmp_path, "x")
    assert stored == lines
    # No post text is kept: a find is an account, a link and a date.
    assert all(set(f) == {"account", "link", "posted_at"} for e in stored for f in e["finds"])
    s = acs.summary(stored)
    assert s["searches"] == 2 and s["failed"] == 1 and "429" in s["last_error"]
    per = {k["keyword"]: k for k in s["by_keyword"]}
    a = per["agents"]
    assert (a["searches"], a["posts"], a["accounts"]) == (1, 1, 1)
    assert per["evals"]["failed"] == 1 and per["evals"]["posts"] == 0
    assert "429" in per["evals"]["last_error"]


def test_no_keywords_and_an_unsearched_platform_are_refused(tmp_path):
    with pytest.raises(StateError, match="keyword library is empty"):
        acs.search(tmp_path, "x", ["", " "], fake({}), source="x")
    with pytest.raises(StateError, match="no search adapter"):
        acs.search(tmp_path, "substack", ["agents"], fake({}), source="substack")
    assert not acs.results_path(tmp_path, "x").exists()


def test_found_counts_distinct_posts_keeps_every_account_and_shows_the_newest_links(tmp_path):
    clock = clock_from()
    acs.search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@a", "https://x.com/a/status/1", "2026-12-01"),
        ("@a", "https://x.com/a/status/2", "2026-12-09"),
        ("@b", "https://x.com/b/status/3", None)]}), source="x", clock=clock)
    acs.search(tmp_path, "x", ["evals"], fake({"evals": [
        ("@a", "https://x.com/a/status/2", "2026-12-09"),
        ("@a", "https://x.com/a/status/4", "2026-12-12"),
        ("@a", "https://x.com/a/status/5", "2026-12-11")]}), source="x", clock=clock)
    found = acs.found(acs.load(tmp_path, "x"))
    assert set(found) == {"@a", "@b"}, "an account with one post is not dropped (rule 8)"
    a = found["@a"]
    assert a["posts"] == 4, "the same post found by two keywords counts once"
    assert a["keywords"] == ["agents", "evals"]
    assert a["links"] == ["https://x.com/a/status/4", "https://x.com/a/status/5",
                          "https://x.com/a/status/2"]
    assert found["@b"]["posts"] == 1


# ---------------------------------------------------------------- the board


def feeds_root(tmp_path, seed_text="@kept\n"):
    cfg = feeds_config.load()
    seed_file = tmp_path / "seed-x.txt"
    seed_file.write_text(seed_text, encoding="utf-8")
    plat = SimpleNamespace(**{**cfg.platforms["x"].__dict__, "seed_list": str(seed_file)})
    d = tmp_path / "sessions" / "2026-12-14"
    d.mkdir(parents=True)
    rec = {"session_id": "x-1", "platform": "x",
           "posts": [{"position": 1, "post_id": "a", "author": "Kept"},
                     {"position": 2, "post_id": "b", "author": "shown"}]}
    (d / "x-1.json").write_text(json.dumps(rec), encoding="utf-8")
    return cfg, plat


def test_the_payload_puts_finds_beside_the_feeds_evidence(tmp_path):
    cfg, plat = feeds_root(tmp_path)
    acs.search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@shown", "https://x.com/shown/status/1", None),
        ("@kept", "https://x.com/kept/status/2", None),
        ("@new", "https://x.com/new/status/3", None)]}), source="x", clock=clock_from())
    out = accounts.board_payload(cfg, plat, tmp_path)
    rows = {r["account"]: r for r in out["rows"]}
    assert rows["@new"]["found"]["posts"] == 1 and rows["@new"]["seen"] == 0
    assert rows["@new"]["followed"] is False and rows["@kept"]["followed"] is True
    assert rows["@kept"]["found"]["keywords"] == ["agents"], "followed is marked, not removed"
    assert out["search"]["searches"] == 1 and out["search"]["after_each_run"] is False
    # Not searched is not "searched and found nobody" (rule 6).
    plat_dd = SimpleNamespace(**{**plat.__dict__, "key": "dailydev"})
    assert accounts.board_payload(cfg, plat_dd, tmp_path)["search"] is None


def test_the_keyword_library_travels_and_a_missing_file_is_not_no_keywords(tmp_path):
    cfg, plat = feeds_root(tmp_path)
    lib = tmp_path / "lane-inputs.json"
    sel = SimpleNamespace(**{**cfg.selection.__dict__, "lane_inputs_file": str(lib)})
    cfg2 = SimpleNamespace(**{**cfg.__dict__, "selection": sel})
    assert accounts.board_payload(cfg2, plat, tmp_path)["keyword_library"] is None
    lib.write_text(json.dumps({"read_at": "2026-12-15T09:00:00+05:30", "source": "lane",
                               "interests": [], "keywords": ["evals", "agents"]}),
                   encoding="utf-8")
    out = accounts.board_payload(cfg2, plat, tmp_path)["keyword_library"]
    assert out == {"keywords": ["agents", "evals"], "read_at": "2026-12-15T09:00:00+05:30"}


def test_a_searched_platform_with_no_search_yet_says_so(tmp_path):
    cfg, plat = feeds_root(tmp_path)
    out = accounts.board_payload(cfg, plat, tmp_path)
    assert out["search"]["searches"] == 0 and not any("found" in r for r in out["rows"])


def test_the_board_lists_finds_most_posts_first_and_lets_them_be_decided(tmp_path):
    cfg, plat = feeds_root(tmp_path)
    acs.search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@one", "https://x.com/one/status/1", None),
        ("@two", "https://x.com/two/status/2", None),
        ("@two", "https://x.com/two/status/3", None)]}), source="x", clock=clock_from())
    payload = {"payload": {"x": accounts.board_payload(cfg, plat, tmp_path)}, "copy": COPY}
    view = lc.feed_accounts(payload, platform="x", item_decisions={}, show="found")
    assert [r["account"] for r in view["rows"]] == ["@two", "@one"]
    assert view["counts"]["found"] == 2 and view["search"]["searches"] == 1
    assert {"@one", "@two"} <= lc.account_targets(payload, "x"), "a find may be decided"
    every = lc.feed_accounts(payload, platform="x", item_decisions={})
    # Besides the finds, only the followed @kept: the session is not labelled, and
    # review.records reads labelled sessions only.
    assert {r["account"] for r in every["rows"]} == {"@kept", "@one", "@two"}


# ----------------------------------------------------------- the command's hook


def test_the_hook_after_a_run_does_nothing_while_it_is_off(tmp_path, monkeypatch):
    from scripts import browser_feeds as bf

    cfg = feeds_config.load()
    assert cfg.account_search.after_each_run is False
    monkeypatch.setattr(bf, "cmd_search_accounts",
                        lambda *a: pytest.fail("searched while after_each_run is false"))
    bf.search_after_run(cfg, tmp_path, "x")


def test_a_failed_search_after_a_run_never_fails_the_run(tmp_path, monkeypatch, capsys):
    from scripts import browser_feeds as bf

    cfg = feeds_config.load()
    on = SimpleNamespace(**{**cfg.__dict__, "account_search": feeds_config.AccountSearch(
        after_each_run=True, platforms=cfg.account_search.platforms)})

    def boom(*a):
        raise RuntimeError("no key")
    monkeypatch.setattr(bf, "cmd_search_accounts", boom)
    bf.search_after_run(on, tmp_path, "x")
    err = capsys.readouterr().err
    assert "account search after the run did not run: RuntimeError: no key" in err
