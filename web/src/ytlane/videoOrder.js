/**
 * WHICH VIDEOS COME FIRST, ONE RULE FOR TWO PLACES (2026-12-23, anooj: the
 * Blogs -> Videos page is to match the home section). The home page's
 * "Watched and discussed" section (home/data.js, home/Rest.jsx) and the
 * Watched and discussed page (ytlane/VideosHub.jsx, /blogs/videos) both order
 * the board's approved video write-ups by `home_first`, the rule /video-articles
 * sends with the cards (contract/video_articles.yaml). Kept here once, so the
 * page and the section cannot drift apart.
 *
 * THREE GROUPS BY A STATED RULE, NO SCORE ON THE PAGE (rule 3): the formats the
 * contract names, uploaded within its window; then videos the lane scored
 * highly (`scored_high`, the board's yes/no answer, never the score) in the
 * same window; then the rest. Each newest first. A video with no format, or no
 * score (`scored_high` null), is never read as a podcast or as scored highly
 * (rule 6). Both places say the rule in words (`orderInWords`) and label the
 * cards it lifts (`lift`), so a reader can check the order.
 */

/** The rule as the board sent it, or an error: no rule is never "newest first" (rule 12). */
export function checkedRule(rule) {
  if (!rule || !Array.isArray(rule.formats) || !(rule.within_days > 0) || rule.scored_high !== true) {
    throw new Error('The board sent no rule for which videos come first.')
  }
  return rule
}

const newestVideo = (a, b) => String(b.video_published_at || '').localeCompare(String(a.video_published_at || ''))

/**
 * `{ ordered, lift }`: the cards in the rule's order, and `lift(a)`, the label
 * that put a card in the first or second group (its format, or "scored
 * highly"), null for the rest.
 */
export function inRuleOrder(articles, rule, now = Date.now()) {
  checkedRule(rule)
  const all = [...(articles || [])].sort((x, y) => newestVideo(x, y) || y.article_id - x.article_id)
  const since = now - rule.within_days * 86400000
  const recent = (a) => Date.parse(a.video_published_at || '') >= since
  const first = (a) => rule.formats.includes(a.video_format) && recent(a)
  const second = (a) => !first(a) && a.scored_high === true && recent(a)
  const lift = (a) => (first(a) ? a.video_format : second(a) ? 'scored highly' : null)
  return {
    ordered: [...all.filter(first), ...all.filter(second), ...all.filter((a) => !first(a) && !second(a))],
    lift,
  }
}

/** The rule in words, for the reader to check the order against the labels. */
export function orderInWords(rule) {
  const formats = rule.formats.map((f) => `${f}s`).join(' and ').replace(/^./, (c) => c.toUpperCase())
  return `${formats} uploaded in the last ${rule.within_days} days come first, then other videos from those days `
    + 'that our selection scored highly, mostly for how closely they are about AI and how many people are watching '
    + 'them, then the newest videos.'
}

/** "podcast" -> "Podcast", for a card's label. */
export const liftLabel = (lifted) => (lifted ? lifted[0].toUpperCase() + lifted.slice(1) : null)
