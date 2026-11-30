-- THE NEWS PAGE'S ANALYSIS PICTURES (2026-11-30, anooj; feat/data-representation;
-- PROPOSED with that branch's PR - CLAUDE.md rule 2, Our reports).
--
-- GENERATED PICTURES WERE TRIED AND ARE OFF (`picture.enabled: false` in
-- contract/news_reports.yaml; anooj, 2026-11-30: no model-generated pictures
-- until the team agrees). Analysis pieces show real Unsplash photographs
-- instead, which are hotlinked and never stored here (judge/news_report_photos.py).
--
-- This table keeps the pictures already made (judge/news_report_pictures.py),
-- served only once a piece using one is approved, labelled as an AI-generated
-- illustration wherever it shows. The stage 'report_picture' stays so the 3
-- trial calls' spend rows ($0.27 as OpenRouter reported) can reach
-- spend_ledger: until this file is applied they exist only in the local ledger
-- file (judge/spend_ledger.py writes the file first); once it is,
-- `flush_unmirrored` sends them here.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_stage_ck;
ALTER TABLE spend_ledger
  ADD CONSTRAINT spend_ledger_stage_ck CHECK (stage IN ('extract', 'ask', 'blog', 'quiz', 'feed', 'report_picture'));

CREATE TABLE news_report_picture (
    id               text PRIMARY KEY,
    created_at       timestamptz NOT NULL DEFAULT now(),
    model            text NOT NULL,
    prompt           text NOT NULL,
    alt              text NOT NULL,
    content_type     text NOT NULL,
    width            integer NOT NULL,
    height           integer NOT NULL,
    bytes            bytea NOT NULL,
    usd              numeric(16, 10),
    pipeline_version text NOT NULL,
    CONSTRAINT news_report_picture_type_ck CHECK (content_type IN ('image/png', 'image/jpeg', 'image/webp'))
);
