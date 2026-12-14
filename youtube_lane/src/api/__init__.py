# PORT NOTE (youtube_lane, phase 1): the team's src/api/__init__.py (140 lines,
# commit 0fac27b) imports every router in their codebase and builds a second
# FastAPI app ("YTVideoCollection API") that their deployment does not serve:
# README, Quickstart and launchd all run `uvicorn src.internal_api:app`; only
# their tests/conftest.py imports it. Because a package __init__ runs on any
# `src.api.*` import, copying it would pull in the whole system, so it is left
# empty here. Nothing else changes.
