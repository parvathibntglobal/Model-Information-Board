/**
 * THE HOME'S READS (2026-12-14). Every section of the home but one reads one
 * of the board's public endpoints, the same ones its own page reads; nothing
 * here is computed on the server for the home alone. The exception is §4's
 * videos, which come from the YouTube lane (its entry below says how).
 *
 * Each read is made at most once per visit and shared: the essays shelf and
 * the model-related essays come from one `/blog-posts` read. A section asks
 * only when it scrolls near the screen (`useNear`), so a reader who leaves
 * after the first screen costs the server the first screen's reads.
 */
import { useEffect, useState } from 'react'
import {
  benchmarkAxes, blogPosts, evidenceRecent, faqPage, industryBlogs, modelCatalog, newsFeed, newsReports,
} from '../api'
import { listArticles } from '../ytlane/api'

/** How many saved videos §4 shows: the large first card and five beside it. */
export const VIDEOS = 6

const memo = new Map()
function once(key, load) {
  if (!memo.has(key)) {
    const p = load()
    // A failed read is not kept: the next visit to the home asks again.
    p.catch(() => memo.delete(key))
    memo.set(key, p)
  }
  return memo.get(key)
}

export const READS = {
  catalog: () => once('catalog', modelCatalog),
  // A week of headlines: the newest for §1, the labs' and releases' for §2.
  news: () => once('news', () => newsFeed(7)),
  reports: () => once('reports', newsReports),
  blogs: () => once('blogs', () => blogPosts()),
  industries: () => once('industries', industryBlogs),
  axes: () => once('axes', benchmarkAxes),
  feed: () => once('feed', () => evidenceRecent(1)),
  faq: () => once('faq', faqPage),
  // The YouTube lane's approved write-ups, newest video first (its reader
  // route returns only what a person approved). Not the board's API: it is
  // reached through the dev server's /yt-lane proxy, which exists only when
  // YT_LANE_URL is set, and §4 is not drawn without it (ytlane/api.js).
  videos: () => once('videos', () => listArticles({ sort_by: 'date', limit: VIDEOS })),
}

/** `{ data, error }` for one read, asked only once `when` is true. */
export function useRead(name, when = true) {
  const [state, setState] = useState({ data: null, error: null })
  useEffect(() => {
    if (!when) return undefined
    let live = true
    READS[name]()
      .then((data) => { if (live) setState({ data, error: null }) })
      .catch((e) => { if (live) setState({ data: null, error: e?.message || String(e) }) })
    return () => { live = false }
  }, [name, when])
  return state
}

/** True once the element is within ~1.5 screens of the viewport; stays true. */
export function useNear() {
  const [el, setEl] = useState(null)
  const [near, setNear] = useState(false)
  useEffect(() => {
    if (!el || near) return undefined
    if (!('IntersectionObserver' in window)) { setNear(true); return undefined }
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting)) setNear(true)
    }, { rootMargin: '150% 0px 150% 0px' })
    io.observe(el)
    return () => io.disconnect()
  }, [el, near])
  return [setEl, near]
}

/** Newest first, by `published_at`. */
export const newest = (a, b) => String(b.published_at || '').localeCompare(String(a.published_at || ''))

/** The formats about particular models: launches, pairs, field reports and costs. */
export const MODEL_KICKERS = new Set(['Release analysis', 'Head-to-head', 'Field report', 'Cost teardown', 'Migration guide'])

/** news.yaml's source groups, by what they publish. */
export const UPDATE_GROUPS = new Set(['lab', 'release'])
