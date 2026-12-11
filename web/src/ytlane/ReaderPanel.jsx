import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Notice } from '../components/ui'
import { IconAlert, IconExternal, IconSearch } from '../components/Icons'
import { getArticle, laneConfigured, listArticles, listTopics, relatedArticles } from './api'
import { ArticleBody } from './markdown'
import '../styles/yt-reader.css'

/**
 * ADMIN -> YOUTUBE LANE -> READER (2026-12-11, local branch feat/youtube-lane-build).
 *
 * The approved articles as a reader would see them, read from the YouTube
 * lane's own API (youtube_lane/, the team's readers' routes). Nothing here
 * writes: approving stays in port/article_review.py. Only 'completed' articles
 * come back, and the routes filter on that themselves.
 *
 * The state lives in the URL beside `p` and `s`, like every Admin section:
 * `a` an open article, `q` the search, `cat` a category slug, `topic` a topic
 * slug, `sort` the order.
 */

const PAGE = 20

// The team's sort names, said as what they order by (user_articles.py, list_articles).
// `popularity` is left out: today it orders exactly as `view_count` does.
const SORTS = [
  ['date', 'Newest'],
  ['relevance', 'Trending'],
  ['view_count', 'Most viewed on YouTube'],
  ['channel_score', 'Channel score'],
  ['subscriber_count', 'Largest channel'],
]
const SORT_HELP = {
  date: 'By the video’s upload date, newest first.',
  relevance: 'For a guest, the team’s trending blend: views, reader engagement and recency, weighted by channel trust.',
  view_count: 'By the video’s YouTube view count.',
  channel_score: 'By the channel’s score in the lane, then newest.',
  subscriber_count: 'By the channel’s estimated subscribers, then newest.',
}

