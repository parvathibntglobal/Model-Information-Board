/**
 * Shared by the "AI in industries" summary (routes/IndustryAI.jsx) and one
 * domain's page (routes/IndustryAIDomain.jsx): the labels and the bar list, so
 * the two pages can never name a type, platform or reason differently.
 */

export const TYPE_LABEL = {
  use_case: 'Use cases', how_to: 'How-to & tips', tool_or_product: 'Tools & products',
  research: 'Research', news: 'News', discussion: 'Discussion',
}
export const STAGE_LABEL = { deployed: 'deployed', pilot: 'pilot', first_hand: 'first-hand' }
export const PLATFORM_LABEL = {
  reddit: 'Reddit', x: 'X', github: 'GitHub', hackernews: 'Hacker News', devto: 'dev.to',
  bluesky: 'Bluesky', feeds: 'Blogs & feeds', instagram: 'Instagram',
}
// What a row IS, read from the platform's own id and link (judge/industry_ai/view.py
// `_KIND`). X and Bluesky replies are not told apart from posts: nothing stored says.
export const KIND_LABEL = {
  post: 'Post', comment: 'Comment', issue: 'GitHub issue', pull_request: 'Pull request',
  discussion: 'GitHub discussion', story: 'HN story', article: 'Article', unknown: 'Unknown',
}
export const REASON_LABEL = {
  no_ai_term: 'No AI term', no_domain_term: 'No industry term',
  // Two windows, named apart (#650 review). No day counts here: they live in
  // contract/industry_ai.yaml (run.window_days, watch.max_age_days), so a number
  // written in this file would go stale the day the contract changes (rule 11).
  outside_window: 'Older than the run window',
  outside_watch_window: 'Watched post older than the watch window',
  shared_link: 'Same article shared elsewhere',
  repeat_post: 'Same author, same post again', near_duplicate: 'Near-duplicate text',
  // iai-7 (2026-11-26): another account's identical text, and a cross-post by anyone.
  copied_post: 'Same text from another account', cross_post: 'Cross-posted on another platform',
  too_short: 'Too short', bot: 'Bot account', non_english: 'Not English', spam: 'Spam or scam',
  promo: 'Sponsored or affiliate', hiring: 'Hiring or job ad', signup_ad: 'Sign-up ad',
  removed_or_deleted: 'Removed or deleted on Reddit',
}

export const n = (v) => (v ?? 0).toLocaleString('en-GB')

/**
 * TAKE THE READER TO WHAT THEIR CLICK CHANGED (2026-11-25, Parvathi): a bar, a source,
 * a person or a page button changes a list further down (or opens another tab), and
 * a change out of sight reads as nothing happening. After the click re-renders, the
 * element with `id` is scrolled to the top, below the sticky nav (`.iai-anchor`).
 */
export function jumpTo(id) {
  // A click that also switches the tab or view mounts the target a moment later (the
  // address change re-renders first), and a list still loading leaves the page too
  // short to scroll to it. So it keeps looking, and re-aligns as the page grows, until
  // the target sits where `.iai-anchor` puts it - for at most three seconds.
  let tries = 0
  let moved = false
  const go = () => {
    const el = document.getElementById(id)
    if (el) {
      const margin = parseFloat(getComputedStyle(el).scrollMarginTop) || 0
      if (Math.abs(el.getBoundingClientRect().top - margin) <= 4) return
      el.scrollIntoView({ behavior: moved ? 'auto' : 'smooth', block: 'start' })
      moved = true
    }
    if (tries++ < 30) setTimeout(go, 100)
  }
  setTimeout(go, 60)
}

/** When the API counted this answer (judge/industry_ai/cache.py: recounted on a visit after 10 minutes; recounted while the visitor waits when over an hour old). */
export function countedAt(iso) {
  if (!iso) return null
  const t = new Date(iso)
  return Number.isNaN(t.getTime()) ? null : `${t.toISOString().slice(11, 16)} UTC`
}

export function Bars({ counts, labels, order, onPick, picked }) {
  const keys = (order || Object.keys(counts)).filter((k) => counts[k])
  if (!keys.length) return <p className="dim iai-none">None yet.</p>
  const max = Math.max(...keys.map((k) => counts[k]))
  return (
    <ul className="iai-bars">
      {keys.map((k) => (
        <li key={k} className={picked === k ? 'iai-picked' : undefined}>
          {onPick
            ? <button type="button" className="iai-bar-label iai-pick" onClick={() => onPick(k)}>{labels?.[k] || k}</button>
            : <span className="iai-bar-label">{labels?.[k] || k}</span>}
          <span className="iai-bar-track"><span className="iai-bar" style={{ width: `${(100 * counts[k]) / max}%` }} /></span>
          <span className="iai-bar-n tnum">{n(counts[k])}</span>
        </li>
      ))}
    </ul>
  )
}
