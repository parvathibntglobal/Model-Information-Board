"""Our reports (judge/news_reports.py): the reporter proposes, code checks,
a person approves (rule 2).

The check tests need no database; the store/decide tests use the local test
database (`test_dsn`) with only the report's own table.
"""

from __future__ import annotations

import copy
import hashlib
import pathlib
from datetime import UTC, datetime

import psycopg
import pytest

from judge import news_reports as nr

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261130T1500_news_report.sql"
KP_SKIP_MIGRATION = ROOT / "contract" / "migrations" / "20261214T1600_kite_pulse_skip.sql"
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
BRIEF = "Tidal will delete around 29 million AI-generated songs starting December 9th."

RULES = {
    "window_days": 2,
    "per_day_max": 5,
    "words_min": 20,
    "words_max": 200,
    "headline_max_chars": 110,
    "standfirst_max_chars": 200,
    "max_copied_words": 6,
    "quote_max_words": 20,
    "max_quotes": 2,
    "max_embeds": 2,
    "posts_read": 10,
    "feed_models": 3,
    "feed_per_model": 3,
}


def _ref(kind, text, **kw):
    return {
        "kind": kind,
        "label": kind,
        "text": text,
        "quotable": kw.get("quotable", []),
        "credit": kw.get("credit", {"kind": "link", "label": kind, "url": "https://e.x/a"}),
        "public": kw.get("public"),
        "picture": kw.get("picture"),
        "at": "t",
        "own_words": kw.get("own", False),
    }


PACK = {
    "rules": RULES,
    "models": [{"id": "m/x", "name": "Model X 5", "has_page": True}],
    "refs": {
        "news:1": _ref(
            "news",
            f"Tidal bans AI music. {BRIEF}",
            quotable=["Tidal bans AI music", BRIEF],
            picture="https://p.x/1.jpg",
        ),
        "news:2": _ref("news", "Character.AI faces 42 state AGs. A sale of user chats."),
        "post:r": _ref(
            "post",
            "my own words on reddit about tidal",
            public={"kind": "embed", "platform": "reddit", "post_id": "abc"},
        ),
        "post:held": _ref("post", "held text", public=None),
        "feed:m/x:d1": _ref(
            "feed",
            "Reports that Model X 5 fixed a refactor in one pass.",
            own=True,
            public={
                "kind": "link",
                "platform": "HN",
                "url": "https://news.ycombinator.com/item?id=1",
            },
        ),
        "count:m/x": _ref(
            "count",
            "Model X 5: 12 working, 3 problems and 1 neutral reports",
            own=True,
            credit={"kind": "board", "model": "m/x"},
        ),
    },
}

GOOD = {
    "slug": "tidal-clears-ai-music",
    "headline": "Tidal will clear AI-made songs from its catalogue",
    "standfirst": "The streaming service says AI tracks go from December 9th.",
    "sources": ["news:1", "post:r", "count:m/x"],
    "body": [
        {
            "p": "Tidal is removing music that AI generated outright, about 29 million songs, "
            "from December 9th onwards, the company told reporters this week.",
            "cites": ["news:1"],
        },
        {"quote": "Tidal will delete around 29 million AI-generated songs", "from": "news:1"},
        {"embed": "post:r"},
        {
            "p": "On this board, Model X 5 drew 12 working reports and 3 problems.",
            "cites": ["count:m/x"],
        },
    ],
    "picture": {"from": "news:1"},
}


def _parts(verdict):
    return {p["id"]: p for p in verdict["parts"]}


def test_a_clean_report_passes_and_carries_its_public_form():
    v = nr.check(GOOD, PACK)
    assert v["ok"], [p for p in v["parts"] if not p["ok"]]
    assert v["public"]["picture"]["url"] == "https://p.x/1.jpg"
    assert [b["kind"] for b in v["public"]["body"]] == ["p", "quote", "embed", "p"]
    assert v["public"]["models"] == [PACK["models"][0]]


def test_a_number_its_cited_sources_lack_refuses_the_report():
    bad = copy.deepcopy(GOOD)
    bad["body"][3]["p"] = "On this board, Model X 5 drew 40 working reports."
    v = nr.check(bad, PACK)
    assert not v["ok"] and v["public"] is None
    assert "40" in " ".join(_parts(v)["body:4"]["problems"])