// A feed category's slug from its name, as feed_categories spells them
// ("AI Research" -> "ai-research"). Checked, not trusted: see the mismatch guard.
const slugOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
const thumb = (a) => a.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(a.yt_video_id)}/hqdefault.jpg`
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : null)

/** Read once, and again when `deps` change; `{data, err, loading}`. */
function useLoad(fn, deps) {
  const [st, setSt] = useState({ data: null, err: null, loading: true })
  useEffect(() => {
    let alive = true
    setSt((s) => ({ ...s, loading: true, err: null }))
    fn().then((data) => alive && setSt({ data, err: null, loading: false }))
      .catch((err) => alive && setSt({ data: null, err, loading: false }))
    return () => { alive = false }
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  return st
}

function LaneError({ err }) {
  return (
    <Notice icon={<IconAlert />}>
      <span>{err.message}</span>
      {err.unreachable && (
        <span className="ytr-help">
          {' '}Start the lane API for reading with <code>youtube_lane/port/serve_read_only.py 8010</code> (with
          {' '}<code>API_AUTH_DISABLED=false</code>). Plain uvicorn also starts the team’s scheduled jobs. Then set
          {' '}<code>YT_LANE_URL</code> in the repo’s .env to its address and restart the web dev server.
        </span>
      )}
    </Notice>
  )
}

export default function ReaderPanel() {
  const [params, setParams] = useSearchParams()
  // Keep Admin's own `p` and `s`; drop a value set to '' or null.
  const update = (changes, opts) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === '' || v == null) next.delete(k)
      else next.set(k, v)
    }
    setParams(next, opts)
  }
  const hrefWith = (changes) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === '' || v == null) next.delete(k)
      else next.set(k, v)
    }
    return `?${next}`
  }

  if (!laneConfigured) {
    return (
      <section className="card stack stack-2">
        <h2 className="ytr-h">Reader</h2>
        <Notice icon={<IconAlert />}>
          <span>
            <code>YT_LANE_URL</code> is not set, so this page has no address for the YouTube lane’s API. Put the
            {' '}lane API’s address in the repo’s .env (for example the port you start it on) and restart the web dev server.
          </span>
        </Notice>
      </section>
    )
  }

  const id = params.get('a')
  return id
    ? <ArticleView id={id} back={hrefWith({ a: null })} hrefWith={hrefWith} />
    : <ArticleList params={params} update={update} hrefWith={hrefWith} />
}

/* ------------------------------------------------------------------ list */

function ArticleList({ params, update, hrefWith }) {
  const q = params.get('q') || ''
  const cat = params.get('cat') || ''
  const topic = params.get('topic') || ''
  const sort = SORTS.some(([v]) => v === params.get('sort')) ? params.get('sort') : 'date'

  // The search box types into local state; the URL follows after a pause.
  const [draft, setDraft] = useState(q)
  useEffect(() => setDraft(q), [q])
  useEffect(() => {
    if (draft.trim() === q) return undefined
    const t = setTimeout(() => update({ q: draft.trim() }, { replace: true }), 350)
    return () => clearTimeout(t)
  }, [draft]) // eslint-disable-line react-hooks/exhaustive-deps

  // CATEGORIES COME FROM THE ARTICLES. The team's reader reads its list from
  // GET /user-app/feeds, in a router not ported (it imports their AI query
  // modules). So the chips are the categories approved articles carry, counted.
  const facets = useLoad(() => listArticles({ limit: 100 }), [])
  const cats = useMemo(() => {
    const n = new Map()
    for (const a of facets.data?.items || []) for (const c of a.categories || []) n.set(c, (n.get(c) || 0) + 1)
    return [...n.entries()].sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0]))
      .map(([name, count]) => ({ name, slug: slugOf(name), count }))
  }, [facets.data])
  const facetsPartial = facets.data && facets.data.total > facets.data.items.length

  const topics = useLoad(() => listTopics(), [])

  const [pages, setPages] = useState(1)
  useEffect(() => setPages(1), [q, cat, topic, sort])
  const list = useLoad(
    () => listArticles({ search: q, category: cat, system_topic_slug: topic, sort_by: sort, limit: PAGE * pages, offset: 0 }),
    [q, cat, topic, sort, pages],
  )
  const items = list.data?.items || []
  const total = list.data?.total ?? null
  const filtered = Boolean(q || cat || topic)

  // RULE 12: a category the facets counted must not quietly come back empty.
  // If the slug guessed from its name is not the lane's slug, the filter
  // matches nothing, and an empty list would read as "no such articles".
  const catInfo = cats.find((c) => c.slug === cat)
  const mismatch = !list.loading && !list.err && total === 0 && catInfo && !q && !topic

  return (
    <section className="stack stack-3 ytr">
      <p className="ytr-intro muted">
        Approved articles as readers get them, from the YouTube lane’s API. Read only; approve and reject with
        {' '}<code>port/article_review.py</code>.
      </p>

      <div className="ytr-controls">
        <label className="ytr-search">
          <IconSearch width={14} height={14} aria-hidden="true" />
          <span className="sr-only">Search articles</span>
          <input type="search" placeholder="Search titles and text" value={draft}
                 onChange={(e) => setDraft(e.target.value)} />
        </label>
        <label className="ytr-sort">
          <span className="label">Order</span>
          <select value={sort} onChange={(e) => update({ sort: e.target.value === 'date' ? null : e.target.value }, { replace: true })}>
            {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      </div>
      <p className="ytr-sort-help dim">{SORT_HELP[sort]}</p>

      <div className="ytr-filter" role="group" aria-label="Category">
        <span className="label ytr-filter-l">Category</span>
        <div className="ytr-chips">
          <button type="button" className={`chip${cat ? '' : ' chip-on'}`} aria-pressed={!cat}
                  onClick={() => update({ cat: null }, { replace: true })}>All</button>
          {facets.loading && <span className="skel ytr-chip-skel" />}
          {cats.map((c) => (
            <button key={c.slug} type="button" className={`chip${cat === c.slug ? ' chip-on' : ''}`}
                    aria-pressed={cat === c.slug}
                    onClick={() => update({ cat: cat === c.slug ? null : c.slug }, { replace: true })}>
              {c.name}<span className="x">{c.count}</span>
            </button>
          ))}
        </div>
      </div>
      {facets.err && <p className="dim ytr-small">Categories could not be read: {facets.err.message}</p>}
      {facetsPartial && (
        <p className="dim ytr-small">
          Category counts are over the newest {facets.data.items.length} of {facets.data.total} articles.
        </p>
      )}

      <div className="ytr-filter" role="group" aria-label="Topic">
        <span className="label ytr-filter-l">Topic</span>
        <div className="ytr-chips">
          <button type="button" className={`chip${topic ? '' : ' chip-on'}`} aria-pressed={!topic}
                  onClick={() => update({ topic: null }, { replace: true })}>Any</button>
          {topics.loading && <span className="skel ytr-chip-skel" />}
          {(topics.data?.items || []).filter((t) => t.active).map((t) => (
            <button key={t.slug} type="button" className={`chip${topic === t.slug ? ' chip-on' : ''}`}
                    aria-pressed={topic === t.slug} title={t.description || undefined}
                    onClick={() => update({ topic: topic === t.slug ? null : t.slug }, { replace: true })}>
              {t.name}
            </button>
          ))}
        </div>
      </div>
      {topics.err && <p className="dim ytr-small">Topics could not be read: {topics.err.message}</p>}

      <div className="ytr-count" aria-live="polite">
        {total != null && !list.err && (
          <span>{total} {total === 1 ? 'article' : 'articles'}{filtered ? ' match' : ''}</span>
        )}
        {filtered && (
          <button type="button" className="btn btn-quiet"
                  onClick={() => { setDraft(''); update({ q: null, cat: null, topic: null }, { replace: true }) }}>
            Clear filters
          </button>
        )}
      </div>

      {list.err && <LaneError err={list.err} />}
      {mismatch && (
        <Notice icon={<IconAlert />}>
          <span>
            {catInfo.count} approved {catInfo.count === 1 ? 'article carries' : 'articles carry'} “{catInfo.name}”, and
            {' '}filtering on <code>{cat}</code> returned none. The category’s slug in the lane is not the one this page
            {' '}derived from its name, so this empty list is wrong, not a finding.
          </span>
        </Notice>
      )}

      {list.loading && !items.length && (
        <ul className="ytr-list" aria-busy="true">
          {[0, 1, 2, 3].map((n) => (
            <li key={n} className="ytr-row ytr-row-skel">
              <span className="skel ytr-thumb" />
              <span className="stack stack-1" style={{ flex: 1 }}>
                <span className="skel" style={{ height: 18, width: '70%' }} />
                <span className="skel" style={{ height: 14, width: '95%' }} />
                <span className="skel" style={{ height: 12, width: '40%' }} />
              </span>
            </li>
          ))}
        </ul>
      )}

      {!list.loading && !list.err && !mismatch && total === 0 && (
        <div className="card ytr-empty">
          <p>{filtered ? 'No approved article matches these filters.' : 'No article is approved yet.'}</p>
          {filtered
            ? <button type="button" className="btn btn-ghost"
                      onClick={() => { setDraft(''); update({ q: null, cat: null, topic: null }, { replace: true }) }}>Clear filters</button>
            : <p className="dim">Articles appear here once approved with <code>port/article_review.py</code>.</p>}
        </div>
      )}

      {items.length > 0 && (
        <ul className="ytr-list">
          {items.map((a) => <Row key={a.article_id} a={a} href={hrefWith({ a: a.article_id })} />)}
        </ul>
      )}

      {total != null && items.length < total && (
        <div className="ytr-more">
          <button type="button" className="btn btn-ghost" disabled={list.loading} onClick={() => setPages((p) => p + 1)}>
            {list.loading ? 'Loading…' : `Show more (${total - items.length} left)`}
          </button>
        </div>
      )}
    </section>
  )
}

function Row({ a, href }) {
  const meta = [a.channel_name, day(a.published_at)].filter(Boolean)
  return (
    <li>
      <Link to={href} className="ytr-row">
        <img className="ytr-thumb" src={thumb(a)} alt="" loading="lazy" width="160" height="90" />
        <span className="ytr-row-text">
          <span className="ytr-row-title">{a.title}</span>
          {a.summary && <span className="ytr-row-sum">{a.summary}</span>}
          <span className="ytr-row-meta">
            {meta.join(' · ')}
            {(a.categories || []).map((c) => <span key={c} className="ytr-tag">{c}</span>)}
          </span>
        </span>
      </Link>
    </li>
  )
}

/* --------------------------------------------------------------- article */

function ArticleView({ id, back, hrefWith }) {
  const art = useLoad(() => getArticle(id), [id])
  const rel = useLoad(() => relatedArticles(id), [id])
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setPlaying(false); window.scrollTo?.({ top: 0 }) }, [id])

  const a = art.data
  return (
    <section className="stack stack-3 ytr">
      <Link to={back} className="btn btn-quiet ytr-back">Back to articles</Link>

      {art.err && (art.err.status === 404
        ? <Notice icon={<IconAlert />}><span>No approved article has id {id}. It may not be approved, or it was rejected.</span></Notice>
        : <LaneError err={art.err} />)}

      {art.loading && (
        <div className="ytr-article stack stack-2" aria-busy="true">
          <span className="skel" style={{ height: 34, width: '80%' }} />
          <span className="skel" style={{ height: 18, width: '95%' }} />
          <span className="skel ytr-video" />
        </div>
      )}

      {a && (
        <article className="ytr-article">
          <header className="ytr-head">
            {(a.categories || []).length > 0 && (
              <div className="ytr-chips">
                {a.categories.map((c) => (
                  <Link key={c} className="chip" to={hrefWith({ a: null, cat: slugOf(c), q: null, topic: null })}>{c}</Link>
                ))}
              </div>
            )}
            <h2 className="ytr-title">{a.title}</h2>
            {a.summary && <p className="ytr-lede">{a.summary}</p>}
            <p className="ytr-meta">
              {[a.channel_name, day(a.published_at),
                a.estimated_read_time_minutes ? `${a.estimated_read_time_minutes} min read` : null,
                a.source === 'srt' ? 'Written from the video’s captions' : null].filter(Boolean).join(' · ')}
              {' · '}
              <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`} target="_blank" rel="noopener noreferrer">
                Watch on YouTube <IconExternal width={12} height={12} aria-hidden="true" />
              </a>
            </p>
          </header>

          {/* CLICK TO LOAD: YouTube's player is not fetched until asked for, and
              then from the no-cookie host. */}
          {playing ? (
            <iframe className="ytr-video" title={`Video: ${a.title}`}
                    src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(a.yt_video_id)}?autoplay=1&rel=0`}
                    allow="autoplay; encrypted-media; picture-in-picture" allowFullScreen />
          ) : (
            <button type="button" className="ytr-video ytr-poster" onClick={() => setPlaying(true)}>
              <img src={thumb(a)} alt="" />
              <span className="ytr-play">
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 1.5v11l9-5.5z" fill="currentColor" /></svg>
                Play video
              </span>
            </button>
          )}

          {(a.key_takeaways || []).length > 0 && (
            <aside className="ytr-takeaways" aria-label="Key takeaways">
              <h3>Key takeaways</h3>
              <ul>{a.key_takeaways.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </aside>
          )}

          <ArticleBody text={a.body} />

          {(a.tags || []).length > 0 && (
            <div className="ytr-tags">
              <span className="label">Tags</span>
              {a.tags.map((t) => <span key={t} className="ytr-tag">{t}</span>)}
            </div>
          )}
        </article>
      )}

      {a && <Related rel={rel} channel={a.channel_name} hasSpeakers={(a.speakers || []).length > 0} hrefWith={hrefWith} />}
    </section>
  )
}

function Related({ rel, channel, hasSpeakers, hrefWith }) {
  if (rel.loading) return <span className="skel" style={{ height: 120 }} />
  if (rel.err) return <p className="dim ytr-small">Related articles could not be read: {rel.err.message}</p>
  const d = rel.data || {}
  const rails = [
    ['more_from_channel', channel ? `More from ${channel}` : 'More from this channel'],
    ['similar_topics', 'On similar topics'],
    ['from_same_speakers', 'With the same speakers'],
  ]
  return (
    <div className="ytr-related stack stack-3">
      <h2 className="ytr-h">Related articles</h2>
      {rails.map(([key, label]) => {
        const list = d[key] || []
        if (!list.length) {
          // Silence is not a finding (rule 4): say why a rail is empty.
          const why = key === 'from_same_speakers'
            ? (hasSpeakers ? 'No other approved article names these speakers.'
              : 'No speakers are named: they come from the audio step, which is not built yet.')
            : 'None among the approved articles.'
          return (
            <div key={key} className="ytr-rail">
              <h3>{label}</h3>
              <p className="dim ytr-small">{why}</p>
            </div>
          )
        }
        return (
          <div key={key} className="ytr-rail">
            <h3>{label}</h3>
            <ul className="ytr-cards">
              {list.map((r) => (
                <li key={r.article_id}>
                  <Link to={hrefWith({ a: r.article_id })} className="ytr-card">
                    <img src={thumb(r)} alt="" loading="lazy" width="320" height="180" />
                    <span className="ytr-card-title">{r.title}</span>
                    <span className="dim ytr-small">{[r.channel_name, day(r.published_at)].filter(Boolean).join(' · ')}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
    </div>
  )
}
