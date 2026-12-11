import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { getArticle, laneConfigured, listArticles, listTopics, relatedArticles } from './api'
import { ArticleBody, headingsOf } from './markdown'
import '../styles/yt-reader.css'

/**
 * ADMIN -> YOUTUBE LANE -> READER (2026-12-11, local branch feat/youtube-lane-build).
 *
 * The approved articles as a reader would see them, read from the YouTube
 * lane's own API (youtube_lane/, the team's readers' routes). Nothing here
 * writes: approving stays in port/article_review.py. Only 'completed' articles
 * come back, and the routes filter on that themselves.
 *
 * IT LOOKS LIKE THE PUBLIC BLOGS PAGES (anooj, 2026-12-11: "make the reader
 * look like public blogs pages"), and does so with their own classes from
 * board.css (`.essay`, `es-*`, `bl-*`), not a copy of them: the list is the
 * Blogs index (board/views.js vBlogs), an article is a blog post (vPost), so a
 * change to the blog look reaches this page too. yt-reader.css holds only what
 * the blog pages have no class for (the filters, the video poster) and the fit
 * inside Admin.
 *
 * The state lives in the URL beside Admin's `p` and `s`: `a` an open article,
 * `q` the search, `cat` a category slug, `topic` a topic slug, `sort` the
 * order, `pg` the page.
 */

const PAGE = 10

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
  date: 'newest video first',
  relevance: 'the team’s trending blend for a guest: views, reader engagement and recency, weighted by channel trust',
  view_count: 'most YouTube views first',
  channel_score: 'highest channel score in the lane first, then newest',
  subscriber_count: 'largest channel by estimated subscribers first, then newest',
}