def test_a_number_is_checked_against_the_paragraphs_own_cites():
    # 29 is in news:1, but this paragraph cites only the count
    bad = copy.deepcopy(GOOD)
    bad["body"][3]["p"] = "On this board, Model X 5 drew 12 working reports, of 29."
    assert not nr.check(bad, PACK)["ok"]


def test_a_quote_must_be_exact_and_from_a_quotable_source():
    bad = copy.deepcopy(GOOD)
    bad["body"][1]["quote"] = "Tidal will remove around 29 million AI songs"
    assert not _parts(nr.check(bad, PACK))["body:2"]["ok"]
    post = copy.deepcopy(GOOD)
    post["body"][1] = {"quote": "my own words", "from": "post:r"}
    assert "may be quoted" in " ".join(_parts(nr.check(post, PACK))["body:2"]["problems"])


def test_copying_a_source_outside_a_quote_is_refused():
    bad = copy.deepcopy(GOOD)
    bad["body"][0]["p"] = f"{BRIEF} That is the news, reported this week by the company."
    assert not _parts(nr.check(bad, PACK))["body:1"]["ok"]


def test_a_held_post_cannot_be_a_source_or_an_embed():
    bad = copy.deepcopy(GOOD)
    bad["sources"].append("post:held")
    bad["body"][2] = {"embed": "post:held"}
    p = _parts(nr.check(bad, PACK))
    assert not p["sources"]["ok"] and not p["body:3"]["ok"]


def test_a_brand_named_like_a_domain_passes_only_when_its_source_spells_it():
    ok = copy.deepcopy(GOOD)
    ok["sources"].append("news:2")
    ok["body"][0] = {
        "p": "Character.AI now faces attorneys general from 42 states over a "
        "planned sale of its users' chats, which they want stopped.",
        "cites": ["news:2"],
    }
    assert _parts(nr.check(ok, PACK))["body:1"]["ok"]
    bad = copy.deepcopy(ok)
    bad["body"][0]["p"] = bad["body"][0]["p"].replace("Character.AI", "example.com")
    assert not _parts(nr.check(bad, PACK))["body:1"]["ok"]


SCENE = {
    "prompt": "An empty record shop at dusk, rows of vinyl crates under warm light",
    "alt": "An empty record shop with crates of vinyl records",
}


def _generated(prompt=SCENE["prompt"], alt=SCENE["alt"]):
    r = copy.deepcopy(GOOD)
    r["picture"] = {"generated": {"prompt": prompt, "alt": alt}}
    return r


def _pictures(monkeypatch, enabled: bool):
    real = nr.rules()
    on = {**real, "picture": {**real["picture"], "enabled": enabled}}
    monkeypatch.setattr(nr, "rules", lambda *a, **k: on)


@pytest.fixture
def pictures_on(monkeypatch):
    """The switched-on path, whatever the contract says today (it was off
    2026-11-30 to 2026-12-03, and is on since)."""
    _pictures(monkeypatch, True)


@pytest.fixture
def pictures_off(monkeypatch):
    """The switch's other position, which must still refuse every prompt."""
    _pictures(monkeypatch, False)


def test_a_scene_prompt_passes_and_waits_for_its_picture(pictures_on):
    v = nr.check(_generated(), PACK)
    assert v["ok"], [p for p in v["parts"] if not p["ok"]]
    assert v["public"]["picture"] == {
        "kind": "generated",
        "prompt": SCENE["prompt"],
        "alt": SCENE["alt"],
    }


@pytest.mark.parametrize(
    "prompt",
    [
        "A server room with the OpenAI logo on the wall",  # a company, and a logo
        "A laptop running Model X on a desk",  # a word of a model in the pack
    ],
)
def test_a_prompt_naming_a_company_product_or_model_is_refused(prompt, pictures_on):
    assert not _parts(nr.check(_generated(prompt), PACK))["picture"]["ok"]


def test_a_picture_needs_alt_text(pictures_on):
    assert not _parts(nr.check(_generated(alt=""), PACK))["picture"]["ok"]


