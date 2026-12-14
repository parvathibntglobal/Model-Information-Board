"""Collect a channel's recent uploads as evidence, with NO model step. OURS.

    .venv/Scripts/python.exe port/channel_uploads.py --subscribed [--sample 30]
    .venv/Scripts/python.exe port/channel_uploads.py UC... UC... [--sample 30]

anooj, 2026-12-14: the trusted-channel list must rest on what a channel
publishes, not on the one or two of its videos our feeds happened to meet.
This runs the team's channel-history collector (RapidAPI /channel/videos, one
call per page of 30) for the named channels, exactly as
POST /channel-history/collect does, with two differences made here:

- src.internal_api is imported first, as port/run_job.py does, so the lane's
  transport patches are in place (LLM_BY_HAND: no request reaches
  openrouter.ai; every RapidAPI call is logged in rapidapi_call_log).
- The collector's "LLM selection for NEW videos" step is switched off for
  this run (its selector is set to None), because this run gathers evidence
  and selects nothing. The videos are stored as the collector stores them,
  feed_type HISTORY_COLLECTION, status NEW.

Always name the channels; the collector with no ids runs over every channel.
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
import psycopg  # noqa: E402
import src.channel_history_collector as chc  # noqa: E402
import src.internal_api  # noqa: E402,F401  (transport patches; builds the app, starts no scheduler)

sys.stdout.reconfigure(encoding="utf-8")
args = [a for a in sys.argv[1:]]
sample = 30
if "--sample" in args:
    i = args.index("--sample")
    sample = int(args[i + 1])
    del args[i : i + 2]
ids = [a for a in args if a.startswith("UC")]
if "--subscribed" in args:
    url = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
    with psycopg.connect(url) as c:
        ids += [
            r[0]
            for r in c.execute("SELECT yt_channel_id FROM channels WHERE is_subscribed ORDER BY 1")
        ]
if not ids:
    sys.exit(
        "name the channels (UC... ids) or pass --subscribed; "
        "the collector with no ids runs over every channel"
    )

chc._home_call_llm = None  # evidence only: no selection step in this run
print(f"{len(ids)} channels, sample {sample} each")
result = asyncio.run(chc.run_channel_history_collection(ids, sample_size=sample))
print(json.dumps(result, default=str)[:2000])
