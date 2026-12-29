"""Our reports: journalistic reports for the News page's third column, written
from everything the board holds, checked by code, approved by a person
(2026-11-30, anooj; feat/data-representation; PROPOSED - CLAUDE.md rule 2).

AN LLM MAY PROPOSE, IT MAY NEVER DECIDE (rule 2). Claude Code, run by hand,
reads the day's material (`export_pack`) and writes reports:

    {"slug": "short-address",
     "headline": text, "standfirst": text,
     "sources": [ref, ...],                 every ref the report draws on
     "body": [{"p": text, "cites": [ref, ...]},
              {"quote": exact words, "from": ref},
              {"embed": ref}],
     "picture": {"from": "news:<id>"} | {"generated": {...}} | null}

A REF names one piece of material in the pack:

    news:<headline id>     a headline and its publisher's brief (quotable, with
                           credit; its picture may lead the report)
    post:<iai_item id>     an AI Watch post, shown only as the
                           public pages may show it (Reddit and X as embeds by
                           id); its text is never quoted
    feed:<model>:<doc id>  an evidence-feed report: our checked paraphrase and
                           where it came from
    count:<model>          this board's report counts for a model in the window
    update:<id>            an AI update a person approved
    blog:<slug>            one of our published blogs (quotable)

WHAT CODE CHECKS (`check`): every ref is in the pack and listed in `sources`;
each paragraph cites at least one ref and carries only numbers its cited refs
carry (judge/feed/checks.py `number_problem`); no written part copies more than
`max_copied_words` consecutive words from a source's own words; no URL or handle,
and a domain-like name only when a cited source spells it so ("Character.AI");
a quote block is an exact substring of a quotable ref (rule 1); an embed or a
cited post can be shown publicly; lengths and counts are within the contract.
NOT CHECKED: faithfulness beyond numbers and copying, and whether the story is
fair - the approver reads every report, and Admin says so beside it.

A report with any failing part is stored as `refused` with its reasons, never
corrected (rule 12); only a `proposed` report can be approved.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from judge import kite_pulse_mix as kpm
from judge import news, news_stories
from judge import writer_habits as wh
from judge.feed import checks as fc
from judge.industry_ai.view import WATCH_ARM

#: reports-2 (2026-12-14): the Kite Pulse checks (judge/kite_pulse_mix.py).
PIPELINE_VERSION = "reports-2"
#: The product overview's ref in a pack: the source a Kite Pulse section cites.
KP_REF = "product:kite-pulse"
CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "news_reports.yaml"


class ReportError(ValueError):
    """A report that cannot be stored or decided as asked."""


_INT_KEYS = (
    "window_days",
    "per_day_max",
    "words_min",
    "words_max",
    "headline_max_chars",
    "standfirst_max_chars",
    "max_copied_words",
    "quote_max_words",
    "max_quotes",
    "max_embeds",
    "posts_read",
    "feed_models",
    "feed_per_model",
    "page_max",
)


def rules(contract: dict[str, Any] | None = None) -> dict[str, Any]:
    """contract/news_reports.yaml, validated (rule 12: nothing defaulted)."""
    raw = contract if contract is not None else yaml.safe_load(CONTRACT.read_text("utf-8"))
    r = (raw or {}).get("reports")
    if not isinstance(r, dict):
        raise ValueError("contract/news_reports.yaml: no `reports` block")
    for k in _INT_KEYS:
        if not isinstance(r.get(k), int) or r[k] <= 0:
            raise ValueError(f"contract/news_reports.yaml: reports.{k} must be a positive integer")
    pic = raw.get("picture")
    if not isinstance(pic, dict) or not isinstance(pic.get("enabled"), bool):
        raise ValueError("contract/news_reports.yaml: picture.enabled must be true or false")
    for k in ("label", "model", "aspect_ratio", "style"):
        if not isinstance(pic.get(k), str) or not pic[k].strip():
            raise ValueError(f"contract/news_reports.yaml: picture.{k} is required")
    for k in ("prompt_max_chars", "max_bytes"):
        if not isinstance(pic.get(k), int) or pic[k] <= 0:
            raise ValueError(f"contract/news_reports.yaml: picture.{k} must be a positive integer")
    if pic.get("store_format") not in ("webp", "as_returned"):
        raise ValueError(
            "contract/news_reports.yaml: picture.store_format must be webp or as_returned"
        )
    q = pic.get("store_quality")
    if pic["store_format"] == "webp" and (not isinstance(q, int) or not 1 <= q <= 100):
        raise ValueError("contract/news_reports.yaml: picture.store_quality must be 1-100 for webp")
    if not isinstance(pic.get("daily_budget_usd"), (int, float)) or pic["daily_budget_usd"] <= 0:
        raise ValueError("contract/news_reports.yaml: picture.daily_budget_usd must be positive")
    if not isinstance(pic.get("refuse_words"), list) or not pic["refuse_words"]:
        raise ValueError("contract/news_reports.yaml: picture.refuse_words must be a list")
    # No default (rule 12): the wrong endpoint answers 404 for every picture.
    if pic.get("endpoint") not in ("chat", "images"):
        raise ValueError("contract/news_reports.yaml: picture.endpoint must be chat or images")
    if pic["endpoint"] == "images" and (
        not isinstance(pic.get("resolution"), str) or not pic["resolution"].strip()
    ):
        raise ValueError("contract/news_reports.yaml: picture.resolution is required for images")
    photos = raw.get("photos")
    if not isinstance(photos, dict):
        raise ValueError("contract/news_reports.yaml: no `photos` block")
    for k in ("provider", "utm_source", "orientation"):
        if not isinstance(photos.get(k), str) or not photos[k].strip():
            raise ValueError(f"contract/news_reports.yaml: photos.{k} is required")
    if not isinstance(photos.get("per_page"), int) or photos["per_page"] <= 0:
        raise ValueError("contract/news_reports.yaml: photos.per_page must be a positive integer")
    if not isinstance(r.get("batch_max"), int) or r["batch_max"] <= 0:
        raise ValueError("contract/news_reports.yaml: reports.batch_max must be a positive integer")
    return {
        **{k: r[k] for k in _INT_KEYS},
        "batch_max": r["batch_max"],
        "picture": pic,
        "photos": photos,
    }


# ── the material ─────────────────────────────────────────────────────────────

# AI WATCH POSTS ONLY (iai-20, Parvathi 2026-12-15): the old keyword search's posts
# are an archive no reader shows (judge/industry_ai/view.py WATCH_ARM;
# tests/test_ai_watch_population.py names every reader of iai_item). NOT A POST KEPT
# ONLY ON THE `no_ai_term` FLAG (iai-21; #766 review, points 2 and 5): it names no AI
# term, and until iai-21 it was dropped, so it is left out of the population here -
# neither shown nor counted in a story's figure, nor given to the writer.
_POSTS_SQL = f"""
SELECT id, platform, external_id, url, title, body, created_at, domains
FROM iai_item
WHERE verdict = 'kept' AND text_cleared_at IS NULL AND created_at >= %s AND created_at <= %s
  AND {WATCH_ARM}
  AND NOT coalesce('no_ai_term' = ANY(flags), false)