def test_switched_off_pictures_refuse_every_prompt(pictures_off):
    # The switch was used once (2026-11-30, anooj: "Do not call openrouter
    # models for generating pictures"), so its off position keeps a test.
    assert "off" in " ".join(_parts(nr.check(_generated(), PACK))["picture"]["problems"])


def test_the_contract_names_its_picture_model_and_cap():
    # anooj, 2026-12-03: FLUX 3 Image, $1 a day. A change to either is a
    # contract change, reviewed like one.
    pic = nr.rules()["picture"]
    assert pic["enabled"] is True
    assert pic["model"] == "black-forest-labs/flux-3-image"
    assert pic["daily_budget_usd"] == 1


def _photo(photo_id="aB3dE6fG9h"):
    r = copy.deepcopy(GOOD)
    r["picture"] = {"photo": photo_id}
    return r


def test_a_photo_is_named_by_its_unsplash_id():
    v = nr.check(_photo(), PACK)
    assert v["ok"] and v["public"]["picture"] == {"kind": "photo", "id": "aB3dE6fG9h"}
    assert not _parts(nr.check(_photo("../x"), PACK))["picture"]["ok"]


def test_a_subhead_is_checked_like_a_headline():
    r = copy.deepcopy(GOOD)
    r["body"].insert(0, {"h": "What the board counts"})
    v = nr.check(r, PACK)
    assert v["ok"] and v["public"]["body"][0] == {"kind": "h", "text": "What the board counts"}
    r["body"][0] = {"h": "Tidal deletes 99 million songs"}
    assert not _parts(nr.check(r, PACK))["body:1"]["ok"]


def test_a_follow_up_names_an_earlier_piece_among_its_sources():
    pack = copy.deepcopy(PACK)
    pack["refs"]["report:tidal-earlier"] = _ref(
        "report",
        "Tidal will delete around 29 million songs",
        own=True,
        credit={
            "kind": "page",
            "label": "Earlier analysis",
            "title": "Tidal clears AI music",
            "path": "/ai-news/reports/tidal-earlier",
        },
    )
    r = copy.deepcopy(GOOD)
    r["follows"] = "report:tidal-earlier"
    assert not _parts(nr.check(r, pack))["follows"]["ok"]  # not among its sources
    r["sources"].append("report:tidal-earlier")
    v = nr.check(r, pack)
    assert v["ok"] and v["public"]["follows"] == {
        "slug": "tidal-earlier",
        "headline": "Tidal clears AI music",
    }


PICTURE_TABLE = (
    (ROOT / "contract" / "migrations" / "20261130T1600_report_pictures.sql")
    .read_text(encoding="utf-8")
    .split("CREATE TABLE news_report_picture", 1)[1]
)


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        # The Kite Pulse window reads recorded skips too (#752).
        c.execute(KP_SKIP_MIGRATION.read_text(encoding="utf-8"))
        c.execute("CREATE TABLE news_report_picture" + PICTURE_TABLE)
        c.commit()
        yield c


def test_a_chosen_photo_is_fetched_and_credited_at_store(conn):
    credited = {
        "kind": "photo",
        "provider": "Unsplash",
        "id": "aB3dE6fG9h",
        "url": "https://images.unsplash.com/x",
        "alt": "a desk",
        "credit": {"photographer": "A. Person"},
    }
    row = nr.store(
        conn, _photo(), PACK, writer="claude-code", now=NOW, resolve_photo=lambda photo_id: credited
    )
    assert row["status"] == "proposed" and row["public"]["picture"] == credited


def test_a_photo_that_cannot_be_used_refuses_the_report(conn):
    from judge.news_report_photos import PhotoError

    def gone(photo_id):
        raise PhotoError("Unsplash answered 404 for /photos/aB3dE6fG9h")

    row = nr.store(conn, _photo(), PACK, writer="claude-code", now=NOW, resolve_photo=gone)
    assert row["status"] == "refused"
    assert "404" in " ".join(p for c in row["checks"] for p in c["problems"])


