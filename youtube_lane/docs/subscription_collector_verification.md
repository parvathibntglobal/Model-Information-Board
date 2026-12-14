# Subscription Collector Verification Guide
Use this runbook to confirm that [`subscription_collector.py.SubscriptionCollector.collect()`](src/subscription_collector.py:174) successfully launches Chromium with the persistent session and completes an ingestion run without failures.

## Prerequisites
1. `.env` must define valid credentials and set `YT_SUBSCRIPTIONS_HEADLESS=False` to force headed Chromium.
2. The persistent profile referenced by `PLAYWRIGHT_PERSISTENT_CONTEXT_DIR` must exist (run [`youtube_login.py.YouTubeLoginBootstrap.execute()`](src/youtube_login.py:60) if you need to refresh the login context).
3. Ensure any previous Playwright or Chromium processes are terminated before starting verification.

## Verification Steps
1. Activate the project virtual environment and install dependencies: `pip install -r requirements.txt`.
2. From the repository root, trigger the collector: `python -m src.subscription_collector`.
3. Observe a Chromium window launching with the configured viewport and locale; the profile should auto-login to YouTube.
4. Confirm the GDPR consent modal is dismissed automatically and the channel Videos pages load without blocking interstitials.
5. Wait for the ingestion to finish; on success, the terminal will exit cleanly and Chromium will close.
6. Inspect `logs/ingestion_runs.log` for a new entry with `"status": "SUCCESS"` and non-empty counters.
7. Verify that new or updated snapshots appear under the configured `subscriptions.snapshot_dir` (default `data/channel_snapshots/`).
8. If any step fails, capture the console output and relevant log excerpts before re-running for diagnostics.