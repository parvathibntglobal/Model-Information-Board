-- Migration 141: Create user_personas junction table
-- Supports multi-persona selection per user. Users may have zero or more personas.

BEGIN;

CREATE TABLE IF NOT EXISTS user_personas (
    user_id       UUID  NOT NULL,
    persona_slug  TEXT  NOT NULL REFERENCES personas(slug) ON DELETE CASCADE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, persona_slug)
);

COMMENT ON TABLE user_personas IS
    'Multi-persona selection per user. Used to filter public feeds and personalise suggestions.';

CREATE INDEX IF NOT EXISTS idx_user_personas_user
    ON user_personas (user_id);

CREATE INDEX IF NOT EXISTS idx_user_personas_persona
    ON user_personas (persona_slug);

COMMIT;
