BEGIN;

-- 076_add_ai_filtered_cron_and_update_home_cron.sql
-- Purpose:
--   1) Create AI_FILTERED_CRON DB setting if missing (hot-reloadable via API)
--   2) Update HOME_RECS_DAILY_CRON to 4-hour offset cadence so it does not collide with AI
-- Notes:
--   - Randomization windows are controlled by env:
--       AI_SPLAY_WINDOW_MINUTES (default 30)
--       HOME_SPLAY_WINDOW_MINUTES (default 30)
--   - The scheduler reads and applies DB overrides via internal mapping:
--       See SETTING_TO_CONFIG_KEY in [internal_api.py](src/internal_api.py:442)

-- 1) Create AI_FILTERED_CRON if not present (every 4 hours at :30)
INSERT INTO settings (key, display_name, value, type, options, category, visible)
VALUES (
    'AI_FILTERED_CRON',
    'AI-Filtered Ingestion Cron',
    '30 */4 * * *',
    'cron',
    NULL,
    'Scheduler Cadence',
    TRUE
)
ON CONFLICT (key) DO NOTHING;

-- 2) Ensure HOME_RECS_DAILY_CRON is present with a 4-hour offset to keep >= 1 hour gap
--    Fires at 02:00, 06:00, 10:00, 14:00, 18:00, 22:00 (IST), then wrapper randomizes 0-30 min.
UPDATE settings
SET
    display_name = 'Home Recommendations Daily Cron',
    value = '0 2-23/4 * * *',
    type = 'cron',
    category = COALESCE(category, 'Scheduler Cadence'),
    visible = TRUE,
    updated_at = NOW()
WHERE key = 'HOME_RECS_DAILY_CRON';

COMMIT;