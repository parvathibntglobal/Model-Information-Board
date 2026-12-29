/**
 * The real backend. One module, one place to look.
 *
 * Base is `/api`, proxied to the FastAPI app in dev (see vite.config.js) and
 * set with VITE_API_URL in a deployed build.
 *
 * Endpoints, as they actually exist in judge/app.py:
 *
 *   GET  /health                     no database needed
 *   GET  /models/{id}                needs the database
 *   GET  /coverage  /changelog       need the database
 *
 * (`/capabilities`, `/capabilities/{key}` and `/filtered` were removed
 * 2026-10-08: no page called them.)
 *
 * The database-backed reads answer 503 when DATABASE_URL is unset, and the
 * backend is explicit that this is not the same as a board with nothing on it.
 * `BoardUnreadable` keeps that distinction all the way to the screen.
 */

import { sessionToken } from '../auth'
import { bust, cached } from './cache'
import { markSharedNames } from '../compare/path'

const BASE = import.meta.env.VITE_API_URL || '/api'

/**
 * Sent as `Authorization: Bearer` when the API has a token configured.
 *
 * THIS IS NOT A SECRET THE BROWSER CAN KEEP. It ships in the bundle, exactly
 * like the demo hash in auth.js, so it authenticates the DEPLOYMENT and not the
 * person - it stops the internet at large reading the board, and stops nothing
 * that a viewer of this page could not already do. Per-user identity needs a
 * session the server issues; see the note at the top of src/auth.js.
 *
 * Left unset for local work, where the API is open in development anyway.
 */
const TOKEN = import.meta.env.VITE_API_TOKEN || ''

/**
 * The signed token from signing in, read fresh on every request.
 *
 * Read at CALL TIME rather than captured at module load: the user is signed
 * out when this module first evaluates, so a captured value would be '' for
 * the life of the tab and every request after sign-in would go unauthenticated.
 */
const bearer = () => sessionToken() || TOKEN

// ADMIN'S REFRESH (2026-11-25, judge/admin_cache.py): for a few seconds after
// `recountNext()`, every read asks the backend to work its answer out afresh
// (`X-Recount: 1`) instead of sending the copy it kept. A few seconds, not one
// request, because a section mounts and asks for several things at once.
const RECOUNT_WINDOW_MS = 4000
let recountUntil = 0
export function recountNext() {
  recountUntil = Date.now() + RECOUNT_WINDOW_MS
  bust()
}