// A feed category's slug from its name, as feed_categories spells them
// ("AI Research" -> "ai-research"). Checked, not trusted: see the mismatch guard.
const slugOf = (name) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
// The stored thumbnail, else YouTube's own; covers are cropped to 16:9 in CSS,
// which also takes off the black bars of YouTube's 4:3 `hqdefault`.
const thumb = (a) => a.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(a.yt_video_id)}/hqdefault.jpg`
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : null)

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

/** The blog pages' notice box (`es-draft`), for every error and for the unset address. */
function LaneError({ err }) {
  return (
    <div className="es-draft" role="alert">
      <b>Could not read the YouTube lane.</b> {err.message}
      {err.unreachable && (
        <>
          {' '}Start its API for reading with <code>youtube_lane/port/serve_read_only.py 8010</code> (with
          {' '}<code>API_AUTH_DISABLED=false</code>); plain uvicorn also starts the team’s scheduled jobs. Then set
          {' '}<code>YT_LANE_URL</code> in the repo’s .env to its address and restart the web dev server.
        </>
      )}
    </div>
  )
}

export default function ReaderPanel() {
  const [params, setParams] = useSearchParams()
  // Keep Admin's own `p` and `s`; drop a value set to '' or null.
  const withChanges = (changes) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v === '' || v == null) next.delete(k)
      else next.set(k, v)
    }
    return next
  }
  const update = (changes, opts) => setParams(withChanges(changes), opts)
  const hrefWith = (changes) => `?${withChanges(changes)}`

  const id = params.get('a')
  return (
    <div className="essay ytr-essay">
      <div className="es-wrap">
        {!laneConfigured ? (
          <div className="es-draft">
            <b>No address for the YouTube lane.</b> <code>YT_LANE_URL</code> is not set, so this page cannot read the
            {' '}lane’s API. Put its address in the repo’s .env and restart the web dev server.
          </div>
        ) : id
          ? <ArticleView id={id} back={hrefWith({ a: null })} hrefWith={hrefWith} />
          : <ArticleList params={params} update={update} hrefWith={hrefWith} />}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ list */

function ArticleList({ params, update, hrefWith }) {
  const q = params.get('q') || ''
  const cat = params.get('cat') || ''
  const topic = params.get('topic') || ''
  const sort = SORTS.some(([v]) => v === params.get('sort')) ? params.get('sort') : 'date'
  const page = Math.max(1, parseInt(params.get('pg') || '1', 10) || 1)
  // Any filter change starts again at page 1.
  const refine = (changes) => update({ ...changes, pg: null }, { replace: true })

  // The search box types into local state; the URL follows after a pause.
  const [draft, setDraft] = useState(q)
  useEffect(() => setDraft(q), [q])
  useEffect(() => {
    if (draft.trim() === q) return undefined
    const t = setTimeout(() => refine({ q: draft.trim() }), 350)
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
  const everything = facets.data?.total ?? null

  const topics = useLoad(() => listTopics(), [])

  const list = useLoad(
    () => listArticles({ search: q, category: cat, system_topic_slug: topic, sort_by: sort, limit: PAGE, offset: (page - 1) * PAGE }),
    [q, cat, topic, sort, page],
  )
  const items = list.data?.items || []
  const total = list.data?.total ?? null
  const pages = total ? Math.max(1, Math.ceil(total / PAGE)) : 1
  const filtered = Boolean(q || cat || topic)
  const clear = () => { setDraft(''); refine({ q: null, cat: null, topic: null }) }

  // RULE 12: a category the facets counted must not quietly come back empty.
  // If the slug guessed from its name is not the lane's slug, the filter
  // matches nothing, and an empty list would read as "no such articles".
  const catInfo = cats.find((c) => c.slug === cat)
  const mismatch = !list.loading && !list.err && total === 0 && catInfo && !q && !topic

  return (
    <>
      <header className="es-hub">
        <h2 className="ytr-h1">Long-form talks, written up</h2>
        <p className="es-dek">
          Articles written from long-form YouTube talks, interviews and walkthroughs about AI: what was said and by
          whom, with the speakers’ own words quoted.
        </p>
      </header>

      <div className="es-draft">
        <b>Approved in the YouTube lane, not published anywhere.</b> Written by a language model from each video’s
        {' '}captions, and read and approved by a person before it appears here; this page shows approved articles
        {' '}only. The lane does not check quotes against the captions in code: the 23 approved on 11 December 2026
        {' '}were checked by script before approval. Approve and reject with <code>port/article_review.py</code>.
      </div>

      <div className="ytr-tools">
        <div className="ytr-controls">
          <label className="ytr-search">
            <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
              <circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" strokeWidth="1.6" />
              <path d="M11 11l3.5 3.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
            <span className="sr-only">Search articles</span>
            <input type="search" placeholder="Search titles and text" value={draft}
                   onChange={(e) => setDraft(e.target.value)} />
          </label>
          <label className="ytr-sort">
            <span>Order</span>
            <select value={sort} onChange={(e) => refine({ sort: e.target.value === 'date' ? null : e.target.value })}>
              {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
        </div>

        <div className="ytr-filter" role="group" aria-label="Category">
          <span className="ytr-filter-l">Category</span>
          <div className="es-tags ytr-pills">
            <button type="button" className="es-tag" aria-pressed={!cat} onClick={() => refine({ cat: null })}>
              All{everything != null && <span className="n">{everything}</span>}
            </button>
            {cats.map((c) => (
              <button key={c.slug} type="button" className="es-tag" aria-pressed={cat === c.slug}
                      onClick={() => refine({ cat: cat === c.slug ? null : c.slug })}>
                {c.name}<span className="n">{c.count}</span>
              </button>
            ))}
          </div>
        </div>
        {facets.err && <p className="es-empty">Categories could not be read: {facets.err.message}</p>}
        {facetsPartial && (
          <p className="es-empty">Category counts are over the newest {facets.data.items.length} of {facets.data.total} articles.</p>
        )}

        <div className="ytr-filter" role="group" aria-label="Topic">
          <span className="ytr-filter-l">Topic</span>
          <div className="es-tags ytr-pills">
            <button type="button" className="es-tag" aria-pressed={!topic} onClick={() => refine({ topic: null })}>Any</button>
            {(topics.data?.items || []).filter((t) => t.active).map((t) => (
              <button key={t.slug} type="button" className="es-tag" aria-pressed={topic === t.slug}
                      title={t.description || undefined}
                      onClick={() => refine({ topic: topic === t.slug ? null : t.slug })}>
                {t.name}
              </button>
            ))}
          </div>
        </div>
        {topics.err && <p className="es-empty">Topics could not be read: {topics.err.message}</p>}

        <p className="ytr-count" aria-live="polite">
          {total != null && !list.err && <span>{total} {total === 1 ? 'article' : 'articles'}{filtered ? ' match' : ''}, {SORT_HELP[sort]}</span>}
          {filtered && <button type="button" className="bl-more ytr-clear" onClick={clear}>Clear filters</button>}
        </p>
      </div>

      {list.err && <LaneError err={list.err} />}
      {mismatch && (
        <div className="es-draft" role="alert">
          <b>This empty list is wrong, not a finding.</b> {catInfo.count} approved{' '}
          {catInfo.count === 1 ? 'article carries' : 'articles carry'} “{catInfo.name}”, and filtering on{' '}
          <code>{cat}</code> returned none: the category’s slug in the lane is not the one this page derived from its name.
        </div>
      )}

      {list.loading && !items.length && (
        <div className="bl-list" aria-busy="true">
          {[0, 1].map((n) => (
            <div key={n} className="bl-post">
              <span className="skel" style={{ height: 30, width: '75%' }} />
              <span className="skel" style={{ height: 14, width: '35%' }} />
              <span className="skel ytr-cover-skel" />
            </div>
          ))}
        </div>
      )}

      {!list.loading && !list.err && !mismatch && total === 0 && (
        <div className="bl-list">
          <p className="es-empty">{filtered ? 'No approved article matches these filters.' : 'No article is approved yet.'}</p>
          {filtered && <button type="button" className="bl-more ytr-clear" onClick={clear}>Clear filters &rarr;</button>}
        </div>
      )}

      {items.length > 0 && (
        <div className={`bl-list${list.loading ? ' ytr-stale' : ''}`}>
          {items.map((a) => <Post key={a.article_id} a={a} href={hrefWith({ a: a.article_id })} />)}
        </div>
      )}

      {pages > 1 && (
        <nav className="bl-pager" aria-label="More articles">
          {page > 1 ? <Link to={hrefWith({ pg: page - 1 > 1 ? page - 1 : null })}>&larr; Newer</Link> : <span />}
          <span className="bl-pg">Page {page} of {pages}</span>
          {page < pages ? <Link to={hrefWith({ pg: page + 1 })}>Older &rarr;</Link> : <span />}
        </nav>
      )}
    </>
  )
}

/** One entry, as the Blogs index draws a post (views.js vBlogs). */
function Post({ a, href }) {
  const kind = (a.categories || [])[0] || 'Video'
  return (
    <article className="bl-post">
      <h3 className="bl-title"><Link to={href}>{a.title}</Link></h3>
      <div className="bl-by">
        <span className="bl-kind">{kind}</span>
        {a.channel_name && <span>{a.channel_name}</span>}
        {a.published_at && <span>{day(a.published_at)}</span>}
      </div>
      <Link className="bl-fig ytr-cover" to={href} tabIndex={-1} aria-hidden="true">
        <img src={thumb(a)} alt="" loading="lazy" decoding="async" />
      </Link>
      {a.summary && <p className="bl-ex">{a.summary}</p>}
      <Link className="bl-more" to={href}>Continue reading &rarr;</Link>
    </article>
  )
}

/* --------------------------------------------------------------- article */

function ArticleView({ id, back, hrefWith }) {
  const art = useLoad(() => getArticle(id), [id])
  const rel = useLoad(() => relatedArticles(id), [id])
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setPlaying(false) }, [id])

  const a = art.data
  const toc = useMemo(() => headingsOf(a?.body), [a])
  // "On this page" scrolls the pane Admin reads in, and leaves the URL alone.
  const jump = (e, hid) => {
    e.preventDefault()
    document.getElementById(hid)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <>
      <div className="es-crumb"><Link to={back}>All articles</Link></div>

      {art.err && (art.err.status === 404
        ? <div className="es-draft"><b>No approved article has id {id}.</b> It may be waiting for approval, or it was rejected.</div>
        : <LaneError err={art.err} />)}

      {art.loading && (
        <div className="es-hero" aria-busy="true">
          <span className="skel" style={{ height: 14, width: 120, display: 'block' }} />
          <span className="skel" style={{ height: 52, width: '85%', display: 'block', margin: '14px 0' }} />
          <span className="skel" style={{ height: 22, width: '70%', display: 'block' }} />
        </div>
      )}

      {a && (
        <>
          <header className="es-hero">
            <div className="es-kicker">{(a.categories || [])[0] || 'Video'}</div>
            <h2 className="ytr-h1">{a.title}</h2>
            {a.summary && <p className="es-dek">{a.summary}</p>}
            <div className="es-byline">
              {a.channel_name && <span>{a.channel_name}</span>}
              {a.published_at && <span>Video of {day(a.published_at)}</span>}
              {a.estimated_read_time_minutes > 0 && <span>~{a.estimated_read_time_minutes} min read</span>}
            </div>
            {(a.tags || []).length > 0 && (
              <div className="es-tags">{a.tags.map((t) => <span key={t} className="es-tag">{t}</span>)}</div>
            )}
          </header>

          <div className="es-layout">
            <article className="es-article">
              {/* THE COVER IS THE VIDEO, loaded only when asked for, from the
                  no-cookie host. The thumbnail is YouTube's, so it says so. */}
              <figure className="es-fig es-fig-image es-cover ytr-video-fig">
                {playing ? (
                  <iframe className="ytr-video" title={`Video: ${a.title}`}
                          src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(a.yt_video_id)}?autoplay=1&rel=0`}
                          allow="autoplay; encrypted-media; picture-in-picture" allowFullScreen />
                ) : (
                  <button type="button" className="ytr-video ytr-poster" onClick={() => setPlaying(true)}>
                    <img src={thumb(a)} alt="" />
                    <span className="ytr-play">
                      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 1.5v11l9-5.5z" fill="currentColor" /></svg>
                      Play the video
                    </span>
                  </button>
                )}
                <figcaption>
                  {a.channel_name ? `${a.channel_name} on YouTube. ` : 'On YouTube. '}
                  <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`} target="_blank" rel="noopener noreferrer">
                    Watch on YouTube
                  </a>
                  {' '}<span className="es-ai">Thumbnail from YouTube</span>
                </figcaption>
              </figure>

              <div className="es-mode">
                {a.estimated_read_time_minutes > 0 && <span className="es-readtime">{a.estimated_read_time_minutes} min read</span>}
                <p>
                  {a.source === 'srt' ? 'Written from the video’s captions. ' : 'Written from the video’s transcript. '}
                  Boxed lines are quoted from the video.
                </p>
              </div>

              <ArticleBody text={a.body} />

              <footer className="es-foot">
                <p>
                  Written by a language model from {a.source === 'srt' ? 'the video’s captions' : 'the video’s transcript'},
                  {' '}then read and approved by a person in the YouTube lane{a.updated_at ? `; last changed ${day(a.updated_at)}` : ''}.
                  {' '}The lane does not check quotes against the captions in code.
                </p>
                <p>Approved in the lane; not published anywhere.</p>
              </footer>
            </article>

            <aside className="es-side">
              {toc.length > 0 && (
                <div className="es-scard">
                  <div className="lbl">On this page</div>
                  <ol>{toc.map((h) => <li key={h.id}><a href={`#${h.id}`} onClick={(e) => jump(e, h.id)}>{h.label}</a></li>)}</ol>
                </div>
              )}
              {(a.key_takeaways || []).length > 0 && (
                <div className="es-scard">
                  <div className="lbl">Key takeaways</div>
                  <ul className="dec">{a.key_takeaways.map((t, i) => <li key={i}>{t}</li>)}</ul>
                </div>
              )}
              <Related rel={rel} channel={a.channel_name} hasSpeakers={(a.speakers || []).length > 0} hrefWith={hrefWith} />
            </aside>
          </div>
        </>
      )}
    </>
  )
}

