import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { blogPosts } from '../api'
import { useHead } from '../seo/head'
import { guidesHead } from '../seo/pages'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import deskArt from '../design/art/menu-blogs.svg.html?raw'
import { KitePulseTag } from '../components/KitePulseNote'
import { GUIDE_LABEL, GUIDE_TABS, formatOf, isMigrationGuide } from './guideKinds'
import { coverSrc, dayLabel } from './cover'
import '../design/blogs.css'

/**
 * GUIDES (2026-10-30, anooj): Blogs -> Guides, `/blogs/guides`.
 *
 * Three kinds of guide, one hub:
 *   Migration guides  written posts on moving between two models, each with a
 *                     verified-facts box built from the registry (GuideFacts)
 *   Developer guides  how to do one task with one provider's API, and error
 *                     fixes (labelled), written from the providers' official
 *                     cookbooks and SDK release notes (Guides phase B,
 *                     2026-10-30); their code is copied from those sources
 *   Tutorials         one official cookbook notebook, built step by step
 *
 * ON THE TEAM'S T11 TEMPLATE (anooj, 2026-12-14; T11 is Approved in the
 * handover, its v2 visual theme pending sign-off): masthead with plate and
 * notes, then tabs by kind, a search and a model filter, and one card per
 * guide - the guide's own figure in the art panel. A migration guide with no
 * figure gets the template's two-box drawing of its two models; any other
 * guide with none shows no art.
 *
 * A tab with no approved post says so rather than showing an empty list
 * (rule 4). Which format goes under which tab is guideKinds.js GUIDE_TABS.
 * THE SERVER DECIDES WHAT IS LISTED: approved posts only, as the blog index.
 */
const TABS = GUIDE_TABS

const whenOf = (p) => String(p.published_at || '')
/** What a guide covers: a migration guide's two models; another guide's provider. */
const coversOf = (p) => {
  const tags = (p.tags || []).filter((t) => t && t !== p.kicker && t !== p.tag)
  return isMigrationGuide(p) ? tags : tags.slice(0, 1)
}

/** The template's drawing for a migration guide: model A, an arrow, model B. */
function MoveArt({ a, b }) {
  const id = `ga-ar-${a}-${b}`.replace(/[^\w-]/g, '')
  return (
    <svg className="tpl-guide__svg" viewBox="0 0 360 200" aria-hidden="true" focusable="false">
      <defs>
        <marker id={id} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0 0 L8 4 L0 8 Z" className="ga-t" />
        </marker>
      </defs>
      <rect x="0" y="0" width="360" height="200" className="ga-bg" />
      <rect x="18" y="62" width="138" height="66" rx="4" className="ga-box ga-box--a" />
      <rect x="204" y="62" width="138" height="66" rx="4" className="ga-box ga-box--b" />
      <text x="87" y="100" textAnchor="middle" className="ga-t">{a}</text>
      <text x="273" y="100" textAnchor="middle" className="ga-t">{b}</text>
      <path d="M160 95 L198 95" className="ga-arrow" markerEnd={`url(#${id})`} />
    </svg>
  )
}

function Card({ p }) {
  const c = coverSrc(p)
  const covers = coversOf(p)
  const [a, b] = covers
  const draw = !c && isMigrationGuide(p) && a && b
  const on = dayLabel(p.published_at)
  const label = GUIDE_LABEL[formatOf(p)] || p.kicker || 'Guide'
  return (
    <li>
      <article className={`tpl-guide${c || draw ? '' : ' mb-post--bare'}`}>
        {c && (
          <div className={`tpl-guide__art mb-post__art${c.drawn ? ' is-drawn' : ''}`}>
            <img src={c.src} alt={c.alt} loading="lazy" decoding="async" />
            {c.credit && <small className="mb-post__credit">{c.credit}</small>}
          </div>
        )}
        {draw && <div className="tpl-guide__art"><MoveArt a={a} b={b} /></div>}
        <div className="tpl-guide__body">
          <p className="tpl-guide__kicker">{[label, ...covers].join(' · ')}</p>
          <h3 className="tpl-guide__title">
            <Link to={`/blogs/${encodeURIComponent(p.slug)}`}><span className="mib-highlight--swipe">{p.title}</span></Link>
          </h3>
          {p.dek && <p className="tpl-guide__dek">{p.dek}</p>}
          <KitePulseTag piece={p} />
          <p className="tpl-guide__meta">
            {[p.read ? `${p.read} min read` : null, on ? `published ${on}` : null].filter(Boolean).join(' · ')}
          </p>
        </div>
      </article>
    </li>
  )
}

