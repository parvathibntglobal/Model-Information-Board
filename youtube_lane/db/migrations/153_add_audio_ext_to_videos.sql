-- Add audio_ext column to videos table so the transcription pipeline
-- can skip the RapidAPI metadata call when the file already exists
-- locally or in S3 (the extension is needed to build the file path).
ALTER TABLE videos ADD COLUMN IF NOT EXISTS audio_ext TEXT;