def test_a_batch_takes_batch_max_in_place_of_the_daily_cap(conn, monkeypatch):
    # The daily cap alone: five plain reports in a row would also break the Kite
    # Pulse mix (contract/kite_pulse_mix.yaml), which has its own tests below.
    monkeypatch.setattr(nr.kpm, "applies", lambda section: False)
    for n in range(nr.rules()["per_day_max"]):
        r = copy.deepcopy(GOOD)
        r["slug"] = f"tidal-piece-{n}"
        nr.store(conn, r, PACK, writer="claude-code", now=NOW)
    extra = copy.deepcopy(GOOD)
    extra["slug"] = "tidal-piece-extra"
    with pytest.raises(nr.ReportError, match="per_day_max"):
        nr.store(conn, extra, PACK, writer="claude-code", now=NOW)
    assert nr.store(conn, extra, PACK, writer="claude-code", now=NOW, batch=True)["status"] == (
        "proposed"
    )


def test_a_made_picture_replaces_the_placeholder_and_keeps_no_prompt(conn, pictures_on):
    made = {"kind": "generated", "id": "p1", "alt": SCENE["alt"], "width": 16, "height": 9}
    row = nr.store(
        conn,
        _generated(),
        PACK,
        writer="claude-code",
        now=NOW,
        make_picture=lambda prompt, alt, run_id: made,
    )
    assert row["status"] == "proposed" and row["public"]["picture"] == made


def test_a_failed_picture_refuses_the_report_with_its_reason(conn, pictures_on):
    from judge.news_report_pictures import PictureError

    def fail(prompt, alt, run_id):
        raise PictureError("the image model answered 503")

    row = nr.store(conn, _generated(), PACK, writer="claude-code", now=NOW, make_picture=fail)
    assert row["status"] == "refused"
    assert "503" in " ".join(p for c in row["checks"] for p in c["problems"])


def test_a_redraft_withdraws_the_writers_own_undecided_draft(conn):
    a = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    again = copy.deepcopy(GOOD)
    again["standfirst"] = "The streaming service says AI tracks leave from December 9th."
    b = nr.store(conn, again, PACK, writer="claude-code", now=NOW)
    statuses = {r["id"]: r["status"] for r in nr.for_review(conn)["reports"]}
    assert statuses == {a["id"]: "withdrawn", b["id"]: "proposed"}


def _png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (16, 9), (200, 120, 40)).save(buf, format="PNG")
    return buf.getvalue()


class _Reply:
    def __init__(self, body, status=200):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body


