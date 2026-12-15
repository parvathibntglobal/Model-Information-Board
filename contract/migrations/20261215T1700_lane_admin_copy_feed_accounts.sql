-- THE BROWSER FEEDS' ACCOUNTS, IN THE BOARD'S COPY OF THE LANE ADMIN
-- (PROPOSED 2026-12-15, anooj, feat/browser-sources-admin; for Parvathi's review).
--
-- lane_admin_copy (20261214T1800) holds one row per section and its CHECK lists the
-- sections. This adds one: `feed_accounts`, each feed's followed accounts, every
-- account with a post in a kept session, and what the trust rule says of each
-- (collect/browser_feeds/accounts.py board_payload, computed by
-- scripts/sync_lane_admin.py on the lane's machine). Admin -> Browser sources ->
-- <platform> -> Accounts reads it (GET /admin/lane/accounts), and a person's follow
-- or unfollow is a lane_decision of kind `account` (20261215T1600).
--
-- Until this runs, the sync's --write is refused by the CHECK for that one section
-- and the board keeps showing the Accounts tab as "not copied yet".
--
-- The constraint is the one Postgres named for the inline CHECK of 20261214T1800
-- (lane_admin_copy_section_check). Run twice, it drops and adds the same CHECK.
--
-- WHO RUNS THIS MIGRATION, AND WHEN: whoever merges the PR adding it, immediately
-- after the merge, announced the same day (CLAUDE.md, Conventions). No transaction
-- control here: the runner owns it.

ALTER TABLE lane_admin_copy DROP CONSTRAINT IF EXISTS lane_admin_copy_section_check;

ALTER TABLE lane_admin_copy ADD CONSTRAINT lane_admin_copy_section_check
    CHECK (section IN ('overview', 'videos', 'channels', 'trust_list', 'articles', 'browser',
                       'feeds', 'feed_posts', 'feed_accounts'));
