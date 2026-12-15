-- Migration 122: Backfill transcript_source for existing topics
-- All existing topics were generated from the full diarization + Whisper pipeline,
-- so they should be marked as 'whisper'. Only topics created by AI PIS external
-- search (module_9_3_external) will have transcript_source = 'srt'.

UPDATE topics
SET transcript_source = 'whisper'
WHERE transcript_source IS NULL;
