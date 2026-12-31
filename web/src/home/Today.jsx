/**
 * §1 READ TODAY: the essays shelf (the team's T01 §4, `hv2-blog`), then a band
 * with our Analysis, written each morning, beside the newest headlines.
 *
 * The shelf has two tabs, the essays and the essays on AI in industries. The
 * industry count is per industry, as `/industry-blogs` serves it; where every
 * industry is at zero the tab says that in words rather than drawing an empty
 * shelf (rule 4).
 */
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnalysisCard, AnalysisItem, KIND_COLOUR } from '../news/hubParts'
import { headlinePath } from '../news/hubParts'
import { KitePulseTag } from '../components/KitePulseNote'
import { coverSrc } from '../blogs/cover'
import { essaysOnly, newest, useNear, useRead } from './data'
import { SecHead, shortDay, since } from './marks'

const SHELF = 6
const HEADLINES = 9
const CARDS = 2
const LIST = 3

// contract/news_sources.yaml, `coverage_kinds`: a source's group -> its kind.
const KIND_OF_GROUP = { lab: 'vendor', selected: 'press', writer: 'newsletter', release: 'release' }
const KIND_LABEL = { vendor: 'AI lab', press: 'News site', newsletter: 'Newsletter', release: 'Release' }

export function EssayCard({ p }) {
  const c = coverSrc(p)
  const meta = [shortDay(p.published_at), p.read ? `${p.read} min read` : null].filter(Boolean).join(' · ')
  return (
    <li className="tpl-essay">
      <article>
        <div className="tpl-essay__art mb-essay__art">
          {c
            ? <img src={c.src} alt={c.alt} loading="lazy" decoding="async" />
            : <span className="mb-essay__none" aria-hidden="true">{p.kicker}</span>}
        </div>
        {c?.credit && <small className="mb-essay__credit">{c.credit}</small>}
        {p.kicker && <p className="tpl-essay__kicker">{p.kicker}</p>}
        <h3 className="tpl-essay__title">
          <Link to={`/blogs/${encodeURIComponent(p.slug)}`}><span className="mib-highlight--swipe">{p.title}</span></Link>
        </h3>
        {p.dek && <p className="tpl-essay__dek">{p.dek}</p>}
        <KitePulseTag piece={p} />
        {meta && <p className="tpl-essay__meta">{meta}</p>}
      </article>
    </li>
  )
}

