"""Generated pictures for a Claude-Code blog post (blog_formats.yaml `pictures`, 2026-12-08).

The writer proposes each picture as a prompt; code checks it, and only at
--ingest sends it to the image model. What these pin down:
  * the essay's `pictures`: how many, the cover first and in section 0, one
    picture per section and never in a section that holds a figure, and a
    prompt that shows no digit, data, text, brand or product;
  * a post with pictures draws no SVG cover, and still needs its inner figures;
  * a drawn picture is a spend_ledger row, stage `blog`, at the reported cost,
    and is kept in the pack, so the same prompt is never paid for twice;
  * no call once today's picture spend reaches the cap, or once a call today
    came back unpriced; the cap counts every machine's rows in the ledger
    table, and refuses when that table was given and cannot be read;
  * a paid picture over max_bytes is kept and refused, never paid for again,
    and a 200 that is not JSON is still a spend row;
  * pictures in a format without figures are refused, not silently dropped;
  * a block missing a setting raises rather than defaulting;
  * a slug the store holds as approved or rejected is found before any
    picture is paid for (the store would keep its own post).
No network, no database: the image endpoint is a fake and the ledger is temp.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

import generate_sample_blogs as g
from judge import spend_ledger

ROOT = Path(__file__).resolve().parents[1]

SETTINGS = {
    "model": "black-forest-labs/flux-3-image",
    "endpoint": "images",
    "resolution": "1K",
    "aspect_ratio": "16:9",
    "per_post": 2,
    "prompt_max_chars": 600,
    "max_bytes": 6_000_000,
    "daily_budget_usd": 0.1,
    "style": "Realistic editorial photograph.",
    "anchor_terms": ["laptop", "terminal", "server", "robot"],
}

PROMPT = (
    "A long wooden workbench in a quiet workshop at dusk, with an open laptop showing a terminal "
    "of soft unreadable lines beside an open toolbox and a single desk lamp"
)
ANCHOR = "an open laptop showing a terminal"
METAPHOR = (
    "A long wooden workbench in a quiet workshop at dusk, with dozens of small brass keys laid "
    "out in neat rows beside an open toolbox and a single desk lamp"
)


def _essay(pictures=None, figures=None):
    return {
        "sections": [{"heading": f"h{i}", "paragraphs": ["x"]} for i in range(4)],
        "pictures": pictures
        if pictures is not None
        else [
            {
                "section": 0,
                "cover": True,
                "prompt": PROMPT,
                "alt": "A laptop on a bench",
                "caption": "The terminal beside the tools.",
                "anchor": ANCHOR,
            },
            {
                "section": 2,
                "prompt": PROMPT + " seen from above",
                "alt": "The laptop from above",
                "caption": "The same bench from above.",
                "anchor": ANCHOR,
            },
        ],
        "figures": figures
        if figures is not None
        else [
            {"section": 1, "file": "fig-a.svg", "alt": "a", "caption": "a", "_problems": []},
            {"section": 3, "file": "fig-b.svg", "alt": "b", "caption": "b", "_problems": []},
        ],
    }


def test_a_well_formed_pair_of_pictures_passes_with_two_inner_figures():
    e = _essay()
    assert g.picture_violations(e, 4, SETTINGS) == []
    assert g.figure_violations(e, 4, (2, 3), picture_cover=True) == []


def test_with_a_picture_cover_no_figure_may_be_the_cover():
    e = _essay(
        figures=[
            {"section": 0, "cover": True, "file": "fig-c.svg", "alt": "c", "caption": "c"},
            {"section": 1, "file": "fig-a.svg", "alt": "a", "caption": "a"},
            {"section": 3, "file": "fig-b.svg", "alt": "b", "caption": "b"},
        ]
    )
    assert any(
        "no figure may set cover" in x
        for x in g.figure_violations(e, 4, (2, 3), picture_cover=True)
    )


def test_without_pictures_the_svg_cover_is_still_required():
    e = _essay()
    e.pop("pictures")
    assert any("exactly 1 cover" in x for x in g.figure_violations(e, 4, (2, 3)))
    assert g.picture_violations(e, 4, SETTINGS) == []


@pytest.mark.parametrize(
    "pictures, expect",
    [
        (
            [{"section": 0, "cover": True, "prompt": PROMPT, "alt": "a", "caption": "c"}],
            "exactly 2",
        ),
        (
            [
                {"section": 2, "prompt": PROMPT, "alt": "a", "caption": "c"},
                {"section": 0, "cover": True, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "only the first",
        ),
        (
            [
                {"section": 0, "cover": True, "prompt": PROMPT, "alt": "a", "caption": "c"},
                {"section": 1, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "already has a figure",
        ),
        (
            [
                {"section": 0, "cover": True, "prompt": "a bench", "alt": "a", "caption": "c"},
                {"section": 2, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "at least 15 words",
        ),
        (
            [
                {
                    "section": 0,
                    "cover": True,
                    "prompt": PROMPT + " and a chart on the wall",
                    "alt": "a",
                    "caption": "c",
                },
                {"section": 2, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "'chart'",
        ),
        (
            [
                {
                    "section": 0,
                    "cover": True,
                    "prompt": PROMPT + " with 3 lamps",
                    "alt": "a",
                    "caption": "c",
                },
                {"section": 2, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "'3'",
        ),
        (
            [
                {"section": 0, "cover": True, "prompt": PROMPT, "alt": "", "caption": "c"},
                {"section": 2, "prompt": PROMPT, "alt": "a", "caption": "c"},
            ],
            "alt: empty",
        ),
    ],
)
def test_a_malformed_picture_is_refused_with_its_reason(pictures, expect):
    out = g.picture_violations(_essay(pictures=pictures), 4, SETTINGS)
    assert any(expect in x for x in out), out


def test_an_exclusion_list_in_a_prompt_is_not_read_as_something_shown():
    e = _essay()
    e["pictures"][1]["prompt"] = PROMPT + ", without any text or logos"
    assert g.picture_violations(e, 4, SETTINGS) == []


def test_a_picture_must_name_an_anchor_copied_from_its_prompt():
    e = _essay()
    e["pictures"][0].pop("anchor")
    e["pictures"][1]["anchor"] = "a server rack"
    out = g.picture_violations(e, 4, SETTINGS)
    assert any("pictures[0].anchor: empty" in x for x in out), out
    assert any("pictures[1].anchor: 'a server rack' is not in the prompt" in x for x in out), out
    assert not any(g.is_style(x) for x in out)


def test_a_metaphor_anchor_is_a_style_line_not_a_refusal():
    """Literal before metaphor (anooj, 2026-12-08). The term list is
    unmeasured, so naming none of it is recorded, never blocking (rule 8)."""
    e = _essay()
    for p in e["pictures"]:
        p["prompt"], p["anchor"] = METAPHOR, "dozens of small brass keys"
    out = g.picture_violations(e, 4, SETTINGS)
    assert len(out) == 2 and all("names nothing from anchor_terms" in x for x in out), out
    assert all(g.is_style(x) for x in out)


def test_the_repo_anchor_terms_hold_only_things_a_picture_can_show():
    """Parvathi, #739 review (2026-12-11): a word with no visible form let a
    metaphor pass as literal. Each anchor below names one of the removed words
    and nothing else, so each is flagged."""
    s = g.picture_settings()
    removed = ("code", "codebase", "agent", "chat", "chatbot", "assistant", "network")
    assert not set(removed) & set(s["anchor_terms"])
    for anchor in ("a river of glowing code", "a friendly assistant", "a web of agents"):
        e = _essay()
        e["pictures"] = e["pictures"][: s["per_post"]]  # as many as the repo asks for
        for p in e["pictures"]:
            p["prompt"], p["anchor"] = f"{METAPHOR}, and {anchor} drifting above it", anchor
        out = g.picture_violations(e, 4, s)
        flagged = [x for x in out if "names nothing from anchor_terms" in x]
        assert len(out) == s["per_post"] and flagged == out, (anchor, out)


def test_an_anchor_term_matches_its_plural_and_not_inside_a_word():
    e = _essay()
    prompt = PROMPT + ", two robots and a terminally untidy shelf"
    e["pictures"][0]["prompt"], e["pictures"][0]["anchor"] = prompt, "two robots"
    e["pictures"][1]["prompt"], e["pictures"][1]["anchor"] = prompt, "a terminally untidy shelf"
    out = g.picture_violations(e, 4, SETTINGS)
    assert len(out) == 1 and out[0].startswith("pictures[1].anchor: names nothing"), out


def test_pictures_without_a_settings_block_are_refused():
    assert any("no `pictures` block" in x for x in g.picture_violations(_essay(), 4, None))


def test_a_settings_block_missing_a_key_raises(tmp_path, monkeypatch):
    f = tmp_path / "blog_formats.yaml"
    f.write_text("pictures:\n  model: x\n  endpoint: images\n", encoding="utf-8")
    monkeypatch.setattr(g, "FORMATS_FILE", f)
    with pytest.raises(g.BuildError, match="missing"):
        g.picture_settings()


def test_the_repo_settings_block_loads():
    s = g.picture_settings()
    # One generated picture, the cover, since 2026-12-31 (anooj). A change is a
    # decision, so it is made here too.
    assert s is not None and s["endpoint"] == "images" and s["per_post"] == 1
    assert "terminal" in s["anchor_terms"] and not g.SCENE_REFUSED.search(
        "a terminal on a laptop screen"
    )


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (64, 36), (40, 60, 90)).save(out, "PNG")
    return out.getvalue()


class _Reply:
    def __init__(self, cost):
        self.status_code = 200
        self.text = ""
        self._cost = cost

    def json(self):
        return {
            "model": SETTINGS["model"],
            "usage": {"cost": self._cost},
            "data": [{"b64_json": base64.b64encode(_png()).decode()}],
        }


@pytest.fixture
def drawing(tmp_path, monkeypatch):
    monkeypatch.setenv(spend_ledger.LEDGER_PATH_ENV, str(tmp_path / "ledger.jsonl"))
    monkeypatch.setattr(spend_ledger, "read_database_why",
                        lambda dsn=None, **kw: spend_ledger.LedgerRead(None, "test double"))
    monkeypatch.setattr(g, "picture_settings", lambda: dict(SETTINGS))
    monkeypatch.setattr(
        g, "env", lambda: {"OPENROUTER_API_KEY": "k", "OPENROUTER_BASE_URL": "https://x/api/v1"}
    )
    sent = []

    def post(url, **kw):
        sent.append((url, kw["json"]))
        return _Reply(0.048)

    return tmp_path, post, sent


def test_drawing_records_blog_spend_keeps_the_picture_and_never_pays_twice(drawing):
    pack, post, sent = drawing
    e = _essay()
    out = g.draw_pictures({"key": "k"}, e, "k", pack, None, post_fn=post)
    assert [o["cover"] for o in out] == [True, False]
    assert all(
        o["src"].startswith("data:image/jpeg;base64,") and o["kind"] == "illustration" for o in out
    )
    assert len(sent) == 2 and sent[0][0] == "https://x/api/v1/images"
    assert sent[0][1]["prompt"].endswith(SETTINGS["style"])
    calls = [c for c in spend_ledger.read_all() if c.stage == "blog"]
    assert len(calls) == 2 and all(str(c.run_id).startswith(g.PICTURE_RUN) for c in calls)
    assert round(sum(c.usd for c in calls), 3) == 0.096
    assert len(list(pack.glob("pic-*.png"))) == 2
    g.draw_pictures({"key": "k"}, e, "k", pack, None, post_fn=post)
    assert len(sent) == 2  # kept pictures: no second call


class _Conn:
    def __init__(self, row):
        self.row = row

    def execute(self, sql, params):
        assert params == ("a-slug",)
        return self

    def fetchone(self):
        return self.row


@pytest.mark.parametrize(
    "row, taken",
    [
        (None, False),
        (("pending", "Old draft"), False),
        (("approved", "Published post"), True),
        (("rejected", "Refused post"), True),
    ],
)
def test_a_reviewed_slug_is_found_before_any_picture_is_paid_for(row, taken):
    why = g.slug_taken(_Conn(row), "a-slug")
    assert bool(why) is taken
    if taken:
        assert row[0] in why and row[1] in why


def test_no_call_once_the_daily_cap_is_reached(drawing):
    pack, post, sent = drawing
    spend_ledger.record(
        stage="blog",
        model=SETTINGS["model"],
        input_tokens=0,
        output_tokens=0,
        run_id=g.PICTURE_RUN + "other#0",
        reported=True,
        reported_usd=0.2,
        to_database=False,
    )
    with pytest.raises(g.BuildError, match="the cap is"):
        g.draw_pictures({"key": "k"}, _essay(), "k", pack, None, post_fn=post)
    assert sent == []


def test_no_call_after_an_unpriced_picture_today(drawing):
    pack, post, sent = drawing
    spend_ledger.record(
        stage="blog",
        model=SETTINGS["model"],
        input_tokens=0,
        output_tokens=0,
        run_id=g.PICTURE_RUN + "other#0",
        reported=True,
        reported_usd=None,
        to_database=False,
    )
    with pytest.raises(g.BuildError, match="unpriced"):
        g.draw_pictures({"key": "k"}, _essay(), "k", pack, None, post_fn=post)
    assert sent == []


# ── #734 review: the cap is the board's, a paid picture is never paid twice ──


def _other_machine(usd):
    return spend_ledger.Call(
        at=datetime.now(UTC),
        stage="blog",
        model=SETTINGS["model"],
        input_tokens=0,
        output_tokens=0,
        usd=usd,
        unmetered=True,
        machine="another-laptop",
        run_id=g.PICTURE_RUN + "other#0",
    )


def test_another_machines_picture_spend_in_the_table_counts_toward_todays_cap(drawing, monkeypatch):
    """Point 1: two people ingesting the same day share one cap."""
    pack, post, sent = drawing
    monkeypatch.setattr(spend_ledger, "read_database_why",
                        lambda dsn=None, **kw: spend_ledger.LedgerRead([_other_machine(0.2)]))
    with pytest.raises(g.BuildError, match="the cap is"):
        g.draw_pictures({"key": "k"}, _essay(), "k", pack, "postgresql://fake", post_fn=post)
    assert sent == []


def test_without_a_ledger_database_only_this_machine_counts(drawing, monkeypatch, capsys):
    pack, post, sent = drawing
    monkeypatch.setattr(spend_ledger, "read_database_why",
                        lambda dsn=None, **kw: spend_ledger.LedgerRead([_other_machine(0.2)]))
    g.draw_pictures({"key": "k"}, _essay(), "k", pack, None, post_fn=post)
    assert len(sent) == 2
    assert "THIS MACHINE'S FILE ONLY" in capsys.readouterr().out


def test_a_ledger_database_that_cannot_be_read_stops_the_call(drawing):
    """Given but unreadable: the cap would shrink to one machine's share unseen."""
    pack, post, sent = drawing  # the fixture's read_database answers None
    with pytest.raises(g.BuildError, match="cannot be read"):
        g.draw_pictures({"key": "k"}, _essay(), "k", pack, "postgresql://fake", post_fn=post)
    assert sent == []


