/**
 * WHERE A MODEL'S REPORTS LIVE SINCE /reviews WAS REMOVED (2026-12-01, anooj:
 * "remove the page model reviews entirely because we are addressing similar
 * data in many of other pages").
 *
 * A model's page is its /ai-models page when the catalogue lists it, its
 * /ai-assistants page when it is an assistant (Claude Code, Codex...), and
 * otherwise the picker on that model (`/best-ai-model?model=`), which lists
 * the jobs and capabilities it was reported on. Measured 2026-12-01 on
 * staging, of the 207 models /reports lists: 32 had no /ai-models page, 15 of
 * them assistants; the other 17 (at most 2 voices on any one job or
 * capability) were not in the evidence feed's list either, so the feed is no
 * fallback for them - "the model page" alone would have been a not-found page.
 *
 * Plain ESM, no JSX, so node can load it in a test.
 */
import { modelPagePath } from './format.js'

const enc = (id) => String(id).split('/').map(encodeURIComponent).join('/')

/** `(id) => address` from the catalogue and the assistants payloads (either may be null). */
export function modelHomeResolver(catalog, assistants) {
  const listed = new Set((catalog?.models || []).map((m) => m.id))
  const asst = new Set((assistants?.groups || [])
    .flatMap((g) => g.assistants || []).map((a) => a.canonical_id))
  return (id) => (listed.has(id) ? modelPagePath(id)
    : asst.has(id) ? `/ai-assistants/${enc(id)}`
    : `/best-ai-model?model=${encodeURIComponent(id)}`)
}

/**
 * Where an old /reviews address goes: `rest` is the path after `/reviews/`,
 * `search` its query, `home` the resolver above (only a model's page needs it).
 *
 *   /reviews, /reviews/models           the Models hub
 *   /reviews/models/<id>                that model's page (above)
 *   /reviews/jobs[/<slug>]              the picker [on that job]
 *   /reviews/capabilities[/<slug>]      the picker [its page for that capability,
 *                                       /best-ai-model/capability/<slug>]
 *   /reviews/metrics[/<slug>]           GONE (null): engineer-measured figures
 *                                       have no cross-model page now; each
 *                                       model's are on its own page. The server
 *                                       answers 410, so 251 addresses do not
 *                                       fold into one page as soft 404s
 *                                       (Parvathi's #702 review, anooj's call)
 *   ?tab=jobs (the first nav's links)   as /reviews/jobs
 */
export function reviewsTarget(rest, search, home) {
  const sp = new URLSearchParams(search || '')
  let [section, ...item] = (rest || '').split('/').filter(Boolean)
  if (!section && sp.get('tab')) {
    section = sp.get('tab')
    if (sp.get('item')) item = [sp.get('item')]
  }
  const slug = item.length ? decodeURIComponent(item.join('/')) : null
  if (section === 'models' && slug) return home(slug)
  if (section === 'jobs') return slug ? `/best-ai-model/${encodeURIComponent(slug)}` : '/best-ai-model'
  if (section === 'capabilities') return slug ? `/best-ai-model/capability/${encodeURIComponent(slug)}` : '/best-ai-model'
  if (section === 'metrics') return null
  return '/ai-models'
}
