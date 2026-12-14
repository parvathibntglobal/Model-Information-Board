-- Migration 163: In-app notifications + user notification preferences

CREATE TABLE IF NOT EXISTS notifications (
    notification_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL,
    type             TEXT NOT NULL,        -- 'comment_reply','thread_activity','new_article','bookmark_activity'
    title            TEXT NOT NULL,
    body             TEXT,
    payload          JSONB NOT NULL DEFAULT '{}'::jsonb,
    deep_link        TEXT NOT NULL,
    group_key        TEXT,
    actor_count      INT  NOT NULL DEFAULT 1,
    last_actor_id    UUID,
    last_event_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_at          TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_notif_user_created ON notifications(user_id, created_at DESC);
CREATE INDEX idx_notif_user_unread  ON notifications(user_id) WHERE read_at IS NULL;
-- One open (unread) row per (user, group_key) enables in-place batching
CREATE UNIQUE INDEX idx_notif_group_open
  ON notifications(user_id, group_key)
  WHERE read_at IS NULL AND group_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS notification_preferences (
    user_id    UUID NOT NULL,
    type       TEXT NOT NULL,
    enabled    BOOLEAN NOT NULL DEFAULT true,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, type)
);
