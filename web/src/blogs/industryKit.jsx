import { useEffect, useMemo, useState } from 'react'

/**
 * What the AI in industries pages share (anooj, 2026-12-14; local draft): the
 * addresses, the cover as an image, the story date and a loader.
 */

export const BASE = '/blogs/ai-in-industries'

/** An industry's page, or one of its stories. */
export const to = (domain, slug) => (slug
  ? `${BASE}/${encodeURIComponent(domain)}/${encodeURIComponent(slug)}`
  : `${BASE}/${encodeURIComponent(domain)}`)

export const fmt = (x) => Number(x || 0).toLocaleString('en-GB')
export const stories = (k) => `${fmt(k)} ${k === 1 ? 'story' : 'stories'}`

/** A story's `written_on` (YYYY-MM-DD) as "30 Nov 2026", in UTC. '' when absent. */
export function storyDate(iso) {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
}

/** The cover as an image: one copy per card, no shared ids, and nothing in it
 *  runs (judge/industry_blogs.py also refuses a script in it at ingest). */
export function Cover({ cover, eager = false }) {
  const src = useMemo(() => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(cover.svg)}`, [cover.svg])
  return <img src={src} alt={cover.alt} loading={eager ? 'eager' : 'lazy'} decoding="async" />
}

/** fn() once per change of deps: { data, error, loading }. */
export function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  useEffect(() => {
    let live = true
    setState({ data: null, error: null, loading: true })
    fn().then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error, loading: false }))
    return () => { live = false }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return state
}
