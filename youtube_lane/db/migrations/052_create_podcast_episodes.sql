BEGIN;

-- Create podcast_episodes table
CREATE TABLE IF NOT EXISTS podcast_episodes (
    episode_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    persona_slug TEXT NOT NULL,
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes >= 1),
    window_from_date DATE NOT NULL,
    window_to_date DATE NOT NULL,
    generation_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
    podcast_url TEXT,
    claim_token TEXT UNIQUE,
    claimed_by UUID REFERENCES users(id),
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW() NOT NULL,
    UNIQUE (persona_slug, duration_minutes, window_from_date, window_to_date)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_podcast_episodes_claim_token ON podcast_episodes (claim_token) WHERE claim_token IS NOT NULL;

-- Create podcast_episode_users table
CREATE TABLE IF NOT EXISTS podcast_episode_users (
    episode_id UUID NOT NULL REFERENCES podcast_episodes(episode_id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (episode_id, user_id)
);

-- Add episode_id to collections (nullable FK)
ALTER TABLE collections ADD COLUMN IF NOT EXISTS episode_id UUID REFERENCES podcast_episodes(episode_id);

-- Backfill existing collections: derive episode keys and link
-- Step 1: Insert episodes for collections with podcast_url, deriving date-only windows
INSERT INTO podcast_episodes (persona_slug, duration_minutes, window_from_date, window_to_date, podcast_url, created_by, generation_status)
SELECT DISTINCT
    LOWER(c.category) as persona_slug,
    COALESCE(c.podcast_time_minutes, 20) as duration_minutes,
    CASE 
        WHEN c.window_from IS NOT NULL THEN DATE(c.window_from)
        ELSE DATE(c.created_at)
    END as window_from_date,
    CASE 
        WHEN c.window_to IS NOT NULL THEN DATE(c.window_to)
        ELSE DATE(c.created_at)
    END as window_to_date,
    c.podcast_url,
    c.user_id as created_by,
    'COMPLETED' as generation_status  -- Assume completed if URL exists
FROM collections c
WHERE c.podcast_url IS NOT NULL
ON CONFLICT (persona_slug, duration_minutes, window_from_date, window_to_date) DO NOTHING;

-- Step 2: Link collections to episodes
UPDATE collections c
SET episode_id = pe.episode_id
FROM podcast_episodes pe
WHERE c.podcast_url IS NOT NULL
AND c.episode_id IS NULL
AND LOWER(pe.persona_slug) = LOWER(c.category)
AND pe.duration_minutes = COALESCE(c.podcast_time_minutes, 20)
AND pe.window_from_date = CASE WHEN c.window_from IS NOT NULL THEN DATE(c.window_from) ELSE DATE(c.created_at) END
AND pe.window_to_date = CASE WHEN c.window_to IS NOT NULL THEN DATE(c.window_to) ELSE DATE(c.created_at) END
AND pe.podcast_url = c.podcast_url;

-- Step 3: Link users to episodes for existing collections
INSERT INTO podcast_episode_users (episode_id, user_id)
SELECT DISTINCT pe.episode_id, c.user_id
FROM podcast_episodes pe
JOIN collections c ON pe.podcast_url = c.podcast_url
ON CONFLICT (episode_id, user_id) DO NOTHING;

COMMIT;