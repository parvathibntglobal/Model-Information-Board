/**
 * THE YOUTUBE LANE'S READERS' API, as the team's reader app calls it
 * (youtube_lane/src/api/routes/user_articles.py and user_system_topics.py).
 *
 * Reached through the dev server's /yt-lane proxy, which exists only when
 * YT_LANE_URL is set (web/vite.config.js). Only approved ('completed') articles
 * come back: the routes filter on that status themselves.
 *
 * SIGN-IN IS THE TEAM'S GUEST TOKEN. The list is open; a full article and the
 * topic list need a bearer token, which the team's app gets from
 * POST /auth/guest once per browser. Kept per tab, like the board's own sign-in.
 */

const BASE = '/yt-lane/api/v1'
const KEY = 'ytLaneGuestToken'

export const laneConfigured = import.meta.env.VITE_YT_LANE_PROXY === '1'

export class LaneError extends Error {
  constructor(message, { status = null, unreachable = false } = {}) {
    super(message)
    this.status = status
    this.unreachable = unreachable
  }
}

async function readJson(res, path) {
  // A missing proxy, or a stopped lane behind it, answers with the app's own
  // HTML or a proxy error page: never read either as data.
  const type = res.headers.get('content-type') || ''
  if (!type.includes('application/json')) {
    throw new LaneError(`The YouTube lane API did not answer ${path} (HTTP ${res.status}, ${type || 'no content type'}).`,
      { status: res.status, unreachable: true })
  }
  const body = await res.json()
  if (!res.ok) {
    const detail = typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? body)
    throw new LaneError(`HTTP ${res.status}: ${detail}`, { status: res.status })
  }
  return body
}

async function guestToken(fresh = false) {
  if (!fresh) {
    const kept = sessionStorage.getItem(KEY)
    if (kept) return kept
  }
  let res
  try {
    res = await fetch(`${BASE}/auth/guest`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
  } catch (e) {
    throw new LaneError(`The YouTube lane API could not be reached: ${e.message}`, { unreachable: true })
  }
  const body = await readJson(res, '/auth/guest')
  if (!body?.token) throw new LaneError('The guest sign-in answered without a token.')
  sessionStorage.setItem(KEY, body.token)
  return body.token
}

async function request(path, { auth = false, params } = {}) {
  if (!laneConfigured) throw new LaneError('YT_LANE_URL is not set.', { unreachable: true })
  const qs = params ? `?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null))}` : ''
  const go = async (token) => {
    let res
    try {
      res = await fetch(`${BASE}${path}${qs}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
    } catch (e) {
      throw new LaneError(`The YouTube lane API could not be reached: ${e.message}`, { unreachable: true })
    }
    return res
  }
  let res = await go(auth ? await guestToken() : null)
  if (auth && res.status === 401) res = await go(await guestToken(true))   // a kept token expired
  return readJson(res, path)
}

export const listArticles = (params) => request('/user-app/feeds/articles', { params })
export const getArticle = (id) => request(`/user-app/feeds/articles/${encodeURIComponent(id)}`, { auth: true })
export const relatedArticles = (id) => request(`/user-app/feeds/articles/${encodeURIComponent(id)}/related`, { params: { limit: 6 } })
export const listTopics = () => request('/user-app/system-topics/', { auth: true })

/**
 * ADMIN READS (youtube_lane/port/lane_admin.py, ours): plain GETs in READ ONLY
 * transactions, mounted only by the localhost launcher serve_read_only.py.
 * Nothing here changes a status; approvals stay with port/article_review.py.
 */
export const laneOverview = () => request('/lane-admin/overview')
export const laneVideos = (params) => request('/lane-admin/videos', { params })
export const laneChannels = (params) => request('/lane-admin/channels', { params })
export const laneArticles = (params) => request('/lane-admin/articles', { params })
export const laneBrowser = () => request('/lane-admin/browser')
export const laneTrustList = () => request('/lane-admin/trust-list')
export const laneFeeds = () => request('/lane-admin/feeds')
export const laneFeedPosts = (params) => request('/lane-admin/feed-posts', { params })
