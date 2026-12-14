-- Fix serial sequence if needed
SELECT setval('settings_id_seq', COALESCE((SELECT MAX(id) FROM settings), 0) + 1, false);

INSERT INTO settings (key, display_name, value, type, options, category, visible)
VALUES
    ('X_OPENROUTER_API_KEY', 'X OpenRouter API Key', '', 'password', NULL, 'X Pipeline', TRUE),
    ('X_OPENROUTER_MODEL', 'X OpenRouter Model', 'google/gemini-2.5-flash', 'dropdown', '["google/gemini-2.5-flash","google/gemini-2.5-pro","google/gemini-2.0-flash","google/gemini-2.0-flash-lite","openai/gpt-4o-mini","openai/gpt-4o"]'::jsonb, 'X Pipeline', TRUE)
ON CONFLICT (key) DO NOTHING;
