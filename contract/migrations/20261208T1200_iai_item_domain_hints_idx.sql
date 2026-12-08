-- AN INDEX FOR A DOMAIN PAGE'S FILTERED-OUT READS (2026-12-08, anooj; with
-- fix/iai-domain-index's PR, for Parvathi's review). A domain page's Filtered-out
-- tab and its "found" count search `domain_hints` for the domain
-- (judge/industry_ai/view.py, `domain_hints @> ARRAY[...]`). There was no index on
-- that column, so each of those reads went through all of iai_item (235 MB heap
-- on 2026-12-08), which pg_stat_statements listed among the shared database's
-- heaviest reads. `domains` already has its GIN index (iai_item_domains_idx); this
-- is the same index on the sister column. It adds no data and changes no row.
--
-- Plain CREATE INDEX, not CONCURRENTLY: the runner owns the transaction, and
-- CONCURRENTLY cannot run inside one. It blocks writes to iai_item while it
-- builds (107k rows; seconds), so run it outside a harvest or relabel.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR that carries it,
-- immediately after the merge, announced the same day (CLAUDE.md, Conventions).
-- No transaction control here: the runner owns the transaction.

CREATE INDEX iai_item_domain_hints_idx ON iai_item USING gin (domain_hints);
