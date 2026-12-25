import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { videoArticle, videoArticles } from '../api'
import { Eyebrow } from '../design/kit/Eyebrow'
import { DiscussionCards, useDiscussionPicks } from '../home/DiscussionsRail'
import { ArticleBody } from './markdown'
import { checkedRule, inRuleOrder, liftLabel, orderInWords } from './videoOrder'
import '../design/blogs.css'
import '../design/videos.css'

/**
 * BLOGS -> VIDEOS (PROPOSED 2026-12-14, anooj, feat/yt-video-articles-public).
 *
 * The YouTube lane's caption articles that a person approved in the lane, as
 * scripts/sync_yt_video_articles.py copied them into the board's own table
 * (judge/video_articles.py, /video-articles). This page reads the board only,
 * never the lane, so it is the same on the deployed site and on a dev server.
 *
 * ON THE TEAM'S LIBRARY (2026-12-15), like the other Blogs pages: the list in the
 * essay index's frame (masthead, chip filters, cards), a video's page in the
 * post frame (T09: head, sheet, side rail, footer). Same content as before:
 * categories and topics over the list; the player first, then the title,
 * summary, key takeaways, the article, where it came from and related videos.
 *
 * No speakers section: who speaks comes from the lane's audio step, which is not
 * built, and the captions carry no names.
 *
 * WATCHED AND DISCUSSED (2026-12-23, anooj: the page is to match the home
 * section; PROPOSED, for Parvathi's review with the feat/videos-page-watched-
 * and-discussed PR). The page takes the home section's name, its order and its
 * discussion picks; the address stays /blogs/videos, so shared links and
 * search results keep working.
 * - ORDER: by default the home section's three groups (ytlane/videoOrder.js,
 *   `home_first` from /video-articles), said in words under the list's title,
 *   with the label that lifted each card on the card. The date and channel
 *   orders stay a choice away. No rule from the board is said on the page and
 *   the date order is used, never silently (rule 12).
 * - DISCUSSED: the newest picks from /ai-discussions (home/DiscussionsRail.jsx),
 *   below the videos, only once that page is launched and has picks.
 */

const thumb = (a) => a.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(a.yt_video_id)}/hqdefault.jpg`
const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : null)
// Words counted in the body, at 230 a minute: the blog posts' own rate (board/views.js).
const readMinutes = (body) => Math.max(1, Math.round((body || '').split(/\s+/).filter(Boolean).length / 230))
const watchUrl = (a) => `https://www.youtube.com/watch?v=${encodeURIComponent(a.yt_video_id)}`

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
  return <div className="mb-blogs mb-vid">{id ? <VideoArticle id={id} /> : <VideoFeed />}</div>
}

/* ------------------------------------------------------------------ feed */

