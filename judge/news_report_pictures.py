"""Generated pictures for Our reports (phase 2, 2026-11-30, anooj: "Start
phase 2, generate pictures"; PROPOSED - CLAUDE.md rule 2, Our reports).

A report built on a story whose publisher gave a picture uses that picture.
Otherwise the reporter writes a picture PROMPT and code sends it to the image
model in contract/news_reports.yaml `picture`, with the contract's `style`
appended to every prompt (a documentary photograph; no text, logos or
recognisable real people). The picture is kept here, served only once its
report is approved, and labelled `picture.label` wherever it shows.

WHAT CODE CHECKS before any call (`prompt_problem`): the prompt's length, and
that it names no company, product or model - neither a word from
`picture.refuse_words` nor any word of a model name in the pack. Whether the
picture LOOKS like a real person or event is not checkable here; the approver
sees every picture beside its report before approving.

EVERY CALL IS A spend_ledger ROW, stage `report_picture`, at OpenRouter's
reported cost (an unreported cost is recorded as unpriced, never as free), and
no call is made once today's recorded spend on this stage reaches
`picture.daily_budget_usd`. A call OpenRouter did not price today stops
further calls for the day, since the cap can no longer be checked. The local
ledger file is written first, then the row is mirrored to the `spend_ledger`
table of the database the report is stored in (`ledger_dsn`, since
2026-12-25), and the cap counts every machine's rows there. A row whose mirror
fails stays in the file for `scripts/backfill_telemetry.py` (stage migration
20261130T1600_report_pictures.sql, applied to the shared database 2026-11-30).
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
from datetime import datetime
from typing import Any

import httpx

STAGE = "report_picture"
PIPELINE_VERSION = "report-picture-2"  # 2: stored as contract picture.store_format (WebP)


class PictureError(RuntimeError):
    """A picture that was not made, with the reason a person can act on."""


def prompt_problem(
    prompt: str, alt: str, model_names: list[str], pic: dict[str, Any]
) -> str | None:
    """Why a picture prompt is refused before any call, or None."""
    prompt, alt = (prompt or "").strip(), (alt or "").strip()
    if not prompt:
        return "no prompt"
    if len(prompt) > pic["prompt_max_chars"]:
        return f"prompt longer than {pic['prompt_max_chars']} characters"
    if not alt:
        return "no alt text (what the picture shows, for a reader who cannot see it)"
    words = set(re.findall(r"[a-z0-9]+", prompt.lower()))
    named = {w.lower() for w in pic["refuse_words"]}
    for name in model_names:
        named |= {w for w in re.findall(r"[a-z]+", name.lower()) if len(w) > 2}
    hit = sorted(words & named)
    if hit:
        return f"names a company, product or model ({', '.join(hit)}); describe a scene instead"
    return None


def _today_calls(now: datetime | None, ledger_dsn: str | None) -> list:
    """Today's calls on this stage.

    THE CAP IS THE BOARD'S, NOT ONE MACHINE'S (2026-12-25), as for blog
    pictures (generate_sample_blogs.picture_spend_today). With `ledger_dsn`,
    every machine's rows are read from the `spend_ledger` table and merged with
    this machine's file on the call id, so a row not yet mirrored still counts.
    A ledger database that was given and cannot be read RAISES: the cap would
    otherwise shrink to this machine's share without saying so (rule 12).
    Without one, only this machine's file is read.

    Until 2026-12-25 this read the local file only, and the calls were mirrored
    only to DATABASE_URL, which `scripts/news_reports.py ingest --dsn` does not
    set: that day's 10 pictures ($0.48) reached `spend_ledger` only through a
    hand-run `scripts/backfill_telemetry.py --apply`."""
    from judge import spend_ledger

    start = spend_ledger.day_start(now)
    if ledger_dsn:
        calls, readable, why = spend_ledger.read_everywhere_why(
            dsn=ledger_dsn, patient=True, since=start
        )
        if not readable:
            raise PictureError(
                f"the spend_ledger table cannot be read ({why or 'no reason recorded'}), so "
                "today's picture spend on other machines is unknown; "
                "no pictures until it can be read"
            )
    else:
        calls = spend_ledger.read_all()
    return [c for c in calls if c.stage == STAGE and c.at >= start]


def spent_today(now: datetime | None = None, ledger_dsn: str | None = None) -> float:
    """What this stage has recorded today: every machine's rows with
    `ledger_dsn`, this machine's file without it."""
    return sum(c.usd for c in _today_calls(now, ledger_dsn))


def unpriced_today(now: datetime | None = None, ledger_dsn: str | None = None) -> int:
    """Calls this stage made today that OpenRouter did not price. Each is
    recorded at usd 0.0, so `spent_today` cannot count it (#715 review)."""
    return sum(1 for c in _today_calls(now, ledger_dsn) if c.unpriced)