ORDER BY created_at DESC
LIMIT %s
"""


def _ref(
    kind: str,
    label: str,
    text: str,
    *,
    credit: dict | None,
    public: Any = None,
    quotable: list[str] | None = None,
    picture: str | None = None,
    at: Any = None,
    own_words: bool = False,
) -> dict[str, Any]:
    """One citable piece of material. `text` is what numbers and copying are
    checked against; `own_words` marks text that is ours (a paraphrase, a
    count, an approved update), which a report may reuse freely.

    A DATED RECORD'S DATE IS PART OF WHAT IT SAYS: "launched on 12 November"
    is sourced by the update dated 2026-11-12, so the date is written into the
    checked text (first seen 2026-11-30, when a launch date was refused)."""
    stamp = at.isoformat() if isinstance(at, datetime) else (str(at) if at else "")
    return {
        "kind": kind,
        "label": label,
        "text": f"{text} (dated {stamp[:10]})" if stamp[:10] else text,
        "quotable": [q for q in (quotable or []) if q],
        "credit": credit,
        "public": public,
        "picture": picture,
        "at": at.isoformat() if isinstance(at, datetime) else at,
        "own_words": own_words,
    }


def export_pack(
    conn, *, now: datetime | None = None, days: int | None = None, reports_conn=None
) -> dict[str, Any]:
    """Everything the reporter may draw on, by ref. CARRIES POST TEXT -
    restricted data: the caller writes it to a local file, never a commit or a
    public read. A collector that cannot run is named under `unavailable` with
    its reason, never silently empty (rule 6).

    `reports_conn` is where our own pieces are kept (the board's database, or a
    preview database before news_report is migrated there): approved and
    proposed pieces become `report:<slug>` refs, so a follow-up can cite what
    an earlier piece said."""
    from judge import publication

    r = rules()
    now = now or datetime.now(UTC)
    window = days or r["window_days"]
    since = now - timedelta(days=window)
    refs: dict[str, dict[str, Any]] = {}
    unavailable: dict[str, str] = {}

    # 1. News: the stories, their headlines and the posts each was matched with.
    view = news_stories.stories_view(conn, days=window, now=now, keep_candidates=True)
    stories = []
    models: dict[str, dict[str, Any]] = {}
    for st in view["stories"]:
        heads = []
        for h in st["headlines"]:
            ref = f"news:{h['id']}"
            heads.append(ref)
            refs[ref] = _ref(
                "news",
                h["source_label"],
                f"{h['title']}. {h.get('summary') or ''}",
                credit={
                    "kind": "link",
                    "label": h["source_label"],
                    "title": h["title"],
                    "url": h["url"],
                },
                quotable=[h["title"], h.get("summary") or ""],
                picture=h.get("image_url"),
                at=h.get("at"),
            )
        for m in st["models"]:
            models.setdefault(
                m["id"], {"id": m["id"], "name": m["name"], "has_page": m["has_page"]}
            )
        stories.append(
            {
                "key": st["key"],
                "title": st["title"],
                "sources": st["sources"],
                "first_at": st["first_at"],
                "headlines": heads,
                "models": [m["id"] for m in st["models"]],
                "posts": [f"post:{c['id']}" for c in st["_candidates"] if c["tier"] == "strong"],
            }
        )

    # 2. AI Watch and Industry AI posts in the window, newest first.
    terms = publication.assistants_page_terms()
    shown = 0
    for row in conn.execute(_POSTS_SQL, (since, now, r["posts_read"])).fetchall():
        p = {
            "id": row[0],
            "platform": row[1],
            "external_id": row[2],
            "url": row[3],
            "title": row[4],
        }
        ptr = news_stories.pointer(
            p, terms, may_show=lambda src: not publication.withheld_publicly(src)
        )
        shown += ptr is not None
        refs[f"post:{row[0]}"] = _ref(
            "post",
            row[1],
            f"{row[4] or ''} {row[5] or ''}"[:1500],
            credit=ptr,
            public=ptr,
            at=row[6],
        )
        refs[f"post:{row[0]}"]["domains"] = list(row[7] or [])

    # 3. The evidence: report counts and feed paraphrases for the models in play.
    names, labels = news.model_names(conn, min_chars=3)
    counted = news_stories._reports_in_window(conn, since)
    busiest = sorted(counted, key=lambda c: -sum(counted[c].values()))
    in_play = list(models) + [c for c in busiest if c not in models]
    in_play = in_play[: max(len(models), r["feed_models"])]
    for cid in in_play:
        name = models.get(cid, {}).get("name") or labels.get(cid, cid)
        models.setdefault(cid, {"id": cid, "name": name, "has_page": None})
        c = counted.get(cid, {"positive": 0, "negative": 0, "neutral": 0})
        refs[f"count:{cid}"] = _ref(
            "count",
            "This board",
            f"{name}: {c['positive']} working, {c['negative']} problems and "
            f"{c['neutral']} neutral reports on this board since {since.date().isoformat()}",
            credit={"kind": "board", "label": "This board's reports", "model": cid},
            own_words=True,
        )
    try:
        from judge.config import evidence_feed_settings
        from judge.feed import items as feed_items

        cfg = evidence_feed_settings()
        for cid in in_play:
            try:
                got = feed_items.feed(
                    conn,
                    cid,
                    page=1,
                    per_page=r["feed_per_model"],
                    prompt_version=cfg["paraphrase"]["prompt_version"],
                )
            except (feed_items.UnknownModel, feed_items.NotSeated, ValueError):
                continue
            for it in got["items"]:
                src = it["source"]
                if not it["paraphrase"] or src.get("kind") not in ("embed", "link"):
                    continue
                refs[f"feed:{cid}:{it['id']}"] = _ref(
                    "feed",
                    models[cid]["name"],
                    it["paraphrase"],
                    credit=src,
                    public=src,
                    at=it["posted_at"],
                    own_words=True,
                )
                refs[f"feed:{cid}:{it['id']}"]["polarity"] = it["polarity"]
    except Exception as exc:  # noqa: BLE001 - named in the pack, never silent
        unavailable["feed"] = f"{type(exc).__name__}: {exc}"

    # 4. AI updates a person approved.
    try:
        from judge import updates

        for u in updates.approved(conn, now=now)["updates"][:60]:
            words = ". ".join(x for x in (u["headline"], u["detail"]) if x)
            refs[f"update:{u['key']}"] = _ref(
                "update",
                "AI updates",
                words,
                credit={"kind": "page", "label": "AI updates", "path": "/ai-news-headlines"},
                at=u["date"],
                own_words=True,
            )
    except Exception as exc:  # noqa: BLE001
        unavailable["updates"] = f"{type(exc).__name__}: {exc}"

    # 5. Our own published blogs.
    try:
        from judge import blog_store

        for b in blog_store.published(conn)[:40]:
            slug = b.get("slug")
            if not slug:
                continue
            said = [b["title"], b.get("description") or "", b.get("dek") or ""]
            refs[f"blog:{slug}"] = _ref(
                "blog",
                "Model Information Board",
                ". ".join(s for s in said if s),
                credit={
                    "kind": "page",
                    "label": "Our blog",
                    "title": b["title"],
                    "path": f"/blogs/{slug}",
                },
                quotable=said,
                at=b.get("published_at"),
                own_words=True,
            )
    except Exception as exc:  # noqa: BLE001
        unavailable["blogs"] = f"{type(exc).__name__}: {exc}"

    # 6. Our own earlier pieces, approved or still proposed: what a follow-up
    # builds on. Their words are ours, checked when they were stored.
    if reports_conn is None:
        unavailable["reports"] = "no reports database given (export --reports-dsn)"
    else:
        try:
            rows = reports_conn.execute(
                _SELECT + " WHERE status IN ('approved', 'proposed') "
                "ORDER BY report_date DESC, created_at DESC LIMIT 60"
            ).fetchall()
            for row in (_row(x) for x in rows):
                pub = row["public"]
                said = [pub["headline"], pub["standfirst"]] + [
                    b["text"] for b in pub["body"] if b["kind"] in ("p", "h")
                ]
                refs[f"report:{row['slug']}"] = _ref(
                    "report",
                    "Earlier analysis",
                    " ".join(said),
                    credit={
                        "kind": "page",
                        "label": "Earlier analysis",
                        "title": pub["headline"],
                        "path": f"/ai-news/reports/{row['slug']}",
                    },
                    at=row["report_date"],
                    own_words=True,
                )
                refs[f"report:{row['slug']}"]["status"] = row["status"]
        except Exception as exc:  # noqa: BLE001
            unavailable["reports"] = f"{type(exc).__name__}: {exc}"

    # 7. KITE PULSE (2026-12-14, anooj; contract/kite_pulse_mix.yaml): the product
    # overview as a citable source - the only one a Kite Pulse section's product
    # facts may come from - and whether the next report must,
    # may or must not be a Kite Pulse piece, read from our own stored reports.
    kite_pulse = None
    if kpm.applies("news_reports"):
        kp = kpm.rules()
        refs[KP_REF] = _ref(
            "product",
            kp["name"],
            f"{kp['name']}. " + kpm.overview_text(),
            # Links to the home page's Kite Pulse section: there is no public site
            # (contract/kite_pulse_mix.yaml, product.home).
            credit={"kind": "link", "label": kp["name"], "title": kp["name"], "url": kp["home"]},
            own_words=True,
        )
        if reports_conn is None:
            unavailable["kite_pulse"] = (
                "no reports database given (export --reports-dsn), so the Kite Pulse slot "
                "is not known; ingest checks it"
            )
        else:
            try:
                which = kpm.slot(kpm.recent(reports_conn, "news_reports"), "news_reports")
                kite_pulse = {
                    "slot": which,
                    "ref": KP_REF,
                    "brief": kpm.brief("news_reports", which),
                }
            except Exception as exc:  # noqa: BLE001
                unavailable["kite_pulse"] = f"{type(exc).__name__}: {exc}"

    return {
        "made_at": now.isoformat(),
        "pipeline_version": PIPELINE_VERSION,
        "window_from": since.isoformat(),
        "window_to": now.isoformat(),
        "rules": {k: v for k, v in r.items() if k != "picture"},
        "picture_label": r["picture"]["label"],
        "unavailable": unavailable,
        "posts_shown_publicly": shown,
        "models": list(models.values()),
        "stories": stories,
        "refs": refs,
        "kite_pulse": kite_pulse,
    }


# ── the checks ───────────────────────────────────────────────────────────────


def _link_problem(text: str, cited: list[str]) -> str | None:
    """A URL or a handle is refused; a domain-like name is allowed only when a
    cited source spells it so (a brand such as "Character.AI", not a link)."""
    if fc._URL.search(text):
        return "contains a link"
    spelled = " ".join(cited).lower()
    for m in fc._DOMAIN.finditer(text):
        if m.group(0).lower() not in spelled:
            return f"contains a link ({m.group(0)})"
    if fc._HANDLE.search(text):
        return "contains a handle or community name"
    return None


def _written_problem(
    text: str, cited: list[dict], model_label: str, *, max_copied: int, max_chars: int | None = None
) -> str | None:
    text = (text or "").strip()
    if not text:
        return "empty"
    if max_chars is not None and len(text) > max_chars:
        return f"longer than {max_chars} characters (it was {len(text)})"
    texts = [c["text"] for c in cited]
    problem = _link_problem(text, texts) or fc.number_problem(text, texts, model_label)
    if problem:
        return problem
    theirs = [c["text"] for c in cited if not c["own_words"]]
    phrase = fc.longest_shared_phrase(text, theirs)
    if len(phrase.split()) > max_copied:
        return (
            f"copies {len(phrase.split())} consecutive words from a source "
            f"(limit {max_copied}): “{phrase}”"
        )
    return None


def _credit(ref: dict) -> dict | None:
    return ref["credit"]


def check(report: dict[str, Any], pack: dict[str, Any]) -> dict[str, Any]:
    """Every part of `report` with its verdict, and the public form when all
    pass. Nothing is corrected (rule 12)."""
    r = pack["rules"]
    refs = pack["refs"]
    label = " ".join(m["name"] for m in pack["models"])
    parts: list[dict[str, Any]] = []

    def part(pid: str, problems: list[str]) -> None:
        parts.append({"id": pid, "ok": not problems, "problems": problems})

    slug = (report.get("slug") or "").strip()
    part(
        "slug",
        []
        if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+){1,11}", slug)
        else ["a slug is 2-12 lowercase words joined by hyphens"],
    )

    sources = list(dict.fromkeys(report.get("sources") or []))
    missing = [s for s in sources if s not in refs]
    hidden = [
        s for s in sources if s in refs and refs[s]["kind"] == "post" and refs[s]["public"] is None
    ]
    part(
        "sources",
        ([] if sources else ["no sources"])
        + ([f"not in the pack: {missing}"] if missing else [])
        + ([f"cannot be shown publicly: {hidden}"] if hidden else []),
    )
    usable = {s: refs[s] for s in sources if s in refs and s not in hidden}
    every = list(usable.values())

    for key, limit in (
        ("headline", r["headline_max_chars"]),
        ("standfirst", r["standfirst_max_chars"]),
    ):
        why = _written_problem(
            report.get(key) or "", every, label, max_copied=r["max_copied_words"], max_chars=limit
        )
        part(key, [why] if why else [])

    body = report.get("body") or []
    words, quotes, embeds = 0, 0, 0
    out_body: list[dict[str, Any]] = []
    for n, block in enumerate(body, 1):
        pid = f"body:{n}"
        if "h" in block:
            # A SUBHEAD: ours, checked like the headline against every source.
            why = _written_problem(
                block["h"],
                every,
                label,
                max_copied=r["max_copied_words"],
                max_chars=r["headline_max_chars"],
            )
            words += len(fc.words(block["h"]))
            part(pid, [why] if why else [])
            out_body.append({"kind": "h", "text": block["h"].strip()})
        elif "p" in block:
            cites = list(dict.fromkeys(block.get("cites") or []))
            problems = []
            if not cites:
                problems.append("a paragraph cites at least one source")
            stray = [c for c in cites if c not in usable]
            if stray:
                problems.append(f"cites what is not among the report's usable sources: {stray}")
            cited = [usable[c] for c in cites if c in usable]
            why = _written_problem(
                block["p"], cited or every, label, max_copied=r["max_copied_words"]
            )
            if why:
                problems.append(why)
            words += len(fc.words(block["p"]))
            part(pid, problems)
            out_body.append(
                {
                    "kind": "p",
                    "text": block["p"].strip(),
                    "cites": [_credit(usable[c]) for c in cites if c in usable],
                }
            )
        elif "quote" in block:
            quotes += 1
            src = usable.get(block.get("from") or "")
            q = (block["quote"] or "").strip()
            problems = []
            if src is None:
                problems.append(f"quotes {block.get('from')!r}, not a usable source")
            elif not src["quotable"]:
                problems.append(
                    "only a publisher's brief or our own blog may be quoted; "
                    "an engineer's words appear as their post or our paraphrase"
                )
            elif not any(q and q in t for t in src["quotable"]):
                problems.append("not an exact substring of what the source says (rule 1)")
            if len(fc.words(q)) > r["quote_max_words"]:
                problems.append(f"longer than {r['quote_max_words']} words")
            words += len(fc.words(q))
            part(pid, problems)
            out_body.append({"kind": "quote", "text": q, "credit": _credit(src) if src else None})
        elif "embed" in block:
            embeds += 1
            src = usable.get(block.get("embed") or "")
            ok = src is not None and src["public"] is not None
            part(
                pid,
                []
                if ok
                else [f"{block.get('embed')!r} is not a usable source that a public page may show"],
            )
            out_body.append(
                {
                    "kind": "embed",
                    "pointer": src["public"] if src else None,
                    "at": src["at"] if src else None,
                }
            )
        else:
            part(pid, ["a block is a subhead, a paragraph, a quote or an embed"])

    counts = []
    if not r["words_min"] <= words <= r["words_max"]:
        counts.append(f"{words} words; a report runs {r['words_min']}-{r['words_max']}")
    if quotes > r["max_quotes"]:
        counts.append(f"{quotes} quotes; at most {r['max_quotes']}")
    if embeds > r["max_embeds"]:
        counts.append(f"{embeds} embeds; at most {r['max_embeds']}")
    if not any("p" in b for b in body):
        counts.append("no paragraphs")
    part("length", counts)

    # WRITER HABITS (contract/writer_habits.yaml; writing handover,
    # 2026-12-22): a label before the headline, stage directions, long dashes.
    # Our own words only: a quote block is a publisher's and is not read.
    habits = [f"headline: {w}" for w in wh.title_problems(report.get("headline") or "")]
    habits += [f"standfirst: {w}" for w in wh.prose_problems(report.get("standfirst") or "")]
    read = [report.get("headline") or "", report.get("standfirst") or ""]
    for n, block in enumerate(body, 1):
        own = block.get("h") if "h" in block else block.get("p") if "p" in block else None
        if isinstance(own, str):
            habits += [f"body:{n}: {w}" for w in wh.prose_problems(own)]
            read.append(own)
    # A capped phrase ('in our view') is counted over the whole report.
    habits += [f"report: {w}" for w in wh.piece_problems(read)]
    part("habits", habits)
    # ADVICE (writer_habits.yaml `advisory`; Parvathi, #853 review): reported
    # beside the parts, never one of them, so it refuses nothing (rule 8).
    advice = [f"standfirst: {w}" for w in wh.advisory_problems(report.get("standfirst") or "")]
    for n, block in enumerate(body, 1):
        own = block.get("p") if "p" in block else None
        if isinstance(own, str):
            advice += [f"body:{n}: {w}" for w in wh.advisory_problems(own)]

    # A FOLLOW-UP names the earlier piece it continues; it must be one of the
    # report's sources, so what it says about the earlier piece is checked too.
    follows = None
    if report.get("follows"):
        ref = report["follows"]
        src = usable.get(ref)
        if src is None or src["kind"] != "report":
            part("follows", [f"{ref!r} is not an earlier piece among the report's sources"])
        elif ref == f"report:{slug}":
            part("follows", ["a piece cannot follow itself"])
        else:
            part("follows", [])
            follows = {"slug": ref.split(":", 1)[1], "headline": src["credit"]["title"]}

    pic = report.get("picture")
    picture = None
    if pic and pic.get("photo"):
        # A REAL PHOTOGRAPH named by its Unsplash id; `store` fetches and
        # credits it (judge/news_report_photos.py). A placeholder until then.
        pid_ = str(pic["photo"]).strip()
        ok_id = bool(re.fullmatch(r"[A-Za-z0-9_-]{6,32}", pid_))
        part("picture", [] if ok_id else [f"{pid_!r} is not an Unsplash photo id"])
        picture = {"kind": "photo", "id": pid_}
    elif pic and pic.get("from"):
        src = usable.get(pic["from"])
        if src is None or not src["picture"]:
            part("picture", [f"{pic['from']!r} is not a usable source with a picture"])
        else:
            part("picture", [])
            picture = {"kind": "publisher", "url": src["picture"], "credit": src["credit"]}
    elif pic and pic.get("generated"):
        from judge.news_report_pictures import prompt_problem

        g = pic["generated"] or {}
        settings = rules()["picture"]
        if not settings["enabled"]:
            part(
                "picture",
                ["generated pictures are off (contract/news_reports.yaml picture.enabled)"],
            )
        else:
            why = prompt_problem(
                g.get("prompt") or "",
                g.get("alt") or "",
                [m["name"] for m in pack["models"]],
                settings,
            )
            part("picture", [why] if why else [])
            # A PLACEHOLDER until `store` makes the picture: the call is paid,
            # so it is made only for a report whose every other part passed.
            picture = {
                "kind": "generated",
                "prompt": g.get("prompt", "").strip(),
                "alt": (g.get("alt") or "").strip(),
            }
    else:
        part("picture", [])

    # A KITE PULSE REPORT (contract/kite_pulse_mix.yaml): the product named only in
    # its closing section, under a subhead naming it, with its address; figures
    # there from the product overview alone. The headline and standfirst are the
    # report's opening, so naming the product there is caught too.
    is_kp = False
    if kpm.applies("news_reports"):
        is_kp, kp_problems = kpm.piece_problems(_kp_parts(report))
        part("kite_pulse", kp_problems)

    ok = all(p["ok"] for p in parts)
    named = {m["id"]: m for m in pack["models"]}
    in_report = sorted(
        {
            c.split(":", 1)[1] if c.startswith("count:") else c.split(":")[1]
            for c in sources
            if c.startswith(("count:", "feed:"))
        }
        & set(named)
    )
    public = None
    if ok:
        public = {
            "slug": slug,
            "headline": report["headline"].strip(),
            "standfirst": report["standfirst"].strip(),
            "body": out_body,
            "picture": picture,
            "follows": follows,
            "sources": [_credit(usable[s]) for s in sources if s in usable],
            "models": [named[m] for m in in_report],
            "words": words,
            # Read by web/src/routes/NewsReport.jsx, which says so above the
            # report, and by kite_pulse_mix.recent through the stored text.
            "kite_pulse": is_kp,
        }
    # `advice` is read by scripts/news_reports.py (ingest's printout) and by the
    # reporter skill's check_all; it is not stored, and it never sets `ok`.
    return {"ok": ok, "parts": parts, "public": public, "advice": advice}


def _kp_parts(report: dict[str, Any]) -> list[kpm.Part]:
    """The report in reading order for the Kite Pulse check: the headline and
    standfirst, then one part per subhead with the blocks under it."""
    parts = [kpm.Part("", f"{report.get('headline') or ''} {report.get('standfirst') or ''}")]
    for block in report.get("body") or []:
        if "h" in block:
            parts.append(kpm.Part(str(block["h"]), ""))
            continue
        text = block.get("p") or block.get("quote") or ""
        last = parts[-1]
        parts[-1] = kpm.Part(last.heading, f"{last.text} {text}".strip())
    return parts


# ── storing and deciding ─────────────────────────────────────────────────────

_INSERT = """
-- created_at is the moment of THIS insert (clock_timestamp), not the transaction's
-- start (now()): reports stored in one transaction must still have an order, which
-- the Kite Pulse mix reads (judge/kite_pulse_mix.py, `recent`).
INSERT INTO news_report (id, slug, report_date, writer, status, report, checks, public,
                         pipeline_version, created_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())