def test_an_oversized_paid_picture_is_kept_and_never_paid_for_again(drawing, monkeypatch):
    """Point 3: kept before the size check, refused after, on every ingest."""
    pack, post, sent = drawing
    monkeypatch.setattr(g, "picture_settings", lambda: dict(SETTINGS, max_bytes=10))
    for _ in range(2):
        with pytest.raises(g.BuildError, match="over max_bytes"):
            g.draw_pictures({"key": "k"}, _essay(), "k", pack, None, post_fn=post)
    assert len(sent) == 1 and len(list(pack.glob("pic-*.png"))) == 1


class _NotJson(_Reply):
    def json(self):
        raise ValueError("not JSON")


def test_a_200_that_is_not_json_is_still_a_spend_row(drawing):
    pack, _post, sent = drawing
    with pytest.raises(g.BuildError, match="not a JSON object"):
        g.draw_pictures(
            {"key": "k"},
            _essay(),
            "k",
            pack,
            None,
            post_fn=lambda url, **kw: sent.append(url) or _NotJson(None),
        )
    calls = [c for c in spend_ledger.read_all() if c.stage == "blog"]
    assert len(sent) == 1 and len(calls) == 1 and calls[0].unpriced


def test_pictures_in_a_format_without_figures_are_refused_not_dropped():
    v = g.check(_essay(), "", {})
    assert any("this format takes no pictures" in x for x in v)