/** The team's sideways shelf, with its previous/next buttons. */
export function Shelf({ items, label, card = (p) => <EssayCard key={p.slug} p={p} /> }) {
  const list = useRef(null)
  const [at, setAt] = useState(0)
  // How many cards fit is read from the list, which does not exist on the
  // first render (it said "1–3 of 6" on a phone showing one): count again once
  // it is on the page, and whenever the window changes width.
  const [, recount] = useState(0)
  useEffect(() => {
    recount((n) => n + 1)
    const on = () => recount((n) => n + 1)
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  const per = () => {
    const el = list.current
    const first = el?.querySelector('.tpl-essay')
    return el && first ? Math.max(1, Math.round(el.clientWidth / first.getBoundingClientRect().width)) : 3
  }
  const go = (dir) => {
    const el = list.current
    const kids = el ? [...el.querySelectorAll('.tpl-essay')] : []
    const next = Math.min(Math.max(0, at + dir * per()), Math.max(0, kids.length - per()))
    kids[next]?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' })
    setAt(next)
  }
  const shown = Math.min(items.length, at + per())
  return (
    <div>
      <div className="tpl-essays__head">
        <div className="tpl-shelfnav">
          <p className="tpl-shelfnav__status" aria-live="polite">{at + 1 >= shown ? shown : `${at + 1}–${shown}`} of {items.length}</p>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-label={`Previous ${label}`}
                  onClick={() => go(-1)} disabled={at === 0}>‹</button>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-label={`Next ${label}`}
                  onClick={() => go(1)} disabled={shown >= items.length}>›</button>
        </div>
      </div>
      <ol className="tpl-essays__list" tabIndex={0} aria-label={`${label}, scroll sideways`} ref={list}
          onScroll={(e) => {
            const el = e.currentTarget
            const first = el.querySelector('.tpl-essay')
            if (first) setAt(Math.round(el.scrollLeft / (first.getBoundingClientRect().width + 28)))
          }}>
        {items.map(card)}
      </ol>
    </div>
  )
}

function Industries({ near }) {
  const r = useRead('industries', near)
  if (r.error) return <p className="mb-quiet">The industry essays could not be read: {r.error}</p>
  if (!r.data) return <div className="mb-skel" style={{ height: 180 }} />
  const ds = r.data.domains || []
  const written = ds.filter((d) => d.stories > 0)
  return (
    <div>
      <p className="mb-ind__lead">
        {written.length === 0
          ? <>None of the {ds.length} industries we follow has a published essay yet. Each one is listed here, and fills in as its first essay is approved.</>
          : <>{written.length} of the {ds.length} industries we follow have published essays.</>}
      </p>
      <ul className="mb-ind__list">
        {ds.map((d) => (
          <li key={d.key}>
            <span>{d.name}</span>
            <b className={d.stories ? '' : 'is-none'}>{d.stories ? `${d.stories} ${d.stories === 1 ? 'essay' : 'essays'}` : 'none yet'}</b>
          </li>
        ))}
      </ul>
      <p>
        <Link className="mib-link mib-link--mono" to="/blogs/ai-in-industries">
          <span className="mib-link__text">AI in industries</span><span className="mib-link__arrow" aria-hidden="true">→</span>
        </Link>
      </p>
    </div>
  )
}

function Essays({ near }) {
  const [tab, setTab] = useState('all')
  const r = useRead('blogs', near)
  // The latest essays. Guides, tutorials and error fixes are listed under Guides
  // only (anooj, 2026-12-29; blogs/guideKinds.js).
  const posts = r.data?.posts
    ? essaysOnly(r.data.posts).sort(newest).slice(0, SHELF)
    : null
  return (
    <div>
      <div className="mib-tabs mb-shelf__tabs">
        <div className="mib-tabs__list" role="tablist" aria-label="Essays">
          {[['all', 'Essays'], ['industry', 'AI in industries']].map(([k, label], i) => (
            <button key={k} type="button" role="tab" className="mib-tab" id={`et-${k}`} aria-controls={`ep-${k}`}
                    aria-selected={tab === k} tabIndex={tab === k ? 0 : -1} onClick={() => setTab(k)}>
              <span className="mib-tab__num">0{i + 1}</span><span className="mib-tab__label">{label}</span>
            </button>
          ))}
        </div>
      </div>
      <div role="tabpanel" id="ep-all" aria-labelledby="et-all" hidden={tab !== 'all'}>
        {r.error && <p className="mb-quiet">The essays could not be read: {r.error}</p>}
        {!r.error && !posts && <div className="mb-skel" style={{ height: 320 }} />}
        {posts?.length === 0 && <p className="mb-quiet">No essay is published yet.</p>}
        {posts?.length > 0 && <Shelf items={posts} label="essays" />}
        <p className="tpl-essays__all">
          <Link className="mib-link mib-link--mono" to="/blogs"><span className="mib-link__text">All essays</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
          {' · '}
          <Link className="mib-link mib-link--mono" to="/blogs/guides"><span className="mib-link__text">Guides</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
        </p>
      </div>
      <div role="tabpanel" id="ep-industry" aria-labelledby="et-industry" hidden={tab !== 'industry'}>
        {tab === 'industry' && <Industries near={near} />}
      </div>
    </div>
  )
}

function Analysis({ near }) {
  const r = useRead('reports', near)
  const reports = r.data?.reports
  return (
    <div>
      <h3 className="mb-colhead">Our analysis <small>written each morning, approved by a person</small></h3>
      {r.error && <p className="mb-quiet">The analysis could not be read: {r.error}</p>}
      {!r.error && !reports && <div className="mb-skel" style={{ height: 260 }} />}
      {reports?.length === 0 && <p className="mb-quiet">No analysis is published yet.</p>}
      {reports?.length > 0 && (
        <>
          <ol className="tpl-ancards mb-ancards">
            {reports.slice(0, CARDS).map((x) => <li key={x.id}><AnalysisCard r={x} label={r.data.picture_label} /></li>)}
          </ol>
          {reports.length > CARDS && (
            <ol className="tpl-nlist mb-more-analysis" aria-label="Earlier analysis">
              {reports.slice(CARDS, CARDS + LIST).map((x) => <AnalysisItem key={x.id} r={x} />)}
            </ol>
          )}
        </>
      )}
      <p className="mb-more">
        <Link className="mib-link mib-link--mono" to="/ai-news"><span className="mib-link__text">All analysis, on the News page</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </div>
  )
}

/** A week of headlines in the shape the list needs: label, kind and time from the feed's sources. */
export function headlines(data) {
  if (!data?.items) return null
  const src = Object.fromEntries((data.sources || []).map((s) => [s.key, s]))
  return [...data.items]
    .filter((h) => h.published_at || h.first_seen_at)
    .map((h) => ({
      ...h,
      at: h.published_at || h.first_seen_at,
      label: src[h.source_key]?.label || h.source_key,
      kind: KIND_OF_GROUP[src[h.source_key]?.group] || null,
    }))
    .sort((a, b) => b.at.localeCompare(a.at))
}

export function HeadlineList({ items, now }) {
  return (
    <ol className="tpl-nlist tpl-nlatest mb-heads">
      {items.map((h) => (
        <li key={h.id}>
          <span className="tpl-nlatest__k" style={{ '--_c': KIND_COLOUR[h.kind] || 'var(--text-tertiary)' }}>
            {KIND_LABEL[h.kind] || 'Source'} · {h.label}
          </span>
          <Link to={headlinePath(h)}>{h.title}</Link>
          <time dateTime={h.at}>{since(h.at, now)}</time>
        </li>
      ))}
    </ol>
  )
}

function Headlines({ near }) {
  const r = useRead('news', near)
  const all = headlines(r.data)
  const [now] = useState(() => Date.now())
  return (
    <div>
      <h3 className="mb-colhead">Latest headlines <small>{r.data ? `${r.data.population.items_in_window} in the last 7 days` : 'from the sources we read'}</small></h3>
      {r.error && <p className="mb-quiet">The headlines could not be read: {r.error}</p>}
      {!r.error && !all && <div className="mb-skel" style={{ height: 260 }} />}
      {all?.length === 0 && <p className="mb-quiet">No headline arrived in the last 7 days.</p>}
      {all?.length > 0 && <HeadlineList items={all.slice(0, HEADLINES)} now={now} />}
      <p className="mb-more">
        <Link className="mib-link mib-link--mono" to="/ai-news"><span className="mib-link__text">The News page</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </div>
  )
}

export default function Today() {
  const [ref, near] = useNear()
  return (
    <section className="tpl-sec hv2-blog" aria-labelledby="h-home-1" id="read" ref={ref}>
      <SecHead num={1} label="Read today" id="h-home-1" title="Essays, news and our analysis"
               dek="What changed, what it means and what engineers found, in one place."
               note={{ label: 'Written how', text: 'Every essay and analysis keeps what engineers reported apart from what providers claimed, and links its sources.' }} />
      <Essays near={near} />
      <div className="mb-today__band">
        <Analysis near={near} />
        <Headlines near={near} />
      </div>
    </section>
  )
}
