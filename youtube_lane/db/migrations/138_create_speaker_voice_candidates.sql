-- Voice match candidates awaiting admin review
BEGIN;

CREATE TABLE IF NOT EXISTS speaker_voice_candidates (
    id SERIAL PRIMARY KEY,
    yt_video_id TEXT NOT NULL,
    original_speaker TEXT NOT NULL,  -- diarization label e.g. SPEAKER_0
    matched_speaker_id INTEGER NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
    similarity_score FLOAT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending/approved/rejected
    reviewed_by UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ,
    CONSTRAINT fk_voice_candidates_video FOREIGN KEY (yt_video_id) REFERENCES videos(yt_video_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_speaker_voice_candidates_status ON speaker_voice_candidates (status);
CREATE INDEX IF NOT EXISTS idx_speaker_voice_candidates_video ON speaker_voice_candidates (yt_video_id);

COMMIT;
