/**
 * THE HOME'S READS (2026-12-14). Every section of the home reads one of the
 * board's public endpoints, the same ones its own page reads; nothing here is
 * computed on the server for the home alone. §4's videos read the YouTube
 * lane instead where a dev server can reach it (its entry below says how).
 *
 * Each read is made at most once per visit and shared: the essays shelf and
 * the model-related essays come from one `/blog-posts` read. A section asks
 * only when it scrolls near the screen (`useNear`), so a reader who leaves
 * after the first screen costs the server the first screen's reads.
 */
import { useEffect, useState } from 'react'
import {
  benchmarkAxes, blogPosts, evidenceRecent, faqPage, industryBlogs, modelCatalog, newsFeed, newsReports,
  videoArticles,
} from '../api'
import { laneConfigured, listArticles } from '../ytlane/api'
import { isGuide } from '../blogs/guideKinds'
import { checkedRule, inRuleOrder } from '../ytlane/videoOrder'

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

/**
 * §4's videos from the BOARD (2026-12-16): the approved write-ups the board
 * copies from the lane (judge/video_articles.py, `/video-articles`), the list
 * Blogs → Videos shows. Reshaped to the lane reader's `{ items, total }`, the
 * newest video first, so §4 draws one shape from either source. A `reason`
 * from the board (it could not read its table) is an error here, never an
 * empty list: "nothing approved" and "could not read" must not look alike.
 */
async function boardVideos() {
  const r = await videoArticles()
  if (r?.reason) throw new Error(r.reason)
  // No rule, no order: the board always sends one (contract/video_articles.yaml),
  // so its absence is a broken read, never "newest first" (rule 12). The three
  // groups and their labels are ytlane/videoOrder.js, shared with the
  // Watched and discussed page so the two cannot drift apart.
  const rule = checkedRule(r?.home_first)
  const { ordered, lift } = inRuleOrder(r?.articles, rule)
  return {
    total: ordered.length,
    rule,
    // `page`: the write-up's own page on the board. Only these items carry it,
    // so a card opens the write-up when the board is the source (Rest.jsx).
    items: ordered.slice(0, VIDEOS).map((a) => ({
      ...a,
      published_at: a.video_published_at,
      'page': `/blogs/videos/${encodeURIComponent(a.article_id)}`,
      // the label the card shows: the format, or "scored highly", that put it
      // in a first or second group; nothing on the rest
      lifted: lift(a),
    })),
  }
}

export const READS = {
  catalog: () => once('catalog', modelCatalog),
  // A week of headlines: the newest for §1, the labs' and releases' for §2.
  news: () => once('news', () => newsFeed(7)),
  reports: () => once('reports', newsReports),
  blogs: () => once('blogs', () => blogPosts()),
  industries: () => once('industries', industryBlogs),
  axes: () => once('axes', benchmarkAxes),
  feed: () => once('feed', () => evidenceRecent(1, { written: 'only' })),
  faq: () => once('faq', faqPage),
  // The approved write-ups of long-form videos, newest video first. Where the
  // YouTube lane is reachable (a dev server with YT_LANE_URL set, through its
  // /yt-lane proxy) they come from the lane's reader route; everywhere else,
  // the deployed site included, from the board's own copy (boardVideos).
  videos: () => once('videos', () => (laneConfigured
    ? listArticles({ sort_by: 'date', limit: VIDEOS })
    : boardVideos())),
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

/** The essay formats about particular models: launches, pairs, field reports and costs. */
export const MODEL_KICKERS = new Set(['Release analysis', 'Head-to-head', 'Field report', 'Cost teardown'])

/** news.yaml's source groups, by what they publish. */
export const UPDATE_GROUPS = new Set(['lab', 'release'])

/**
 * The posts the home calls essays. Migration guides, developer guides, error
 * fixes and tutorials are listed under Blogs -> Guides only, as on the Blogs
 * page itself (blogs/guideKinds.js is the one definition; anooj, 2026-12-29).
 * A copy, so a caller may sort it.
 */
export const essaysOnly = (posts) => posts.filter((p) => !isGuide(p))
