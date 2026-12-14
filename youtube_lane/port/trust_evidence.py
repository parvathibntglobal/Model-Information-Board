"""What each subscribed channel publishes, counted from its recent uploads. OURS, read only.

    .venv/Scripts/python.exe port/trust_evidence.py [--json out.json]

anooj, 2026-12-14: the trusted list is built from the subscribed channels,
judged on what they publish. For each subscribed channel this counts, over
the uploads the lane holds for it (mostly its latest ~30, from
port/channel_uploads.py):

- uploads: how many videos are counted (the denominator for every share)
- median length, and how many are 20 min or longer / under 10 min
- news-style titles: titles carrying a marker of a news roundup or reaction
  (NEWS_MARKERS below). A marker in a title is a signal for a person to read,
  not a verdict: "AI NEWS" is a roundup, "news" inside another word is not
  matched (whole words only). It never makes a channel a news channel: only
  a news company is one (anooj, 2026-12-14); it keeps a channel out of trusted.
- AI titles: titles naming an AI term (AI_TERMS below).
- three example titles, longest first, so the counts can be checked by eye.

Nothing here decides. The verdicts live in config/trusted_channels.yaml, and
each is a person's.
"""

import json
import os
import re
import statistics
import sys

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()
sys.stdout.reconfigure(encoding="utf-8")

# News: a roundup of the week's announcements, leaks and reactions. Hype words
# ("insane", "shocked") are counted apart: on 2026-12-14 they marked a two-hour
# course as news, so they are a separate signal, never a news marker.
NEWS_MARKERS = [
    r"ai news",
    r"news",
    r"this week",
    r"breaking",
    r"leak(?:ed|s)?",
    r"incoming",
    r"emergency",
    r"just (?:happened|dropped|released|announced|revealed)",
    r"wild(?:est)? week",
    r"today",
]
HYPE_MARKERS = [
    r"insane",
    r"shock(?:ed|ing)?",
    r"nuked",
    r"crazy",
    r"terrifying",
    r"mind-?blowing",
    r"changes everything",
    r"out of control",
    r"bombshell",
]
AI_TERMS = [
    r"ai",
    r"llms?",
    r"gpt[-\w.]*",
    r"claude",
    r"gemini",
    r"openai",
    r"anthropic",
    r"agents?",
    r"agentic",
    r"rag",
    r"transformers?",
    r"machine learning",
    r"deep learning",
    r"neural",
    r"prompt\w*",
    r"codex",
    r"copilot",
    r"mcp",
    r"fine-?tun\w*",
    r"diffusion",
    r"reinforcement learning",
    r"deepmind",
    r"model",
]
NEWS = re.compile(r"\b(?:" + "|".join(NEWS_MARKERS) + r")\b", re.I)
HYPE = re.compile(r"\b(?:" + "|".join(HYPE_MARKERS) + r")\b", re.I)

# The proposal rule, stated so a person can check every row against it. These
# thresholds are a PROPOSAL (2026-12-14) for anooj to accept or change; the
# verdict in config/trusted_channels.yaml is the person's.
# anooj, 2026-12-14: only a news COMPANY is a news channel, named by a person
# in config/trusted_channels.yaml. A creator's weekly news roundup is not one;
# its news-style titles only keep it out of trusted, as hype does, because
# trusted would auto-select every roundup.
RULE = {
    "news_share_max": 1 / 8,  # news-style titles at or above this keep a channel out of trusted
    "long_share": 1 / 2,  # uploads of 20 min or more at or above this: long-form
    "ai_share_trusted": 0.8,  # AI titles at or above this, with long-form: trusted
    "hype_share_max": 0.1,  # hype titles above this keep a channel out of trusted
}


