"""New accounts for a feed from keyword searches (2026-12-15, PROPOSED,
feat/browser-sources-admin; collect/browser_feeds/account_search.py).

The lane searches its keywords on X's, Reddit's and GitHub's APIs and records the
account behind each post that came back, with the keyword and the post's link and
nothing of its text. A person decides on the Accounts tab. These tests pin what is
recorded; that a failed, throttled or cut-short search is recorded as one and never
as "found nobody" (#761 review, point 1); the call cap and the nightly wait (point
2); retention of the record and the raw pages (point 3); the quota reading labelled
for the API usage panel (point 5); that nothing found is dropped; and that the board
lists and lets a person decide on the finds. No network: the searchers are stand-ins.
"""
from __future__ import annotations

import copy
import json
import os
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
START = "2026-12-15T09:00:00+05:30"


def clock_from(start=START):
    t = [datetime.fromisoformat(start)]

    def tick():
        t[0] += timedelta(minutes=1)
        return t[0]
    return tick


def run_search(root, platform, keywords, searcher, *, max_calls=10, clock=None):
    return acs.search(root, platform, keywords, searcher, source=platform, pages=1,
                      max_calls=max_calls, clock=clock or clock_from())


# ------------------------------------------------------------------ the contract


def raw_contract():
    return yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))


def test_the_contract_searches_three_platforms_by_hand_with_a_cap():
    cfg = feeds_config.load()
    s = cfg.account_search
    assert s.after_each_run is False, "searching after every run is a decision, not a default"
    assert set(s.platforms) == {"x", "reddit", "github"}
    assert {k: p.source for k, p in s.platforms.items()} == {
        "x": "x", "reddit": "reddit", "github": "github"}
    assert all(p.max_calls_per_run >= p.pages for p in s.platforms.values())
    # The RapidAPI arms wait for every nightly user of the keys the guard knows.
    rapid = {"scheduled-fetches.yml", "agent-fetches.yml", "industry-ai-harvest.yml",
             "coding-lane.yml"}
    assert set(s.platforms["x"].waits_for) == rapid == set(s.platforms["reddit"].waits_for)
    assert s.platforms["github"].waits_for == ()