export class ApiError extends Error {
  constructor(message, status, body) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

/** 503 from a read surface: the board cannot be read, which is not emptiness. */
export class BoardUnreadable extends ApiError {
  constructor(message, body) {
    super(message, 503, body)
    this.name = 'BoardUnreadable'
  }
}

async function request(path, { method = 'GET', body, signal } = {}) {
  let res
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      signal,
      headers: {
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(bearer() ? { Authorization: `Bearer ${bearer()}` } : {}),
        ...(method === 'GET' && Date.now() < recountUntil ? { 'X-Recount': '1' } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw new ApiError('Cannot reach the API. Is the backend running on port 8000?', 0, null)
  }

  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }

  if (!res.ok) {
    // FastAPI puts the message in `detail`; the backend writes real sentences there
    const detail = (data && (data.detail || data.message)) || `Request failed (${res.status})`
    if (res.status === 503) throw new BoardUnreadable(detail, data)
    throw new ApiError(detail, res.status, data)
  }
  return data
}

/* ------------------------------------------------------------------ reads */

export const health = () => request('/health')

// ⚠ NOTHING HERE READS THE CLOSED CAPABILITY VOCABULARY ANY MORE, ruled
//   2026-09-24. `listCapabilities`, `capabilityPage` and `capLabel` are gone:
//   they served `cell.capability_key`, the ratified twelve from the first
//   plan, and measured that day 0 of 196 models on the roster carried a
//   non-empty list — every cell is `insufficient` and e5.5 writes none.
//
//   The board's own open sections (`board_entry.slug`) are what this UI
//   reads. `/capabilities` still answers; no page asks it.

// ── Tracked registry (UI-only narrowing) ─────────────────────────────────────
// The board is tracking exactly two models for now, and shows no evidence until
// engineer reports land for them. The shared database still holds the full
// 342-model registry and every evidence cell — this narrows only what the UI
// reads, and writes nothing. Delete this block (and the three overrides below)
// to restore the live registry straight from the API.
//
// IT NOW NARROWS THE LIVE ROSTER INSTEAD OF REPLACING IT, AND THAT WAS A REAL
// DEFECT RATHER THAN A STYLE CHOICE. `listModels` used to resolve a hardcoded
// two-element array, so the page read "2 models in the registry, 0 with any
// evidence" off two literals and NOTHING WRITTEN TO THE DATABASE COULD EVER
// CHANGE IT. A fetch that harvested, extracted and stored 13 board entries for
// minimax/minimax-m3 left the page identical - and the page was not wrong
// about what it had been handed; it had been handed a constant.
//
// The literals also had to state each model's price, context and evidence
// count - figures with no source, which go stale the moment anything is
// fetched (rule 3: a displayed number is counted or measured). Filtering the
// live roster keeps the narrowing and removes the invention.
// The tracked set moved to `contract/tracked_models.yaml`.
//
// It was a Set here, matched against both `model_version_id` and `canonical_id`
// - correct, and the right size for four models. Thirty needs three things a
// Set cannot hold: a model the registry does not carry at all, WHY its rate is
// absent, and the order the page shows them in. All three now come from the
// contract, and the backend joins them to the registry row.
//
// The dual-id matching it did is not lost: the backend indexes by both fields
// for exactly the reason recorded here - a polled model carries an `mv_` id and
// its canonical id separately, and matching one field would drop the other kind.

/**
 * Model ids can contain a slash — `google/gemini-2.5-flash`. The handoff is
 * explicit that the slash must NOT be percent-encoded, so each segment is
 * encoded and the separators are kept.
 *
 * The backend route is `{model_version_id:path}` as of ae280be, so a
 * vendor-prefixed id resolves. Every id the registry actually holds today is
 * an `mv_…` hash with no slash in it, but the helper handles both.
 */
export const modelPath = (id) => String(id).split('/').map(encodeURIComponent).join('/')
/**
 * THE MODEL'S READABLE URL (SEO item 2, 2026-10-08): `/models/<canonical id>`,
 * e.g. `/models/anthropic/claude-opus-4.6` - the registry's own id, unique
 * across all 247 models and URL-safe, rather than a second slug that could
 * drift from it (rule 10). The internal `mv_…` id is used only where a row
 * carries no canonical id, and ModelDetail redirects those to the readable form.
 */
export const modelUrl = (m) => `/models/${modelPath(
  typeof m === 'string' ? m : (m.canonical_id || m.model_version_id))}`
export const modelPage = (id) => request(`/models/${modelPath(id)}`)

/**
 * The registry with what each provider advertises — price, context window,
 * feature flags. One call; the roster used to be reconstructed from twelve
 * capability pages.
 *
 * None of this is evidence. It is what a vendor says about itself, and the UI
 * has to keep saying so: no amount of cheapness makes a model recommendable
 * here, and a page that puts price beside consensus without marking the
 * difference is the one mistake this board exists to avoid.
 */
/**
 * The tracked set, chosen by `contract/tracked_models.yaml` and joined to the
 * registry by the backend.
 *
 * WHAT CHANGED AND WHY, because #292 had just replaced a hardcoded array with
 * this client-side filter and the filter was the right shape for four models.
 * It does not carry thirty. Three things the set could not express:
 *
 *   - A MODEL THE REGISTRY DOES NOT HOLD. 17 of the 30 are image, video and
 *     speech models; the OpenRouter poll carries none of them, so a filter over
 *     `/models` drops them silently and the page is shorter than the list it is
 *     built from. A missing row reads as "not tracked" rather than "no rate is
 *     published for this kind", and those are opposite claims (rule 6).
 *   - WHY a rate is absent. `no rate` on a text model means the provider has not
 *     published one; on an image model it means the column is in the wrong unit.
 *     `tracked_kind` carries that distinction.
 *   - The ORDER. The four the board holds evidence for lead the page, and that
 *     is editorial.
 *
 * And the set lived in the frontend, which is where rule 5 says configuration
 * does not go: `contract/` is versioned and reviewable, a constant in a bundle
 * is neither - which is exactly how the hosted build and the local one came to
 * disagree about how many models existed.
 *
 * `?tracked=1` is ADDITIVE on the backend. Plain `/models` still returns all
 * 344, so nothing that wanted the catalogue lost it.
 */
export const listModels = async (limit = 100, offset = 0) => {
  const data = await request(`/models?tracked=1&limit=${limit}&offset=${offset}`)
  // ⚠ A BACKEND THAT IGNORES `tracked` MUST NOT LOOK LIKE ONE THAT HONOURED IT.
  //
  // FastAPI drops unknown query parameters silently, so a server older than the
  // parameter answers `?tracked=1` with the WHOLE REGISTRY and a 200. That
  // happened: the page rendered 344 rows and nothing anywhere said the filter
  // had not been applied - it simply looked like the tracked set had grown by
  // 314. The previous version filtered client-side and so could not fail this
  // way; moving the filter to the server removed a check nobody had noticed was
  // one.
  //
  // `tracked_kind` is the tell. The tracked endpoint puts it on every row and
  // the plain roster puts it on none, so its absence across the whole page
  // means the flag did not land. Refusing is rule 4: a filter that silently did
  // not happen is worse than a page that says it could not.
  const models = data.models || []
  const honoured = models.length === 0 || models.some((m) => m.tracked_kind)
  if (!honoured) {
    throw new Error(
      `The registry page asked for the tracked models and the server returned ` +
      `all ${data.count} instead, which means it does not know the \`tracked\` ` +
      `parameter yet. Showing the whole registry here would misread as the ` +
      `tracked set having grown. Restart the backend so it picks up the change.`
    )
  }
  return data
}

/**
 * THE WHOLE REGISTRY, not the tracked set: the token counter and the spec
 * finder read every model. Plain `/models` (no `tracked`), paged like any list;
 * `priced_at` is the newest price CHANGE recorded (pricing_history is written
 * on change only), not the last poll.
 */
export const listRegistry = (limit = 100, offset = 0) =>
  request(`/models?limit=${limit}&offset=${offset}`)

/**
 * Every page of a list endpoint, followed to the end.
 *
 * `/models` and `/capabilities/{key}` now page at 100 by default. A client that
 * takes the first page and renders it is the worst outcome available here: the
 * roster would silently become "the first 100 of 342" with nothing on screen
 * saying so, and "no model matches" would start meaning "not in the first
 * hundred". Pagination that a caller ignores is worse than none.
 *
 * `has_more` is read from the response rather than inferred from
 * `returned === limit`, which is wrong on a last page that happens to be full.
 * The loop is bounded because a server that always says `has_more` should stop
 * a UI, not hang it.
 */
export const fetchAll = async (fetchPage, key = 'models') => {
  const first = await fetchPage(500, 0)
  const rows = [...(first[key] || [])]
  let meta = first.page
  let guard = 0

  while (meta?.has_more && guard++ < 40) {
    const next = await fetchPage(500, rows.length)
    rows.push(...(next[key] || []))
    meta = next.page
    if (!next[key]?.length) break     // no progress: stop rather than spin
  }

  return { ...first, [key]: rows, page: meta, truncated: Boolean(meta?.has_more) }
}
/**
 * Per-model fetch. Kicks off this model's evidence pipeline (harvest → …) in a
 * subprocess and returns a run id; poll fetchLog(runId) for live per-stage
 * progress. Append-only — it adds this model's rows, never edits existing ones.
 */
export const startFetch = (modelVersionId) =>
  request('/fetch/start', { method: 'POST', body: { model_version_id: modelVersionId } })
/**
 * Ask a running fetch to stop at its next stage boundary.
 *
 * COOPERATIVE, NOT A KILL. The backend writes a stop-request file the
 * subprocess notices in `Progress.stage()`, so the run ends between things it
 * was going to report and writes its own `stopped` end record rather than
 * vanishing. Nothing is undone: every write in the pipeline is an append, so a
 * stopped run holds LESS evidence, never wrong evidence.
 *
 * `was_running` comes back false when the run had already finished, so the UI
 * can stop saying "stopping…" over a run that ended a minute ago.
 */
export const stopFetch = (runId) =>
  request('/fetch/stop', { method: 'POST', body: { run_id: runId } })
export const fetchLog = (runId) =>
  request(`/fetch/log?run_id=${encodeURIComponent(runId)}`)
export const fetchRuns = (modelVersionId) =>
  request(`/fetch/runs?model_version_id=${encodeURIComponent(modelVersionId)}`)

/**
 * The board's three sections, DISCOVERED by the classifier rather than chosen
 * from a list. Returns { jobs, caps, mets, counts, report_counts_are_a_floor,
 * grouped, parent_coverage }.
 *
 * `grouped` is the SAME leaves under their parent headings - `{jobs, caps,
 * mets}`, each a list of `{kind:'parent', name, leaves, children}` or
 * `{kind:'leaf', …}`. It is additive: `caps`/`mets`/`jobs` are unchanged and
 * still authoritative for anything that looks a leaf up by slug.
 *
 * `best_for` is DELIBERATELY UNGROUPED (#412), so `grouped.jobs` comes back as
 * flat leaves with `parent: null` - confirmed against staging rather than
 * assumed, 74 rows, 0 parents.
 *
 * `parent_coverage` is computed per request and MUST NOT be copied into the
 * UI as a literal: the ungrouped count read 19, 20 and 21 within one day.
 *
 * `reports` on each section IS A FLOOR and the UI must say so: the vocabulary
 * is open, so one section can arrive under two names until the duplicates are
 * merged. Rendering it as an exact total would overstate what was counted.
 */
// CACHED FOR TWO MINUTES. Building the board is the slowest read the site makes
// (about 1.6s on the shared database, measured 2026-10-01), and the landing,
// the board and its section pages all ask for it - every page view used to pay
// it again. A ruling clears the copy (below), so a decision still shows at once.
const BOARD_TTL_MS = 2 * 60 * 1000
export const boardPage = () => cached('board', () => request('/board'), { ttl: BOARD_TTL_MS })
// When the board last changed and how new its evidence is (components/Freshness.jsx).
export const freshness = () => cached('freshness', () => request('/freshness'), { ttl: BOARD_TTL_MS })
// THE REPORTS PAGE: the board's counts over the PUBLIC view, never a quote
// (judge/reports.py). Cached like the board, which it is read from.
export const reportsPage = () => cached('reports', () => request('/reports'), { ttl: BOARD_TTL_MS })
// THE AI ASSISTANTS PAGE (judge/assistants.py, 2026-11-12, PROPOSED): the grouping
// in contract/assistant_groups.yaml with each assistant's COUNTS, public, never a
// quote. The detail is keyed by canonical id (it contains a slash).
export const assistantsPage = () => cached('assistants', () => request('/assistants'), { ttl: BOARD_TTL_MS })
export const assistantDetail = (id) => request(`/assistants/${String(id).split('/').map(encodeURIComponent).join('/')}`)
// The Models pages: OpenRouter's whole list by provider and type (judge/catalog.py).
// Reading the catalogue also tells comparison addresses which model names two
// providers share (compare/path.js `markSharedNames`).
export const modelCatalog = () => cached('catalog', () => request('/model-catalog').then((v) => {
  markSharedNames(v?.models)
  return v
}), { ttl: BOARD_TTL_MS })
// One model's page: price, specs, registry facts and engineer voices.
export const modelCatalogEntry = (id) => request(`/model-catalog/${modelPath(id)}`)
// The local VRAM tool (judge/local_models.py): measured GGUF sizes, cache shapes,
// hardware and constants. Re-measured weekly, so the default cache is plenty.
export const localModels = () => cached('local-models', () => request('/local-models'))

export const coveragePage = () => request('/coverage')

/**
 * Blog posts, from the shared `blog_post` table — `{posts, skipped, reason}`.
 *
 * Public (the Blogs page): APPROVED posts only, filtered on the server.
 * `blogPosts('all')` (Admin → Blogs and its preview): every stored post —
 * pending, approved and rejected — with its `review` state, plus `unstored`
 * (draft files on that backend's machine not yet stored) and `files_reason`.
 *
 * `reason` is set when the store could not be read, and then `posts` is empty:
 * the page shows nothing rather than everything. An empty list with no reason
 * means nothing is approved yet — the page must show those differently.
 */
// `include='all'` is Admin -> Blogs: every draft with its review state. The
// default is what a reader may see, filtered by the server (fails closed).
// THE BLOG'S LIVE PAGES (2026-10-15): code over the board, public sources
// only (judge/blog_live.py). Previews are cached: a hover asks for the same
// card many times.
export const liveDisagree = () => cached('live-disagree', () => request('/blog-live/disagree'), { ttl: BOARD_TTL_MS })
export const liveWall = (section, slug, modelId) =>
  request(`/blog-live/wall/${encodeURIComponent(section)}/${encodeURIComponent(slug)}/${modelPath(modelId)}`)
export const liveWeek = (start) => request(`/blog-live/week${start ? `?start=${encodeURIComponent(start)}` : ''}`)
export const liveQuiz = (day) => request(`/blog-live/quiz${day ? `?day=${encodeURIComponent(day)}` : ''}`)
export const livePreview = (kind, id) =>
  cached(`preview:${kind}:${id}`, () => request(`/blog-live/preview/${kind}/${modelPath(id)}`), { ttl: BOARD_TTL_MS })

export const blogPosts = (include) => request(`/blog-posts${include ? `?include=${include}` : ''}`)

/** Store this machine's draft files the database does not have yet, as pending. */
export const storeBlogDrafts = () => request('/blog-posts/store', { method: 'POST' })

/** Start a background run that plans and writes `count` new drafts (local only). */
export const startBlogGeneration = (count = 3) =>
  request('/blog-posts/generate', { method: 'POST', body: { count } })

/** `{state, items:[{key, format, subject, state, attempt}], message, cost_usd, alive}` */
export const blogGenerationStatus = () => request('/blog-posts/generate')

// The latest generation run's console log (Admin → Blogs). Read-only; keys masked.
export const blogGenerationLog = (lines = 400) => request(`/blog-posts/generate/log?lines=${lines}`)

// Recorded generation runs, newest first (each post's review state travels with the post).
export const blogRuns = (limit = 20) => request(`/blog-posts/runs?limit=${limit}`)

// Approve, reject or move back a stored post. A rejected post is kept, never shown.
// THE BLOG'S REFERENCE FORMATS (judge/blog_reference.py): glossary, known
// issues, answers. Code over the board and the catalogue, public sources only.
// THE AI GLOSSARY (2026-10-20): reviewed copy from glossary.yaml, public.
export const glossaryTerms = () => cached('glossary-terms', () => request('/glossary-terms'), { ttl: BOARD_TTL_MS })
export const glossaryTerm = (slug) =>
  cached(`glossary-term:${slug}`, () => request(`/glossary-terms/${encodeURIComponent(slug)}`), { ttl: BOARD_TTL_MS })
export const refGlossary = () => cached('ref-glossary', () => request('/blog-ref/glossary'), { ttl: BOARD_TTL_MS })
export const refGlossaryEntry = (section, slug) =>
  request(`/blog-ref/glossary/${encodeURIComponent(section)}/${encodeURIComponent(slug)}`)
export const refIssues = () => cached('ref-issues', () => request('/blog-ref/issues'), { ttl: BOARD_TTL_MS })
export const refIssuesFor = (id) => request(`/blog-ref/issues/${modelPath(id)}`)
export const refAnswers = () => cached('ref-answers', () => request('/blog-ref/answers'), { ttl: BOARD_TTL_MS })
export const refAnswersFor = (id) => request(`/blog-ref/answers/${modelPath(id)}`)

// THE QUIZ QUESTION BANK (judge/quiz_bank.py): drafted by a model, approved here.
export const quizBank = (state = 'pending') => request(`/quiz-bank?state=${encodeURIComponent(state)}`)
export const draftQuizQuestions = (topic) => request('/quiz-bank/draft', { method: 'POST', body: { topic } })
export const reviewQuizQuestion = (id, decision, note) =>
  request('/quiz-bank/review', { method: 'POST', body: { id, decision, note: note || null } })

// THE EVIDENCE FEED (judge/feed/, 2026-10-21, PROPOSED): the reports behind a
// count, each in our own words with its source, and a person-approved summary.
// The two reads are public; the drafts and their review need a token.
// NOT CACHED: this is the page that says "live", and a refetch on focus that
// came back from a cache would say it falsely.
export const evidenceFeed = (model, { section, slug, category, polarity, written, page } = {}) => {
  const q = new URLSearchParams({ model })
  if (category) q.set('category', category)
  if (section) q.set('section', section)
  if (slug) q.set('slug', slug)
  if (polarity) q.set('polarity', polarity)
  if (written) q.set('written', written)
  if (page && page > 1) q.set('page', String(page))
  return request(`/feed?${q}`)
}
// ONE MODEL'S FEED AT A GLANCE (2026-12-01): counts by category, topic, platform
// and week. Cached briefly: it is the frame around the live list, not the list.
export const evidenceOverview = (model, { weeks, topics }) => cached(`feed-overview:${model}:${weeks}:${topics}`,
  () => request(`/feed/overview?${new URLSearchParams({ model, weeks: String(weeks), topics: String(topics) })}`), { ttl: BOARD_TTL_MS })
export const evidenceSummary = (model) => request(`/feed/summary?${new URLSearchParams({ model })}`)
// THE NEWEST REPORTS ACROSS EVERY SEATED MODEL (2026-11-30): /evidence's stream.
export const evidenceRecent = (page = 1, { written, polarity } = {}) => {
  const q = new URLSearchParams()
  if (page > 1) q.set('page', page)
  if (written) q.set('written', written)
  if (polarity) q.set('polarity', polarity)
  const s = q.toString()
  return request(`/feed/recent${s ? `?${s}` : ''}`)
}
// The models whose feed is shown (the models page's seated list), in both id
// shapes. Cached like the board: it changes when a model is seated, not per view.
export const feedModels = () => cached('feed-models', () => request('/feed/models'), { ttl: BOARD_TTL_MS })
export const feedSummaries = (state = 'pending') => request(`/feed/summaries?state=${encodeURIComponent(state)}`)
export const draftFeedSummary = (model) => request('/feed/summaries/draft', { method: 'POST', body: { model } })
export const reviewFeedSummary = (id, decision, note) =>
  request('/feed/summaries/review', { method: 'POST', body: { id, decision, note: note || null } })

// THE DISCUSSIONS PAGE (judge/discussions.py, 2026-10-20). The page reads the
// topics and APPROVED posts and posts without a token (the one public write);
// what a reader posts is stored pending until Admin -> Discussions approves it.
export const discussionsPage = () => request('/discussions')
export const postDiscussion = (post) => request('/discussions/posts', { method: 'POST', body: post })
export const discussionsReview = (state = 'pending') =>
  request(`/discussions/review?state=${encodeURIComponent(state)}`)
export const reviewDiscussion = (id, decision, note) =>
  request('/discussions/review', { method: 'POST', body: { id, decision, note: note || null } })
export const deleteDiscussion = (id) => request('/discussions/delete', { method: 'POST', body: { id } })

// KITE PULSE OUTREACH REVIEW (web/src/kitepulse/outreach/kp_review.py,
// 2026-11-09). Threads the outreach Finders saved, in outreach's own database.
// Skip, or answer by hand and record the reply's URL. Nothing here posts.
export const outreachThreads = ({ tab = 'found', source = '', problem = '', view = '' } = {}) => {
  const q = new URLSearchParams({ tab })
  if (source) q.set('source', source)
  if (problem) q.set('problem', problem)
  if (view) q.set('view', view)
  return request(`/admin/outreach/threads?${q}`)
}
export const outreachSkip = (id, reason, note) =>
  request(`/admin/outreach/threads/${id}/skip`, { method: 'POST', body: { reason, note: note || null } })
export const outreachPosted = (id, url, account) =>
  request(`/admin/outreach/threads/${id}/posted`, { method: 'POST', body: { url, account } })
export const outreachReopen = (id) =>
  request(`/admin/outreach/threads/${id}/reopen`, { method: 'POST' })
// The REPLY CHECK (outreach/reply_check.py) on a reply about to be posted.
// Advisory in phase 1; writes nothing.
export const outreachCheck = (id, text) =>
  request(`/admin/outreach/threads/${id}/check`, { method: 'POST', body: { text } })

// KITE PULSE THREAD RADAR (web/src/kitepulse/thread_radar/, 2026-12-09).
// Read-only: the latest Reddit and X threads (run.py's review.json) and the
// latest Hacker News stories (try_hn.py's result.json). Older runs not shown.
export const threadRadarLatest = () => request('/admin/thread-radar/latest')


// THE CONTENT WORKSPACE (judge/content_workspace/, 2026-11-17). Per-platform
// notes people edit, coded topic suggestions read from the board, drafts and
// the platform fit check. Its own database; nothing here posts anywhere.
export const contentPlatforms = () => request('/admin/content/platforms')
export const contentPlatform = (key, archived = false) =>
  request(`/admin/content/platforms/${encodeURIComponent(key)}${archived ? '?archived=true' : ''}`)
export const contentSuggestions = (key) =>
  request(`/admin/content/platforms/${encodeURIComponent(key)}/suggestions`)
export const contentNoteCreate = (note) =>
  request('/admin/content/notes', { method: 'POST', body: note })
export const contentNoteUpdate = (id, changes) =>
  request(`/admin/content/notes/${id}`, { method: 'POST', body: changes })
export const contentNoteHistory = (id) => request(`/admin/content/notes/${id}/history`)
export const contentDraftCreate = (draft) =>
  request('/admin/content/drafts', { method: 'POST', body: draft })
export const contentDraftUpdate = (id, changes) =>
  request(`/admin/content/drafts/${id}`, { method: 'POST', body: changes })
// The platform fit check on a saved draft. Advisory: it blocks nothing.
export const contentDraftCheck = (id) =>
  request(`/admin/content/drafts/${id}/check`, { method: 'POST' })
// A model week by week, with paraphrased proof, as a suggestion to draft from.
export const contentModels = (q) => request(`/admin/content/models?q=${encodeURIComponent(q)}`)
export const contentTrajectory = (model, { start = '', weeks = '' } = {}) => {
  const q = new URLSearchParams({ model })
  if (start) q.set('start', start)
  if (weeks) q.set('weeks', String(weeks))
  return request(`/admin/content/trajectory?${q}`)
}
// The same model's reports by capability and job over a span of days (topic selection A).
export const contentCapabilitySplit = (model, { start = '', days = '' } = {}) => {
  const q = new URLSearchParams({ model })
  if (start) q.set('start', start)
  if (days) q.set('days', String(days))
  return request(`/admin/content/capability-split?${q}`)
}
// Phase 2: the AI writer (X and LinkedIn). It proposes; a person uses and edits.
export const contentWriterStatus = () => request('/admin/content/writer')
export const contentProposals = (draftId) => request(`/admin/content/drafts/${draftId}/proposals`)
export const contentPropose = (draftId, instructions) =>
  request(`/admin/content/drafts/${draftId}/propose`, { method: 'POST', body: { instructions: instructions || null } })
export const contentUseProposal = (runId) =>
  request(`/admin/content/proposals/${runId}/use`, { method: 'POST' })
// Phase 3: a coded starting template, the tracked link and the results log.
export const contentTemplate = (draftId) => request(`/admin/content/drafts/${draftId}/template`)
export const contentResults = (draftId) => request(`/admin/content/drafts/${draftId}/results`)
export const contentAddResult = (draftId, reading) =>
  request(`/admin/content/drafts/${draftId}/results`, { method: 'POST', body: reading })
// Saved ticks for rules checked by hand; the results overview per platform;
// a draft's media files (made in Claude Code, stored in the workspace).
export const contentTick = (draftId, noteId, ticked) =>
  request(`/admin/content/drafts/${draftId}/ticks`, { method: 'POST', body: { note_id: noteId, ticked } })
export const contentPlatformResults = (key) =>
  request(`/admin/content/platforms/${encodeURIComponent(key)}/results`)
export const contentMedia = (draftId) => request(`/admin/content/drafts/${draftId}/media`)
// A media file's bytes, with the sign-in token (an <img src> cannot carry it:
// the workspace stays behind the login, so its files do too).
export const contentMediaBlob = async (mediaId) => {
  const res = await fetch(`${BASE}/admin/content/media/${mediaId}`, {
    headers: bearer() ? { Authorization: `Bearer ${bearer()}` } : {},
  })
  if (!res.ok) throw new ApiError(`media ${mediaId}: HTTP ${res.status}`, res.status, null)
  return res.blob()
}

// THE BENCHMARKS PAGE (judge/benchmarks.py, 2026-10-22). Signed in: every call
// carries the token. Values are the sources' own; the page formats, never computes.
export const benchmarksTable = () => request('/benchmarks/table')
// THE PUBLIC AI BENCHMARKS PAGE (/ai-benchmarks, 2026-10-30): built from the same table. Kept two
// minutes per model like the board's reads, so going back to a model, or
// reopening the page, is instant; a run's new values show within that window.
export const aiBenchmarks = (model) =>
  cached(`ai-benchmarks:${model || ''}`,
    () => request(`/ai-benchmarks${model ? `?model=${encodeURIComponent(model)}` : ''}`),
    { ttl: BOARD_TTL_MS })
export const benchmarksChanges = (runId, kind, beforeRun) => {
  const q = new URLSearchParams()
  if (runId) q.set('run_id', runId)
  if (kind && kind !== 'all') q.set('kind', kind)
  if (beforeRun) q.set('before_run', beforeRun)
  return request(`/benchmarks/changes${q.toString() ? `?${q}` : ''}`)
}
export const benchmarksRuns = (before) => request(`/benchmarks/runs${before ? `?before=${encodeURIComponent(before)}` : ''}`)
export const benchmarksRunLog = ({ runId, requestId }) =>
  request(`/benchmarks/run-log?${runId ? `run_id=${encodeURIComponent(runId)}` : `request_id=${encodeURIComponent(requestId)}`}`)
export const benchmarksUnmatched = () => request('/benchmarks/unmatched')
export const decideBenchmarkName = ({ key, name, action, target }) =>
  request('/benchmarks/names/decide', { method: 'POST', body: { key, name, action, target: target || null } })
export const undoBenchmarkName = (key) => request('/benchmarks/names/undo', { method: 'POST', body: { key } })
export const benchmarksReview = () => request('/benchmarks/review')
export const startBenchmarksRun = ({ dryRun = false, useSnapshot = false } = {}) =>
  request('/benchmarks/run', { method: 'POST', body: { dry_run: dryRun, use_snapshot: useSnapshot } })

// HOW A POST IS MADE, AND THE WRITING PACKS (judge/blog_method.py, 2026-10-16).
export const blogMethod = () => request('/blog-posts/method')
export const blogPacks = () => request('/blog-posts/packs')
export const startBlogPacks = (count = 3) => request('/blog-posts/packs', { method: 'POST', body: { count } })

// THE BLOG'S TOPIC HARVEST (judge/topics.py, 2026-10-16): no model call.
export const blogTopics = () => request('/blog-topics')
export const startTopicHarvest = () => request('/blog-topics/harvest', { method: 'POST' })

export const reviewBlogPost = (slug, decision, reason) =>
  request('/blog-posts/review', { method: 'POST', body: { slug, decision, reason: reason || null } })

/**
 * The landing page's FAQ, from `contract/faq.yaml`.
 *
 * NEEDS NO DATABASE, which is why the FAQ renders even when the board cannot
 * be read — half of what it explains is why an empty board is a real state.
 *
 * Each question carries `established`. Three of the eleven ask something about
 * MODELS rather than about how the board works, and the landing demo answered
 * those from demo data ("$0.14 in and $0.28 out"). Those arrive
 * `established: false` with an answer that says what the board cannot yet
 * support, and the page must render that answer rather than the demo's.
 */
// Cached: the landing's FAQ and the footer both read it on every visit.
export const faqPage = () => cached('faq', () => request('/faq'))
/** Paths worth indexing, by contract/indexing.yaml (SEO item 5). Read by seo/indexable.js. */
export const seoIndexable = () => cached('seo-indexable', () => request('/seo/indexable'))

/**
 * Two or three models side by side. `ids` is an array of model_version_ids.
 *
 * The response splits `advertised` from `reported` and never merges them: a
 * price is the vendor's claim about itself, a report count is what somebody
 * found. It also returns `unsourced` — the rows the landing demo showed that
 * this board has no source for (licence, benchmark standing, the hand-written
 * blurb) — so the page can say what is missing instead of quietly showing a
 * shorter table.
 */
/* --------------------------------------------------------------- guides */

// THE VERIFIED-FACTS BOX inside a migration guide (2026-10-30,
// judge/migrations.py `guide`): the registry's published facts for the guide's
// two models and a checklist worded by contract/migrations.yaml. Public read.
export const guideFacts = (slug) => request(`/guide-facts?slug=${encodeURIComponent(slug)}`)

export const comparePage = (ids) =>
  request(`/compare?ids=${encodeURIComponent((ids || []).join(','))}`)

/* ------------------------------------------------------------------ ask */

/**
 * OUR spend against OUR shared daily cap — not OpenRouter's ceilings, which are
 * different numbers on a different schedule. Covers both LLM stages under one
 * limit; see judge/spend_ledger.py.
 */
export const adminUsage = (hours = 24, days = 14) =>
  request(`/admin/usage?hours=${hours}&days=${days}`)

/**
 * The evidence pipeline, stage by stage. Counts (not money): how many rows sit
 * in each stage grouped by its status column, plus the job_run ledger for the
 * last pass. An empty stage reports as not-yet-run, never a clean zero.
 */
// ⚠ NOTHING CALLS `/admin/pipeline` ANY MORE. `PipelinePanel` was its only
//   reader and was removed 2026-09-25: its seven rows counted different units
//   against different denominators and rendered as seven comparable bars.
//   The endpoint still answers; no page asks it. Removed rather than left
//   exported, because an uncalled client function is the same orphan one
//   layer down (rule 9).

/**
 * Capabilities the extractor PROPOSED that none of the current keys name. The
 * model proposes, an admin rules. Adopting one is a contract/capabilities.yaml
 * PR, never a write here — these record the decision and its evidence.
 */
/**
 * Discovered board sections awaiting CONSOLIDATION, not publication.
 *
 * The distinction matters at the call site: an unruled row here is ALREADY on
 * the board, so this list is not a queue of things waiting to appear. It exists
 * because an open vocabulary produces duplicates - one section arriving under
 * two slugs - and only a person can decide two words mean one thing.
 */
/**
 * What has been said about ONE model, grouped by discovered section.
 *
 * Not a slice of the board payload: the board groups by section and this groups
 * by model, so deriving one from the other would make a model page move whenever
 * the board changed how it sorts. Same rows, asked a different question.
 *
 * Three empty sections is a real answer — a tracked model nobody has discussed —
 * and the page renders it as an absence rather than a spinner that never ends.
 */
export const modelEvidence = (id) => request(`/models/${modelPath(id)}/evidence`)

export const boardEntries = () => request('/admin/board-entries')

//: Models the board holds evidence about that the models page does not list.
//: Read by TWO panels - Models and Board sections - because it answers a
//: question each of them raises and neither owns: the models list shows what
//: we chose to watch, the board shows what people wrote about, and this is
//: the gap between them.
export const discussedModels = () => request('/admin/discussed-models')

// Models the board holds entries about but has not seated (#602), against the
// seating bar. NOT cached: a run adds held entries and a seat files them.
export const adminHeldModels = () => request('/admin/held-models')

// Every prompt this project sends to a model, COMPOSED by the backend from the
// real builders rather than transcribed. A copy in the frontend would drift the
// first time somebody edits a prompt and not this file, and then the page would
// be confidently wrong about the one thing it exists to show.
export const adminPrompts = () => cached('prompts', () => request('/admin/prompts'))

// CACHED, like the three reference surfaces beside it. Each is derived from a
// contract file or the registry, so nothing a reader does on this page can
// change one - and the admin page remounts a section on every click, so without
// this each visit paid the full remote round trip again. Runs, Usage, Database
// and Board sections are deliberately NOT cached: see web/src/api/cache.js.
//
// Every platform the harvest reaches, read from `contract/sources.yaml` - the
// same file the harvest reads. Whether an arm uses a key is a BOOLEAN in this
// payload; no key, fingerprint or prefix is in it.
export const adminSources = () => cached('sources', () => request('/admin/sources'))

// What each fetch stage does, in words. The LIST is parsed from the file that
// emits the stages and the WORDS come from contract/pipeline_stages.yaml, so a
// new stage shows up described as undescribed rather than silently missing.
// Carries no counts - those are on the fetch log, attached to their run.
export const adminStages = () => cached('stages', () => request('/admin/stages'))

// The search terms each platform is actually sent, per tracked model. Composed
// through the same `_variants_for` the harvest calls, and sliced by each arm's
// real budget - so these are the terms that would go out on the next fetch.
export const adminKeywords = () => cached('keywords', () => request('/admin/keywords'))

// What adding or dropping a tracked model would mean. WRITES NOTHING - it
// derives the spellings, counts what the corpus attests, finds alias collisions
// and composes the exact contract entry, and a person commits it.
//
// The board's model list is versioned config (rule 5). A button that wrote it
// from here would put it in two places that can disagree, and on the hosted
// deployment the filesystem is ephemeral, so the YAML edit would die at the next
// deploy while any rows it caused survived.
export const proposeModel = ({ action, registry = '', name = '', kind = 'text' }) =>
  request(
    `/admin/models/propose?action=${encodeURIComponent(action)}`
    + `&registry=${encodeURIComponent(registry)}`
    + `&name=${encodeURIComponent(name)}&kind=${encodeURIComponent(kind)}`,
  )

// Every fetch run this database has seen, newest first and across machines.
// The host is a RELATION ("this machine" / "another host"), never a name.
//
// `looks_dead` is a MEASUREMENT, not a status: a run with no end record may be
// a corpse, since a killed process writes nothing, and the missed heartbeats
// beside it are the evidence for that reading.
export const adminRuns = (limit) => request(`/admin/runs${limit ? `?limit=${limit}` : ''}`)
// Admin -> API usage: billed against estimated cost per run.
export const adminUsageBilled = () => request('/admin/usage/billed')
// Admin -> Runs: claims each run lost to validation, by error.
export const adminLostClaims = () => request('/admin/runs/lost-claims')

// Admin -> Scheduler: workflow setup, policy, due queue, switch and GitHub runs. Read-only.
export const adminScheduler = () => request('/admin/scheduler')
// Admin -> Scheduler, under the nightly fetches: the Actions that feed AI benchmarks and AI updates.
export const adminSchedules = () => request('/admin/schedules')
// Admin -> Board & content: what the public AI benchmarks and AI updates pages hold now.
export const adminSections = () => request('/admin/sections')

// Keywords dashboard: which SEO keywords sit on which public page, and where. A dated snapshot.
// (Not `adminKeywords` above - that is the search terms each platform is sent.)
export const adminSeoKeywords = () => request('/admin/seo-keywords')
// Keyword plan: which keywords to use on which public page, and pages/tools worth adding.
export const adminSeoKeywordPlan = () => request('/admin/seo-keyword-plan')
// Price changelog: OpenRouter list-price changes the registry poll has seen, with fixed flags.
export const adminPriceChanges = (days) => request(`/admin/price-changes${days ? `?days=${days}` : ''}`)
// The News page: fresh AI headlines (judge/news.py). Signed in.
export const newsFeed = (days) => request(`/news${days ? `?days=${days}` : ''}`)
// AI Watch's Info view: keywords, filing and settings from contract/industry_ai.yaml. Signed in.
// (The old AI in industries summary and domain pages were removed on 2026-12-15.)
export const industryAiInfo = () => request('/industry-ai/info')
// Its stage 7 run log (judge/industry_ai/view.py kind_read_runs): the kind-of-post runs, answers and spend. Signed in.
export const industryAiKindRuns = () => request('/industry-ai/kind-runs')
// Admin -> AI in industries blogs, Overview: stories per industry, their states and the posts used (judge/industry_blogs.py stats). Signed in.
export const industryAiBlogs = () => request('/industry-ai/blogs')
// The writing standard (industry_blogs/WRITING.md), by section, read from the file. Signed in.
export const industryAiBlogsWriting = () => request('/industry-ai/blogs/writing')
export const adminIndustryAi = () => request('/admin/industry-ai')
/** The kept posts Jev's hide rule leaves out of AI Watch's list (Admin -> AI Watch), newest first. Signed in. */
export const adminJevHidden = (offset = 0, limit = 25) => request(`/admin/industry-ai/jev-hidden?offset=${offset}&limit=${limit}`)
/** One AI Watch run's printed log (#769), read when its "Log" is opened. */
export const adminIndustryAiRunLog = (runId) =>
  request(`/admin/industry-ai/runs/${encodeURIComponent(runId)}/log`)
// Account discovery (PROPOSED; rebuilt 2026-12-16): the runs, their logs and the set-aside counts (judge/industry_ai/discovery_view.py runs_view). Signed in.
export const adminAccountDiscovery = (source = 'search') => request(`/admin/account-discovery?source=${encodeURIComponent(source)}`)
// The Discovered accounts page: accounts to review, verified and rejected, and the audit list (accounts_view). Signed in.
// source: search (the live searches' accounts) | kept_posts (the kept keyword posts', kept apart).
export const adminDiscoveredAccounts = (source = 'search') => request(`/admin/discovered-accounts?source=${encodeURIComponent(source)}`)
// The same page's Reddit communities list (comm-3, discovery only): every stored community with its tier, reasons, labels and listing counts (communities_view). Signed in.
export const adminDiscoveredCommunities = () => request('/admin/discovered-communities')
// Verify or reject one community on To review (verify may file it under another industry); recorded with who decided. Signed in.
export const adminDiscoveredCommunityDecide = (name, action, reason, industry) =>
  request('/admin/discovered-communities/decide', {
    method: 'POST', body: { name, action, reason: reason || null, industry: industry || null },
  })
// That page's Info view: the steps, settings and the model's instructions from the contract (discovery_view.info). Signed in.
export const adminDiscoveredAccountsInfo = () => request('/admin/discovered-accounts/info')
// One discovery run's transcript, from this machine's logs/discovery-<run_id>.log. Signed in.
export const adminAccountDiscoveryLog = (runId) =>
  request(`/admin/account-discovery/log?run_id=${encodeURIComponent(runId)}`)
// Verify or reject one account (verify may file it under another industry), or record an audit reading; recorded with who decided. Signed in.
export const adminAccountDiscoveryDecide = (platform, accountId, action, reason, industry, source = 'search') =>
  request('/admin/account-discovery/decide', {
    method: 'POST', body: { platform, account_id: accountId, action, reason: reason || null, industry: industry || null, source },
  })
// AI Watch (2026-11-25): its counts and posts (judge/industry_ai/view.py). Signed in.
export const aiWatch = () => request('/ai-watch')
export const aiWatchPosts = (opts = {}) => {
  const q = new URLSearchParams(Object.entries(opts).filter(([, v]) => v !== '' && v != null))
  return request(`/ai-watch/posts?${q}`)
}
// One story's page: what its source gave, the models it names, related stories.
export const newsStory = (id) => request(`/news/${encodeURIComponent(id)}`)
// THE MODELS HUB (/ai-models, 2026-11-30): benchmark values across models, as
// their sources print them (judge/benchmarks.py chart_axes), and each job's
// leading models in the board's order (judge/models_hub.py). Both public.
export const benchmarkAxes = () => cached('benchmark-axes', () => request('/ai-benchmarks/axes'), { ttl: BOARD_TTL_MS })
export const modelsHubJobs = () => cached('models-hub-jobs', () => request('/models-hub/jobs'), { ttl: BOARD_TTL_MS })
/** The Models hub's category grid (judge/models_hub.py, GET /models-hub/grid): counts per model and category, no score. */
export const modelsHubGrid = () => cached('models-hub-grid', () => request('/models-hub/grid'), { ttl: BOARD_TTL_MS })
// The hub's map: models, assistants and coding tools in one counts table (judge/models_hub.py map_view).
export const modelsHubMap = () => cached('models-hub-map', () => request('/models-hub/map'), { ttl: BOARD_TTL_MS })
// The hub's release strip: registry release dates, newest first, the undated named (judge/models_hub.py releases_view).
export const modelsHubReleases = () => cached('models-hub-releases', () => request('/models-hub/releases'), { ttl: BOARD_TTL_MS })
export const modelsHubBenchmarkReports = () => cached('models-hub-benchmark-reports', () => request('/models-hub/benchmark-reports'), { ttl: BOARD_TTL_MS })
// THE PUBLIC NEWS PAGE (/ai-news, 2026-11-29): headlines grouped by event, with
// coverage by kind of source, engineer report counts and community post counts
// (judge/news_stories.py). Public.
export const newsStories = (days) => request(`/news-stories${days ? `?days=${days}` : ''}`)
// One grouped story, with the community posts a public page may show.
export const newsStoryGroup = (key) => request(`/news-stories/${encodeURIComponent(key)}`)
// COMMUNITY TRENDS (/ai-community, 2026-12-01, PROPOSED; judge/community_trends.py):
// how many AI Watch posts named each AI term or model, by day. Counts only on the
// list; a term adds the posts that passed the show rule, a model its page's line.
export const communityTrends = () => cached('community-trends', () => request('/community-trends'), { ttl: BOARD_TTL_MS })
export const communityTrendsTerm = (key) => request(`/community-trends/term/${encodeURIComponent(key)}`)
export const communityTrendsModel = (id) => request(`/community-trends/model/${modelPath(id)}`)
// THE NEWS EDITION (2026-11-30, PROPOSED; judge/news_edition.py): the newest
// edition a person approved, approved and unstruck items only. Public.
export const newsEdition = () => request('/news-edition')
// Admin -> News edition: the newest editions with every item's check result.
export const adminNewsEditions = () => request('/admin/news-edition')
export const approveNewsEdition = (id, struck, by) =>
  request(`/admin/news-edition/${encodeURIComponent(id)}/approve`, { method: 'POST', body: { struck, by } })
// OUR REPORTS (2026-11-30, PROPOSED; judge/news_reports.py): approved reports
// only. Public.
export const newsReports = () => request('/news-reports')
export const newsReport = (slug) => request(`/news-reports/${encodeURIComponent(slug)}`)
// Admin -> Our reports: every report with each part's check result.
export const adminNewsReports = () => request('/admin/news-reports')
export const decideNewsReport = (id, decision, by, note) =>
  request(`/admin/news-reports/${encodeURIComponent(id)}/decide`, { method: 'POST', body: { decision, by, note } })
// AI IN INDUSTRIES BLOGS (2026-12-01, PROPOSED; judge/industry_blogs.py): every
// industry with its approved stories' count, one industry's stories as cards,
// one story. Public: approved stories only.
const ib = (s) => encodeURIComponent(s)
export const industryBlogs = () => request('/industry-blogs')
export const industryBlogDomain = (key) => request(`/industry-blogs/${ib(key)}`)
export const industryBlogStory = (key, slug) => request(`/industry-blogs/${ib(key)}/${ib(slug)}`)
// BLOGS -> VIDEOS (2026-12-14, PROPOSED; judge/video_articles.py): the YouTube
// lane's approved caption articles as copied into the board. Public.
export const videoArticles = () => request('/video-articles')
export const videoArticle = (id) => request(`/video-articles/${encodeURIComponent(id)}`)
// ADMIN -> YOUTUBE LANE, DEPLOYED (2026-12-14, PROPOSED; judge/lane_admin_copy.py):
// the lane's admin answers as scripts/sync_lane_admin.py copied them. Signed in.
// `section` is the path's last part (overview, videos, channels, trust-list,
// articles, browser, feeds, feed-posts); params as the lane's own routes take them.
export const laneCopy = (section, params) => {
  const kept = Object.entries(params || {}).filter(([, v]) => v !== '' && v != null)
  const qs = kept.length ? `?${new URLSearchParams(kept)}` : ''
  return request(`/admin/lane/${section}${qs}`)
}
// One lane article with its text, and a person's Approve / Reject, which the
// lane applies at its next copy (DELETE takes back one not yet applied).
export const laneArticle = (id) => request(`/admin/lane/articles/${encodeURIComponent(id)}`)
export const decideLaneArticle = (id, decision, by, note) =>
  request(`/admin/lane/articles/${encodeURIComponent(id)}/decide`,
    { method: 'POST', body: { decision, by, note: note || null } })
export const withdrawLaneArticleDecision = (id) =>
  request(`/admin/lane/articles/${encodeURIComponent(id)}/decide`, { method: 'DELETE' })
// ADMIN -> BROWSER SOURCES -> TO DO (2026-12-15, PROPOSED): what waits on a person,
// and a decision on one item other than an article (a feed post's verdict), which
// the lane applies at its next copy as it does an article's.
export const laneTodo = () => request('/admin/lane/todo')
// One feed's accounts (always the board's copy: the lane's admin has no such read).
export const laneAccounts = (params) => laneCopy('accounts', params)
export const decideLaneItem = (kind, platform, target, decision, by, note) =>
  request('/admin/lane/decisions',
    { method: 'POST', body: { kind, platform, target, decision, by, note: note || null } })
export const withdrawLaneItem = (kind, platform, target) =>
  request(`/admin/lane/decisions?${new URLSearchParams({ kind, platform, target })}`,
    { method: 'DELETE' })
// A person's answer to a channel trust suggestion (trust | untrust | keep).
export const decideLaneTrust = (platform, target, decision, by, note) =>
  request('/admin/lane/trust',
    { method: 'POST', body: { platform, target, decision, by, note: note || null } })
export const withdrawLaneTrust = (platform, target) =>
  request(`/admin/lane/trust?${new URLSearchParams({ platform, target })}`,
    { method: 'DELETE' })
// THE LATEST DISCUSSIONS (2026-12-21, PROPOSED, feat/public-discussions;
// judge/feed_discussions.py). Public: the picked posts and the home rail, never
// cached here, so a struck post leaves on the next load. Signed in: the
// candidates and a person's pick / strike / withdraw.
export const feedDiscussions = () => request('/feed-discussions')
export const feedDiscussionsRail = () => request('/feed-discussions/rail')
export const adminFeedDiscussions = () => request('/admin/feed-discussions')
export const decideFeedDiscussion = (platform, postId, action, by, note) =>
  request('/admin/feed-discussions/decisions',
    { method: 'POST', body: { platform, post_id: postId, action, by, note: note || null } })
// Admin -> AI in industries blogs: every stored story with its state, a story in
// any state for the preview, and the decision (approve / reject / move_back).
export const adminIndustryBlogs = () => request('/admin/industry-blogs')
export const adminIndustryBlogStory = (key, slug) => request(`/admin/industry-blogs/${ib(key)}/${ib(slug)}`)
export const decideIndustryBlog = (slug, decision, by, note) =>
  request(`/admin/industry-blogs/${ib(slug)}/decide`, { method: 'POST', body: { decision, by, note } })
// A generated analysis picture: the public address (served only once its
// report is approved), and a draft's picture with the sign-in token for Admin.
export const newsReportPictureUrl = (id) => `${BASE}/news-report-pictures/${encodeURIComponent(id)}`
export const adminNewsReportPictureBlob = async (id) => {
  const res = await fetch(`${BASE}/admin/news-report-pictures/${encodeURIComponent(id)}`, {
    headers: bearer() ? { Authorization: `Bearer ${bearer()}` } : {},
  })
  if (!res.ok) throw new ApiError(`picture ${id}: HTTP ${res.status}`, res.status, null)
  return res.blob()
}
/** One model's pulse for its page (judge/watch.py, GET /watch): new since the last look, weekly trend. */
export const watchModels = (ids, since) => request(
  `/watch?ids=${encodeURIComponent(ids.join(','))}${since ? `&since=${encodeURIComponent(since)}` : ''}`)
/** The launch verdict for a model's page (judge/verdict.py, GET /verdict): listing words beside reports per window. */
export const launchVerdict = (id) => request(`/verdict?id=${encodeURIComponent(id)}`)
/** One week of a model's reports for its "What's new" trend (judge/verdict.py, GET /verdict/week). */
export const launchVerdictWeek = (id, week) => request(`/verdict/week?${new URLSearchParams({ id, week })}`)
// News stories whose headline title names one model, for the marks on its weekly line (judge/news_marks.py).
export const modelNewsMarks = (id) => request(`/model-news-marks?${new URLSearchParams({ id })}`)

/** One model's OpenRouter list prices, one step per move (judge/price_history.py, GET /price-history). */
export const modelPriceHistory = (id) => request(`/price-history?${new URLSearchParams({ id })}`)

// THE UPDATES PAGE (judge/updates.py, 2026-10-29). Signed in. An edit that
// brings in a number the update's facts do not hold is a 409 whose
// `body.detail.numbers` names them; send it again with `confirm` to save.
export const updatesList = (days) => request(`/updates${days ? `?days=${days}` : ''}`)
export const reviewUpdate = ({ key, action, style, headline, detail, confirm = false, days }) =>
  request('/updates/review', {
    method: 'POST',
    body: { key, action, style: style ?? null, headline: headline ?? null, detail: detail ?? null, confirm, days: days || null },
  })
export const approveAllUpdates = (keys, days) =>
  request('/updates/approve-all', { method: 'POST', body: { keys, days: days || null } })
export const undoUpdate = (key) => request('/updates/undo', { method: 'POST', body: { key } })
// The home page's updates strip: published updates only. A public read.
export const publishedUpdates = () => cached('updates-published', () => request('/updates/published'), { ttl: BOARD_TTL_MS })
// THE PUBLIC AI UPDATES PAGE (/ai-news-headlines, 2026-10-30): every update a person
// approved in Manage, in its words as Manage shows them. A public read.
export const approvedUpdates = () => cached('updates-approved', () => request('/updates/approved'), { ttl: BOARD_TTL_MS })

// Which database this is, what is in it, and whether the schema matches the
// migration files. The target is `host:port/dbname` from `writeguard.describe`
// - there is no credential in this payload and none can be derived from it.
export const adminDatabase = () => request('/admin/database')

// The signed-in account, the stack this runs on, the running commit and every
// operational cap - with whether each cap is the default or an override.
//
// CREDENTIALS ARE BOOLEANS HERE. `set` / `not set`, never a value, a prefix or
// a hash, in the payload as much as on the page.
export const adminSettings = () => request('/admin/settings')

// `entry_ids` IS OMITTED, NOT EMPTIED, when the whole section is meant.
//
// The backend treats `null` as "the whole slug" and `[]` as a mistake, because
// those are different intents and only one is safe to guess at: a caller that
// sent [] believed it had a selection. Sending `[]` here would turn "I ticked
// nothing yet" into "decline this capability", so the distinction is preserved
// across the wire rather than flattened in the client.
export const ruleBoardEntry = (section, slug, ruling, ruling_target = null, entry_ids = null) =>
  request('/admin/board-entries/rule', {
    method: 'POST',
    body: { section, slug, ruling, ruling_target, entry_ids: entry_ids?.length ? entry_ids : null },
  }).finally(() => bust('board'))

export const unruleBoardEntry = (section, slug, entry_ids = null) =>
  request('/admin/board-entries/unrule', {
    method: 'POST',
    body: { section, slug, ruling: 'adopted', entry_ids: entry_ids?.length ? entry_ids : null },
  }).finally(() => bust('board'))

// ⚠ NOTHING HERE REACHES `/admin/capability-candidates`, ON PURPOSE. Four
//   functions did — list, rule, edit, delete — and no component ever called
//   them. Rather than wire them up, the surface was ruled unwanted on
//   2026-09-24: `capability_key` is the closed twelve from the first plan,
//   and discovery moved to `board_entries`, whose vocabulary is open. Board
//   sections is the review surface; capabilities get no separate one.
//
//   The read endpoint still answers and the extractor still proposes into
//   it. The rule / edit / delete endpoints were removed 2026-10-08, since
//   nothing called them; the prompt field upstream is #434's open half.

/* ------------------------------------------------------------------ display */

export const fmtTokens = (n) => {
  if (n == null) return '—'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n % 1_000_000 ? 1 : 0)}M`
  if (n >= 1000) return `${Math.round(n / 1000)}k`
  return String(n)
}

/**
 * Price, in USD per million tokens.
 *
 * Three states that must not collapse into each other, which is rule 6 at the
 * last layer before a human reads it:
 *
 *   null → "no rate"   the five routers, which dispatch to other models
 *   0    → "Free"      ten models that genuinely cost nothing
 *   n    → "$0.075"    everything else
 *
 * Returning "$0.00" for null would put the word free on models that bill.
 */
export const fmtPrice = (n) => {
  if (n == null) return 'no rate'
  if (n === 0) return 'Free'
  // A rate below the rounding floor must not become "$0" — that is the NULL
  // mistake wearing a different hat, a real charge displayed as no charge.
  // Today's cheapest is $0.002/Mtok so nothing hits this, but providers ship
  // sub-$0.001 rates and the failure would be silent when one does.
  if (n < 0.001) return '<$0.001'
  if (n < 1) return `$${n.toFixed(3).replace(/0+$/, '').replace(/\.$/, '')}`
  return `$${n % 1 === 0 ? n : n.toFixed(2)}`
}

