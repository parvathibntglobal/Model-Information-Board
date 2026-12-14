-- Migration 106: Add channel_type classification field to channels
--
-- Values:
--   official_company      — channel owned by a company (promotional content by definition)
--   independent_creator   — individual creator / independent researcher
--   media_outlet          — news organisation, tech press
--   aggregator            — re-uploads or compiles content from other sources
--   academic_institution  — university, research lab, conference channel
--   NULL                  — unclassified (default)
--
-- Used by selection agents to apply channel-type-aware bias labels (e.g. promotional flag for official_company).

BEGIN;

ALTER TABLE channels
    ADD COLUMN IF NOT EXISTS channel_type TEXT
    CHECK (
        channel_type IS NULL OR channel_type IN (
            'official_company',
            'independent_creator',
            'media_outlet',
            'aggregator',
            'academic_institution'
        )
    );

CREATE INDEX IF NOT EXISTS idx_channels_channel_type
    ON channels (channel_type)
    WHERE channel_type IS NOT NULL;

COMMIT;
