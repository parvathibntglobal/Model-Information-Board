-- THE NEWS PAGE'S ANALYSIS PICTURES (2026-11-30, anooj; feat/data-representation;
-- PROPOSED with that branch's PR - CLAUDE.md rule 2, Our reports).
--
-- A report with no publisher picture gets a generated one: the reporter writes
-- a prompt, code checks it and calls the image model in
-- contract/news_reports.yaml `picture` (judge/news_report_pictures.py). The
-- picture is kept here and served only once its report is approved, labelled
-- as an AI-generated illustration wherever it shows.
--
-- Every call is a spend_ledger row with the new stage 'report_picture', at the
-- cost OpenRouter reports, outside the extraction cap. Until this file is
-- applied, those rows exist only in the local ledger file (judge/spend_ledger.py
-- writes the file first); once it is, `flush_unmirrored` sends them here.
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
