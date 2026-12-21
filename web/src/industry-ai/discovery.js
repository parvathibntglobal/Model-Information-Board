/**
 * ACCOUNT DISCOVERY words (PROPOSED, feat/iai-account-discovery; rebuilt 2026-12-16),
 * shared by routes/DiscoveredAccounts.jsx, components/DiscoveredAccountsInfo.jsx and
 * components/AccountDiscoveryPanel.jsx.
 */

export const PLATFORM_WORDS = { x: 'X', bluesky: 'Bluesky' }

/** Labels an account carries: information for the person, never a drop. */
export const LABEL_WORDS = {
  news_account: 'mostly news', follow_farm: 'follows many, followed by few',
  selling_bio: 'its bio sells', faceless: 'no bio, a numbered handle',
  emerging: 'new account', cut_off: 'not all its posts were read',
  mostly_replies: 'mostly replies, few posts of its own',
  same_pattern: 'many posts share one phrase',
  ai_business: 'mostly about AI stocks, chips or funding',
}
/** The account model's categories (contract `judge.categories`). */
export const CATEGORY_WORDS = {
  practitioner: 'practitioner', builder: 'builder', tutorials: 'tutorials',
  podcast_media: 'podcast & media', analysis: 'analysis', research: 'research',
  news_curation: 'news & curation', own_product: 'its own product', other: 'other',
  // disc-4/5 categories, on ratings made before disc-6.
  practitioner_use_cases: 'practitioner use cases', discussion_analysis: 'discussion & analysis',
  promotion: 'promotion',
}
/** The kinds of a substantive post (contract `judge.kinds`). */
export const KIND_WORDS = {
  own_use: 'own use', experiment: 'experiment', tutorial: 'tutorial', podcast: 'podcast',
  analysis: 'analysis', research: 'research',
}
/** Where the industry trace breaks: keyword -> code -> model. */
export const BREAK_WORDS = {
  keyword_vs_code: 'the keyword was about another industry than its posts',
  code_vs_model: 'the model files it under another industry than its posts name',
}
/** The step an account was set aside at. */
export const STEP_WORDS = {
  search: 'the search results', junk: 'junk in its own posts',
  lookup: 'its posts could not be read', enough: 'not enough to read', model: 'the account model',
}
/** Why an account was set aside. */
export const REASON_WORDS = {
  selling: 'selling', hiring: 'hiring posts', bot_listed: 'on the bot list',
  non_english: 'not English', link_only: 'links only', filler: 'generated filler',
  copying: 'copies itself', automation: 'automation-like volume in a day',
  listicle: 'lists and engagement bait', posts_flood: 'a posting flood',
  brand_account: 'a brand account',
  one_product: 'one product, nothing first-hand', lookup_failed: 'the lookup failed twice',
  too_few_own_posts: 'too few posts of its own', too_few_ai_posts: 'too few valid AI posts',
  few_industry_posts: 'too few posts in one industry',
  no_industry_post: 'no post or bio naming an industry',
  low_post_engagement: 'the posts found got too little engagement',
  few_followers: 'few followers', few_posts: 'few posts in all',
  low_engagement: 'its posts get little engagement',
  no_valid_answer: 'the model gave no valid answer',
}
/** A set-aside reason in words, including the model's `rated_N`. */
export const reasonWords = (reason) => {
  const m = /^rated_(\d)$/.exec(reason || '')
  if (m) return `rated ${m[1]} of 5`
  return REASON_WORDS[reason] || (reason || '').replace(/_/g, ' ')
}
export const words = (k) => (k || '').replace(/_/g, ' ')

/** REDDIT COMMUNITIES (comm-3, discovery only): why one is set aside, R2 on its own
 *  search fields or R4 on its newest posts. */
export const COMMUNITY_REASON_WORDS = {
  type_private: 'private', quarantined: 'quarantined', adult: 'adult (over 18)',
  not_english: 'not English', name_jobs: 'a jobs name', name_promo: 'a promotion name',
  name_showcase: 'a showcase name', name_adult: 'an adult name', name_against_ai: 'against AI (its name)',
  junk_share: 'too many junk posts', removed_share: 'too many removed posts',
  one_voice: 'mostly one voice', product_showcase: 'mostly product showcases',
  too_quiet: 'too few posts', inactive: 'too few posts a week',
  few_industry_posts: 'too few posts in one industry', few_industry_authors: 'too few authors in one industry',
  few_industry_days: 'industry posts on too few days', low_top_share: 'no one industry leads',
  low_fit_share: 'too few posts name the industry', no_ai_in_listing: 'no AI in its posts',
  not_readable: 'its posts could not be read',
}
/** A community's labels: for the reader, never a reason. */
export const COMMUNITY_LABEL_WORDS = {
  under_subscriber_floor: 'under 1,000 members', very_large: '1M+ members, read last',
  already_in_keyword_config: 'already in the keyword config', money_making: 'make money (its name)',
  tool_roundup: 'AI tool round-up (its name)', mostly_questions: 'mostly questions',
  industry_from_description: 'industry from its name and description',
  ai_in_description_only: 'AI in its description only',
}
/** The reading tiers (R3). */
export const TIER_WORDS = {
  1: 'AI + industry', 2: 'industry, no AI term', 3: 'AI, no industry', 4: 'neither',
}