def test_generate_records_the_spend_and_keeps_the_picture(conn, tmp_path, monkeypatch, pictures_on):
    import base64

    from judge import news_report_pictures as pics

    monkeypatch.setenv("SPEND_LEDGER_PATH", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.invalid/api/v1")
    data = base64.b64encode(_png()).decode()
    sent = {}

    def post(url, headers, json, timeout):
        sent.update(json)
        return _Reply(
            {
                "model": "m/img",
                "usage": {"cost": 0.003},
                "choices": [
                    {
                        "message": {
                            "images": [{"image_url": {"url": f"data:image/png;base64,{data}"}}]
                        }
                    }
                ],
            }
        )

    pic = {**nr.rules()["picture"], "endpoint": "chat"}  # a model that also writes text
    got = pics.generate(
        conn, prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r1", post=post
    )
    assert got["width"] == 16 and got["height"] == 9
    assert sent["messages"][0]["content"].endswith(pic["style"].strip())  # style always appended
    assert pics.spent_today() == pytest.approx(0.003)
    kind, stored = pics.served(conn, got["id"], approved_only=False)
    # The model sent PNG; what is kept is WebP (contract picture.store_format,
    # 2026-12-21), and the id is the hash of the STORED bytes.
    assert kind == "image/webp" and stored[:4] == b"RIFF" and stored[8:12] == b"WEBP"
    assert got["id"] == hashlib.sha256(stored).hexdigest()[:24]
    assert pics.served(conn, got["id"], approved_only=True) is None  # no approved report yet
    assert pics.for_admin(conn, [got["id"]])[got["id"]]["usd"] == pytest.approx(0.003)

    # The same prompt again reuses the kept picture: no second call, no spend.
    def no_call(*a, **k):
        raise AssertionError("a kept picture is never bought twice")

    again = pics.generate(
        conn, prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r3", post=no_call
    )
    assert again["id"] == got["id"] and pics.spent_today() == pytest.approx(0.003)

    # A picture #821's conversion stored as WebP kept its OLD pipeline_version.
    # Reuse matches the model asked and the prompt sent, never the version, so
    # such a picture is still reused and never bought again (#822 review).
    conn.execute(
        "UPDATE news_report_picture SET pipeline_version = 'report-picture-1' WHERE id = %s",
        (got["id"],),
    )
    old = pics.generate(
        conn, prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r4", post=no_call
    )
    assert old["id"] == got["id"] and pics.spent_today() == pytest.approx(0.003)


def test_an_image_only_model_is_called_on_the_images_endpoint(
    conn, tmp_path, monkeypatch, pictures_on
):
    """2026-12-03: FLUX 3 Image is served only by /images; chat/completions
    answered 404 for all 10 pictures of a batch. The contract names the
    endpoint, and the reply's raw base64 is read from `data[0].b64_json`."""
    import base64

    from judge import news_report_pictures as pics

    monkeypatch.setenv("SPEND_LEDGER_PATH", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.invalid/api/v1")
    seen = {}

    def post(url, headers, json, timeout):
        seen["url"], seen["json"] = url, json
        return _Reply(
            {
                "created": 1,
                "data": [
                    {"b64_json": base64.b64encode(_png()).decode(), "media_type": "image/png"}
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 4096, "cost": 0.04},
            }
        )

    pic = {**nr.rules()["picture"], "endpoint": "images", "resolution": "1K"}
    got = pics.generate(
        conn, prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r1", post=post
    )
    assert seen["url"].endswith("/images")
    assert seen["json"]["prompt"].endswith(pic["style"].strip())
    assert seen["json"]["resolution"] == "1K" and seen["json"]["n"] == 1
    assert "messages" not in seen["json"]
    assert got["width"] == 16 and pics.spent_today() == pytest.approx(0.04)


def _images_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SPEND_LEDGER_PATH", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.invalid/api/v1")
    return {**nr.rules()["picture"], "endpoint": "images", "resolution": "1K"}


@pytest.mark.parametrize(
    "reply, why",
    [
        ({"data": [{"b64_json": "not base64 !!"}], "usage": {"cost": 0.04}}, "base64"),
        ({"data": [{"url": "https://x.invalid/p.png"}], "usage": {"cost": 0.04}}, "no picture"),
    ],
)
def test_a_bad_images_reply_is_refused_and_its_spend_kept(
    conn, tmp_path, monkeypatch, pictures_on, reply, why
):
    """#715 review: a reply of the wrong shape fails loudly, after its spend
    is recorded (a billed call without a picture is still billed)."""
    from judge import news_report_pictures as pics

    pic = _images_env(monkeypatch, tmp_path)
    with pytest.raises(pics.PictureError, match=why):
        pics.generate(
            conn,
            prompt=SCENE["prompt"],
            alt=SCENE["alt"],
            pic=pic,
            run_id="r1",
            post=lambda *a, **k: _Reply(reply),
        )
    assert pics.spent_today() == pytest.approx(0.04)


def test_an_unpriced_call_stops_pictures_for_the_day(conn, tmp_path, monkeypatch, pictures_on):
    """#715 review: an unpriced call is recorded at usd 0.0, so the cap would
    count it as free. After one, no further call is made that day."""
    import base64

    from judge import news_report_pictures as pics

    pic = _images_env(monkeypatch, tmp_path)
    png = base64.b64encode(_png()).decode()
    got = pics.generate(
        conn,
        prompt=SCENE["prompt"],
        alt=SCENE["alt"],
        pic=pic,
        run_id="r1",
        post=lambda *a, **k: _Reply({"data": [{"b64_json": png}], "usage": {}}),
    )
    assert got["kind"] == "generated" and pics.unpriced_today() == 1

    def no_call(*a, **k):
        raise AssertionError("no call once the cap cannot be checked")

    with pytest.raises(pics.PictureError, match="no reported cost"):
        pics.generate(
            conn, prompt="A different quiet scene", alt="x", pic=pic, run_id="r2", post=no_call
        )


class _NoKeptPicture:
    """A connection that has kept no picture, so generate goes on to the cap."""

    def execute(self, *a, **k):
        return self

    def fetchone(self):
        return None


def _a_call(usd, unpriced=False):
    from types import SimpleNamespace

    from judge import news_report_pictures as pics
    from judge import spend_ledger

    return SimpleNamespace(
        stage=pics.STAGE, at=spend_ledger.day_start(), usd=usd, unpriced=unpriced
    )


def test_with_a_ledger_database_the_cap_counts_every_machine(monkeypatch, tmp_path, pictures_on):
    """2026-12-25: the cap read this machine's file only, so another machine's
    pictures that day were not counted. With the report's database, today's
    rows are read from spend_ledger (merged with the file), patiently."""
    from judge import news_report_pictures as pics
    from judge import spend_ledger

    pic = _images_env(monkeypatch, tmp_path)
    seen = []

    def read(path=None, **kw):
        seen.append(kw)
        return [_a_call(pic["daily_budget_usd"])], True, None  # another machine's spend

    monkeypatch.setattr(spend_ledger, "read_everywhere_why", read)
    with pytest.raises(pics.PictureError, match="today's picture spend"):
        pics.generate(
            _NoKeptPicture(), prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r1",
            ledger_dsn="postgresql://ledger.invalid/db",
            post=lambda *a, **k: pytest.fail("no call past the cap"),
        )
    assert seen == [{"dsn": "postgresql://ledger.invalid/db", "patient": True,
                     "since": spend_ledger.day_start()}]
    assert pics.spent_today() == 0  # this machine's file alone says nothing was spent


def test_an_unreadable_ledger_table_stops_pictures_and_says_why(monkeypatch, tmp_path, pictures_on):
    """A database that was given and cannot be read is not this machine's
    share of the spend (rule 12): no picture until it can be read."""
    from judge import news_report_pictures as pics
    from judge import spend_ledger

    pic = _images_env(monkeypatch, tmp_path)
    monkeypatch.setattr(spend_ledger, "read_everywhere_why",
                        lambda path=None, **kw: ([], False, "failed: ConnectionTimeout: timed out"))
    with pytest.raises(pics.PictureError, match=r"cannot be read \(failed: ConnectionTimeout"):
        pics.generate(
            _NoKeptPicture(), prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r1",
            ledger_dsn="postgresql://ledger.invalid/db",
            post=lambda *a, **k: pytest.fail("no call when the spend is unknown"),
        )


def test_a_paid_call_is_mirrored_to_the_ledger_database(monkeypatch, tmp_path, pictures_on):
    """The call's row goes to the file AND to the given database's spend_ledger,
    even when the reply then carries no picture (it was still billed), and not
    to DATABASE_URL as well."""
    from judge import news_report_pictures as pics
    from judge import spend_ledger

    pic = _images_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        spend_ledger, "read_everywhere_why", lambda path=None, **kw: ([], True, None)
    )
    sent = []

    def mirror(calls, *, dsn=None):
        calls = list(calls)
        sent.append((dsn, calls))
        return spend_ledger.Mirrored(spend_ledger.MIRROR_WRITTEN, len(calls), len(calls))

    monkeypatch.setattr(spend_ledger, "append_to_database", mirror)
    with pytest.raises(pics.PictureError, match="no picture"):
        pics.generate(
            _NoKeptPicture(), prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="rp-1",
            ledger_dsn="postgresql://ledger.invalid/db",
            post=lambda *a, **k: _Reply({"data": [{"url": "https://x.invalid/p.png"}],
                                         "usage": {"cost": 0.04}}),
        )
    assert len(sent) == 1
    dsn, calls = sent[0]
    assert dsn == "postgresql://ledger.invalid/db"
    assert [(c.stage, c.usd, c.run_id) for c in calls] == [(pics.STAGE, 0.04, "rp-1")]
    assert pics.spent_today() == pytest.approx(0.04)  # the file row is there too


