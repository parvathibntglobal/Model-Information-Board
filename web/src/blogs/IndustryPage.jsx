import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { industryBlogDomain, industryBlogs } from '../api'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { industryBlogsDomain } from '../seo/pages'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import workshopArt from '../design/art/industries-workshop.svg.html?raw'
import { BASE, Cover, stories, storyDate, to, useLoad } from './industryKit'
import '../design/blogs.css'
import { KitePulseTag } from '../components/KitePulseNote'

/**
 * ONE INDUSTRY'S STORIES, on the team's library (anooj, 2026-12-14; local
 * draft). `/blogs/ai-in-industries/:industry`.
 *
 * The library has no template for it. The handover's P24 is the signed-in
 * Industry AI lane's industry page (a table of models), Provisional; its
 * masthead, plate, "on this page" strip and "Other industries" list are
 * borrowed here. The stories keep the order Parvathi's magazine gave them
 * (#701's demo): the first leads, three top stories follow, a story that weighs
 * two sides is the big question, and the rest follow, each in its `position`
 * in the industry's edition (the server sends them in that order). The cards
 * are the Blogs index's (T10) and the home page's (T01).
 *
 * Choosing formats shows those formats' stories alone, newest edition order kept.
 */

/** Formats a big-question story is given first: the ones that weigh two sides. */
const BAND_KINDS = ['Debate', 'Myth vs reality', 'Essay']
/** The formats in the order the plan lists them (industry_blogs/WRITING.md). */
const KINDS = ['Field guide', 'Field report', 'Tutorial', 'Explainer', 'Analysis', 'Research radar',
  'Debate', 'Myth vs reality', 'Roundup', 'Essay']

/** A row card: the lead, and the big question. */
function RowCard({ p, lead = false }) {
  return (
    <article className={`tpl-guide tpl-post${lead ? ' mb-post--lead' : ''}`}>
      <div className="tpl-guide__art mb-post__art mb-post__art--wide"><Cover cover={p.cover} eager={lead} /></div>
      <div className="tpl-guide__body">
        <p className="tpl-guide__kicker">{p.kind}</p>
        <h3 className="tpl-guide__title">
          <Link to={to(p.domain, p.slug)}><span className="mib-highlight--swipe">{p.title} {p.accent}</span></Link>
        </h3>
        {p.dek && <p className="tpl-guide__dek">{p.dek}</p>}
        <KitePulseTag piece={p} />
        <p className="tpl-guide__meta">{storyDate(p.written_on)} · {p.read_minutes} min read</p>
      </div>
    </article>
  )
}

/** A column card, three to a row. */
function ColCard({ p }) {
  return (
    <li className="tpl-essay">
      <article>
        <div className="tpl-essay__art mb-post__art mb-post__art--wide"><Cover cover={p.cover} /></div>
        <p className="tpl-essay__kicker">{p.kind}</p>
        <h3 className="tpl-essay__title">
          <Link to={to(p.domain, p.slug)}><span className="mib-highlight--swipe">{p.title} {p.accent}</span></Link>
        </h3>
        {p.dek && <p className="tpl-essay__dek">{p.dek}</p>}
        <KitePulseTag piece={p} />
        <p className="tpl-essay__meta">{storyDate(p.written_on)} · {p.read_minutes} min read</p>
      </article>
    </li>
  )
}

function Grid({ items }) {
  return <ol className="tpl-essays__list mb-ind-grid">{items.map((p) => <ColCard key={p.slug} p={p} />)}</ol>
}

function Sec({ id, num, label, count, title, band = false, children }) {
  return (
    <section className={`tpl-sec${band ? ' mb-ind-band' : ''}`} aria-labelledby={id}>
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={num} label={label} count={count} />
          <h2 className="tpl-h2" id={id}>{title}</h2>
        </header>
      </div>
      {children}
    </section>
  )
}

