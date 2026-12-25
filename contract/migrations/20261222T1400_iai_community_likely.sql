-- REDDIT COMMUNITY DISCOVERY, comm-4 (Parvathi, 2026-12-22; for Anooj's review with the
-- account discovery PR): To review holds communities that discuss AI in one industry.
--
--   industry  grade A: its AI posts name the industry
--   likely    grade B: its name or description names AI and an industry and it posts
--             AI from many people, but too few posts name the industry; checked by hand
--
-- General AI communities are no longer a list: rows on it are set aside with the reason
-- `general_ai` (grade D) before the check. (An `industry_low` list was never allowed by
-- the constraint, so there is nothing of it to move; #854 review.)
UPDATE iai_community
   SET status = 'set_aside', on_list = NULL, industry = NULL, reasons = ARRAY['general_ai'],
       counts = counts || '{"refiled": "comm-4 general_ai list retired"}'
 WHERE on_list = 'general_ai' AND status = 'to_review';
ALTER TABLE iai_community DROP CONSTRAINT iai_community_list_ck;
ALTER TABLE iai_community ADD CONSTRAINT iai_community_list_ck
  CHECK (on_list IS NULL OR on_list IN ('industry', 'likely'));
