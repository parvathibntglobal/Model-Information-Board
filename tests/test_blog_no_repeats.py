"""The blog planner does not retell a story or repeat an FAQ question.

Measured 2026-10-30 over the 283 stored posts not rejected: 38 pairs of posts
shared half or more of their sources, and 81 FAQ questions were answered in 2
to 5 posts each. The topic planner's fresh-first rule read only the packs on the
machine that ran it, so on any other machine it did nothing. No database here.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gsb", ROOT / "generate_sample_blogs.py")
g = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(g)


def _rec(subject, docs=(), faq=(), plan_key=None):
    return {"plan_key": plan_key, "subject": subject, "documents": set(docs), "faq": list(faq)}


def test_faq_questions_are_read_from_an_exported_body():
    body = [["h2", {"text": "How it works", "id": "how"}], ["h3", "Not a question"],
            ["h2", {"text": "Questions people ask", "num": "FAQ", "id": "faq"}],
            ["h3", "Is GPT-6 Sol good for coding?"], ["p", "Yes."],
            ["h3", "How much does GPT-6 Sol cost?"], ["p", "..."],
            ["h3", "List prices"]]
    # "List prices" is an h3 after the FAQ with no h2 between: export_post
    # writes it there, and it is not a question.
    assert g.faq_questions(body)[:2] == ["Is GPT-6 Sol good for coding?",
                                         "How much does GPT-6 Sol cost?"]


def test_used_sources_are_gathered_by_subject():
    used, by = g.used_sources([_rec("openai/gpt-6-sol", ["t1", "t2"]), _rec("concept/rag", ["i1"]),
                               _rec(None, ["t9"])])
    assert used == {"t1", "t2", "i1", "t9"}
    assert by == {"openai/gpt-6-sol": {"t1", "t2"}, "concept/rag": {"i1"}}


def test_a_post_mostly_from_used_sources_is_a_repeat():
    same = {"t1", "t2", "t3"}
    assert g.repeat_share(["t1", "t2", "t3", "t4"], same) == 0.75
    assert g.repeat_share(["t4", "t5"], same) == 0.0
    assert g.repeat_share([], same) == 0.0


def test_faq_questions_are_taken_per_subject_and_per_model():
    recs = [_rec("openai/gpt-6-sol", faq=["Is GPT-6 Sol good for coding?"]),
            _rec("anthropic/claude-opus-5+openai/gpt-6-sol",
                 faq=["Is GPT-6 Sol cheaper than Opus 5?"]),
            _rec("concept/rag", faq=["What is RAG?"]),
            _rec("concept/memory", faq=["How does agent memory work?"])]
    sol = g.taken_faq(recs, "openai/gpt-6-sol")
    assert g.norm_heading("Is GPT-6 Sol good for coding?") in sol
    # A pair naming the model counts too.
    assert g.norm_heading("Is GPT-6 Sol cheaper than Opus 5?") in sol
    assert g.norm_heading("What is RAG?") not in sol
    assert g.taken_faq(recs, "concept/rag") == {g.norm_heading("What is RAG?")}


def test_a_repeated_faq_question_is_refused_and_a_new_one_passes():
    taken = {g.norm_heading("Why do LLMs hallucinate?")}
    faq = [{"question": "why do LLMs hallucinate?", "answer": "x"},
           {"question": "Can retrieval stop hallucinations?", "answer": "x"}]
    v = g.faq_violations(faq, taken)
    assert len(v) == 1 and v[0].startswith("faq[0].question")


def test_the_repeat_cut_is_required_and_bounded():
    assert g.max_repeat_share(g.load_formats()) == pytest.approx(0.5)
    for bad in ({}, {"planner": {}}, {"planner": {"max_repeat_share": 0}},
                {"planner": {"max_repeat_share": 1.5}}):
        with pytest.raises(g.BuildError):
            g.max_repeat_share(bad)


def test_rejected_posts_free_their_sources(tmp_path, monkeypatch):
    """Only the files on this machine here; the shared table is read with the
    same rule (`state <> 'rejected'`) in post_records."""
    monkeypatch.setattr(g, "POSTS_OUT", tmp_path / "posts")
    monkeypatch.setattr(g, "PACKS", tmp_path / "packs")
    (tmp_path / "posts").mkdir()
    (tmp_path / "packs").mkdir()
    assert g.post_records(None) == []
    assert g.used_topic_items(None) == set()


def test_a_rewrite_is_not_refused_for_its_own_questions():
    """--format/--subject replaces the post, so its own FAQ is not taken; another
    post on the same subject still is (#588 review)."""
    recs = [_rec("openai/gpt-6-sol", faq=["Is GPT-6 Sol good for coding?"],
                 plan_key="field-report:openai/gpt-6-sol"),
            _rec("openai/gpt-6-sol", faq=["How much does GPT-6 Sol cost?"],
                 plan_key="cost-teardown:openai/gpt-6-sol")]
    taken = g.taken_faq(recs, "openai/gpt-6-sol", own_key="field-report:openai/gpt-6-sol")
    assert taken == {g.norm_heading("How much does GPT-6 Sol cost?")}


class _FakeTable:
    """Stands in for a connection to the shared blog_post table."""

    def __init__(self, rows):
        self.rows = rows

    def transaction(self):
        import contextlib
        return contextlib.nullcontext()

    def cursor(self, row_factory=None):
        rows = self.rows

        class _Cur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=None):
                pass

            def fetchall(self):
                return rows
        return _Cur()


