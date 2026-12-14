"""Flag videos whose captions largely repeat another video's (LANE RULE, anooj 2026-12-14; OURS).

    .venv/Scripts/python.exe port/caption_duplicates.py [--min 0.5]

Read only. For every pair of videos with captions on disk, counts the 8-word
runs of the SHORTER caption that also occur in the longer one ("containment").
A clip, a highlights re-upload or the same talk on two channels shows a high
share; two talks on one subject share almost no 8-word runs.

It is a FLAG, never a gate (CLAUDE.md rule 8): nothing is dropped, hidden or
deselected. Its threshold is unmeasured, so pairs over --min are listed for a
person to read, with both titles and channels, in
var/caption_duplicates/<stamp>.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agents.srt_article_generation_agent import _read_srt_text, _resolve_srt_path  # noqa: E402
from src.db_pool import get_bg_connection  # noqa: E402

N = 8
_WORD = re.compile(r"[a-z0-9']+")


def shingles(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower().replace(">>", " "))
    return {tuple(words[i : i + N]) for i in range(len(words) - N + 1)}


def containment(a: set, b: set) -> float:
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    return len(small & big) / len(small) if small else 0.0


def _side(h: tuple) -> dict:
    return {"video": h[0], "title": h[1], "channel": h[2], "runs": len(h[3])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=float, default=0.5, help="share of the shorter caption (0-1)")
    args = ap.parse_args()
    os.chdir(ROOT)  # caption paths are relative to the lane root

    with get_bg_connection() as conn, conn.cursor() as cur:
        cur.execute("""SELECT v.yt_video_id, v.title, v.srt_path, c.name
                       FROM videos v LEFT JOIN channels c USING (yt_channel_id)
                       WHERE v.srt_path IS NOT NULL""")
        rows = cur.fetchall()

    held = []
    for r in rows:  # the lane's pool returns dict rows
        vid, title, srt_path, channel = r["yt_video_id"], r["title"], r["srt_path"], r["name"]
        p = _resolve_srt_path(vid, srt_path)
        text = _read_srt_text(p) if p else ""
        s = shingles(text)
        if s:
            held.append((vid, title, channel, s))

    pairs = []
    highest = 0.0
    for i in range(len(held)):
        for j in range(i + 1, len(held)):
            share = containment(held[i][3], held[j][3])
            highest = max(highest, share)
            if share >= args.min:
                a, b = held[i], held[j]
                pairs.append({"share_of_shorter": round(share, 3), "a": _side(a), "b": _side(b)})
    pairs.sort(key=lambda p: -p["share_of_shorter"])

    out_dir = ROOT / "var" / "caption_duplicates"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    record = {
        "run_at": stamp,
        "videos_with_srt_path": len(rows),
        "captions_read": len(held),
        "pairs_compared": len(held) * (len(held) - 1) // 2,
        "min": args.min,
        "highest_share": round(highest, 4),
        "flagged": pairs,
    }
    (out_dir / f"{stamp}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"{len(rows)} videos with a caption path, {len(held)} captions read, "
        f"{record['pairs_compared']} pairs compared, {len(pairs)} at or over {args.min}; "
        f"highest share {highest:.1%}"
    )
    for p in pairs:
        print(
            f"  {p['share_of_shorter']:.0%}  {p['a']['channel']}: {p['a']['title'][:50]}"
            f"  <->  {p['b']['channel']}: {p['b']['title'][:50]}"
        )
    print(f"record: var/caption_duplicates/{stamp}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