@pytest.mark.parametrize("change, problem", [
    (lambda a: a["platforms"].update(substack={"source": "substack", "pages": 1}),
     "platforms.substack: no search adapter"),
    (lambda a: a["platforms"]["x"].update(pages=0), "platforms.x.pages: must be at least 1"),
    (lambda a: a["platforms"]["x"].update(source=" "), "platforms.x.source: must not be empty"),
    (lambda a: a["platforms"]["x"].pop("max_calls_per_run"),
     "platforms.x.max_calls_per_run: missing"),
    (lambda a: a["platforms"]["x"].update(pages=3, max_calls_per_run=2),
     "max_calls_per_run: 2 is below one keyword's 3 pages"),
    (lambda a: a["platforms"]["x"].update(waits_for=["nightly-nothing.yml"]),
     "'nightly-nothing.yml' is not a workflow in nightly_guard.yaml"),
    (lambda a: a.pop("keep_days"), "account_search.keep_days: missing"),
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


# ------------------------------------------------- judging a run (review point 1)


def reddit_run(posts=(), **record):
    """A stand-in RedditRun: the fields failure_of reads, and the posts."""
    base = {"http_errors": 0, "rate_limited": False, "empty_response": 0}
    return SimpleNamespace(posts=list(posts), **{**base, **record})


POST = SimpleNamespace(subreddit="LocalLLaMA", url="https://www.reddit.com/r/LocalLLaMA/c/1",
                       created_at=None)


def test_a_throttled_reddit_search_is_an_error_not_found_nobody(tmp_path):
    """The Reddit adapter counts a 429 in `rate_limited` and leaves `http_errors` at 0;
    the search was judged by http_errors alone and stored a throttled keyword as a
    success with no finds (#761 review, point 1)."""
    throttled = reddit_run(rate_limited=True)

    def searcher(kw):
        return acs.judged(throttled, acs.finds_reddit(throttled.posts), 1)

    (line,) = run_search(tmp_path, "reddit", ["agents"], searcher)
    assert line["error"] == "RuntimeError: rate-limited" and line["finds"] == []
    s = acs.summary(acs.load(tmp_path, "reddit"), keep_days=30)
    assert s["failed"] == 1 and s["by_keyword"][0]["failed"] == 1


@pytest.mark.parametrize("record, says", [
    ({"empty_response": 2}, "2 page(s) came back empty after retries"),
    ({"http_errors": 1}, "1 request(s) failed"),
])
def test_an_empty_or_failed_page_with_no_posts_is_an_error(tmp_path, record, says):
    run = reddit_run(**record)
    (line,) = run_search(tmp_path, "reddit", ["agents"],
                         lambda kw: acs.judged(run, acs.finds_reddit(run.posts), 1))
    assert says in line["error"] and line["finds"] == []


def test_a_search_that_failed_partway_keeps_its_posts_and_says_it_was_cut_short(tmp_path):
    part = reddit_run([POST], rate_limited=True)
    (line,) = run_search(tmp_path, "reddit", ["agents"],
                         lambda kw: acs.judged(part, acs.finds_reddit(part.posts), 2))
    assert line["error"] is None and line["truncated"] == "rate-limited"
    assert [f["account"] for f in line["finds"]] == ["r/localllama"]
    assert acs.summary([line], keep_days=30)["truncated"] == 1


# --------------------------------------------------------- running and recording


def fake(results):
    """A searcher: keyword -> list of (account, link, posted_at), or an exception."""
    def run(kw):
        r = results[kw]
        if isinstance(r, Exception):
            raise r
        return {"finds": [{"account": a, "link": u, "posted_at": p} for a, u, p in r],
                "calls": 1, "truncated": None}
    return run


def test_every_keyword_is_one_line_and_a_failed_call_is_not_found_nobody(tmp_path):
    lines = run_search(tmp_path, "x", ["agents", " evals ", "", "agents"], fake({
        "agents": [("@a", "https://x.com/a/status/1", "2026-12-10")],
        "evals": RuntimeError("429 from the provider"),
    }))
    assert [e["keyword"] for e in lines] == ["agents", "evals"]
    ok, failed = lines
    assert ok["error"] is None and ok["calls"] == 1 and ok["finds"][0]["account"] == "@a"
    assert failed["finds"] == [] and failed["calls"] is None
    assert "429 from the provider" in failed["error"]
    stored = acs.load(tmp_path, "x")
    assert stored == lines
    # No post text is kept: a find is an account, a link and a date.
    assert all(set(f) == {"account", "link", "posted_at"} for e in stored for f in e["finds"])
    s = acs.summary(stored, keep_days=30)
    assert s["searches"] == 2 and s["failed"] == 1 and "429" in s["last_error"]
    per = {k["keyword"]: k for k in s["by_keyword"]}
    a = per["agents"]
    assert (a["searches"], a["posts"], a["accounts"]) == (1, 1, 1)
    assert per["evals"]["failed"] == 1 and per["evals"]["posts"] == 0
    assert "429" in per["evals"]["last_error"]


def test_no_keywords_and_an_unsearched_platform_are_refused(tmp_path):
    with pytest.raises(StateError, match="keyword library is empty"):
        run_search(tmp_path, "x", ["", " "], fake({}))
    with pytest.raises(StateError, match="no search adapter"):
        run_search(tmp_path, "substack", ["agents"], fake({}))
    assert not acs.results_path(tmp_path, "x").exists()


def test_found_counts_distinct_posts_keeps_every_account_and_shows_the_newest_links(tmp_path):
    clock = clock_from()
    run_search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@a", "https://x.com/a/status/1", "2026-12-01"),
        ("@a", "https://x.com/a/status/2", "2026-12-09"),
        ("@b", "https://x.com/b/status/3", None)]}), clock=clock)
    run_search(tmp_path, "x", ["evals"], fake({"evals": [
        ("@a", "https://x.com/a/status/2", "2026-12-09"),
        ("@a", "https://x.com/a/status/4", "2026-12-12"),
        ("@a", "https://x.com/a/status/5", "2026-12-11")]}), clock=clock)
    found = acs.found(acs.load(tmp_path, "x"))
    assert set(found) == {"@a", "@b"}, "an account with one post is not dropped (rule 8)"
    a = found["@a"]
    assert a["posts"] == 4, "the same post found by two keywords counts once"
    assert a["keywords"] == ["agents", "evals"]
    assert a["links"] == ["https://x.com/a/status/4", "https://x.com/a/status/5",
                          "https://x.com/a/status/2"]
    assert found["@b"]["posts"] == 1


# ----------------------------------------------------- the call cap (review point 2)


