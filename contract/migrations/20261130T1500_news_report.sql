-- OUR REPORTS (2026-11-30, anooj; feat/data-representation; PROPOSED with that
-- branch's PR). One row per report the reporter proposes for the News page's
-- third column: Claude Code, run by hand, writes a report from the exported
-- pack; code checks every part at ingest (judge/news_reports.py) and stores the
-- report as `proposed`, or `refused` with its reasons when any part fails. A
-- person approves or rejects each proposed report in Admin; only `approved`
-- reports reach /ai-news. An LLM may propose, it may never decide (rule 2).
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

CREATE TABLE news_report (
    id               text PRIMARY KEY,
    slug             text NOT NULL,
    report_date      date NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    writer           text NOT NULL,
    status           text NOT NULL,
    report           jsonb NOT NULL,
    checks           jsonb NOT NULL,
    public           jsonb,
    decided_by       text,
    decided_at       timestamptz,
    decision_note    text,
    pipeline_version text NOT NULL,
    -- 'withdrawn': the reporter replaced its own proposed draft with a new one
    -- of the same address before anyone decided it (judge/news_reports.py store).
    CONSTRAINT news_report_status_ck CHECK (status IN ('proposed', 'approved', 'rejected', 'refused', 'withdrawn')),
    CONSTRAINT news_report_decided_ck CHECK ((status IN ('approved', 'rejected')) = (decided_at IS NOT NULL)),
    CONSTRAINT news_report_public_ck CHECK ((status = 'refused') = (public IS NULL))
);

CREATE INDEX news_report_date_idx ON news_report (report_date DESC, created_at DESC);
CREATE UNIQUE INDEX news_report_approved_slug_uq ON news_report (slug) WHERE status = 'approved';
