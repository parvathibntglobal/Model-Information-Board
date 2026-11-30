/**
 * THE REVIEWS PAGES' COUNTS, shared by routes/Reports.jsx and the tables in
 * models/ReviewTables.jsx (feat/models-pages, 2026-11-30). Moved here
 * unchanged from Reports.jsx so the two read one rule.
 *
 * NOTHING IS A SCORE. The phrases ("Mostly working") are a fixed rule over the
 * counts (`phrase`), and the order on an axis is the board's own.
 */

export const KINDS = [
  { id: 'job', tab: 'jobs', label: 'Jobs', one: 'job', short: 'job', shortPl: 'jobs' },
  { id: 'capability', tab: 'capabilities', label: 'Capabilities', one: 'capability', short: 'cap', shortPl: 'cap' },
  { id: 'metric', tab: 'metrics', label: 'Metrics', one: 'metric', short: 'metric', shortPl: 'metrics' },
]
export const KIND = Object.fromEntries(KINDS.map((k) => [k.id, k]))
export const MINS = [3, 5, 10]
export const GROUPS = [
  { id: 'working', label: 'Reported working', colour: 'var(--pass)' },
  { id: 'neutral', label: 'Neutral reports only', colour: 'var(--neutral)' },
  { id: 'problems', label: 'Problems reported, none working', colour: 'var(--fail)' },
]

// ── names ──────────────────────────────────────────────────────────────────
export const shortName = (m) => {
  const l = m.label || m.key || ''
  return l.includes(':') ? l.split(':').slice(1).join(':').trim() : l
}
export const providerOf = (m) => {
  const l = m.label || ''
  if (l.includes(':')) return l.split(':')[0]
  return m.canonical && m.canonical.includes('/') ? m.canonical.split('/')[0] : ''
}
export const modelId = (m) => m.canonical || m.key
export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

// ── counts → words (a fixed rule, never a score) ─────────────────────────────
export function phrase(s) {
  const p = s.positive, n = s.negative
  if (!p && !n) return { t: 'No side taken', c: 'neutral' }
  if (!n) return { t: 'Reported working, no problems reported', c: 'working' }
  if (!p) return { t: 'Problems reported, none working', c: 'problems' }
  if (p >= 3 * n) return { t: 'Mostly working', c: 'working' }
  if (n >= 3 * p) return { t: 'Mostly problems', c: 'problems' }
  return { t: 'Mixed reports', c: 'mixed' }
}

/** The four phrase classes, in the order a stacked bar draws them. */
export const READS = [
  { c: 'working', label: 'working' },
  { c: 'mixed', label: 'mixed' },
  { c: 'problems', label: 'problems' },
  { c: 'neutral', label: 'no side taken' },
]

/** How many of `rows` (each with a `split`) read as each phrase class. */
export function readCounts(rows) {
  const out = { working: 0, mixed: 0, problems: 0, neutral: 0 }
  for (const r of rows) out[phrase(r.split).c] += 1
  return out
}

/** Who qualifies, and the per-model and per-axis views, at this threshold. */
export function build(axes, min, multi) {
  const ok = (m) => m.voices >= min && (!multi || m.platforms >= 2)
  const models = new Map()
  const byKind = { job: [], capability: [], metric: [] }
  for (const a of axes) {
    const kept = []
    for (const m of a.models) {
      let r = models.get(m.key)
      if (!r) {
        r = { key: m.key, label: m.label, canonical: m.canonical, axes: { job: [], capability: [], metric: [] }, below: 0 }
        models.set(m.key, r)
      }
      if (ok(m)) { r.axes[a.kind].push({ axis: a, m }); kept.push(m) } else r.below += 1
    }
    if (kept.length && byKind[a.kind]) byKind[a.kind].push({ axis: a, models: kept })
  }
  const shown = [...models.values()].filter((r) => KINDS.some((k) => r.axes[k.id].length))
  for (const r of shown) {
    r.total = KINDS.reduce((n, k) => n + r.axes[k.id].length, 0)
    for (const k of KINDS) r.axes[k.id].sort((x, y) => y.m.voices - x.m.voices || y.m.reports - x.m.reports)
  }
  shown.sort((a, b) => b.total - a.total || shortName(a).localeCompare(shortName(b)))
  for (const k of KINDS) byKind[k.id].sort((a, b) => b.models.length - a.models.length || b.axis.voices - a.axis.voices)
  return { models: shown, all: models, byKind }
}

/** The model first in the board's order on one axis: the first of the first
 *  non-empty group (working, then neutral only, then problems), as the axis
 *  page ranks it. A metric is ranked by reports. */
export function firstInOrder(kind, models) {
  if (!models.length) return null
  if (kind === 'metric') return [...models].sort((x, y) => y.reports - x.reports)[0]
  for (const g of GROUPS) {
    const hit = models.find((m) => (m.group || 'neutral') === g.id)
    if (hit) return hit
  }
  return models[0]
}