"""
_SELECT = """
SELECT id, slug, report_date, created_at, writer, status, report, checks, public, decided_by,
       decided_at, decision_note, pipeline_version
FROM news_report
"""
_COLUMNS = (
    "id",
    "slug",
    "report_date",
    "created_at",
    "writer",
    "status",
    "report",
    "checks",
    "public",
    "decided_by",
    "decided_at",
    "decision_note",
    "pipeline_version",
)


def _row(r) -> dict[str, Any]:
    out = dict(zip(_COLUMNS, r, strict=True))
    for k in ("report_date", "created_at", "decided_at"):
        out[k] = out[k].isoformat() if out[k] else None
    return out


def _one(conn, report_id: str) -> dict[str, Any] | None:
    row = conn.execute(_SELECT + " WHERE id = %s", (report_id,)).fetchone()
    return _row(row) if row else None


def store(
    conn,
    report: dict[str, Any],
    pack: dict[str, Any],
    *,
    writer: str,
    now: datetime | None = None,
    make_picture=None,
    resolve_photo=None,
    batch: bool = False,
    ledger_dsn: str | None = None,
) -> dict[str, Any]:
    """Check and keep one report: `proposed` when every part passes, otherwise
    `refused` with its reasons. Refuses a day's report past `per_day_max` -
    except in a one-off batch the owner asked for (`batch=True`), which the
    caller holds to `batch_max` reports in all (scripts/news_reports.py ingest).

    A CHOSEN PHOTOGRAPH IS FETCHED HERE (judge/news_report_photos.py
    `resolve`): its address and credit from Unsplash, its use recorded there.
    A photo that cannot be found refuses the report with the reason.

    A GENERATED PICTURE IS MADE HERE, and only for a report whose every other
    part passed: the call is paid. `make_picture(prompt, alt, run_id)` returns
    the picture's public form or raises `PictureError`; a failure refuses the
    report with the reason, it never ships without its picture silently.

    A new passing report WITHDRAWS the same writer's earlier proposed report at
    the same address: the reporter replacing its own undecided draft."""
    from judge.news_report_pictures import PictureError, generate

    now = now or datetime.now(UTC)
    r = rules()
    slug = (report.get("slug") or "").strip()
    (today,) = conn.execute(
        "SELECT count(*) FROM news_report WHERE report_date = %s "
        "AND status NOT IN ('refused', 'withdrawn') AND NOT (slug = %s AND status = 'proposed')",
        (now.date(), slug),
    ).fetchone()
    verdict = check(report, pack)
    if verdict["ok"] and not batch and today >= r["per_day_max"]:
        raise ReportError(
            f"{today} reports already stored for {now.date()}; "
            f"the contract's per_day_max allows {r['per_day_max']}"
        )
    # THE MIX (contract/kite_pulse_mix.yaml): 1-2 Kite Pulse reports in every 5
    # stored, counted over the proposed and approved ones. Asked before any
    # picture is paid for; a report that breaks it is stored refused, with why.
    if verdict["ok"] and kpm.applies("news_reports"):
        why = kpm.window_problem(
            kpm.recent(conn, "news_reports", skip_slug=slug),
            bool(verdict["public"]["kite_pulse"]),
            "news_reports",
        )
        if why:
            verdict["parts"].append({"id": "kite_pulse_mix", "ok": False, "problems": [why]})
            verdict["ok"], verdict["public"] = False, None
    # SALTED WITH THE MOMENT (2026-11-30): a retry of the same report in the same
    # minute once collided with the refused attempt before it, and the failed
    # insert rolled back the paid picture made for it.
    digest = hashlib.sha256(
        (json.dumps(report, sort_keys=True) + now.isoformat()).encode()
    ).hexdigest()[:8]
    report_id = f"rp-{now:%Y%m%d-%H%M%S}-{digest}"
    pub_pic = (verdict["public"] or {}).get("picture") or {}
    if verdict["ok"] and pub_pic.get("kind") == "generated":
        if make_picture is None:

            def make_picture(prompt, alt, run_id):
                return generate(
                    conn,
                    prompt=prompt,
                    alt=alt,
                    pic=r["picture"],
                    run_id=run_id,
                    now=now,
                    ledger_dsn=ledger_dsn,
                )

        try:
            verdict["public"]["picture"] = make_picture(
                pub_pic["prompt"], pub_pic["alt"], report_id
            )
        except PictureError as exc:
            for p in verdict["parts"]:
                if p["id"] == "picture":
                    p["ok"], p["problems"] = False, [f"no picture was made: {exc}"]
            verdict["ok"], verdict["public"] = False, None
    if verdict["ok"] and pub_pic.get("kind") == "photo":
        from judge import news_report_photos as photos

        if resolve_photo is None:

            def resolve_photo(photo_id):
                return photos.resolve(photo_id, r["photos"])

        try:
            verdict["public"]["picture"] = resolve_photo(pub_pic["id"])
        except photos.PhotoError as exc:
            for p in verdict["parts"]:
                if p["id"] == "picture":
                    p["ok"], p["problems"] = False, [f"the photo could not be used: {exc}"]
            verdict["ok"], verdict["public"] = False, None
    if verdict["ok"]:
        conn.execute(
            "UPDATE news_report SET status = 'withdrawn' "
            "WHERE slug = %s AND status = 'proposed' AND writer = %s",
            (slug, writer),
        )
    conn.execute(
        _INSERT,
        (
            report_id,
            (report.get("slug") or "").strip() or report_id,
            now.date(),
            writer,
            "proposed" if verdict["ok"] else "refused",
            json.dumps(report),
            json.dumps(verdict["parts"]),
            json.dumps(verdict["public"]) if verdict["ok"] else None,
            PIPELINE_VERSION,
        ),
    )
    row = _one(conn, report_id)
    row["advice"] = verdict["advice"]
    return row


def for_review(conn, *, limit: int = 40) -> dict[str, Any]:
    """The newest reports of every status, every part with its verdict - Admin."""
    from judge.news_report_pictures import for_admin

    rows = [
        _row(x)
        for x in conn.execute(
            _SELECT + " ORDER BY report_date DESC, created_at DESC LIMIT %s", (limit,)
        ).fetchall()
    ]
    ids = [
        r["public"]["picture"]["id"]
        for r in rows
        if r["public"] and (r["public"].get("picture") or {}).get("kind") == "generated"
    ]
    made = for_admin(conn, ids) if ids else {}
    for r in rows:
        pic = (r["public"] or {}).get("picture") or {}
        r["generated_picture"] = made.get(pic.get("id")) if pic.get("kind") == "generated" else None
    _with_addresses(conn, [r["public"] for r in rows])
    return {"reports": rows, "picture_label": rules()["picture"]["label"]}


def decide(
    conn,
    report_id: str,
    *,
    decision: str,
    by: str,
    note: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Approve or reject a proposed report. Who decided is required; a refused
    report can never be approved; an approved slug cannot be taken twice."""
    if decision not in ("approve", "reject"):
        raise ReportError("decision is approve or reject")
    if not (by or "").strip():
        raise ReportError("say who is deciding")
    got = _one(conn, report_id)
    if got is None:
        raise ReportError(f"no report {report_id!r}")
    if got["status"] != "proposed":
        raise ReportError(f"report {report_id!r} is {got['status']}, not proposed")
    status = "approved" if decision == "approve" else "rejected"
    if status == "approved":
        (taken,) = conn.execute(
            "SELECT count(*) FROM news_report WHERE slug = %s AND status = 'approved'",
            (got["slug"],),
        ).fetchone()
        if taken:
            raise ReportError(f"an approved report already has the address {got['slug']!r}")
    conn.execute(
        "UPDATE news_report SET status = %s, decided_by = %s, decided_at = %s, "
        "decision_note = %s WHERE id = %s",
        (status, by.strip(), now or datetime.now(UTC), (note or "").strip() or None, report_id),
    )
    return _one(conn, report_id)


