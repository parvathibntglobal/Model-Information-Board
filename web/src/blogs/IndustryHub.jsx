import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { industryBlogs } from '../api'
import { useHead } from '../seo/head'
import { industryBlogsHub } from '../seo/pages'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import shelfArt from '../design/art/industries-shelf.svg.html?raw'
import '../design/blogs.css'

/**
 * BLOGS -> AI IN INDUSTRIES, THE HUB, on the team's library (anooj,
 * 2026-12-14; local draft). `/blogs/ai-in-industries`.
 *
 * The library has no template for this page. The handover's P23 is the
 * signed-in Industry AI lane (/ai-in-industries), a different page, and it is
 * Provisional; only its card list (tpl-icards) and its shelf plate are
 * borrowed here, with the Blogs index's masthead. An industry's own page and a
 * story keep the demo design Parvathi asked for (routes/IndustryBlogs.jsx)
 * until the team decides otherwise.
 *
 * Industries and roles come from contract/industry_ai.yaml through
 * GET /industry-blogs, each with its count of approved stories. An industry
 * with none says so in words (rule 4); it is never hidden.
 */

const BASE = '/blogs/ai-in-industries'
const fmt = (x) => Number(x || 0).toLocaleString('en-GB')
const stories = (k) => `${fmt(k)} ${k === 1 ? 'story' : 'stories'}`

function Cards({ items, start }) {
  return (
    <ol className="tpl-icards">
      {items.map((d, i) => (
        <li key={d.key}>
          <article className="tpl-icard">
            <p className="tpl-icard__no">{String(start + i + 1).padStart(2, '0')}</p>
            <h3 className="tpl-icard__t"><Link to={`${BASE}/${encodeURIComponent(d.key)}`}>{d.name}</Link></h3>
            <p className="tpl-icard__m">
              {d.stories ? <><b>{fmt(d.stories)}</b> {d.stories === 1 ? 'story' : 'stories'}</> : <span className="mb-none">No stories yet</span>}
            </p>
          </article>
        </li>
      ))}
    </ol>
  )
}

export default function IndustryHub() {
  useHead(industryBlogsHub())
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [q, setQ] = useState('')
  useEffect(() => { industryBlogs().then(setData).catch((e) => setErr(e.message)) }, [])

  const domains = data?.domains || []
  const total = domains.reduce((s, d) => s + (d.stories || 0), 0)
  const withStories = domains.filter((d) => d.stories).length
  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const hit = (d) => !needle || d.name.toLowerCase().includes(needle)
    return [
      { key: 'industry', label: 'Industries', title: 'By industry', items: domains.filter((d) => d.kind !== 'function') },
      { key: 'function', label: 'Roles', title: 'By role, in any industry', items: domains.filter((d) => d.kind === 'function') },
    ].map((g) => ({ ...g, all: g.items.length, items: g.items.filter(hit) }))
  }, [domains, q])
  const shown = groups.reduce((s, g) => s + g.items.length, 0)
  const live = data && !data.reason

  return (
    <div className="mb-blogs">
      <section className="tpl-mx tpl-mx--blogs" aria-labelledby="ih-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/blogs">Blogs</Link></li>
                <li><span aria-current="page">AI in industries</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="ih-title">AI in <span className="mib-underline mib-underline--ink">industries</span></h1>
            <p className="tpl-mx__meta">
              {live ? `${domains.length} industries and roles · ${total ? `${stories(total)} in ${withStories}` : 'no stories approved yet'}` : 'Reading the industries…'}
            </p>
            <p className="tpl-mx__lead">
              How AI is changing real work, one industry at a time: <span className="mib-highlight">what the
              people in each line of work report</span> about the tools they tried, what stuck and what they
              went back on.
            </p>
            {live && total === 0 && (
              <aside className="mib-callout mib-callout--disclosure" role="note" aria-label="Where the stories are">
                <p className="mib-callout__label">No stories approved yet</p>
                <p className="mib-callout__body">
                  Each industry&rsquo;s page is ready and will list its stories as soon as a person on the team
                  approves them. Until then, the essays on the <Link to="/blogs">Blogs</Link> page cover AI at work
                  across fields.
                </p>
              </aside>
            )}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={shelfArt} tone="t2" small num="Plate 1"
                   caption={live ? `The shelf. ${domains.length} slots, one for each industry or role.` : 'The shelf.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Industries and roles</span>
              An industry is a line of business, such as legal or retail. A role is a kind of work done in
              many of them, such as sales or design.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-ind">
        {err && <p className="mb-blogs__err">The industries could not be read: {err}</p>}
        {!data && !err && <div className="mb-blogs__skel" aria-hidden="true" />}
        {data?.reason && <p className="tpl-nores__p">{data.reason}</p>}

        {live && (
          <>
            <div className="tpl-indbar">
              <div className="mib-field tpl-indbar__f">
                <label className="mib-field__label" htmlFor="ih-q">Find an industry or role</label>
                <div className="mib-search">
                  <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
                       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="7.5" cy="7.5" r="5" /><path d="m11.3 11.3 4.2 4.2" />
                  </svg>
                  <input className="mib-search__input" id="ih-q" type="search" autoComplete="off"
                         placeholder="e.g. legal, marketing" value={q} onChange={(e) => setQ(e.target.value)} />
                  {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
                </div>
              </div>
              <span className="tpl-postcount" role="status">{shown} of {domains.length}</span>
            </div>
            {shown === 0 && <p className="tpl-nores__p">No industry or role matches that name.</p>}
            {groups.map((g, i) => g.items.length > 0 && (
              <section key={g.key} className="tpl-sec" aria-labelledby={`ih-${g.key}`}>
                <div className="tpl-sec__head">
                  <header className="tpl-chapter__head">
                    <Eyebrow num={i + 1} label={g.label} count={g.all} />
                    <h2 className="tpl-h2" id={`ih-${g.key}`}>{g.title}</h2>
                  </header>
                </div>
                <Cards items={g.items} start={i === 0 ? 0 : groups[0].all} />
              </section>
            ))}
          </>
        )}
      </div>
    </div>
  )
}
