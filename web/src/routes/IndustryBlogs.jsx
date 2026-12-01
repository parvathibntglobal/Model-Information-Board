import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { adminIndustryBlogStory, industryBlogDomain, industryBlogStory, industryBlogs } from '../api'
import { loadEmbeds } from '../board/embeds'
import { embedBlock } from '../board/views'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { industryBlogStory as storyHead, industryBlogsDomain, industryBlogsHub } from '../seo/pages'
import '../styles/industry-blogs.css'

/**
 * BLOGS -> AI IN INDUSTRIES (2026-12-01, PROPOSED with feat/industry-blogs).
 *
 *   /blogs/ai-in-industries                   every industry, with its stories' count
 *   /blogs/ai-in-industries/:industry         one industry's stories, as a magazine
 *   /blogs/ai-in-industries/:industry/:slug   one story
 *
 * The industries are contract/industry_ai.yaml's domains; the stories come from
 * GET /industry-blogs (judge/industry_blogs.py), approved ones only. Admin's
 * preview adds `?preview=1`, which reads the story in any state with the
 * sign-in token.
 *
 * DESIGNED AFTER KITE STUDIO (Parvathi, 2026-12-01): its two typefaces (Cabinet
 * Grotesk for display, Switzer for text), its cream paper, ink and forest-green
 * palette, its soft cards and deep shadows. KITE'S OWN COLOUR THEME, ALWAYS
 * (Parvathi, 2026-12-01): the pages keep Kite's day palette whatever the
 * board's light / dark switch says, as the Kite site itself does. Styles:
 * styles/industry-blogs.css, all under `.ib` so nothing leaks into the board.
 */

const BASE = '/blogs/ai-in-industries'
const to = (domain, slug) => (slug ? `${BASE}/${encodeURIComponent(domain)}/${encodeURIComponent(slug)}` : `${BASE}/${encodeURIComponent(domain)}`)
const n = (x) => Number(x || 0).toLocaleString('en-GB')
/** Formats a band story is given first: the ones that weigh two sides. */
const BAND_KINDS = ['Debate', 'Myth vs reality', 'Essay']
/** Tab labels, plural, in the order the plan lists the formats. */
const KIND_TABS = [
  ['Field guide', 'Field guides'], ['Field report', 'Field reports'], ['Tutorial', 'Tutorials'],
  ['Explainer', 'Explainers'], ['Analysis', 'Analysis'], ['Research radar', 'Research radar'],
  ['Debate', 'Debates'], ['Myth vs reality', 'Myth vs reality'], ['Roundup', 'Roundups'], ['Essay', 'Essays'],
]

const longDate = (iso) => {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
}

/** The cover as an image: one copy per card, no shared ids, and nothing in it runs. */
function Cover({ cover, eager = false }) {
  const src = useMemo(() => `data:image/svg+xml;charset=utf-8,${encodeURIComponent(cover.svg)}`, [cover.svg])
  return <img className="ib-cover-img" src={src} alt={cover.alt} loading={eager ? 'eager' : 'lazy'} decoding="async" />
}

