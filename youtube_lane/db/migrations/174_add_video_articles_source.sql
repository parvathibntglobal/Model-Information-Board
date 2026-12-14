-- Migration 174: Add `source` column to video_articles to distinguish
-- transcription-derived articles from SRT-derived stop-gap articles.
--
-- Background: diarization can take many hours on large videos, leaving the
-- video without an article in the meantime. The SRT-based article generator
-- writes a quick stop-gap row (source='srt') so the feed never shows an empty
-- video, then the diarization run later writes its own row (source='transcription').
-- The feeds API picks the higher-priority row per video at read time.

ALTER TABLE video_articles
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'transcription';

-- Build the new compound unique index BEFORE dropping the old single-column
-- constraint, so we never have a window where (yt_video_id, source) is not
-- guaranteed unique. All existing rows default to source='transcription', and
-- yt_video_id was previously unique, so the new index is satisfiable
-- without data cleanup.
CREATE UNIQUE INDEX IF NOT EXISTS uq_video_articles_video_source
    ON video_articles (yt_video_id, source);

-- Now retire the per-video uniqueness. The constraint was created inline in
-- migration 147 as `UNIQUE(yt_video_id)`, which Postgres named
-- `video_articles_yt_video_id_key`.
ALTER TABLE video_articles DROP CONSTRAINT IF EXISTS video_articles_yt_video_id_key;

CREATE INDEX IF NOT EXISTS idx_video_articles_source ON video_articles (source);

COMMENT ON COLUMN video_articles.source IS
    'Origin of this article: ''transcription'' (diarized, full pipeline) or ''srt'' (subtitle-derived stop-gap shown until the transcription article is ready).';
