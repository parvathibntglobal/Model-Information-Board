import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { getArticle, laneConfigured, listArticles, listTopics, relatedArticles } from './api'
import { ArticleBody } from './markdown'
import '../styles/yt-reader.css'

/**
 * BLOGS -> VIDEOS, LOCAL ONLY (2026-12-14, local branch feat/youtube-lane-build).
 *
 * The team's reader app, as their wireframes lay it out (team
 * docs/frontend/user-app-desktop-wireframes.html, screen "Feeds", and
 * article-detail-wireframe.png): categories, speakers and trending topics over
 * a list of videos, each line with its topics, source, length and date; a
 * video's page puts the player first, then tags, title, summary, key
 * takeaways, the article, its speakers and where it came from.
 *
 * Drawn in the Blogs pages' own look (board.css `.essay`, `es-*`), because it
 * sits under /blogs. anooj, 2026-12-14: "plan it inside blogs session for now".
 *
 * IT EXISTS ONLY WHERE THE DEV SERVER POINTS AT THE LANE (YT_LANE_URL ->
 * VITE_YT_LANE_PROXY). The deployed site has no lane, so there the address
 * goes back to /blogs and no link to it is drawn. Articles are approved in the
 * lane but not published anywhere; the page says so.
 */

const thumb = (a) => a.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(a.yt_video_id)}/hqdefault.jpg`
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : null)
const views = (n) => (n == null ? null : `${Number(n).toLocaleString('en-GB')} views`)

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

function Problem({ err }) {
  return (
    <div className="es-draft" role="alert">
      <b>Could not read the YouTube lane.</b> {err.message}
      {err.unreachable && <> Start it with <code>youtube_lane/port/serve_read_only.py 8010</code>.</>}
    </div>
  )
}

export default function VideosHub({ rest }) {
  if (!laneConfigured) return <Navigate to="/blogs" replace />
  const id = rest.startsWith('videos/') ? decodeURIComponent(rest.slice('videos/'.length)) : null
  return (
    <div className="essay ytv-page">
      <div className="es-wrap">
        {id ? <VideoArticle id={id} /> : <VideoFeed />}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ feed */

function VideoFeed() {
  const list = useLoad(() => listArticles({ limit: 100, sort_by: 'date' }), [])
  const topics = useLoad(() => listTopics(), [])
  const [cat, setCat] = useState('')
  const all = useMemo(() => list.data?.items || [], [list.data])
  const cats = useMemo(() => {
    const m = new Map()
    for (const a of all) for (const c of a.categories || []) m.set(c, (m.get(c) || 0) + 1)
    return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }, [all])
  const shown = cat ? all.filter((a) => (a.categories || []).includes(cat)) : all
  const speakers = [...new Set(all.flatMap((a) => a.speaker_names || []))]
  const topicNames = (topics.data?.items || []).filter((t) => t.active !== false).map((t) => t.name)

  return (
    <>
      <div className="es-crumb"><Link to="/blogs">All posts</Link></div>
      <header className="es-hub">
        <h1>Videos</h1>
        <p className="es-dek">Long-form talks from YouTube, each written up as an article you can read in a few minutes.</p>
      </header>
      <div className="es-draft">
        <b>Local preview.</b> Read from the YouTube lane on this machine; the deployed site does not have this page.
        {' '}Each article was written by a language model from the video’s captions and approved by a person in the lane.
      </div>

      {list.err && <Problem err={list.err} />}

      <section className="ytv-band" aria-label="Categories">
        <h2 className="ytv-h">Categories</h2>
        <div className="es-tags ytr-pills" role="group" aria-label="Filter by category">
          <button type="button" className="es-tag" aria-pressed={!cat} onClick={() => setCat('')}>
            All <span className="n">{all.length}</span>
          </button>
          {cats.map(([c, k]) => (
            <button key={c} type="button" className="es-tag" aria-pressed={cat === c} onClick={() => setCat(cat === c ? '' : c)}>
              {c} <span className="n">{k}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="ytv-band" aria-label="Speakers">
        <h2 className="ytv-h">Speakers</h2>
        {speakers.length ? (
          <div className="es-tags">{speakers.map((s) => <span key={s} className="es-tag">{s}</span>)}</div>
        ) : (
          <p className="ytv-note">No speakers yet. Who speaks in a video comes from the audio step (transcription and speaker
            {' '}separation), which is not built: articles are written from captions, which carry no names.</p>
        )}
      </section>

      <section className="ytv-band" aria-label="Trending topics">
        <h2 className="ytv-h">Trending topics</h2>
        {topics.err ? <p className="ytv-note">The topic list could not be read: {topics.err.message}</p> : (
          <>
            <div className="es-tags ytv-topics">{topicNames.map((t) => <span key={t} className="es-tag">{t}</span>)}</div>
            <p className="ytv-note">These are the lane’s {topicNames.length || ''} topics. No video is filed under one yet, so
              {' '}they do not filter: the topic step reads a video’s transcript.</p>
          </>
        )}
      </section>

      <section className="ytv-band" aria-label="Videos">
        <h2 className="ytv-h">Videos <span className="ytv-count">{shown.length}{cat ? ` in ${cat}` : ''}</span></h2>
        {list.loading && <span className="skel" style={{ height: 320, display: 'block' }} />}
        <ol className="ytv-list">
          {shown.map((a) => (
            <li key={a.article_id}>
              <Link className="ytv-card" to={`/blogs/videos/${encodeURIComponent(a.article_id)}`}>
                <img className="ytv-thumb" src={thumb(a)} alt="" loading="lazy" decoding="async" />
                <span className="ytv-body">
                  <span className="ytv-title">{a.title}</span>
                  {(a.tags || []).length > 0 && <span className="ytv-tagline">{a.tags.slice(0, 4).join(' | ')}</span>}
                  <span className="ytv-meta">
                    <span>YouTube</span>
                    {a.channel_name && <span>{a.channel_name}</span>}
                    {a.published_at && <span>{day(a.published_at)}</span>}
                    {views(a.view_count) && <span>{views(a.view_count)}</span>}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}

/* --------------------------------------------------------------- article */

function VideoArticle({ id }) {
  const art = useLoad(() => getArticle(id), [id])
  const rel = useLoad(() => relatedArticles(id), [id])
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setPlaying(false); window.scrollTo(0, 0) }, [id])
  const a = art.data
  const related = useMemo(() => {
    const d = rel.data || {}
    const seen = new Set()
    return [...(d.more_from_channel || []), ...(d.from_same_speakers || []), ...(d.similar_topics || [])]
      .filter((r) => !seen.has(r.article_id) && seen.add(r.article_id))
  }, [rel.data])

  return (
    <div className="ytv-article">
      <div className="es-crumb"><Link to="/blogs/videos">All videos</Link></div>
      {art.err && (art.err.status === 404
        ? <div className="es-draft"><b>No approved article has id {id}.</b></div>
        : <Problem err={art.err} />)}
      {art.loading && <span className="skel" style={{ height: 360, display: 'block' }} />}
      {a && (
        <>
          <figure className="ytv-video">
            {playing ? (
              <iframe title={`Video: ${a.title}`}
                src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(a.yt_video_id)}?autoplay=1&rel=0`}
                allow="autoplay; encrypted-media; picture-in-picture" allowFullScreen />
            ) : (
              <button type="button" className="ytr-poster" onClick={() => setPlaying(true)}>
                <img src={thumb(a)} alt="" />
                <span className="ytr-play">
                  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 1.5v11l9-5.5z" fill="currentColor" /></svg>
                  Play the video
                </span>
              </button>
            )}
          </figure>

          {(a.tags || []).length > 0 && <div className="ytv-tagrow">{a.tags.map((t) => <span key={t}>{t}</span>)}</div>}
          <h1>{a.title}</h1>
          {a.summary && <p className="es-dek">{a.summary}</p>}
          <div className="es-byline">
            {a.channel_name && <span>{a.channel_name}</span>}
            {a.published_at && <span>{day(a.published_at)}</span>}
            {a.estimated_read_time_minutes > 0 && <span>{a.estimated_read_time_minutes} min read</span>}
          </div>

          {(a.key_takeaways || []).length > 0 && (
            <aside className="ytv-takeaways" aria-label="Key takeaways">
              <h2>Key takeaways</h2>
              <ul>{a.key_takeaways.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </aside>
          )}

          <ArticleBody text={a.body} />

          <section className="ytv-band" aria-label="Speakers">
            <h2 className="ytv-h">Speakers</h2>
            {(a.speakers || []).length ? (
              <div className="es-tags">{a.speakers.map((s, i) => <span key={i} className="es-tag">{s.name || String(s)}</span>)}</div>
            ) : <p className="ytv-note">Not named yet: speakers come from the audio step, which is not built.</p>}
          </section>

          <p className="ytv-source">
            Source: {a.channel_hint || (a.channel_name ? `Shared on ${a.channel_name}` : 'YouTube')} ·{' '}
            <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`} target="_blank" rel="noopener noreferrer">Watch on YouTube</a>
            {' '}· Thumbnail from YouTube. Written by a language model from the video’s captions and approved by a person;
            {' '}not published anywhere.
          </p>

          {related.length > 0 && (
            <section className="ytv-band" aria-label="More videos">
              <h2 className="ytv-h">More videos</h2>
              <ul className="ytv-more">
                {related.slice(0, 6).map((r) => (
                  <li key={r.article_id}><Link to={`/blogs/videos/${encodeURIComponent(r.article_id)}`}>{r.title}</Link></li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  )
}
