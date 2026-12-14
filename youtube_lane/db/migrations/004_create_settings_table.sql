BEGIN;

CREATE TABLE IF NOT EXISTS settings (
    id SERIAL PRIMARY KEY,
    key VARCHAR(255) NOT NULL UNIQUE,
    display_name VARCHAR(255) NOT NULL,
    value TEXT,
    type VARCHAR(50) NOT NULL CHECK (type IN ('text','password','dropdown','cron','number','boolean')),
    options JSONB,
    category VARCHAR(100) NOT NULL DEFAULT 'General',
    visible BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_settings_category ON settings (category);
CREATE INDEX IF NOT EXISTS idx_settings_visible ON settings (visible);

INSERT INTO settings (key, display_name, value, type, options, category, visible)
VALUES
    ('YT_EMAIL', 'YouTube Email', NULL, 'password', NULL, 'Credentials', TRUE),
    ('YT_PASSWORD', 'YouTube Password', NULL, 'password', NULL, 'Credentials', TRUE),
    ('OPENROUTER_API_KEY', 'OpenRouter API Key', NULL, 'password', NULL, 'Credentials', TRUE),
    ('RAPID_API_KEY', 'Rapid API Key', NULL, 'password', NULL, 'Credentials', TRUE),
    ('OPENROUTER_MODEL', 'OpenRouter Model', 'google/gemini-2.5-flash', 'dropdown', '["google/gemini-2.5-flash","google/gemini-2.5-pro","google/gemini-2.0-flash","google/gemini-2.0-flash-lite","google/gemini-3.0-flash","google/gemini-3.5-flash"]'::jsonb, 'AI Model Configuration', TRUE),
    ('SUBSCRIPTIONS_DAILY_CRON', 'Subscriptions Daily Cron', '0 */4 * * *', 'cron', NULL, 'Scheduler Cadence', TRUE),
    ('HOME_RECS_DAILY_CRON', 'Home Recommendations Daily Cron', '5 */4 * * *', 'cron', NULL, 'Scheduler Cadence', TRUE),
    ('SUBSCRIPTIONS_REFRESH_INTERVAL_HOURS', 'Subscriptions Refresh Interval (Hours)', '20', 'number', NULL, 'Collection Limits', TRUE),
    ('SUBSCRIPTIONS_INITIAL_FULL_LIMIT', 'Subscriptions Initial Full Limit', '20', 'number', NULL, 'Collection Limits', TRUE),
    ('HOME_RECS_MAX_CARDS', 'Home Recommendations Max Cards', '3', 'number', NULL, 'Collection Limits', TRUE)
ON CONFLICT (key) DO NOTHING;

COMMIT;