def test_the_cap_leaves_keywords_out_as_not_searched_and_takes_the_oldest_first(tmp_path):
    asked = []

    def searcher(kw):
        asked.append(kw)
        return {"finds": [], "calls": 1, "truncated": None}

    clock = clock_from()
    first = run_search(tmp_path, "x", ["c", "a", "b"], searcher, max_calls=2, clock=clock)
    assert asked == ["a", "b"]
    left = [e for e in first if e["not_searched"]]
    assert [e["keyword"] for e in left] == ["c"] and left[0]["calls"] == 0
    assert "cap of 2 calls" in left[0]["not_searched"]
    s = acs.summary(acs.load(tmp_path, "x"), keep_days=30)
    assert s["searches"] == 2 and s["not_searched"] == 1
    assert {k["keyword"]: k["not_searched"] for k in s["by_keyword"]}["c"] == 1
    # The next run starts with the keyword never asked, then the one asked longest ago.
    asked.clear()
    run_search(tmp_path, "x", ["a", "b", "c"], searcher, max_calls=2, clock=clock)
    assert asked == ["c", "a"]


def test_the_plan_is_known_before_any_call():
    asked, left = acs.plan(["a", "b", "c"], [], pages=2, max_calls=5)
    assert asked == ["a", "b"] and left == ["c"], "two keywords of 2 pages fit a cap of 5"


def test_the_search_waits_for_a_nightly_run_and_refuses_when_it_cannot_ask():
    from scripts import browser_feeds as bf

    def busy(name):
        return name == "agent-fetches.yml", f"{name} run 9 is still going"

    with pytest.raises(StateError, match="agent-fetches.yml run 9 is still going"):
        bf.nightly_wait(("scheduled-fetches.yml", "agent-fetches.yml"), "x", still_running=busy)

    def unreachable(name):
        raise OSError("no network")

    with pytest.raises(StateError, match="refusing rather than guessing"):
        bf.nightly_wait(("agent-fetches.yml",), "x", still_running=unreachable)
    bf.nightly_wait(("agent-fetches.yml",), "x", still_running=lambda n: (False, "idle"))
    bf.nightly_wait((), "github", still_running=lambda n: pytest.fail("asked for no list"))


# --------------------------------------------------- retention (review point 3)


def test_searches_older_than_keep_days_leave_the_record(tmp_path):
    run_search(tmp_path, "x", ["old"], fake({"old": [("@o", "https://x.com/o/status/1", None)]}),
               clock=clock_from("2026-11-01T09:00:00+05:30"))
    run_search(tmp_path, "x", ["new"], fake({"new": [("@n", "https://x.com/n/status/2", None)]}),
               clock=clock_from())
    now = datetime.fromisoformat(START)
    assert acs.prune(tmp_path, "x", 30, now) == 1
    assert [e["keyword"] for e in acs.load(tmp_path, "x")] == ["new"]
    assert set(acs.found(acs.load(tmp_path, "x"))) == {"@n"}
    assert acs.prune(tmp_path, "x", 30, now) == 0


def test_search_pages_older_than_the_text_retention_are_deleted(tmp_path):
    base = acs.raw_root(tmp_path) / "raw" / "ab"
    base.mkdir(parents=True)
    old, new = base / "old.json", base / "new.json"
    old.write_text("{}", encoding="utf-8")
    new.write_text("{}", encoding="utf-8")
    now = datetime.fromisoformat(START)
    stamp = (now - timedelta(days=31)).timestamp()
    os.utime(old, (stamp, stamp))
    assert acs.prune_raw(tmp_path, 30, now) == 1
    assert not old.exists() and new.exists()
    assert acs.prune_raw(tmp_path / "nowhere", 30, now) == 0


@pytest.mark.parametrize("entry", ["run", "capture"])
def test_a_feed_run_clears_old_searches_even_when_nobody_searches(tmp_path, capsys, entry):
    """Searching is by hand, so retention cannot wait for a search: every feed
    run (and capture) prunes the record and the search pages too (#761 review)."""
    from collect.browser_feeds import session

    raw = raw_contract()
    raw["selection"]["model_names_file"] = ""
    raw["selection"]["exchange_dir"] = str(tmp_path / "exchange")
    if entry == "capture":
        raw["platforms"]["x"]["account_label"] = ""  # the guard refuses: no browser
    cfg = feeds_config.parse(raw)
    plat = next(p for p in cfg.platforms.values() if p.capture_only) if entry == "run" \
        else cfg.platforms["x"]
    now = datetime.fromisoformat(START)

    run_search(tmp_path, "reddit", ["old"], fake({"old": [("u/o", "https://r/1", None)]}),
               clock=clock_from("2026-11-01T09:00:00+05:30"))
    run_search(tmp_path, "reddit", ["new"], fake({"new": [("u/n", "https://r/2", None)]}),
               clock=clock_from())
    page = acs.raw_root(tmp_path) / "raw" / "ab" / "old.json"
    page.parent.mkdir(parents=True)
    page.write_text("{}", encoding="utf-8")
    stamp = (now - timedelta(days=cfg.clear_text_after_days + 1)).timestamp()
    os.utime(page, (stamp, stamp))

    getattr(session, entry)(cfg, plat, tmp_path, now=now)
    out = capsys.readouterr().out
    assert not page.exists()
    assert [e["keyword"] for e in acs.load(tmp_path, "reddit")] == ["new"]
    assert "dropped 1 account search" in out and "deleted 1 account search page" in out


