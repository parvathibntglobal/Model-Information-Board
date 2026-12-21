"""The Models hub's map (judge/models_hub.py `map_view`, /models-hub/map):
site review phase 6, part E, Option A decided on #798.

Pinned without a database: a post is one report per model however many entries
it filed, and is counted once when it reaches the model through both its ids;
the split puts each post on one side so the bar is the reports; a post with an
unknown author adds a report and no person; fewer sided posts than Compare's
floor is `too_few`, not a lean; an assistant with no registry row is
`not_tracked`, and one in the registry with no reports takes the assistants
page's own state; a model without reports is counted, not listed; groups list
most reported first; no score in the payload (rule 3); the route is a public
read; the page draws each absence in words.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from judge import models_hub

T = datetime(2026, 12, 20, 9, tzinfo=UTC)


class FakeConn:
    """Answers the map's post query, then the registry query."""

    def __init__(self, posts, registry):
        self.posts, self.registry = posts, registry

    def execute(self, sql, params=()):
        self._sql = sql
        return self

    def fetchall(self):
        if "bool_or" in self._sql:
            return self.posts
        return self.registry


def run(monkeypatch, posts, registry, groups, *, searched=(), listed=()):
    import judge.assistants as a
    import judge.config as config

    monkeypatch.setattr(config, "assistant_groups", lambda: {"groups": groups})
    monkeypatch.setattr(config, "category_scores", lambda: {"min_sided_reports": 3})
    monkeypatch.setattr(a, "_coverage", lambda conn: (set(listed), set(searched)))
    monkeypatch.setattr(a, "_registry", lambda conn, ids: {
        cid: {"id": "mv-" + cid, "canonical_id": cid, "display_name": cid.upper()}
        for cid in ids if cid in {r[0] for r in registry}})
    return models_hub.map_view(FakeConn(posts, registry))


GROUPS = [{"key": "works-for-you", "members": ["a/one", "a/missing", "a/quiet"]},
          {"key": "workspaces", "members": []},
          {"key": "coding-builders", "members": ["c/code"]}]


def test_a_post_is_one_report_and_the_bar_is_the_reports(monkeypatch):
    posts = [  # (model, post, author, date, positive?, negative?)
        ("m/big", 1, "u1", T, True, False),
        ("m/big", 2, "u2", T, True, True),     # said both
        ("m/big", 3, None, T, False, False),   # neutral, author unknown
        ("m/big", 4, "u1", T, False, True),
        ("m/big", 4, "u1", T, False, True),    # the same post through the model's other id
    ]
    registry = [("m/big", "Big"), ("m/none", "None")]
    out = run(monkeypatch, posts, registry, GROUPS)
    models = out["groups"][0]
    assert models["key"] == "models"
    (big,) = models["rows"]
    assert big["reports"] == 4 and big["people"] == 2
    assert big["split"] == {"positive": 2, "negative": 2, "neutral": 1, "both": 1}
    s = big["split"]
    assert s["positive"] + s["negative"] - s["both"] + s["neutral"] == big["reports"]
    assert big["state"] == "reports"  # 3 posts took a side, the floor is 3
    assert models["no_reports"] == 1   # m/none: counted, not listed


def test_too_few_sided_posts_is_its_own_state(monkeypatch):
    posts = [("m/small", 1, "u1", T, True, False), ("m/small", 2, "u2", T, False, False)]
    out = run(monkeypatch, posts, [("m/small", "Small")], GROUPS)
    assert out["groups"][0]["rows"][0]["state"] == "too_few"


def test_assistant_states_follow_the_assistants_page(monkeypatch):
    posts = [("c/code", n, f"u{n}", T, True, False) for n in range(3)]
    registry = [("a/one", "One"), ("a/quiet", "Quiet"), ("c/code", "Code")]
    out = run(monkeypatch, posts, registry, GROUPS, searched={"mv-a/quiet"})
    assistants = {r["id"]: r for r in out["groups"][1]["rows"]}
    assert assistants["a/missing"]["state"] == "not_tracked"  # no registry row
    assert assistants["a/quiet"]["state"] == "no_reports"     # searched, nothing found
    assert assistants["a/one"]["state"] == "not_tracked"      # in the registry, nothing searches it
    coding = out["groups"][2]
    assert coding["key"] == "coding" and coding["rows"][0]["reports"] == 3
    # Grouped models never repeat in the models group.
    assert not out["groups"][0]["rows"]


def test_no_score_reaches_the_payload(monkeypatch):
    posts = [("m/big", n, f"u{n}", T, n % 2 == 0, n % 3 == 0) for n in range(9)]
    out = run(monkeypatch, posts, [("m/big", "Big")], GROUPS)
    keys = {k for g in out["groups"] for r in g["rows"] for k in r}
    assert keys <= {"id", "name", "state", "reports", "people", "newest", "split"}
    assert set(out) == {"groups", "min_sided_reports"}


def test_the_route_is_a_public_read():
    from starlette.requests import Request

    from judge import app, gate

    req = Request({"type": "http", "method": "GET", "path": "/models-hub/map",
                   "query_string": b"", "headers": []})
    assert gate.is_public_read(req)
    assert "/models-hub/map" in [r.path for r in app.app.routes]


def test_the_page_draws_each_absence_in_words():
    src = (Path(__file__).resolve().parents[1] / "web" / "src" / "models" / "hub"
           / "ModelsMap.jsx").read_text(encoding="utf-8")
    for words in ("too few to say",
                  "not searched: no entry in our registry, so nothing collects reports on these",
                  "searched, nothing found: we search for these",
                  "search starting: the first search has not finished",
                  "no reports yet; the catalogue below lists each"):
        assert words in src, words
    assert "no score" in src.lower()
    # The order within a group is by reports and nothing else, and says so
    # (#809 review).
    assert "in order of how many reports" in src
    assert "not a measure of how good a model is or how much it is" in src
