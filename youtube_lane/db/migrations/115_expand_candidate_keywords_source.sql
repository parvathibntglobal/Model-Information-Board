-- Migration 115: Expand candidate_keywords source CHECK constraint
-- Adds 'topic_titles_structured' and 'trending_detection' and 'counter_narrative'
-- to allow new mining sources beyond the original four values.

ALTER TABLE candidate_keywords
    DROP CONSTRAINT IF EXISTS candidate_keywords_source_check;

ALTER TABLE candidate_keywords
    ADD CONSTRAINT candidate_keywords_source_check
        CHECK (source IN (
            'ner_entities',
            'topic_titles',
            'topic_titles_structured',
            'llm_expansion',
            'trending_detection',
            'counter_narrative',
            'manual'
        ));