# ---------------------------------------------- spend in one place (review point 5)


def test_each_search_reads_its_quota_onto_the_boards_meter(monkeypatch):
    seen = {}
    monkeypatch.setattr("collect.usage.record_rapidapi_quota", lambda **kw: seen.update(kw))
    monkeypatch.setenv(acs.BOARD_DB_ENV, "postgresql://board.invalid/db")
    run = SimpleNamespace(quota_remaining=900, quota_limit=1000, quota_reset_seconds=60)
    acs._record_quota(run, read_on="reddit", api_key="k")
    assert seen["read_by"] == "account_search" and seen["read_on"] == "reddit"
    assert seen["database_url"] == "postgresql://board.invalid/db"
    assert seen["env_database"] is False, "DATABASE_URL is the lane's database on that machine"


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
    run_search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@shown", "https://x.com/shown/status/1", None),
        ("@kept", "https://x.com/kept/status/2", None),
        ("@new", "https://x.com/new/status/3", None)]}))
    out = accounts.board_payload(cfg, plat, tmp_path)
    rows = {r["account"]: r for r in out["rows"]}
    assert rows["@new"]["found"]["posts"] == 1 and rows["@new"]["seen"] == 0
    assert rows["@new"]["followed"] is False and rows["@kept"]["followed"] is True
    assert rows["@kept"]["found"]["keywords"] == ["agents"], "followed is marked, not removed"
    assert out["search"]["searches"] == 1 and out["search"]["after_each_run"] is False
    assert out["search"]["keep_days"] == cfg.account_search.keep_days
    # Switched off, the earlier finds are still listed and the page is told so.
    assert out["search"]["enabled"] is False
    assert rows["@new"]["selection"] == [0, 0] and rows["@new"]["worth_a_look"] is False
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
    run_search(tmp_path, "x", ["agents"], fake({"agents": [
        ("@one", "https://x.com/one/status/1", None),
        ("@two", "https://x.com/two/status/2", None),
        ("@two", "https://x.com/two/status/3", None)]}))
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
        enabled=True, after_each_run=True, keep_days=30,
        platforms=cfg.account_search.platforms)})

    def boom(*a):
        raise RuntimeError("no key")
    monkeypatch.setattr(bf, "cmd_search_accounts", boom)
    bf.search_after_run(on, tmp_path, "x")
    err = capsys.readouterr().err
    assert "account search after the run did not run: RuntimeError: no key" in err


# ── the switch (2026-12-16: keyword searches for accounts are the account
#    discovery agent's, which is separate from AI Watch) ──


def test_the_contract_has_the_search_switched_off_and_the_switch_is_required():
    assert feeds_config.load().account_search.enabled is False
    raw = raw_contract()
    raw["account_search"].pop("enabled")
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert "account_search.enabled: missing" in str(e.value)


def test_a_switched_off_search_refuses_before_reading_keywords_or_calling(tmp_path, monkeypatch):
    from scripts import browser_feeds as bf

    cfg = feeds_config.load()
    monkeypatch.setattr(bf.selection, "load_lane_inputs",
                        lambda *a: pytest.fail("read the keywords while switched off"))
    monkeypatch.setattr(bf, "nightly_wait",
                        lambda *a, **k: pytest.fail("asked GitHub while switched off"))
    monkeypatch.setattr(acs, "searcher_for",
                        lambda *a, **k: pytest.fail("built a searcher while switched off"))
    for key in sorted(cfg.account_search.platforms):
        with pytest.raises(bf.StateError, match="account_search.enabled is false"):
            bf.cmd_search_accounts(cfg, tmp_path, key)


def test_a_switched_off_search_never_runs_after_a_run_even_when_asked_to(tmp_path, monkeypatch):
    from scripts import browser_feeds as bf

    cfg = feeds_config.load()
    off = SimpleNamespace(**{**cfg.__dict__, "account_search": feeds_config.AccountSearch(
        enabled=False, after_each_run=True, keep_days=30,
        platforms=cfg.account_search.platforms)})
    monkeypatch.setattr(bf, "cmd_search_accounts",
                        lambda *a: pytest.fail("searched while switched off"))
    bf.search_after_run(off, tmp_path, "x")