def test_the_table_decides_for_any_post_it_holds(tmp_path, monkeypatch):
    """A local export of a post the table rejected no longer holds its sources on
    the machine that wrote it; a pack the table has never seen still counts."""
    import json

    posts, packs = tmp_path / "posts", tmp_path / "packs"
    posts.mkdir()
    (packs / "p1").mkdir(parents=True)
    monkeypatch.setattr(g, "POSTS_OUT", posts)
    monkeypatch.setattr(g, "PACKS", packs)
    (posts / "r.json").write_text(json.dumps({
        "provenance": {"plan_key": "field-report:m/rejected", "documents": ["t-rej"]},
        "body": []}), encoding="utf-8")
    (packs / "p1" / "pack.json").write_text(json.dumps({
        "post": {"plan": {"plan_key": "field-report:m/in-progress"}},
        "docs": [{"thread_context_id": "t-new"}]}), encoding="utf-8")
    table = _FakeTable([("field-report:m/rejected", "rejected", {"documents": ["t-rej"]}, [],
                         "r", "Rejected", "Field report"),
                        ("field-report:m/live", "approved", {"documents": ["t-live"]}, [],
                         "l", "Live", "Field report")])
    used, _by = g.used_sources(g.post_records(table))
    assert used == {"t-live", "t-new"}


def _post(subject, title, plan_key, docs=(), date=None, kicker="Field report"):
    return {**_rec(subject, docs, plan_key=plan_key), "title": title, "kicker": kicker,
            "date": date, "slug": plan_key.replace(":", "-").replace("/", "-")}


def test_the_stored_title_format_and_date_reach_the_records(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "POSTS_OUT", tmp_path / "posts")
    monkeypatch.setattr(g, "PACKS", tmp_path / "packs")
    prov = {"documents": ["i1"], "generated_at": "2026-10-16T09:00:00+00:00"}
    table = _FakeTable([("debate:concept/rag", "approved", prov, [], "debate-concept-rag",
                         "Retrieval on trial", "Debate")])
    (r,) = g.post_records(table)
    assert (r["title"], r["kicker"], r["date"], r["slug"]) == (
        "Retrieval on trial", "Debate", "2026-10-16", "debate-concept-rag")


def test_posts_on_a_subject_leave_out_other_subjects_and_the_post_itself():
    recs = [_post("concept/rag", "B", "debate:concept/rag", date="2026-11-01"),
            _post("concept/rag", "A", "field-guide:concept/rag", date="2026-10-01"),
            _post("concept/rag", "Mine", "myth:concept/rag", date="2026-12-01"),
            _post("concept/memory", "Other", "debate:concept/memory")]
    on = g.posts_on_subject(recs, "concept/rag", own_key="myth:concept/rag")
    assert [r["title"] for r in on] == ["A", "B"]