export default function Guides() {
  useHead(guidesHead())
  const [sp, setSp] = useSearchParams()
  const tab = TABS.find((t) => t.key === sp.get('tab')) || TABS[0]
  const model = sp.get('model') || ''
  const [posts, setPosts] = useState(null)
  const [err, setErr] = useState(null)
  const [q, setQ] = useState('')
  const tabRefs = useRef({})

  useEffect(() => { blogPosts().then((d) => setPosts(d.posts || [])).catch((e) => setErr(e.message)) }, [])

  const byTab = useMemo(() => {
    const out = {}
    for (const t of TABS) out[t.key] = (posts || []).filter((p) => t.formats.includes(formatOf(p)))
    return out
  }, [posts])
  const total = TABS.reduce((n, t) => n + byTab[t.key].length, 0)
  const options = useMemo(() => [...new Set(byTab[tab.key].flatMap(coversOf))].sort(), [byTab, tab])
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return byTab[tab.key]
      .filter((p) => !model || coversOf(p).includes(model))
      .filter((p) => !needle || [p.title, p.dek, ...(p.tags || [])].join(' ').toLowerCase().includes(needle))
      .sort((x, y) => whenOf(y).localeCompare(whenOf(x)) || String(x.title).localeCompare(String(y.title)))
  }, [byTab, tab, model, q])

  const go = (patch) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k) }
    setSp(next, { replace: true })
  }
  const pick = (t) => go({ tab: t.key === TABS[0].key ? '' : t.key, model: '' })
  // The tablist's keys, as the library's tabs expect: arrows move, Home/End jump.
  const onKey = (e) => {
    const i = TABS.findIndex((t) => t.key === tab.key)
    const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: TABS.length - 1 }[e.key]
    if (j == null) return
    e.preventDefault()
    const t = TABS[(j + TABS.length) % TABS.length]
    pick(t)
    tabRefs.current[t.key]?.focus()
  }

  const n = (k) => byTab[k].length
  const migration = TABS[0].key
  const kindWord = tab.key === migration ? 'model' : 'provider'

  return (
    <div className="mb-blogs">
      <section className="tpl-mx tpl-mx--guides" aria-labelledby="gh-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/blogs">Blogs</Link></li>
                <li><span aria-current="page">Guides</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="gh-title">
              Guides for switching and running <span className="mib-underline">AI models</span>
            </h1>
            <p className="tpl-mx__meta">
              {posts ? TABS.map((t) => `${n(t.key)} ${t.label.toLowerCase()}`).join(' · ') : 'Reading the guides…'}
            </p>
            <p className="tpl-mx__lead">
              {posts && <><span className="mib-circle">{total}</span>{' '}</>}
              guides for engineers building with AI: moving a workload from one model to another, calling a
              provider&rsquo;s API for one task, and following an official notebook step by step. Their code
              is <span className="mib-highlight">copied from each provider&rsquo;s own documentation and checked
              against it</span>; what engineers reported is kept apart, as their reports.
            </p>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={deskArt} tone="t2" small num="Plate 1"
                   caption={posts ? `The desk. ${total} guides, each filed with the models or provider it covers.` : 'The desk.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Where the code comes from</span>
              The providers&rsquo; own cookbooks and SDK release notes, copied and checked against them, never
              written from memory.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Migration guides</span>
              Each carries a box of facts for both models, read from our model list when the guide is
              opened.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-guides">
        <Eyebrow num={1} label="Guides by type" count={posts ? total : null} />
        {err && <p className="mb-blogs__err">The guides could not be read: {err}</p>}
        {!posts && !err && <div className="mb-blogs__skel" aria-hidden="true" />}

        {posts && (
          <div className="mib-tabs">
            <div className="mib-tabs__list tpl-guides__tabs" role="tablist" aria-label="Guide type" onKeyDown={onKey}>
              {TABS.map((t) => (
                <button key={t.key} ref={(el) => { tabRefs.current[t.key] = el }} type="button" role="tab"
                        className="mib-tab" id={`gt-${t.key}`} aria-controls={`gp-${t.key}`}
                        aria-selected={t.key === tab.key} tabIndex={t.key === tab.key ? 0 : -1}
                        onClick={() => pick(t)}>
                  <span className="mib-tab__label">{t.label}</span>
                  <span className="mib-tab__count">{n(t.key)}</span>
                </button>
              ))}
            </div>

            {n(tab.key) > 0 && (
              <div className="tpl-guides__bar">
                <div className="mib-field tpl-guides__q">
                  <label className="mib-sr-only" htmlFor="gq">Find a guide or a {kindWord}</label>
                  <div className="mib-search mib-search--sm">
                    <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
                         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <circle cx="7.5" cy="7.5" r="5" /><path d="m11.3 11.3 4.2 4.2" />
                    </svg>
                    <input className="mib-search__input" id="gq" type="search" autoComplete="off"
                           placeholder={`Find a guide or a ${kindWord}…`} value={q} onChange={(e) => setQ(e.target.value)} />
                    {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
                  </div>
                </div>
                <div className="mib-field">
                  <label className="mib-field__label" htmlFor="gm">{tab.key === migration ? 'Model' : 'Provider'}</label>
                  <div className="mib-select mib-select--sm">
                    <select id="gm" value={model} onChange={(e) => go({ model: e.target.value })}>
                      <option value="">{tab.key === migration ? 'All models' : 'All providers'}</option>
                      {options.map((m) => <option key={m} value={m}>{m}</option>)}
                    </select>
                  </div>
                </div>
                <p className="tpl-guides__count" role="status">{shown.length} of {n(tab.key)} guides</p>
              </div>
            )}

            <div className="mib-tabs__panel tpl-guides__panel" role="tabpanel" id={`gp-${tab.key}`} aria-labelledby={`gt-${tab.key}`}>
              <h2 className="mib-sr-only">{tab.label}</h2>
              {n(tab.key) === 0 && (
                <p className="tpl-guides__none">
                  No {tab.label.toLowerCase()} have been approved yet. A guide gives steps you can follow, so it rests
                  on each provider&rsquo;s own documentation, with every code sample copied from it; one appears here
                  once a person on the team has approved it.
                </p>
              )}
              {n(tab.key) > 0 && shown.length === 0 && (
                <p className="tpl-guides__none">
                  No {tab.label.toLowerCase()} match.{' '}
                  <button type="button" className="mib-link" onClick={() => { setQ(''); go({ model: '' }) }}>
                    <span className="mib-link__text">Clear the search and the filter</span>
                  </button>
                </p>
              )}
              {shown.length > 0 && (
                <ol className="tpl-guides__list">
                  {shown.map((p) => <Card key={p.slug} p={p} />)}
                </ol>
              )}
            </div>
          </div>
        )}

        <p className="tpl-guides__foot">
          Every guide was read and approved by a person on the team before it appeared here. Essays in every other
          format are on the <Link to="/blogs">Blogs</Link> page.
        </p>
      </div>
    </div>
  )
}
