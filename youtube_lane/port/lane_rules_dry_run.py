"""Dry run of our lane rules on the stored videos (ours): what the duplicate
rule and the retention job would change, without changing anything.

    .venv/Scripts/python.exe port/lane_rules_dry_run.py
"""

import json
import os
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()
from src.agents.lane_rules import run_duplicate_resolution  # noqa: E402
from src.jobs.video_retention_job import run_video_retention_job  # noqa: E402

print("duplicates:", json.dumps(run_duplicate_resolution(dry_run=True), default=str))
print("retention:", json.dumps(run_video_retention_job(dry_run=True), default=str))
