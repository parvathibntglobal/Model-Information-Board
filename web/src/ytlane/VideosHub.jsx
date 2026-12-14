import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { videoArticle, videoArticles } from '../api'
import { ArticleBody } from './markdown'
import '../styles/yt-reader.css'

/**
 * BLOGS -> VIDEOS (PROPOSED 2026-12-14, anooj, feat/yt-video-articles-public).
 *
 * The YouTube lane's caption articles that a person approved in the lane, as
 * scripts/sync_yt_video_articles.py copied them into the board's own table
 * (judge/video_articles.py, /video-articles). This page reads the board only,
 * never the lane, so it is the same on the deployed site and on a dev server.
 *
 * Laid out like the team's reader app (their wireframes, screen "Feeds", and the
 * article-detail wireframe): categories and topics over a list of videos; a
 * video's page puts the player first, then tags, title, summary, key takeaways,
 * the article and where it came from. Drawn in the Blogs pages' own look
 * (board.css `.essay`, `es-*`), because it sits under /blogs.
 *
 * No speakers section: who speaks comes from the lane's audio step, which is not
 * built, and the captions carry no names.
 */

const thumb = (a) => a.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(a.yt_video_id)}/hqdefault.jpg`
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : null)
// Words counted in the body, at 230 a minute: the blog posts' own rate (board/views.js).
const readMinutes = (body) => Math.max(1, Math.round((body || '').split(/\s+/).filter(Boolean).length / 230))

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

const HOW_MADE = 'Each article was written by a language model from the video’s captions. Code checked only that every '
  + 'quoted passage appears word for word in those captions. The rest of the text, including who said what, was checked '
  + 'by the person who approved the article before it was published here.'

export default function VideosHub({ rest }) {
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

function counted(all, key) {
  const m = new Map()
  for (const a of all) for (const c of a[key] || []) m.set(c, (m.get(c) || 0) + 1)
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

function Pills({ label, items, value, onChange, total }) {
  return (
    <div className="es-tags ytr-pills" role="group" aria-label={label}>
      <button type="button" className="es-tag" aria-pressed={!value} onClick={() => onChange('')}>
        All <span className="n">{total}</span>
      </button>
      {items.map(([c, k]) => (
        <button key={c} type="button" className="es-tag" aria-pressed={value === c} onClick={() => onChange(value === c ? '' : c)}>
          {c} <span className="n">{k}</span>
        </button>
      ))}
    </div>
  )
}

function VideoFeed() {
  const list = useLoad(() => videoArticles(), [])
  const [cat, setCat] = useState('')
  const [topic, setTopic] = useState('')
  const all = useMemo(() => list.data?.articles || [], [list.data])
  const cats = useMemo(() => counted(all, 'categories'), [all])
  const topics = useMemo(() => counted(all, 'topics'), [all])
  const shown = all.filter((a) => (!cat || (a.categories || []).includes(cat)) && (!topic || (a.topics || []).includes(topic)))
  const reason = list.data?.reason

  return (
    <>
      <div className="es-crumb"><Link to="/blogs">All posts</Link></div>
      <header className="es-hub">
        <h1>Videos</h1>
        <p className="es-dek">Long-form talks from YouTube, each written up as an article you can read in a few minutes.</p>
      </header>
      <p className="ytv-note">{HOW_MADE}</p>

      {list.err && <div className="es-draft" role="alert"><b>The videos could not be read.</b> {list.err.message}</div>}
      {reason && <div className="es-draft" role="alert"><b>No videos are shown.</b> {reason}</div>}

      {cats.length > 0 && (
        <section className="ytv-band" aria-label="Categories">
          <h2 className="ytv-h">Categories</h2>
          <Pills label="Filter by category" items={cats} value={cat} onChange={setCat} total={all.length} />
        </section>
      )}
      {topics.length > 0 && (
        <section className="ytv-band" aria-label="Topics">
          <h2 className="ytv-h">Topics</h2>
          <Pills label="Filter by topic" items={topics} value={topic} onChange={setTopic} total={all.length} />
        </section>
      )}

      <section className="ytv-band" aria-label="Videos">
        <h2 className="ytv-h">
          Videos <span className="ytv-count">{shown.length}{cat ? ` in ${cat}` : ''}{topic ? ` on ${topic}` : ''}</span>
        </h2>
        {list.loading && <span className="skel" style={{ height: 320, display: 'block' }} />}
        {!list.loading && !list.err && !reason && all.length === 0 && (
          <p className="ytv-note">No video article has been approved and published yet.</p>
        )}
        <ol className="ytv-list">
          {shown.map((a) => <VideoCard key={a.article_id} a={a} />)}
        </ol>
      </section>
    </>
  )
}

function VideoCard({ a }) {
  return (
    <li>
      <Link className="ytv-card" to={`/blogs/videos/${encodeURIComponent(a.article_id)}`}>
        <img className="ytv-thumb" src={thumb(a)} alt="" loading="lazy" decoding="async" />
        <span className="ytv-body">
          <span className="ytv-title">{a.title}</span>
          {(a.tags || []).length > 0 && <span className="ytv-tagline">{a.tags.slice(0, 4).join(' | ')}</span>}
          <span className="ytv-meta">
            <span>YouTube</span>
            {a.channel_name && <span>{a.channel_name}</span>}
            {a.video_published_at && <span>{day(a.video_published_at)}</span>}
          </span>
        </span>
      </Link>
    </li>
  )
}

/* --------------------------------------------------------------- article */

function VideoArticle({ id }) {
  const art = useLoad(() => videoArticle(id), [id])
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setPlaying(false); window.scrollTo(0, 0) }, [id])
  const a = art.data && !art.data.withdrawn ? art.data : null
  const rel = a?.related

  return (
    <div className="ytv-article">
      <div className="es-crumb"><Link to="/blogs/videos">All videos</Link></div>
      {art.err && (art.err.status === 404 || art.err.status === 422
        ? <div className="es-draft"><b>There is no video article at this address.</b></div>
        : <div className="es-draft" role="alert"><b>This article could not be read.</b> {art.err.message}</div>)}
      {art.data?.withdrawn && <div className="es-draft"><b>This article has been withdrawn.</b></div>}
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
            {a.channel_name && (a.yt_channel_id
              ? <a className="ytv-byline-link" href={`https://www.youtube.com/channel/${encodeURIComponent(a.yt_channel_id)}`} target="_blank" rel="noopener noreferrer">{a.channel_name} on YouTube</a>
              : <span>{a.channel_name}</span>)}
            <a className="ytv-byline-link" href={`https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`} target="_blank" rel="noopener noreferrer">
              {a.video_published_at ? `Video from ${day(a.video_published_at)}` : 'The video'} on YouTube
            </a>
            <span>{readMinutes(a.body)} min read</span>
          </div>

          {(a.key_takeaways || []).length > 0 && (
            <aside className="ytv-takeaways" aria-label="Key takeaways">
              <h2>Key takeaways</h2>
              <ul>{a.key_takeaways.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </aside>
          )}

          <ArticleBody text={a.body} />

          <p className="ytv-source">
            Source: {a.channel_name ? `${a.channel_name} on YouTube` : 'YouTube'} ·{' '}
            <a href={`https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`} target="_blank" rel="noopener noreferrer">Watch on YouTube</a>
            {' '}· Thumbnail from YouTube. {HOW_MADE}
          </p>

          {rel?.from_channel?.length > 0 && (
            <section className="ytv-band" aria-label="More from this channel">
              <h2 className="ytv-h">More from {rel.channel}</h2>
              <ol className="ytv-list">{rel.from_channel.map((r) => <VideoCard key={r.article_id} a={r} />)}</ol>
            </section>
          )}
          {rel?.in_category?.length > 0 && (
            <section className="ytv-band" aria-label="More in this category">
              <h2 className="ytv-h">More in {rel.category}</h2>
              <ol className="ytv-list">{rel.in_category.map((r) => <VideoCard key={r.article_id} a={r} />)}</ol>
            </section>
          )}
        </>
      )}
    </div>
  )
}