def _inspect(data: bytes, max_bytes: int) -> tuple[str, int, int]:
    """(content type, width, height), read from the bytes, never trusted."""
    from PIL import Image

    if len(data) > max_bytes:
        raise PictureError(f"the picture is {len(data)} bytes; the contract allows {max_bytes}")
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        kind = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(im.format)
        if kind is None:
            raise PictureError(f"the model returned a {im.format} picture; PNG, JPEG or WebP only")
        return kind, im.width, im.height


def _for_storage(data: bytes, pic: dict[str, Any]) -> bytes:
    """The bytes to keep, per contract `picture.store_format` (2026-12-21).

    `webp` re-encodes at `store_quality`: FLUX 3 Image returns PNG of about
    1.5 MB, and 118 of them had become 177 MB of the shared database. The
    picture keeps its size; a re-encode that cannot be read back, or changes
    the size, raises (rule 12) rather than storing something else."""
    from PIL import Image

    fmt = pic["store_format"]
    if fmt == "as_returned":
        return data
    if fmt != "webp":
        raise PictureError(f"picture.store_format {fmt!r} is neither webp nor as_returned")
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        size = im.size
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="WEBP", quality=pic["store_quality"], method=6)
    out = buf.getvalue()
    with Image.open(io.BytesIO(out)) as back:
        if back.format != "WEBP" or back.size != size:
            raise PictureError(
                f"the WebP re-encode came back {back.format} {back.size}, not {size}"
            )
    return out


_INSERT = """
INSERT INTO news_report_picture (id, model, prompt, alt, content_type, width, height, bytes, usd,
                                 pipeline_version)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (id) DO NOTHING
"""