function counted(all, key) {
  const m = new Map()
  for (const a of all) for (const c of a[key] || []) m.set(c, (m.get(c) || 0) + 1)
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

/** One choice at a time, or All: the chips the Blogs list uses. */
function Chips({ id, label, items, value, onChange, total }) {
  return (
    <div className="tpl-postbar mb-vid__bar" role="group" aria-labelledby={id}>
      <span className="tpl-index__k" id={id}>{label}</span>
      <div className="mib-chip-group">
        <button type="button" className="mib-chip mib-chip--sm" aria-pressed={!value} onClick={() => onChange('')}>
          All<span className="mib-chip__count">{total}</span>
        </button>
        {items.map(([c, k]) => (
          <button key={c} type="button" className="mib-chip mib-chip--sm" aria-pressed={value === c}
                  onClick={() => onChange(value === c ? '' : c)}>
            {c}<span className="mib-chip__count">{k}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

/* SEARCH, ORDER AND PAGES (2026-12-17), after the team's article list
   (team src/api/routes/user_articles.py: search, sort, 20 a page). The API sends
   every approved card, so this filters and pages in the browser. The team's
   "relevance" order blends engagement and trust into a hidden score and is not
   taken. Since 2026-12-23 the first order is the home section's rule
   (`RULE_ORDER`, videoOrder.js): groups by the format label and the board's
   yes/no `scored_high`, never a score, said in words on the page (rule 3). The
   others are by a date or by a name. */
const PAGE = 20
const RULE_ORDER = 'rule'
// Short, to fit the menu; the full rule is said in words under the list's title.
const ruleOrderLabel = (rule) => `${rule.formats[0]}s first`.replace(/^./, (c) => c.toUpperCase())
const ORDERS = {
  video: ['Newest video first', (x, y) => String(y.video_published_at || '').localeCompare(String(x.video_published_at || ''))],
  added: ['Newest here first', (x, y) => String(y.first_published_at || '').localeCompare(String(x.first_published_at || ''))],
  channel: ['Channel, A to Z', (x, y) => (x.channel_name || '￿').localeCompare(y.channel_name || '￿')
    || String(y.video_published_at || '').localeCompare(String(x.video_published_at || ''))],
}
const matches = (a, ql) => !ql || [a.title, a.summary, a.channel_name, ...(a.tags || [])]
  .some((f) => (f || '').toLowerCase().includes(ql))

function VideoFeed() {
  const list = useLoad(() => videoArticles(), [])
  const [cat, setCat] = useState('')
  const [topic, setTopic] = useState('')
  const [q, setQ] = useState('')
  const [chosen, setOrder] = useState(RULE_ORDER)
  const [page, setPage] = useState(0)
  const picks = useDiscussionPicks()
  const all = useMemo(() => list.data?.articles || [], [list.data])
  const cats = useMemo(() => counted(all, 'categories'), [all])
  const topics = useMemo(() => counted(all, 'topics'), [all])
  // The home section's rule, as the board sent it. Absent or malformed, the
  // page says so and orders by date: never a silent "newest first" (rule 12).
  const rule = useMemo(() => {
    if (!list.data || list.data.reason) return null
    try { return checkedRule(list.data.home_first) } catch { return null }
  }, [list.data])
  const ruleMissing = Boolean(list.data && !list.data.reason && all.length > 0 && !rule)
  const order = chosen === RULE_ORDER && !rule ? 'video' : chosen
  const ql = q.trim().toLowerCase()
  const filtered = all
    .filter((a) => (!cat || (a.categories || []).includes(cat)) && (!topic || (a.topics || []).includes(topic)) && matches(a, ql))
  const grouped = order === RULE_ORDER ? inRuleOrder(filtered, rule) : null
  const shown = grouped
    ? grouped.ordered
    : filtered.sort((x, y) => ORDERS[order][1](x, y) || y.article_id - x.article_id)
  const pages = Math.max(1, Math.ceil(shown.length / PAGE))
  const at = Math.min(page, pages - 1)
  const onPage = shown.slice(at * PAGE, at * PAGE + PAGE)
  useEffect(() => { setPage(0) }, [cat, topic, ql, order])
  const turn = (p) => {
    setPage(p)
    document.getElementById('vid-list')?.scrollIntoView({ block: 'start' })
  }
  const reason = list.data?.reason
  const channels = new Set(all.map((a) => a.channel_name).filter(Boolean)).size

  return (
    <>
      <section className="tpl-mx" aria-labelledby="vid-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/">Home</Link></li>
                <li><Link to="/blogs">Blogs</Link></li>
                <li><span aria-current="page">Watched and discussed</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="vid-title">
              {picks ? 'What people building with AI are watching ' : 'What people building with AI are watching, '}
              <span className="mib-underline">{picks ? 'and discussing' : 'written up to read'}</span>
            </h1>
            <p className="tpl-mx__meta">
              {list.data ? `${all.length} ${all.length === 1 ? 'video' : 'videos'} · ${channels} ${channels === 1 ? 'channel' : 'channels'} · from YouTube` : 'Reading the videos…'}
              {picks && <> · <a href="#vid-disc">{picks.length === 1 ? 'the newest post' : `the ${picks.length} newest posts`} a person picked from the feeds</a></>}
            </p>
            <p className="tpl-mx__lead">
              Podcasts, interviews, conference talks and tutorials on building with AI, each written up as an
              article <span className="mib-highlight">you can read in a few minutes</span>, with the video one click
              away.{picks ? ' Below them, posts from the feeds we read that a person picked.' : ''}
            </p>
            <aside className="mib-callout mib-callout--disclosure" role="note" aria-label="How an article is made">
              <p className="mib-callout__label">Approved by a person</p>
              <p className="mib-callout__body">{HOW_MADE}</p>
            </aside>
          </div>
        </div>
      </section>

      <div className="tpl-wrap tpl-blogs">
        {list.err && <p className="mb-blogs__err" role="alert"><b>The videos could not be read.</b> {list.err.message}</p>}
        {reason && <p className="mb-blogs__err" role="alert"><b>No videos are shown.</b> {reason}</p>}

        {cats.length > 0 && <Chips id="vid-cat" label="Category" items={cats} value={cat} onChange={setCat} total={all.length} />}
        {topics.length > 0 && <Chips id="vid-topic" label="Topic" items={topics} value={topic} onChange={setTopic} total={all.length} />}

        <section className="tpl-sec" aria-labelledby="vid-list">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="Videos" count={shown.length} />
              <h2 className="tpl-h2" id="vid-list">
                {cat || topic ? [cat, topic].filter(Boolean).join(' · ') : `All ${shown.length.toLocaleString('en-GB')} videos`}
              </h2>
              {grouped && <p className="tpl-dek">{orderInWords(rule)}</p>}
            </header>
          </div>
          {ruleMissing && (
            <p className="mb-blogs__err" role="alert">
              <b>The rule for which videos come first could not be read,</b> so the videos are newest first.
            </p>
          )}
          {all.length > 0 && (
            <div className="tpl-guides__bar">
              <div className="mib-field tpl-guides__q">
                <label className="mib-sr-only" htmlFor="vid-q">Find a video</label>
                <div className="mib-search mib-search--sm">
                  <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
                       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="7.5" cy="7.5" r="5" /><path d="m11.3 11.3 4.2 4.2" />
                  </svg>
                  <input className="mib-search__input" id="vid-q" type="search" autoComplete="off"
                         placeholder="Find a talk, a channel or a subject…" value={q} onChange={(e) => setQ(e.target.value)} />
                  {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
                </div>
              </div>
              <div className="mib-field">
                <label className="mib-field__label" htmlFor="vid-order">Order</label>
                <div className="mib-select mib-select--sm">
                  <select id="vid-order" value={order} onChange={(e) => setOrder(e.target.value)}>
                    {rule && <option value={RULE_ORDER}>{ruleOrderLabel(rule)}</option>}
                    {Object.entries(ORDERS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}
                  </select>
                </div>
              </div>
              <p className="tpl-guides__count" role="status">
                {shown.length} of {all.length} videos{pages > 1 ? ` · page ${at + 1} of ${pages}` : ''}
              </p>
            </div>
          )}
          {all.length > 0 && shown.length === 0 && (
            <p className="tpl-guides__none">
              No video matches.{' '}
              <button type="button" className="mib-link" onClick={() => { setQ(''); setCat(''); setTopic('') }}>
                <span className="mib-link__text">Clear the search and the filters</span>
              </button>
            </p>
          )}
          {list.loading && (
            <ol className="tpl-guides__list tpl-posts" aria-hidden="true">
              {[0, 1, 2].map((i) => <li key={i}><div className="mb-blogs__skel" /></li>)}
            </ol>
          )}
          {!list.loading && !list.err && !reason && all.length === 0 && (
            <p className="tpl-nores__p">No video article has been approved and published yet.</p>
          )}
          {onPage.length > 0 && (
            <ol className="tpl-guides__list tpl-posts">
              {onPage.map((a) => <VideoCard key={a.article_id} a={a} lifted={grouped ? liftLabel(grouped.lift(a)) : null} />)}
            </ol>
          )}
          {pages > 1 && (
            <nav className="mb-term__pager" aria-label="Pages of videos">
              <button type="button" className="mib-link" disabled={at === 0} onClick={() => turn(at - 1)}>
                <span className="mib-link__text">← Previous {PAGE}</span>
              </button>
              <span className="tpl-guides__count">Page {at + 1} of {pages}</span>
              <button type="button" className="mib-link" disabled={at >= pages - 1} onClick={() => turn(at + 1)}>
                <span className="mib-link__text">Next {Math.min(PAGE, shown.length - (at + 1) * PAGE)} →</span>
              </button>
            </nav>
          )}
        </section>

        {picks && (
          <section className="tpl-sec" aria-labelledby="vid-disc">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={2} label="Discussed" count={picks.length} />
                <h2 className="tpl-h2" id="vid-disc">Posts a person picked from the feeds</h2>
                <p className="tpl-dek">The newest picks from the feeds we read, each shown in full on the page of picks.</p>
              </header>
            </div>
            <DiscussionCards items={picks} />
          </section>
        )}
      </div>
    </>
  )
}

/** `lifted`: the label that put the card in a first or second group, shown only in that order. */
function VideoCard({ a, lifted }) {
  const href = `/blogs/videos/${encodeURIComponent(a.article_id)}`
  return (
    <li>
      <article className="tpl-guide tpl-post">
        <div className="tpl-guide__art mb-post__art">
          <img src={thumb(a)} alt="" loading="lazy" decoding="async" />
        </div>
        <div className="tpl-guide__body">
          <p className="tpl-guide__kicker">{[lifted, 'YouTube', a.channel_name].filter(Boolean).join(' · ')}</p>
          <h3 className="tpl-guide__title">
            <Link to={href}><span className="mib-highlight--swipe">{a.title}</span></Link>
          </h3>
          {(a.tags || []).length > 0 && <p className="tpl-guide__dek">{a.tags.slice(0, 4).join(' · ')}</p>}
          {a.video_published_at && <p className="tpl-guide__meta">Video from {day(a.video_published_at)}</p>}
        </div>
      </article>
    </li>
  )
}

/* --------------------------------------------------------------- article */

function RailList({ id, title, items }) {
  return (
    <nav className="tpl-railcard" aria-labelledby={id}>
      <h2 className="tpl-railcard__title" id={id}>{title}</h2>
      <ol className="tpl-contlist">
        {items.map((r) => (
          <li key={r.article_id}>
            <Link to={`/blogs/videos/${encodeURIComponent(r.article_id)}`}>
              <span>{r.channel_name || 'YouTube'}</span>{r.title}
            </Link>
          </li>
        ))}
      </ol>
    </nav>
  )
}

function VideoArticle({ id }) {
  const art = useLoad(() => videoArticle(id), [id])
  const [playing, setPlaying] = useState(false)
  useEffect(() => { setPlaying(false); window.scrollTo(0, 0) }, [id])
  const a = art.data && !art.data.withdrawn ? art.data : null
  const rel = a?.related
  const all = <p className="tpl-bloghead__all"><Link className="mib-link mib-link--mono" to="/blogs/videos">← All videos</Link></p>

  if (!a) {
    return (
      <div className="tpl-wrap mb-vid__alone">
        {all}
        {art.err && (art.err.status === 404 || art.err.status === 422
          ? <p className="tpl-nores__p">There is no video article at this address.</p>
          : <p className="mb-blogs__err" role="alert"><b>This article could not be read.</b> {art.err.message}</p>)}
        {art.data?.withdrawn && <p className="tpl-nores__p">This article has been withdrawn.</p>}
        {art.loading && <div className="mb-blogs__skel" aria-hidden="true" />}
      </div>
    )
  }

  return (
    <article className="tpl-blog mb-post" aria-labelledby="vid-h1">
      <header>
        <div className="tpl-bloghead__inner">
          {all}
          <p className="tpl-kickerfmt">{['Video', ...(a.categories || []).slice(0, 1)].join(' · ')}</p>
          <h1 className="tpl-bloghead__title" id="vid-h1">{a.title}</h1>
          {a.summary && <p className="tpl-bloghead__dek">{a.summary}</p>}
          <p className="tpl-bloghead__meta">
            {a.channel_name && (a.yt_channel_id
              ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(a.yt_channel_id)}`} target="_blank" rel="noopener noreferrer">{a.channel_name} on YouTube</a>
              : <span>{a.channel_name}</span>)}
            {a.channel_name && ' · '}
            <a href={watchUrl(a)} target="_blank" rel="noopener noreferrer">
              {a.video_published_at ? `Video from ${day(a.video_published_at)}` : 'The video'} on YouTube
            </a>
            {' · '}{readMinutes(a.body)} min read
          </p>
          {(a.tags || []).length > 0 && (
            <ul className="tpl-bloghead__tags" aria-label="Tags">
              {a.tags.map((t) => <li key={t}><span className="mib-chip mib-chip--sm mb-chip--still">{t}</span></li>)}
            </ul>
          )}
        </div>
      </header>
      <div className="tpl-blog__body">
        <div className="tpl-blog__sheet">
          <figure className="mb-vid__video">
            {playing ? (
              <iframe title={`Video: ${a.title}`}
                src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(a.yt_video_id)}?autoplay=1&rel=0`}
                allow="autoplay; encrypted-media; picture-in-picture" allowFullScreen />
            ) : (
              <button type="button" className="mb-vid__poster" onClick={() => setPlaying(true)}>
                <img src={thumb(a)} alt="" />
                <span className="mb-vid__play">
                  <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 1.5v11l9-5.5z" fill="currentColor" /></svg>
                  Play the video
                </span>
              </button>
            )}
            <figcaption className="tpl-caption">The video plays from YouTube only when you press play. Thumbnail from YouTube.</figcaption>
          </figure>

          {(a.key_takeaways || []).length > 0 && (
            <aside className="mib-callout mb-vid__takeaways" aria-label="Key takeaways">
              <p className="mib-callout__label">Key takeaways</p>
              <ul className="mib-callout__body">{a.key_takeaways.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </aside>
          )}

          <div className="essay mb-essay"><div className="es-article">
            <ArticleBody text={a.body} />
          </div></div>

          <footer className="mb-post__foot">
            <p>
              Source: {a.channel_name ? `${a.channel_name} on YouTube` : 'YouTube'} ·{' '}
              <a href={watchUrl(a)} target="_blank" rel="noopener noreferrer">Watch on YouTube</a>.
            </p>
            <p>{HOW_MADE}</p>
          </footer>
        </div>
        {(rel?.from_channel?.length > 0 || rel?.in_category?.length > 0) && (
          <aside className="tpl-blog__rail" aria-label="Side rail">
            {rel?.from_channel?.length > 0 && <RailList id="vid-ch" title={`More from ${rel.channel}`} items={rel.from_channel} />}
            {rel?.in_category?.length > 0 && <RailList id="vid-cat-rel" title={`More in ${rel.category}`} items={rel.in_category} />}
          </aside>
        )}
      </div>
    </article>
  )
}
