"""Run one job through the scheduler's own dispatcher, internal_api._run_job.

    .venv/Scripts/python.exe port/run_job.py <job> [<job> ...]

The team's POST /jobs/run-now goes through api.utils._run_job, which knows 11
of the scheduler's 28 jobs (port/compare_dispatchers.py). This calls the
dispatcher the scheduler calls, so a job runs exactly as at its cron time.
Importing internal_api builds the app but starts no scheduler (that happens on
the server's startup event).
"""

import json
import logging
import os
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())

from src.internal_api import _run_job  # noqa: E402

for job in sys.argv[1:]:
    print(job, json.dumps(_run_job(job), default=str))