def test_automatic_planning_stops_at_the_cap_and_counts_no_rejections():
    """Rejected posts never reach the records (_stored_posts), so they do not count."""
    recs = [_post("m/x", str(i), f"f{i}:m/x") for i in range(3)] + [_post("m/y", "y", "f:m/y")]
    assert g.saturated(recs, "m/x", 3) == 3
    assert g.saturated(recs, "m/y", 3) is None
    assert g.saturated(recs, "m/z", 3) is None


def test_the_post_cap_is_required():
    assert g.max_auto_posts(g.load_formats()) >= 1
    for bad in ({}, {"planner": {}}, {"planner": {"max_auto_posts_per_subject": 0}},
                {"planner": {"max_auto_posts_per_subject": 2.5}},
                {"planner": {"max_auto_posts_per_subject": True}}):
        with pytest.raises(g.BuildError):
            g.max_auto_posts(bad)


def test_the_brief_lists_the_subjects_posts_and_what_they_share():
    on = [_post("concept/rag", "Retrieval on trial", "debate:concept/rag", docs=["i1", "i2"],
                date="2026-10-16", kicker="Debate")]
    text = g.on_subject_brief(on, ["i1", "i3", "i4"])
    assert "POSTS ALREADY ON THIS SUBJECT (1" in text
    assert ("Retrieval on trial (Debate, 2026-10-16) [debate-concept-rag]; "
            "shares 1 of this pack's 3 sources") in text
    assert "New here:" in text
    assert g.on_subject_brief([], ["i1"]) == ""


def test_a_post_without_source_ids_reads_not_known_never_zero():
    """#803 review, rule 4: no ids on either side is 'not known', not 'shares 0'."""
    on = [{**_post("concept/rag", "No ids", "debate:concept/rag"), "documents": set()}]
    text = g.on_subject_brief(on, ["i1", "i2"])
    assert "sources shared: not known" in text and "shares 0" not in text
    on = [_post("concept/rag", "Has ids", "debate:concept/rag", docs=["i1"])]
    assert "sources shared: not known" in g.on_subject_brief(on, [])


BLOG = "blog:example.substack.com|https://example.substack.com/p/one"


def test_one_article_under_the_lane_and_topic_spellings_is_one_source(tmp_path, monkeypatch):
    """#803 review: the coding lane names a blog article `feeds:blog:...`, topic_item
    names it `blog:...`. Unfolded, the two read as sharing nothing."""
    monkeypatch.setattr(g, "POSTS_OUT", tmp_path / "posts")
    monkeypatch.setattr(g, "PACKS", tmp_path / "packs")
    assert g.source_key("feeds:" + BLOG) == BLOG and g.source_key("devto:123") == "devto:123"
    assert g.source_key(None) is None
    prov = {"documents": ["feeds:" + BLOG, None]}
    table = _FakeTable([("debate:concept/rag", "approved", prov, [],
                         "debate-concept-rag", "Lane post", "Debate")])
    (r,) = g.post_records(table)
    assert r["documents"] == {BLOG}
    assert "shares 1 of this pack's 2 sources" in g.on_subject_brief([r], [BLOG, "devto:9"])
    assert g.repeat_share(["feeds:" + BLOG, "devto:9"], r["documents"]) == 0.5


def test_every_check_run_is_recorded_with_its_title_echoes(tmp_path, monkeypatch):
    """#803 review: checks.txt keeps only the last run, so refusals need a log."""
    import json

    monkeypatch.setattr(g, "PACKS", tmp_path)
    assert g.check_runs_tally() == "no check runs recorded on this machine"
    echo = "title: 'A' echoes another post's title 'B' (shares 3 words)"
    g.record_check_run("p1", "check", [echo, "numbers: x"], ["style: y"])
    g.record_check_run("p1", "ingest", [], [])
    log = (tmp_path / g.CHECK_RUNS).read_text(encoding="utf-8")
    runs = [json.loads(x) for x in log.splitlines()]
    assert [(r["mode"], r["blocking"], r["style"], r["title_echo"]) for r in runs] == [
        ("check", 2, 1, 1), ("ingest", 0, 0, 0)]
    assert g.check_runs_tally().startswith("title echo refused in 1 of 2 check runs (1 packs)")