def test_an_unknown_endpoint_is_refused_not_sent_to_chat(monkeypatch, tmp_path, pictures_on):
    from judge import news_report_pictures as pics

    class _NoKept:
        def execute(self, *a, **k):
            return self

        def fetchone(self):
            return None

    pic = {**_images_env(monkeypatch, tmp_path), "endpoint": "chats"}
    with pytest.raises(pics.PictureError, match="neither chat nor images"):
        pics.generate(
            _NoKept(),
            prompt=SCENE["prompt"],
            alt=SCENE["alt"],
            pic=pic,
            run_id="r1",
            post=lambda *a, **k: pytest.fail("no call on an unknown endpoint"),
        )


def test_the_contract_names_an_endpoint_and_has_no_default():
    import yaml

    raw = yaml.safe_load((ROOT / "contract" / "news_reports.yaml").read_text(encoding="utf-8"))
    assert raw["picture"]["endpoint"] in ("chat", "images")
    del raw["picture"]["endpoint"]
    with pytest.raises(ValueError, match="picture.endpoint"):
        nr.rules(raw)


def test_the_contract_names_a_store_format_and_has_no_default():
    import yaml

    raw = yaml.safe_load((ROOT / "contract" / "news_reports.yaml").read_text(encoding="utf-8"))
    assert raw["picture"]["store_format"] in ("webp", "as_returned")
    bad_quality = {**raw, "picture": {**raw["picture"], "store_format": "webp", "store_quality": 0}}
    with pytest.raises(ValueError, match="picture.store_quality"):
        nr.rules(bad_quality)
    del raw["picture"]["store_format"]
    with pytest.raises(ValueError, match="picture.store_format"):
        nr.rules(raw)