def propose(r: dict) -> tuple[str, str]:
    n = r["uploads"]
    if n < 10:
        return "unknown", f"only {n} uploads held: too few to judge"
    news, long_, ai, hype = (
        r["news_titles"] / n,
        r["long_20"] / n,
        r["ai_titles"] / n,
        r["hype_titles"] / n,
    )
    if long_ < RULE["long_share"]:
        return "unknown", f"short-form: {r['long_20']}/{n} uploads are 20 min or longer"
    if (
        ai >= RULE["ai_share_trusted"]
        and hype <= RULE["hype_share_max"]
        and news < RULE["news_share_max"]
    ):
        return (
            "trusted",
            f"long-form ({r['long_20']}/{n}), {r['ai_titles']}/{n} AI titles, "
            f"{r['hype_titles']} hype",
        )
    if ai < RULE["ai_share_trusted"]:
        why = f"{r['ai_titles']}/{n} AI titles"
    elif hype > RULE["hype_share_max"]:
        why = f"{r['hype_titles']}/{n} hype titles"
    else:
        why = f"{r['news_titles']}/{n} news-style titles (a news roundup)"
    return (
        "reliable",
        f"long-form ({r['long_20']}/{n}), but {why}: selection still checks each video",
    )


AI = re.compile(r"\b(?:" + "|".join(AI_TERMS) + r")\b", re.I)

url = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
out = []
with psycopg.connect(url, options="-c default_transaction_read_only=on", row_factory=dict_row) as c:
    chans = c.execute("""SELECT yt_channel_id, name, handle, subscribers_est FROM channels
                         WHERE is_subscribed ORDER BY name""").fetchall()
    for ch in chans:
        vids = c.execute(
            """SELECT title, duration_sec, published_at FROM videos
                            WHERE yt_channel_id = %s AND duration_sec IS NOT NULL
                            ORDER BY published_at DESC NULLS LAST LIMIT 40""",
            (ch["yt_channel_id"],),
        ).fetchall()
        durs = [v["duration_sec"] for v in vids]
        titles = [v["title"] or "" for v in vids]
        row = {
            "channel_id": ch["yt_channel_id"],
            "name": ch["name"],
            "handle": ch["handle"],
            "subscribers": ch["subscribers_est"],
            "uploads": len(vids),
            "median_min": round(statistics.median(durs) / 60) if durs else None,
            "long_20": sum(d >= 1200 for d in durs),
            "short_10": sum(d < 600 for d in durs),
            "news_titles": sum(bool(NEWS.search(t)) for t in titles),
            "ai_titles": sum(bool(AI.search(t)) for t in titles),
            "newest": str(vids[0]["published_at"])[:10] if vids else None,
            "oldest": str(vids[-1]["published_at"])[:10] if vids else None,
            "examples": [
                f"{round(v['duration_sec'] / 60)}m {v['title']}"
                for v in sorted(vids, key=lambda v: -v["duration_sec"])[:3]
            ],
            "news_examples": [t for t in titles if NEWS.search(t)][:3],
            "hype_titles": sum(bool(HYPE.search(t)) for t in titles),
            "non_ai_examples": [t for t in titles if not AI.search(t)][:3],
        }
        row["proposed"], row["because"] = propose(row)
        out.append(row)

if "--json" in sys.argv:
    with open(sys.argv[sys.argv.index("--json") + 1], "w", encoding="utf-8") as json_out:
        json.dump(
            out,
            json_out,
            indent=1,
            default=str,
        )
for r in out:
    n = r["uploads"] or 1
    print(
        f"== {r['name']} {r['handle'] or ''} | uploads {r['uploads']} "
        f"({r['oldest']}..{r['newest']}) "
        f"median {r['median_min']}m | >=20m {r['long_20']}/{r['uploads']} "
        f"| <10m {r['short_10']}/{r['uploads']} "
        f"| news-style {r['news_titles']}/{r['uploads']} | hype {r['hype_titles']}/{r['uploads']} "
        f"| AI {r['ai_titles']}/{r['uploads']} => {r['proposed'].upper()}: {r['because']}"
    )
    for e in r["examples"]:
        print("   -", e[:110])
    for e in r["news_examples"]:
        print("   news?", e[:100])
    for e in r["non_ai_examples"]:
        print("   not-AI?", e[:100])
