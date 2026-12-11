/**
 * ACCOUNT DISCOVERY words (PROPOSED, feat/iai-account-discovery, 2026-12-11), shared by
 * routes/DiscoveredAccounts.jsx and components/DiscoveredAccountsInfo.jsx.
 */

/** Labels a stored (qualified or queued) account can carry: information, never a drop. */
export const LABEL_WORDS = {
  one_product: 'one product', heavy_poster: 'posts a lot', emerging: 'new account',
  lookup_failed: 'lookup failed', brand_account: 'brand account',
  promo_post: 'a promotional post (too few read to set aside)',
  hiring_post: 'a hiring post (too few read to set aside)',
  weeks_unread: 'weeks not all read (cut off)', went_quiet: 'needs recheck',
  selling_bio: 'its bio sells', faceless: 'no bio, a numbered handle',
  follow_farm: 'follows many, followed by few', posts_flood: 'a posting flood over its life',
  judge_dip: 'rated under the bar at its last recheck', same_person: 'the same person as a kept account elsewhere',
}
/** The quality judge's categories (contract `judge.categories`). */
export const CATEGORY_WORDS = {
  practitioner_use_cases: 'practitioner use cases', tutorials: 'tutorials',
  discussion_analysis: 'discussion & analysis', research: 'research', builder: 'builder',
}
/** How an account qualified in an industry (contract `qualify`). */
export const ROUTE_WORDS = { real_work: 'by real work', discussion: 'by discussion', ai_posts: 'by its AI posts' }
/** Why an account was set aside as junk. */
export const ASIDE_WORDS = {
  selling: 'selling', hiring: 'hiring posts', bot_listed: 'on the bot list',
  non_english: 'not English', link_only: 'links only', filler: 'generated filler',
  copying: 'copies itself', automation: 'automation-like volume', news_account: 'mostly news',
  listicle: 'listicles and engagement bait', follow_farm: 'follow-farming', posts_flood: 'a posting flood',
  mostly_replies: 'mostly replies, too few posts of its own',
}
/** A set-aside reason in words, including the judge's `judge_rating:N`. */
export const asideWords = (reason) => {
  const m = /^judge_rating:(\d)$/.exec(reason || '')
  if (m) return `rated ${m[1]} of 5 by the quality judge`
  return ASIDE_WORDS[reason] || NOT_QUALIFIED_WORDS[reason] || (reason || '').replace(/_/g, ' ')
}
/** Why a looked-up account did not qualify (contract `qualify`). */
export const NOT_QUALIFIED_WORDS = {
  no_recent_posts: 'no recent posts of its own', too_few_on_topic: 'too few on-topic posts',
  too_few_weeks: 'on topic in too few weeks', too_few_weeks_read: 'too few weeks in the posts read (cut off)',
  low_share: 'mostly off-topic', no_real_work: 'no real work', one_product: 'one product, nothing first-hand',
  brand_account: 'a brand account, no post in a person’s voice',
  too_few_discussions: 'too few discussion posts', too_few_discussion_weeks: 'discussions in too few weeks',
  selling_post: 'a selling post (the discussion route needs none)',
  too_few_authors: 'on-topic posts from too few people (a community)',
  too_few_own_posts: 'too few posts of its own read',
  below_score_gate: 'under the trust-score gate', too_little_to_judge: 'too few of its posts for the judge',
  few_comments: 'its posts get few comments (a community)',
  one_poster_dominates: 'one person writes most of it (a community)',
  heavily_removed: 'moderators removed many posts (a community)',
}
