-- Fix reddit_posts unique constraint: permalink -> (permalink, time_period)
-- This allows the same post to exist as both daily and weekly entries.

-- Drop the old unique constraint on permalink alone
ALTER TABLE reddit_posts DROP CONSTRAINT IF EXISTS reddit_posts_permalink_key;

-- Add new composite unique constraint (idempotent)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'reddit_posts_permalink_time_period_key'
    ) THEN
        ALTER TABLE reddit_posts ADD CONSTRAINT reddit_posts_permalink_time_period_key UNIQUE (permalink, time_period);
    END IF;
END
$$;
