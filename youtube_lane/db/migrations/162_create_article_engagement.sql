-- Migration 162: Article engagement — likes, bookmarks, comments, shares

CREATE TABLE IF NOT EXISTS article_likes (
    article_id  INTEGER NOT NULL REFERENCES video_articles(article_id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (article_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_article_likes_user ON article_likes (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_likes_article ON article_likes (article_id);

CREATE TABLE IF NOT EXISTS article_bookmarks (
    article_id  INTEGER NOT NULL REFERENCES video_articles(article_id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (article_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_article_bookmarks_user ON article_bookmarks (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS article_comments (
    comment_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id         INTEGER NOT NULL REFERENCES video_articles(article_id) ON DELETE CASCADE,
    user_id            TEXT NOT NULL,
    parent_comment_id  UUID REFERENCES article_comments(comment_id) ON DELETE CASCADE,
    body               TEXT NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deleted_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_article_comments_article ON article_comments (article_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_comments_user ON article_comments (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_comments_parent ON article_comments (parent_comment_id);

CREATE TABLE IF NOT EXISTS article_shares (
    share_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id  INTEGER NOT NULL REFERENCES video_articles(article_id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    channel     TEXT NOT NULL DEFAULT 'link',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_article_shares_article ON article_shares (article_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_article_shares_user ON article_shares (user_id, created_at DESC);
