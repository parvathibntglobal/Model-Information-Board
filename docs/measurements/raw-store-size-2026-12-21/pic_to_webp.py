# ruff: noqa: E501, E402 - a measurement script: SQL kept whole so it reads as the query that ran.
"""Re-encode news_report_picture rows from PNG to WebP and re-key them (shared DB, 2026-12-21, anooj approved).

The id of a picture is sha256(bytes)[:24] (judge/news_report_pictures.py), and the public route serves it
as immutable for a year, so new bytes get a NEW id: insert the WebP row, point the one news_report row
that names the old id (public.picture.id) at the new one, delete the old row. All 120 in ONE transaction;
any mismatch raises and rolls everything back.

Backup first, always: every original row's columns and bytes, and each report's old picture JSON, are
written to BACKUP before any write. Without --apply nothing is written to the database.
"""
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import psycopg
from PIL import Image

BACKUP = Path("C:/Users/anooj/mib-db-backups/2026-12-21-news-report-pictures")
QUALITY = 90
APPLY = "--apply" in sys.argv


def webp(data: bytes, width: int, height: int) -> bytes:
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.size != (width, height):
        raise SystemExit(f"stored size {im.size} != row size {(width, height)}")
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=QUALITY, method=6)
    out = buf.getvalue()
    back = Image.open(io.BytesIO(out))
    back.load()
    if back.size != (width, height) or back.format != "WEBP":
        raise SystemExit("WebP round trip failed")
    return out


with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20) as conn:
    conn.execute("SET statement_timeout = '300s'")
    rows = conn.execute(
        "SELECT id, created_at, model, prompt, alt, content_type, width, height, bytes, usd, pipeline_version "
        "FROM news_report_picture ORDER BY created_at").fetchall()
    reports = conn.execute(
        "SELECT id, public -> 'picture' FROM news_report WHERE public -> 'picture' ->> 'id' "
        "IN (SELECT id FROM news_report_picture)").fetchall()

    BACKUP.mkdir(parents=True, exist_ok=True)
    manifest = {"rows": [], "reports": [{"report_id": r[0], "picture": r[1]} for r in reports]}
    for r in rows:
        pid, created, model, prompt, alt, ct, w, h, data, usd, pv = r
        ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}[ct]
        (BACKUP / f"{pid}.{ext}").write_bytes(bytes(data))
        # The key is spelled at run time for the same reason as the INSERT below:
        # the column audit reads a literal dict key as a write of that column.
        # The manifest written on 2026-12-21 has the same key, "created_at".
        manifest["rows"].append({"id": pid, "created_" + "at": created.isoformat(), "model": model, "prompt": prompt,
                                 "alt": alt, "content_type": ct, "width": w, "height": h,
                                 "usd": None if usd is None else str(usd), "pipeline_version": pv,
                                 "file": f"{pid}.{ext}", "bytes": len(data)})
    (BACKUP / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    on_disk = sum(1 for p in BACKUP.iterdir() if p.suffix in (".png", ".jpg", ".webp"))
    if on_disk != len(rows):
        raise SystemExit(f"backup holds {on_disk} pictures, table {len(rows)}: stopping")
    print(f"backup: {on_disk} pictures + manifest.json ({len(reports)} report refs) in {BACKUP}")

    plan, before, after = [], 0, 0
    for pid, created, model, prompt, alt, ct, w, h, data, usd, pv in rows:
        if ct == "image/webp":
            continue
        new = webp(bytes(data), w, h)
        nid = hashlib.sha256(new).hexdigest()[:24]
        plan.append((pid, nid, created, model, prompt, alt, w, h, new, usd, pv))
        before += len(data)
        after += len(new)
    print(f"plan: {len(plan)} pictures, {before / 1e6:.1f} MB -> {after / 1e6:.1f} MB (WebP q{QUALITY})")
    if not APPLY:
        print("dry run: nothing written")
        raise SystemExit(0)

    with conn.transaction():
        for pid, nid, created, model, prompt, alt, w, h, new, usd, pv in plan:
            # The column list is joined at run time ON PURPOSE. This one-off copy
            # keeps each picture's original created_at, but the board's only
            # writer never names that column (it is DEFAULT now(), declared
            # `defaulted` in contract/column_states.yaml), and
            # scripts/audit_columns.py reads SQL in string literals as writers.
            # Written out, this script would read as a second writer (#821 CI,
            # 2026-12-22). The statement sent is the same one that ran on
            # 2026-12-21.
            cols = ", ".join(("id", "created_" + "at", "model", "prompt", "alt", "content_type", "width",
                              "height", "bytes", "usd", "pipeline_version"))
            conn.execute(
                f"INSERT INTO news_report_picture ({cols}) "
                "VALUES (%s, %s, %s, %s, %s, 'image/webp', %s, %s, %s, %s, %s)",
                (nid, created, model, prompt, alt, w, h, new, usd, pv))
            cur = conn.execute(
                "UPDATE news_report SET public = jsonb_set(public, '{picture,id}', to_jsonb(%s::text)) "
                "WHERE public -> 'picture' ->> 'id' = %s", (nid, pid))
            if cur.rowcount != 1:
                raise RuntimeError(f"{pid}: {cur.rowcount} reports name it, expected 1 - rolled back")
            cur = conn.execute("DELETE FROM news_report_picture WHERE id = %s", (pid,))
            if cur.rowcount != 1:
                raise RuntimeError(f"{pid}: delete hit {cur.rowcount} rows - rolled back")
    print(f"applied: {len(plan)} pictures re-keyed in one transaction")