def _with_addresses(conn, reports: list[dict[str, Any] | None]) -> None:
    """Each Reddit embed in these reports' bodies, and each Reddit post in their
    sources (the page can show those too), gets its post's full address, read
    now and never stored (judge/news_stories.py `with_reddit_addresses`)."""
    news_stories.with_reddit_addresses(conn, [
        *(b.get("pointer")
          for r in reports if r
          for b in r.get("body") or [] if b.get("kind") == "embed"),
        *(s for r in reports if r for s in r.get("sources") or [] if s.get("kind") == "embed"),
    ])


def _served(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row["public"],
        # Computed as it is served, the way the window counts it, so a report
        # stored before `public.kite_pulse` existed carries the flag too (#752
        # review point 1: every card and page says so before it is read).
        "kite_pulse": kpm.is_piece(row["public"]),
        "id": row["id"],
        "report_date": row["report_date"],
        "approved_at": row["decided_at"],
    }


def published(conn, *, limit: int = 30) -> dict[str, Any]:
    """Approved reports, newest first, in their public form only."""
    rows = conn.execute(
        _SELECT + " WHERE status = 'approved' ORDER BY report_date DESC, created_at DESC LIMIT %s",
        (limit,),
    ).fetchall()
    reports = [_served(_row(x)) for x in rows]
    _with_addresses(conn, reports)
    return {
        "reports": reports,
        "picture_label": rules()["picture"]["label"],
    }


def approved_addresses(conn) -> list[dict[str, Any]]:
    """Every approved report's address and date, oldest first - the same
    `status = 'approved'` that `find` serves, so a listed address always opens.
    Read by judge/seo.py `indexable_pages` (the page list search engines get)."""
    rows = conn.execute(
        "SELECT slug, report_date FROM news_report WHERE status = 'approved' AND slug IS NOT NULL "
        "ORDER BY report_date, slug").fetchall()
    return [{"slug": s, "report_date": d.isoformat() if d else None} for s, d in rows]


def find(conn, slug: str) -> dict[str, Any] | None:
    """One approved report by its address, or None."""
    row = conn.execute(_SELECT + " WHERE slug = %s AND status = 'approved'", (slug,)).fetchone()
    if not row:
        return None
    report = _served(_row(row))
    _with_addresses(conn, [report])
    return report