def test_a_picture_is_kept_as_webp_at_its_own_size():
    import io

    from PIL import Image

    from judge import news_report_pictures as pics

    out = pics._for_storage(_png(), {"store_format": "webp", "store_quality": 90})
    with Image.open(io.BytesIO(out)) as im:
        assert im.format == "WEBP" and im.size == (16, 9)


def test_as_returned_keeps_the_models_bytes():
    from judge import news_report_pictures as pics

    png = _png()
    assert pics._for_storage(png, {"store_format": "as_returned"}) == png
    with pytest.raises(pics.PictureError, match="store_format"):
        pics._for_storage(png, {"store_format": "gif"})


def test_no_call_is_made_past_the_daily_cap(conn, tmp_path, monkeypatch, pictures_on):
    from judge import news_report_pictures as pics
    from judge import spend_ledger

    monkeypatch.setenv("SPEND_LEDGER_PATH", str(tmp_path / "ledger.jsonl"))
    pic = nr.rules()["picture"]
    spend_ledger.record(
        stage=pics.STAGE,
        model="m/img",
        input_tokens=0,
        output_tokens=0,
        reported=True,
        reported_usd=pic["daily_budget_usd"],
        to_database=False,
    )

    def post(*a, **k):
        raise AssertionError("no call past the cap")

    with pytest.raises(pics.PictureError, match="cap"):
        pics.generate(
            conn, prompt=SCENE["prompt"], alt=SCENE["alt"], pic=pic, run_id="r2", post=post
        )


def test_only_an_approved_report_is_served(conn):
    row = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    assert row["status"] == "proposed"
    assert nr.published(conn)["reports"] == []
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="approve", by="")  # who decided is required
    nr.decide(conn, row["id"], decision="approve", by="anooj")
    got = nr.published(conn)["reports"]
    assert [r["slug"] for r in got] == ["tidal-clears-ai-music"]
    assert nr.find(conn, "tidal-clears-ai-music")["headline"] == GOOD["headline"]
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="reject", by="anooj")  # decided once only


def test_the_news_page_lists_the_newest_page_max_from_the_contract(monkeypatch):
    """anooj, 2026-12-02: only the latest 10 in the Analysis column; 20 since
    2026-12-08. The number is the contract's (rule 5), and the endpoint passes
    it as the limit."""
    import contextlib

    from judge import app as app_module

    assert nr.rules()["page_max"] == 20
    seen = {}

    def published(conn, *, limit):
        seen["limit"] = limit
        return {"reports": []}

    monkeypatch.setattr(nr, "published", published)
    monkeypatch.setattr(app_module, "_reports_conn", lambda: contextlib.nullcontext(None))
    app_module.news_reports_page()
    assert seen["limit"] == nr.rules()["page_max"]