PHOTO = {
    "section": 0,
    "cover": True,
    "photo": "aB3dE6fG9h_",
    "alt": "A server rack.",
    "caption": "Why.",
}


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({}, None),
        ({"photo": "https://x/y"}, "not an Unsplash photo id"),
        ({"photo": ""}, "not an Unsplash photo id"),
        ({"prompt": PROMPT}, "takes no prompt"),
        ({"alt": ""}, "alt: empty"),
        ({"caption": " "}, "caption: empty"),
    ],
)
def test_the_cover_may_be_a_real_photo_named_by_its_id(change, said):
    v = g.picture_violations(_essay(pictures=[{**PHOTO, **change}]), 4, dict(SETTINGS, per_post=1))
    assert v == [] if said is None else any(said in x for x in v), v


def test_only_the_cover_may_be_a_photo():
    e = _essay()
    e["pictures"][1] = {**PHOTO, "section": 2, "cover": False}
    assert any("only the cover" in x for x in g.picture_violations(e, 4, SETTINGS))


def test_a_photo_cover_is_credited_and_calls_no_model(drawing, monkeypatch):
    from judge import news_report_photos as photos

    pack, post, sent = drawing
    credit = {"photographer": "P", "photographer_url": "https://unsplash.com/@p",
              "photo_url": "https://unsplash.com/photos/1", "provider_url": "https://unsplash.com/"}
    got = {"kind": "photo", "provider": "Unsplash", "id": PHOTO["photo"], "alt": "theirs",
           "url": "https://images.unsplash.com/photo-1", "credit": credit}
    monkeypatch.setattr(photos, "resolve", lambda pid, settings: got)
    (out,) = g.draw_pictures({"key": "k"}, _essay(pictures=[PHOTO]), "k", pack, None, post_fn=post)
    assert out["kind"] == "photo" and out["src"] == got["url"] and out["cover"]
    assert out["credit"]["photographer"] == "P" and out["alt"] == PHOTO["alt"]
    assert sent == [] and spend_ledger.read_all() == []

    def refuse(pid, settings):
        raise photos.PhotoError("gone")

    monkeypatch.setattr(photos, "resolve", refuse)
    with pytest.raises(g.BuildError, match="gone"):
        g.draw_pictures({"key": "k"}, _essay(pictures=[PHOTO]), "k", pack, None, post_fn=post)