function useLoad(fn, deps) {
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

function Status({ state, what }) {
  if (state.loading) return <div className="ib-wrap ib-status">Loading {what}…</div>
  if (state.error) return <div className="ib-wrap ib-status ib-status-err">{what[0].toUpperCase() + what.slice(1)} could not be loaded: {state.error.message}</div>
  return null
}

export default function IndustryBlogs({ rest }) {
  const [, domain, slug, extra] = rest.split('/')
  let page
  if (extra !== undefined) page = <NotFound />
  else if (slug) page = <Story domain={domain} slug={slug} />
  else if (domain) page = <Industry domainKey={domain} />
  else page = <Hub />
  return <div className="ib">{page}</div>
}

/** Kite's section head, as on its site: a large title on the left, a line of
 *  explanation on the right. */
function SecHead({ title, note }) {
  return (
    <div className="ib-sechead">
      <div><h2>{title}</h2></div>
      {note && <p className="ib-sechead-note">{note}</p>}
    </div>
  )
}

/* ── the hub: every industry ──────────────────────────────────────────── */

function Hub() {
  useHead(industryBlogsHub())
  const state = useLoad(() => industryBlogs(), [])
  const groups = useMemo(() => {
    const ds = state.data?.domains || []
    return [['Industries', ds.filter((d) => d.kind !== 'function')], ['Roles', ds.filter((d) => d.kind === 'function')]]
  }, [state.data])
  const total = (state.data?.domains || []).reduce((s, d) => s + d.stories, 0)
  return (
    <>
      <header className="ib-wrap ib-mast">
        <p className="ib-eyebrow"><Link to="/blogs">Blogs</Link> <span aria-hidden="true">/</span> AI in industries</p>
        <h1 className="ib-mast-title"><em>AI</em> in industries</h1>
        <p className="ib-lead">Stories on how AI is changing real work, one industry at a time, written from what the people in each industry report.</p>
        {state.data && !state.data.reason && (
          <p className="ib-mast-meta">{n(total)} {total === 1 ? 'story' : 'stories'} across {n(state.data.domains.filter((d) => d.stories).length)} industries so far</p>
        )}
      </header>
      <Status state={state} what="the industries" />
      {state.data?.reason && <div className="ib-wrap ib-status">{state.data.reason}</div>}
      {state.data && !state.data.reason && groups.map(([label, ds], i) => ds.length > 0 && (
        <section key={label} className="ib-wrap ib-sec">
          <SecHead title={label}
            note={label === 'Roles'
              ? 'Stories on AI in a kind of work that runs across industries, such as marketing or support.'
              : 'Each industry gets its own front page once its first story is approved.'} />
          <div className="ib-domains">
            {ds.map((d) => (
              <Link key={d.key} to={to(d.key)} className={`ib-domain${d.stories ? '' : ' ib-domain-empty'}`}>
                <span className="ib-domain-name">{d.name}</span>
                <span className="ib-domain-count">{d.stories ? `${n(d.stories)} ${d.stories === 1 ? 'story' : 'stories'}` : 'No stories yet'}</span>
                <span className="ib-domain-go" aria-hidden="true">→</span>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </>
  )
}

/* ── one industry: a magazine page ────────────────────────────────────── */

function StoryCard({ p, variant = 'card' }) {
  const href = to(p.domain, p.slug)
  return (
    <article className={`ib-card ib-card-${variant}`} data-kind={p.kind}>
      <Link className="ib-card-img" to={href} tabIndex={-1} aria-hidden="true"><Cover cover={p.cover} eager={variant === 'lead'} /></Link>
      <div className="ib-card-body">
        <span className="ib-kind">{p.kind}</span>
        <p className="ib-card-hook">{p.hook}</p>
        <h3 className="ib-card-title"><Link to={href}>{p.title} <em>{p.accent}</em></Link></h3>
        {variant !== 'small' && <p className="ib-card-dek">{p.dek}</p>}
        <p className="ib-meta">
          <span className="ib-chip">From {n(p.sources)} {p.sources === 1 ? 'source' : 'sources'}</span>
          <span>{p.read_minutes} min read</span>
        </p>
      </div>
    </article>
  )
}

function Industry({ domainKey }) {
  const state = useLoad(() => industryBlogDomain(domainKey), [domainKey])
  useHead(industryBlogsDomain(state.data?.domain || { key: domainKey }))
  const [kind, setKind] = useState('')
  useEffect(() => setKind(''), [domainKey])
  if (state.error?.status === 404) return <NotFound />
  const posts = state.data?.posts || []
  const name = state.data?.domain?.name
  const tabs = KIND_TABS.filter(([k]) => posts.some((p) => p.kind === k))
  const shown = kind ? posts.filter((p) => p.kind === kind) : posts
  // The magazine: the first story leads, a story that weighs two sides gets the
  // band, the next three are the top stories, the rest follow, in each story's
  // `position` in its industry's edition (the server sends them in that order).
  let lead = null, band = null, top = [], more = []
  if (!kind && posts.length) {
    lead = posts[0]
    const rest = posts.slice(1)
    band = rest.find((p) => BAND_KINDS.includes(p.kind)) || null
    const others = rest.filter((p) => p !== band)
    top = others.slice(0, 3)
    more = others.slice(3)
  }
  return (
    <>
      <header className="ib-wrap ib-mast">
        <p className="ib-eyebrow">
          <Link to="/blogs">Blogs</Link> <span aria-hidden="true">/</span> <Link to={BASE}>AI in industries</Link>
          {name && <> <span aria-hidden="true">/</span> {name}</>}
        </p>
        <h1 className="ib-mast-title"><em>AI</em> {name || ''} <span className="ib-mast-tail">Industry</span></h1>
        {name && <p className="ib-lead">Reporting on how AI is changing {name.toLowerCase()}, written for the people who work in it.</p>}
        {tabs.length > 1 && (
          <nav className="ib-utabs" aria-label="Story formats">
            <button type="button" className={kind ? '' : 'on'} onClick={() => setKind('')}>All stories <span>{n(posts.length)}</span></button>
            {tabs.map(([k, label]) => (
              <button key={k} type="button" className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>
                {label} <span>{n(posts.filter((p) => p.kind === k).length)}</span>
              </button>
            ))}
          </nav>
        )}
      </header>
      <Status state={state} what="the stories" />
      {state.data?.reason && <div className="ib-wrap ib-status">{state.data.reason}</div>}
      {state.data && !state.data.reason && posts.length === 0 && (
        <div className="ib-wrap ib-empty">
          <h2>No stories on {name} yet.</h2>
          <p>Stories are written from the posts the board collects for this industry, and each one is approved by a person before it appears here.</p>
          <Link className="ib-btn" to={BASE}>See every industry</Link>
        </div>
      )}
      {lead && <section className="ib-wrap ib-sec"><p className="ib-label">Lead story</p><StoryCard p={lead} variant="lead" /></section>}
      {top.length > 0 && (
        <section className="ib-wrap ib-sec"><SecHead title="Top stories" note="Three more stories from this desk, after the lead." /><div className="ib-row3">{top.map((p) => <StoryCard key={p.slug} p={p} />)}</div></section>
      )}
      {band && (
        <section className="ib-band ib-band-teal"><div className="ib-wrap"><p className="ib-label">The big question</p><StoryCard p={band} variant="wide" /></div></section>
      )}
      {more.length > 0 && (
        <section className="ib-band ib-band-sand"><div className="ib-wrap"><SecHead title="More from the desk" note="Every other story on this industry, in the order the desk placed them." /><div className="ib-grid">{more.map((p) => <StoryCard key={p.slug} p={p} />)}</div></div></section>
      )}
      {kind && (
        <section className="ib-wrap ib-sec"><div className="ib-grid">{shown.map((p) => <StoryCard key={p.slug} p={p} />)}</div></section>
      )}
      {posts.length > 0 && (
        <div className="ib-wrap ib-note">
          <b>How these stories are made.</b> Each one is written from public posts the board collected on AI in {name ? name.toLowerCase() : 'this industry'}, in our own words, with its sources at the end. Posts from X and Reddit appear as the platforms’ own embeds. A person approves every story before it is shown here.
        </div>
      )}
    </>
  )
}

/** A Reddit post the database no longer holds: the board's embed block with the
 *  evidence feed's fixed label, since there is no title or community to show. */
const escHtml = (t) => String(t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
function redditByLabel(e) {
  const id = (String(e.url).match(/\/comments\/([a-z0-9]+)\//) || [])[1]
  if (!id) return ''
  return `<figure class="es-embed es-embed-reddit"><blockquote class="reddit-embed-bq" style="height:316px">`
    + `<a href="https://www.reddit.com/comments/${id}/">View this post on Reddit</a></blockquote>`
    + `<figcaption><span class="cap">${escHtml(e.caption)}</span><span class="prov">Embedded from Reddit. The author, text and date are shown by`
    + ` Reddit; if the post is deleted it disappears here too.</span></figcaption></figure>`
}

/* ── one story ────────────────────────────────────────────────────────── */

function useReadingProgress() {
  const [p, setP] = useState(0)
  useEffect(() => {
    const on = () => {
      const h = document.documentElement
      const max = h.scrollHeight - h.clientHeight
      setP(max > 0 ? Math.min(1, h.scrollTop / max) : 0)
    }
    on()
    window.addEventListener('scroll', on, { passive: true })
    window.addEventListener('resize', on)
    return () => { window.removeEventListener('scroll', on); window.removeEventListener('resize', on) }
  }, [])
  return p
}

function useActiveSection(ids, root) {
  const [active, setActive] = useState(null)
  useEffect(() => {
    if (!root.current || !ids.length || typeof IntersectionObserver === 'undefined') return undefined
    const els = ids.map((id) => root.current.querySelector(`[id="${CSS.escape(id)}"]`)).filter(Boolean)
    const seen = new Map()
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => seen.set(e.target.id, e.isIntersecting ? e.boundingClientRect.top : null))
      const visible = els.filter((el) => seen.get(el.id) != null)
      if (visible.length) setActive(visible[0].id)
    }, { rootMargin: '-80px 0px -60% 0px' })
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [ids, root])
  return active
}

function Story({ domain, slug }) {
  const [params] = useSearchParams()
  const preview = params.get('preview') === '1'
  const state = useLoad(() => (preview ? adminIndustryBlogStory(domain, slug) : industryBlogStory(domain, slug)), [domain, slug, preview])
  const post = state.data?.post
  useHead(storyHead(post, state.data?.domain))
  const body = useRef(null)
  const navigate = useNavigate()
  const progress = useReadingProgress()
  const ids = useMemo(() => (post?.toc || []).map((t) => t.id), [post])
  const active = useActiveSection(ids, body)

  // X AND REDDIT AS THE BOARD'S BLOG POSTS SHOW THEM: each placeholder becomes
  // the board's own embed block (board/views.js embedBlock) - the platform's
  // blockquote, our caption and where it is embedded from - drawn now, in the
  // page's theme, from the story's `embeds`. A Reddit post the database no
  // longer holds has no community, so it gets the same block with the fixed label.
  const html = useMemo(() => {
    if (!post) return ''
    return post.body_html.replace(/<figure class="ib-embed" data-embed="(\d+)"><\/figure>/g, (m, n) => {
      const e = post.embeds[Number(n)]
      if (!e) return ''
      // In Kite's day theme, whatever the board's switch says.
      return (embedBlock(e) || (e.platform === 'reddit' ? redditByLabel(e) : ''))
        .replace('data-theme="dark"', 'data-theme="light"')
    })
  }, [post])

  // ONE OBJECT PER STRING, as board/BoardView.jsx learned (2026-10-14, React
  // 19.2): a fresh `{ __html }` on every render rewrites the DOM even when the
  // string is the same, and the reading-progress bar re-renders on every scroll,
  // which wiped every X and Reddit post their scripts had drawn.
  const inner = useMemo(() => ({ __html: html }), [html])

  useEffect(() => {
    if (body.current && html) loadEmbeds(body.current)
  }, [html])

  if (state.error?.status === 404) return <NotFound />
  if (!post) return <Status state={state} what="the story" />

  // A link inside the story to another board page stays in the app.
  const onBodyClick = (e) => {
    const a = e.target.closest('a')
    if (!a || a.target === '_blank' || e.metaKey || e.ctrlKey) return
    const href = a.getAttribute('href') || ''
    if (href.startsWith('/')) { e.preventDefault(); navigate(href) }
  }
  const dname = state.data.domain?.name || post.domain
  return (
    <>
      <div className="ib-progress" style={{ transform: `scaleX(${progress})` }} aria-hidden="true" />
      {preview && (
        <div className="ib-preview">Preview from Admin · this story is <b>{state.data.status}</b>{state.data.status !== 'approved' ? ' and not shown to readers' : ''}.</div>
      )}
      <header className={`ib-wrap ib-head ib-head-${post.style}`} data-mark={post.mark || ''}>
        <p className="ib-eyebrow">
          <Link to="/blogs">Blogs</Link> <span aria-hidden="true">/</span> <Link to={BASE}>AI in industries</Link>{' '}
          <span aria-hidden="true">/</span> <Link to={to(post.domain)}>{dname}</Link>
        </p>
        <span className="ib-kind">{post.kind} · {dname}</span>
        <p className="ib-hook">{post.hook}</p>
        <h1 className="ib-title">{post.title} <em>{post.accent}</em></h1>
        <p className="ib-dek">{post.dek}</p>
        <p className="ib-byline">
          <span className="ib-av" aria-hidden="true">M</span>
          <span>By <b>Model Information Board</b></span>
          <span>{longDate(post.written_on)}</span>
          <span>{post.read_minutes} min read</span>
        </p>
      </header>
      <figure className="ib-wrap ib-cover">
        <Cover cover={post.cover} eager />
        {post.cover.caption && <figcaption>{post.cover.caption}</figcaption>}
      </figure>
      {/* Kite's side rail, as on its site: a dot per section in a frosted capsule
          on the right edge, the current one a green diamond, the names on hover. */}
      <nav className="ib-rail" aria-label="In this story">
        {post.toc.map((t) => (
          <a key={t.id} href={`#${t.id}`} className={active === t.id ? 'on' : ''} aria-label={t.label}
             onClick={(e) => { e.preventDefault(); document.getElementById(t.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }}>
            <i aria-hidden="true" />
            <span className="ib-rail-name">{t.label}</span>
          </a>
        ))}
      </nav>
      <div className="ib-wrap ib-layout">
        {/* The reviewed story, stored as HTML (judge/industry_blogs.py validate
            refuses scripts, frames and event handlers before it is stored). */}
        {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
        <article className="ib-article" ref={body} onClick={onBodyClick} dangerouslySetInnerHTML={inner} />
      </div>
      {state.data.related.length > 0 && (
        <section className="ib-wrap ib-sec ib-related">
          <SecHead title="Keep reading" note={`More stories on AI in ${dname.toLowerCase()}.`} />
          <div className="ib-row3">{state.data.related.map((p) => <StoryCard key={p.slug} p={p} variant="small" />)}</div>
          <p className="ib-related-all"><Link to={to(post.domain)}>All stories on AI in {dname.toLowerCase()} →</Link></p>
        </section>
      )}
    </>
  )
}