def test_check_mode_runs_the_ingest_checks_and_stores_nothing(tmp_path, monkeypatch, capsys):
    """--check KEY: the checks --ingest runs, checks.txt and the run line, no store."""
    import json

    def no_db(*a, **k):
        pytest.fail("--check opened a database")

    monkeypatch.setattr(g, "PACKS", tmp_path)
    monkeypatch.setattr(g, "ROOT", tmp_path)
    monkeypatch.setattr(g.kpm, "applies", lambda lane: False)
    monkeypatch.setattr(g, "check", lambda *a, **k: ["numbers: 9 is not in the sources"])
    monkeypatch.setattr(g, "attach_figures", lambda essay, d: None)
    monkeypatch.setattr(g.psycopg, "connect", no_db)
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "pack.json").write_text(json.dumps({"post": {}, "docs": [], "facts": []}),
                                               encoding="utf-8")
    (tmp_path / "p1" / "essay.json").write_text(json.dumps({"title": "T"}), encoding="utf-8")
    g.ingest("p1", "postgresql://unused", check_only=True)
    assert (tmp_path / "p1" / "checks.txt").read_text(encoding="utf-8").startswith("1 blocking")
    assert "--check: nothing stored" in capsys.readouterr().out
    assert json.loads((tmp_path / g.CHECK_RUNS).read_text(encoding="utf-8"))["mode"] == "check"


def test_the_new_here_line_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "PACKS", tmp_path)
    for name, brief in (("a", "Reader: x\nNew here:    a count none had [3]\n"),
                        ("b", "- **New here:** source 4, unused before\n"),
                        ("c", "Reader: x\nNew here:\nThesis: y\n"), ("d", None)):
        (tmp_path / name).mkdir()
        if brief is not None:
            (tmp_path / name / "brief.md").write_text(brief, encoding="utf-8")
    assert [g.new_here_state(tmp_path / k) for k in "abcd"] == ["present", "present", "absent",
                                                              "no brief.md"]
    assert g.new_here_tally().startswith("2 of 3 packs")


def test_the_cap_summary_is_one_line_and_says_how_to_override(capsys):
    g.print_at_cap({"m/x": 5, "m/y": 3}, 3, 0, 2, "--subject S")
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and "passed over 2 subject(s)" in out[0] and "m/x (5)" in out[0]
    assert "--subject S" in out[0] and out[1].strip() == "planned 0 of the 2 asked for"
    g.print_at_cap({}, 3, 2, 2, "--subject S")
    assert capsys.readouterr().out == ""


def test_a_topic_title_need_not_name_the_topic_but_the_description_still_must():
    seo = {"primary": "rag pipeline", "secondary": [], "subject": ["RAG"], "title_names": []}
    essay = {"title": "The index nobody rebuilt", "description": "How a rag pipeline goes stale.",
             "tldr": "A rag pipeline ...", "keywords": ["rag pipeline"], "sections": [],
             "faq": []}
    v = g.seo_violations(essay, seo)
    assert not any(x.startswith("title:") for x in v)
    v2 = g.seo_violations({**essay, "description": "How an index goes stale."}, seo)
    assert any(x.startswith("description:") for x in v2)


def test_a_pack_written_before_title_names_still_needs_the_name():
    seo = {"primary": "rag pipeline", "secondary": [], "subject": ["RAG"]}
    essay = {"title": "The index nobody rebuilt", "description": "rag pipeline",
             "tldr": "rag pipeline", "keywords": ["rag pipeline"], "sections": [], "faq": []}
    assert any(x.startswith("title: must name") for x in g.seo_violations(essay, seo))


def test_a_planned_topic_post_lifts_the_title_rule_only():
    fmt = next(f for f in g.load_formats()["formats"] if f["subject"] == "concept")
    t = {"key": "rag", "name": "Retrieval-augmented generation", "short": "RAG",
         "search": "rag pipeline"}
    post = g.planned_topic_post(fmt, t)
    assert post["seo"]["title_names"] == [] and post["seo"]["subject"] == ["RAG"]
    assert "THE TITLE NAMES THE TOPIC AS" not in post["brief"]