def test_the_page_credits_a_photo_and_never_calls_it_ai_generated():
    node = shutil.which("node")
    assert node, "node is required to render web/src/board/views.js"
    run = subprocess.run([node, str(ROOT / "tests" / "js" / "blog_photo.mjs")],
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    assert run.returncode == 0, run.stderr
    page = json.loads(run.stdout)
    assert "images.unsplash.com/photo-1" in page["good"]
    assert "Photo by <a href=" in page["good"] and "A &quot;Quoted&quot; Name" in page["good"]
    assert "AI-generated illustration" not in page["good"]
    assert page["card"]["credit"] == 'Photo by A "Quoted" Name on Unsplash'
    for broken in ("otherHost", "noCredit", "badLink", "unmarked"):
        assert "<img" not in page[broken], broken


def test_no_page_shows_a_cover_without_the_shared_check():
    """The home shelf read `p.cover.src` itself, so a photo showed with no credit."""
    src = ROOT / "web" / "src"
    files = [f for f in src.rglob("*.js*") if f.name != "cover.js"]
    assert len(files) > 100
    direct = [f.relative_to(src).as_posix() for f in files
              if "cover.src" in (t := f.read_text(encoding="utf-8")) or "cover?.src" in t]
    assert direct == []


def test_the_picture_brief_names_the_anchor_and_takes_its_numbers_from_the_settings():
    """Parvathi, #739 review (2026-12-11): writers read the pack, so the pack says
    what the check wants, from the same settings the check reads."""
    brief = g.picture_brief(dict(SETTINGS, per_post=3, prompt_max_chars=512))
    assert "`anchor` (required)" in brief and "anchor_terms" in brief
    assert "exactly 3" in brief and "at most 512 characters" in brief
    assert "Realistic editorial photograph." in brief


def _pack_post(rules):
    return {
        "key": "k1",
        "kicker": "Guide",
        "plan": {"subject": "S", "plan_key": "p1"},
        "system": "sys",
        "rules": rules,
        "tool": {"function": {"name": "write_post", "parameters": {"type": "object"}}},
    }


@pytest.mark.parametrize(
    ("rules", "has_pictures"),
    [({"visuals": {}, "figures": ["bar"]}, True), ({"visuals": {}}, False), ({}, False)],
)
def test_the_pack_describes_pictures_only_where_the_format_takes_them(
    tmp_path, monkeypatch, rules, has_pictures
):
    monkeypatch.setattr(g, "PACKS", tmp_path)
    monkeypatch.setattr(g, "newsroom_style", lambda: "quoted")
    monkeypatch.setattr(g, "user_message", lambda post, docs, facts: "brief")
    monkeypatch.setattr(g, "picture_settings", lambda: SETTINGS)
    d = g.write_pack(_pack_post(rules), [], [])
    text = (d / "prompt.md").read_text(encoding="utf-8")
    assert ("## Pictures (optional)" in text) is has_pictures