def generate(
    conn,
    *,
    prompt: str,
    alt: str,
    pic: dict[str, Any],
    run_id: str,
    now: datetime | None = None,
    post=httpx.post,
    ledger_dsn: str | None = None,
) -> dict[str, Any]:
    """Make one picture and keep it. Returns its public form. Raises
    `PictureError` with the reason when no picture was made.

    `ledger_dsn`, the database the report is stored in, is where the call's
    spend row is mirrored and where today's spend is read from (every
    machine's). Without it the row is mirrored to DATABASE_URL, if set, and the
    cap reads this machine's file only.

    A PAID PICTURE IS NEVER THROWN AWAY OR BOUGHT TWICE (2026-11-30: the first
    real call, $0.09, was rolled back with a report insert that failed after
    it). The same prompt to the same model reuses the kept picture with no
    call, and a new picture is COMMITTED the moment it is stored, before the
    caller writes anything that could fail and take it back."""
    from judge import spend_ledger

    if not pic["enabled"]:
        raise PictureError("picture.enabled is false in contract/news_reports.yaml")
    sent = f"{prompt.strip()} {pic['style'].strip()}"
    kept = conn.execute(
        "SELECT id, alt, width, height FROM news_report_picture WHERE model = %s AND prompt = %s "
        "ORDER BY created_at DESC LIMIT 1",
        (pic["model"], sent),
    ).fetchone()
    if kept:
        return {
            "kind": "generated",
            "id": kept[0],
            "alt": alt.strip() or kept[1],
            "width": kept[2],
            "height": kept[3],
        }
    # An unpriced call counts $0 toward the cap, so the cap cannot be trusted
    # once one exists today: stop, loudly (rule 12), rather than spend blind.
    today = _today_calls(now, ledger_dsn)  # one read for both figures
    blind = sum(1 for c in today if c.unpriced)
    if blind:
        raise PictureError(
            f"{blind} picture call(s) today had no reported cost, so the daily cap "
            "cannot be checked; no more pictures today"
        )
    spent = sum(c.usd for c in today)
    if spent >= pic["daily_budget_usd"]:
        raise PictureError(
            f"today's picture spend is ${spent:.4f}; the cap is ${pic['daily_budget_usd']}"
        )
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    base = os.getenv("OPENROUTER_BASE_URL", "").strip().rstrip("/")
    if not key or not base:
        raise PictureError("OPENROUTER_API_KEY and OPENROUTER_BASE_URL must both be set")
    # TWO ENDPOINTS, NAMED IN THE CONTRACT (`picture.endpoint`, 2026-12-03).
    # A model that also writes text answers on chat/completions; an image-only
    # model (FLUX 3 Image) is served only by /images, and chat/completions
    # answers it with 404 - which refused a whole batch of 10 reports on
    # 2026-12-03 before this path existed. None of those calls was billed.
    if pic["endpoint"] == "images":
        url = f"{base}/images"
        payload = {
            "model": pic["model"],
            "prompt": sent,
            "aspect_ratio": pic["aspect_ratio"],
            "resolution": pic["resolution"],
            "n": 1,
            "response_format": "b64_json",
        }
    elif pic["endpoint"] == "chat":
        url = f"{base}/chat/completions"
        payload = {
            "model": pic["model"],
            "messages": [{"role": "user", "content": sent}],
            "modalities": ["image"],
            "image_config": {"aspect_ratio": pic["aspect_ratio"]},
            "usage": {"include": True},
        }
    else:
        raise PictureError(f"picture.endpoint {pic['endpoint']!r} is neither chat nor images")
    try:
        r = post(url, headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=240)
    except httpx.HTTPError as exc:
        raise PictureError(f"the image model did not answer: {type(exc).__name__}") from exc
    if r.status_code != 200:
        raise PictureError(f"the image model answered {r.status_code}: {r.text[:300]}")
    body = r.json()
    usage = body.get("usage") or {}
    # Recorded the moment a response exists: a reply without a picture was
    # still billed, and an unreported cost is unpriced, never free (rule 6).
    call = spend_ledger.record(
        stage=STAGE,
        model=body.get("model") or pic["model"],
        input_tokens=usage.get("prompt_tokens") or 0,
        output_tokens=usage.get("completion_tokens") or 0,
        reported=True,
        reported_usd=usage.get("cost"),
        run_id=run_id,
        to_database=not ledger_dsn,
    )
    if ledger_dsn:
        # A failed mirror leaves the row in the file, where the cap above and
        # backfill_telemetry.py still find it; it is printed, never raised,
        # because the picture is already paid for.
        mirrored = spend_ledger.append_to_database([call], dsn=ledger_dsn)
        if mirrored.status != spend_ledger.MIRROR_WRITTEN:
            print(f"  picture spend for {run_id} not in spend_ledger yet: {mirrored}", flush=True)
    try:
        if pic["endpoint"] == "images":
            encoded = body["data"][0]["b64_json"]
        else:
            encoded = body["choices"][0]["message"]["images"][0]["image_url"]["url"]
    except (KeyError, IndexError, TypeError) as exc:
        raise PictureError(f"the reply carried no picture (keys: {sorted(body)})") from exc
    if not isinstance(encoded, str) or not encoded:
        raise PictureError("the reply's picture is empty")
    m = re.match(r"data:image/[a-z]+;base64,(.+)", encoded, re.S)
    if m:
        encoded = m.group(1)
    elif pic["endpoint"] != "images":
        # chat/completions always sends a data URL; anything else is not a picture
        raise PictureError("the reply's picture is not inline data")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise PictureError("the reply's picture is not valid base64") from exc
    _inspect(data, pic["max_bytes"])  # the model's bytes are checked as they came
    data = _for_storage(data, pic)
    kind, width, height = _inspect(data, pic["max_bytes"])
    # The id is the hash of the STORED bytes: the route serves them as immutable.
    pid = hashlib.sha256(data).hexdigest()[:24]
    conn.execute(
        _INSERT,
        (
            pid,
            # The model ASKED, which is what reuse matches on; the one that
            # served the call is on its spend_ledger row.
            pic["model"],
            sent,
            alt.strip(),
            kind,
            width,
            height,
            data,
            usage.get("cost"),
            PIPELINE_VERSION,
        ),
    )
    conn.commit()  # kept before anything else can fail (docstring)
    return {
        "kind": "generated",
        "id": pid,
        "alt": alt.strip(),
        "width": width,
        "height": height,
    }


def served(conn, pid: str, *, approved_only: bool) -> tuple[str, bytes] | None:
    """(content type, bytes) for a picture, or None. The public read serves a
    picture only once a report using it is approved; Admin reads any."""
    sql = "SELECT p.content_type, p.bytes FROM news_report_picture p WHERE p.id = %s"
    if approved_only:
        sql += (
            " AND EXISTS (SELECT 1 FROM news_report r WHERE r.status = 'approved' "
            "AND r.public -> 'picture' ->> 'id' = p.id)"
        )
    row = conn.execute(sql, (pid,)).fetchone()
    return (row[0], bytes(row[1])) if row else None


_FOR_ADMIN = """
SELECT id, created_at, model, prompt, alt, content_type, width, height, usd, pipeline_version
FROM news_report_picture WHERE id = ANY(%s)
"""


def for_admin(conn, ids: list[str]) -> dict[str, dict[str, Any]]:
    """What the approver reads beside each picture: the prompt as sent, the
    model, the size and OpenRouter's reported cost (None when not reported)."""
    out = {}
    for r in conn.execute(_FOR_ADMIN, (list(ids),)).fetchall():
        out[r[0]] = {
            "id": r[0],
            "made_at": r[1].isoformat(),
            "model": r[2],
            "prompt": r[3],
            "alt": r[4],
            "content_type": r[5],
            "width": r[6],
            "height": r[7],
            "usd": float(r[8]) if r[8] is not None else None,
            "pipeline_version": r[9],
        }
    return out