/** The name with its first word underlined, as P24 underlines one word: the
 *  underline does not wrap, so a whole long name ("Manufacturing, Supply
 *  Chain & Logistics") would run off a phone's screen. */
function Underlined({ text }) {
  const m = text.match(/^(\S+?)([,;:]?)(\s.*)?$/)
  if (!m) return text
  return <><span className="mib-underline mib-underline--ink">{m[1]}</span>{m[2]}{m[3] || ''}</>
}

/** Up to four industries (or roles) after this one in the contract's order, wrapping. */
function neighbours(all, key) {
  const self = all.find((d) => d.key === key)
  if (!self) return []
  const same = all.filter((d) => d.kind === self.kind)
  const i = same.indexOf(self)
  return [...same.slice(i + 1), ...same.slice(0, i)].slice(0, 4)
}

export default function IndustryPage({ domainKey }) {
  const state = useLoad(() => industryBlogDomain(domainKey), [domainKey])
  const [index, setIndex] = useState(null)
  useEffect(() => { industryBlogs().then(setIndex).catch(() => setIndex(null)) }, [])
  useHead(industryBlogsDomain(state.data?.domain || { key: domainKey }))
  const [on, setOn] = useState(() => new Set())
  useEffect(() => setOn(new Set()), [domainKey])

  const posts = useMemo(() => state.data?.posts || [], [state.data])
  const name = state.data?.domain?.name
  const kinds = useMemo(() => {
    const c = new Map()
    for (const p of posts) c.set(p.kind, (c.get(p.kind) || 0) + 1)
    return [...c.entries()].sort((a, b) => KINDS.indexOf(a[0]) - KINDS.indexOf(b[0]))
  }, [posts])

  if (state.error?.status === 404) return <NotFound />

  const latest = posts.reduce((d, p) => (p.written_on > d ? p.written_on : d), '')
  const live = state.data && !state.data.reason
  const filtered = on.size > 0
  let lead = null, band = null, top = [], more = []
  if (!filtered && posts.length) {
    lead = posts[0]
    const rest = posts.slice(1)
    band = rest.find((p) => BAND_KINDS.includes(p.kind)) || null
    const others = rest.filter((p) => p !== band)
    top = others.slice(0, 3)
    more = others.slice(3)
  }
  const matching = filtered ? posts.filter((p) => on.has(p.kind)) : posts
  const near = neighbours(index?.domains || [], domainKey)

  // The sections this page shows, in order, so "On this page" and the § numbers agree.
  const secs = []
  if (lead) secs.push({ id: 'ind-lead', label: 'Lead story', title: 'Start here' })
  if (top.length) secs.push({ id: 'ind-top', label: 'Top stories', count: top.length, title: 'Read next' })
  if (band) secs.push({ id: 'ind-band', label: 'The big question', title: 'One question, weighed from both sides' })
  if (more.length) secs.push({ id: 'ind-more', label: 'More stories', count: more.length, title: 'More from the desk' })
  if (filtered) secs.push({ id: 'ind-match', label: 'Chosen formats', count: matching.length, title: [...on].join(', ') })
  if (near.length) secs.push({ id: 'ind-near', label: index.domains.find((d) => d.key === domainKey)?.kind === 'function' ? 'Other roles' : 'Other industries', title: 'Next to this one' })
  const num = (id) => secs.findIndex((s) => s.id === id) + 1
  const sec = (id) => secs.find((s) => s.id === id)

  const toggle = (k) => setOn((s) => {
    const n = new Set(s)
    if (n.has(k)) n.delete(k)
    else n.add(k)
    return n
  })

  return (
    <div className="mb-blogs">
      <section className="tpl-mx" aria-labelledby="ind-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/blogs">Blogs</Link></li>
                <li><Link to={BASE}>AI in industries</Link></li>
                <li><span aria-current="page">{name || 'Industry'}</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="ind-title">
              AI in <Underlined text={name || 'this industry'} />
            </h1>
            <p className="tpl-mx__meta">
              {state.loading ? 'Reading the stories…'
                : live ? (posts.length ? `${stories(posts.length)} · newest ${storyDate(latest)}` : 'No stories yet') : ''}
            </p>
            {name && (
              <p className="tpl-mx__lead">
                Reporting on how AI is changing {name.toLowerCase()}, <span className="mib-highlight">written for
                the people who work in it</span>.
              </p>
            )}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={workshopArt} tone="t2" small num="Plate 1"
                   caption={posts.length ? `The workshop. ${stories(posts.length)} on the bench.` : 'The workshop.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">In our own words</span>
              Each story is written from public posts the board collected on AI in this line of work, with its
              sources at the end. Posts from X and Reddit appear as the platforms&rsquo; own embeds.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Read by a person</span>
              A person approves every story before it is shown here. Nothing here is advice.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-ind tpl-idetail">
        {state.loading && <div className="mb-blogs__skel" aria-hidden="true" />}
        {state.error && <p className="mb-blogs__err">The stories could not be read: {state.error.message}</p>}
        {state.data?.reason && <p className="tpl-nores__p">{state.data.reason}</p>}

        {live && posts.length === 0 && (
          <aside className="mib-callout mib-callout--disclosure" role="note" aria-label="No stories yet">
            <p className="mib-callout__label">No stories on {name} yet</p>
            <p className="mib-callout__body">
              Stories are written from the posts the board collects for this industry, and each one is approved by
              a person before it appears here. <Link to={BASE}>See every industry</Link>.
            </p>
          </aside>
        )}

        {posts.length > 0 && (
          <>
            {secs.length > 2 && (
              <nav className="mib-rail mib-rail--strip tpl-strip" aria-label={`On this page, ${name}`}>
                <p className="mib-rail__title">On this page</p>
                <ol>
                  {secs.map((s, i) => (
                    <li key={s.id}><a href={`#${s.id}`}><span className="mib-rail__num">{String(i + 1).padStart(2, '0')}</span>{s.label}</a></li>
                  ))}
                </ol>
              </nav>
            )}
            {kinds.length > 1 && (
              <div className="tpl-postbar" role="group" aria-label="Show formats">
                <span className="tpl-index__k">Show</span>
                <div className="mib-chip-group">
                  {kinds.map(([k, c]) => (
                    <button key={k} type="button" className="mib-chip mib-chip--sm" aria-pressed={on.has(k)} onClick={() => toggle(k)}>
                      {k}<span className="mib-chip__count">{c}</span>
                    </button>
                  ))}
                </div>
                <span className="tpl-postcount" role="status">{matching.length} of {stories(posts.length)}</span>
                {filtered && <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => setOn(new Set())}>Show all</button>}
              </div>
            )}

            {lead && <Sec {...sec('ind-lead')} num={num('ind-lead')}><RowCard p={lead} lead /></Sec>}
            {top.length > 0 && <Sec {...sec('ind-top')} num={num('ind-top')}><Grid items={top} /></Sec>}
            {band && <Sec {...sec('ind-band')} num={num('ind-band')} band><RowCard p={band} /></Sec>}
            {more.length > 0 && <Sec {...sec('ind-more')} num={num('ind-more')}><Grid items={more} /></Sec>}
            {filtered && <Sec {...sec('ind-match')} num={num('ind-match')}><Grid items={matching} /></Sec>}
          </>
        )}

        {near.length > 0 && (
          <Sec {...sec('ind-near')} num={num('ind-near')}>
            <ul className="tpl-iother">
              {near.map((d) => <li key={d.key}><Link to={to(d.key)}>{d.name}</Link></li>)}
            </ul>
            <p className="tpl-iother__all">
              <Link className="mib-link mib-link--marked" to={BASE}>
                <span className="mib-link__text">All {index.domains.length} industries and roles</span>
                <span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </p>
          </Sec>
        )}
      </div>
    </div>
  )
}