def test_a_refused_report_is_kept_and_can_never_be_approved(conn):
    bad = copy.deepcopy(GOOD)
    bad["headline"] = "Tidal deletes 99 million songs"
    row = nr.store(conn, bad, PACK, writer="claude-code", now=NOW)
    assert row["status"] == "refused" and row["public"] is None
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="approve", by="anooj")


def test_an_approved_address_cannot_be_taken_twice(conn):
    a = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    nr.decide(conn, a["id"], decision="approve", by="anooj")
    again = copy.deepcopy(GOOD)
    again["standfirst"] = "The streaming service says AI tracks leave from December 9th."
    b = nr.store(conn, again, PACK, writer="claude-code", now=NOW)
    with pytest.raises(nr.ReportError):
        nr.decide(conn, b["id"], decision="approve", by="anooj")


# ── A REDDIT EMBED IS SERVED WITH ITS FULL ADDRESS (anooj, 2026-12-08) ────────
# The short /comments/<id>/ form drew a blank box on the News page. The address
# is looked up when the report is served and never stored with it.

FULL = "https://www.reddit.com/r/LocalLLaMA/comments/abc/a_title_slug/"


def _embed_pointers(report):
    return [b["pointer"] for b in report["body"] if b.get("kind") == "embed"]


def _iai(conn, url):
    conn.execute("CREATE TABLE iai_item (id text, platform text, external_id text, url text)")
    conn.execute("INSERT INTO iai_item VALUES ('reddit:abc', 'reddit', 't3_abc', %s)", (url,))


def test_a_served_reddit_embed_carries_its_full_address_and_none_is_stored(conn):
    _iai(conn, FULL)
    row = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    assert "url" not in _embed_pointers(row["public"])[0]  # stored by id only
    nr.decide(conn, row["id"], decision="approve", by="anooj")
    assert _embed_pointers(nr.find(conn, GOOD["slug"]))[0]["url"] == FULL
    assert _embed_pointers(nr.published(conn)["reports"][0])[0]["url"] == FULL
    assert _embed_pointers(nr.for_review(conn)["reports"][0]["public"])[0]["url"] == FULL
    (stored,) = conn.execute("SELECT public::text FROM news_report").fetchone()
    assert "reddit.com/r/" not in stored


def test_a_cited_reddit_source_gets_its_address_too_so_the_page_can_show_it(conn):
    """A report citing six Reddit posts embedded one (anooj, 2026-12-08); the
    Sources section offers the rest, so they need their addresses as well."""
    _iai(conn, FULL)
    report = {"body": [], "sources": [{"kind": "embed", "platform": "reddit", "post_id": "abc"},
                                      {"kind": "link", "url": "https://e.x/a"}]}
    nr._with_addresses(conn, [report])
    assert report["sources"][0]["url"] == FULL
    assert report["sources"][1] == {"kind": "link", "url": "https://e.x/a"}


def test_an_address_for_another_post_or_of_another_shape_is_not_used(conn):
    _iai(conn, "https://www.reddit.com/r/LocalLLaMA/comments/zzz/other/")  # another post's id
    conn.execute("UPDATE iai_item SET external_id = 't3_abc'")
    row = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    nr.decide(conn, row["id"], decision="approve", by="anooj")
    assert "url" not in _embed_pointers(nr.find(conn, GOOD["slug"]))[0]
    conn.execute("UPDATE iai_item SET url = 'https://evil.example/r/x/comments/abc/'")
    assert "url" not in _embed_pointers(nr.find(conn, GOOD["slug"]))[0]


def test_without_the_post_table_a_report_is_served_by_id_alone(conn):
    row = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    nr.decide(conn, row["id"], decision="approve", by="anooj")
    assert _embed_pointers(nr.find(conn, GOOD["slug"]))[0] == {
        "kind": "embed", "platform": "reddit", "post_id": "abc"}
