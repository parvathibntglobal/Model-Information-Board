"""THREAD RADAR, Hacker News (hn.py): no network, no model."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web/src/kitepulse/thread_radar"))
import engine  # noqa: E402
import hn  # noqa: E402

NOW = datetime(2026, 12, 2, tzinfo=UTC)
RECENT = int(NOW.timestamp()) - 3600


def test_config_loads_and_every_key_is_required(tmp_path):
    cfg = hn.load()
    assert cfg["days"] >= 1 and cfg["comment_queries"]
    text = hn.HN_FILE.read_text(encoding="utf-8")
    bad = tmp_path / "hn.yaml"
    bad.write_text(text.replace("max_tree_reads:", "max_tree_readz:"), encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        hn.load(bad)
    bad.write_text(text.replace("'^Show HN:'", "'^Show HN:('"), encoding="utf-8")
    with pytest.raises(engine.ConfigError):                      # bad regex fails at load
        hn.load(bad)


def test_every_configured_query_is_quoted():
    """Unquoted words match near-words on Algolia ("Codex" found "Advent of
    Code", probe 2026-12-02), so each query starts with a quoted phrase,
    except single words that are tool or setting names."""
    cfg = hn.load()
    allowed_bare = {"subagents", "cleanupPeriodDays", "babysitting agents",
                    "transcripts \"Claude Code\""}
    qs = [q for v in cfg["comment_queries"].values() for q in v]
    qs += cfg["story_queries"] + cfg["ask_queries"]
    assert all(q.startswith('"') or q in allowed_bare for q in qs), qs


def test_clean_keeps_paragraphs_and_decodes():
    assert hn.clean("I can&#x27;t<p>see <i>what</i> my agents do") == \
        "I can't\n\nsee what my agents do"
    assert hn.clean(None) == ""


def test_story_class():
    cfg = hn.load()
    assert hn.story_class(cfg, "Ask HN: Who is hiring? (December 2026)")[0] == "skip"
    assert hn.story_class(cfg, "Show HN: Fleetlayer")[0] == "launch"
    assert hn.story_class(cfg, "Multiagent coding is the future") == ("story", None)


class _Api:
    """Canned Algolia answers by path and query."""
    def __init__(self, searches, items):
        self.searches, self.items, self.calls, self.errors = searches, items, 0, 0

    def get(self, path, params, name):
        self.calls += 1
        if path == hn.SEARCH:
            return {"hits": self.searches.get((params["tags"], params["query"]), []),
                    "nbHits": 1}
        return self.items.get(path.rsplit("/", 1)[1])


def _cfg():
    cfg = hn.load()
    cfg.update(comment_queries={"office": ['"multiple agents"']}, story_queries=[],
               ask_queries=[], max_tree_reads=5)
    return cfg


def _comment(cid, story, title, text, parent):
    return {"objectID": cid, "story_id": story, "story_title": title, "comment_text": text,
            "parent_id": parent, "author": "a", "created_at": "2026-12-01"}


def test_collect_groups_reads_trees_and_sorts_out_hiring_and_launches(tmp_path):
    searches = {("comment", '"multiple agents"'): [
        _comment("11", "1", "Multiagent coding is the future",
                 "How do you keep track of multiple agents?", "10"),
        _comment("21", "2", "Show HN: Fleetlayer", "I run multiple agents", "2"),
        _comment("31", "3", "Ask HN: Who wants to be hired? (December 2026)",
                 "multiple agents, Python", "3")]}
    tree = {"id": 1, "title": "Multiagent coding is the future", "points": 300,
            "children": [
                {"id": 10, "text": "I run 6 agents", "created_at_i": RECENT, "children": [
                    {"id": 11, "text": "How do you keep track of multiple agents?",
                     "created_at_i": RECENT, "children": [
                         {"id": 12, "text": "same", "created_at_i": RECENT}]}]},
                {"id": 13, "text": "Our token bill doubled with subagents",
                 "created_at_i": RECENT},
                {"id": 14, "text": "Old comment about Claude Code", "created_at_i": 1}]}
    log = engine.RunLog(tmp_path, echo=False)
    r = hn.collect(_cfg(), _Api(searches, {"1": tree}), log, NOW)
    log.close()
    assert [s["id"] for s in r["stories"]] == ["1"]
    cands = {c["id"]: c for c in r["stories"][0]["candidates"]}
    # the search hit gets its parent and reply count from the tree
    assert cands["11"]["parent_text"] == "I run 6 agents" and cands["11"]["direct_replies"] == 1
    # a tree comment matching tree_match_patterns is added; an old one is not
    assert "13" in cands and cands["13"]["found_by"][0].startswith("tree: ")
    assert "14" not in cands and "10" not in cands
    # search hits come before tree additions
    assert list(cands) == ["11", "13"]
    assert [s["title"] for s in r["research"]] == ["Show HN: Fleetlayer"]
    assert r["skipped"][0]["comment_hits_ignored"] == 1
    assert r["counts"]["trees_read"] == 1                          # launches' trees not read