/** "Continue reading", as a post's side card draws it, from the lane's three rails. */
function Related({ rel, channel, hasSpeakers, hrefWith }) {
  if (rel.loading) return <div className="es-scard"><div className="lbl">Continue reading</div><span className="skel" style={{ height: 90, display: 'block', marginTop: 10 }} /></div>
  if (rel.err) return <div className="es-scard"><div className="lbl">Continue reading</div><p className="es-empty">Related articles could not be read: {rel.err.message}</p></div>
  const d = rel.data || {}
  const seen = new Set()
  const rows = [
    ...(d.more_from_channel || []).map((r) => [r, channel ? `more from ${channel}` : 'same channel']),
    ...(d.from_same_speakers || []).map((r) => [r, 'same speakers']),
    ...(d.similar_topics || []).map((r) => [r, 'similar topics']),
  ].filter(([r]) => !seen.has(r.article_id) && seen.add(r.article_id))
  return (
    <div className="es-scard">
      <div className="lbl">Continue reading</div>
      {rows.length === 0 && <p className="es-empty">No other approved article shares this one’s channel or topics.</p>}
      {rows.map(([r, why]) => (
        <Link key={r.article_id} className="es-rel" to={hrefWith({ a: r.article_id })}>
          {r.title}<span className="es-rel-why"> · {why}</span>
        </Link>
      ))}
      {/* Silence is not a finding (rule 4): say why one kind is missing. */}
      {(d.from_same_speakers || []).length === 0 && (
        <p className="ytr-side-note">
          {hasSpeakers ? 'No other approved article names these speakers.'
            : 'None by the same speakers: speakers come from the audio step, which is not built yet.'}
        </p>
      )}
    </div>
  )
}
