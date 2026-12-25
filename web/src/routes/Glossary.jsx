import { useEffect, useMemo, useState } from 'react'
import { Link, Route, Routes, useParams, useSearchParams } from 'react-router-dom'
import { glossaryTerm, glossaryTerms } from '../api'
import NotFound from '../components/NotFound'
import { useHead } from '../seo/head'
import { aiGlossaryHead, aiGlossaryTermHead } from '../seo/pages'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import cardsArt from '../design/art/glossary-catalogue.svg.html?raw'
import '../design/blogs.css'
import { KitePulseNote, KitePulseTag } from '../components/KitePulseNote'

/**
 * THE AI GLOSSARY (2026-10-20): what each concept IS, in one short paragraph.
 *
 *   /glossary         every term, A to Z, with a search and the subjects
 *   /glossary/<slug>  one term: the paragraph, its related terms, A-Z neighbours
 *
 * ON THE TEAM'S T18 / T19 TEMPLATES (anooj, 2026-12-14; local draft, both
 * "Pending Design Approval" in the handover): the card catalogue - masthead
 * with plate and notes, a search, one chip per subject with its count, the
 * letter strip, letter sections of numbered cards - and a term page whose
 * masthead holds the definition, then the related terms.
 *
 * T19's "On the board" figure (a term's own list of models) is left out: the
 * glossary API carries no per-term figures, and a figure drawn without data
 * would be a placeholder. The words come from glossary.yaml through
 * /glossary-terms (judge/glossary.py); nothing is written here.
 */

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('')

function letterOf(term) {
  const c = (term || '').trim()[0]?.toUpperCase() || '#'
  return /[A-Z]/.test(c) ? c : '#'
}

const no = (i) => String(i + 1).padStart(3, '0')

export default function Glossary() {
  return (
    <div className="mb-blogs">
      <Routes>
        <Route index element={<GlossaryIndex />} />
        <Route path=":slug" element={<GlossaryTerm />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </div>
  )
}

function GlossaryIndex() {
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [q, setQ] = useState('')
  const [sp, setSp] = useSearchParams()
  const cat = sp.get('cat') || ''
  useHead(aiGlossaryHead())
  useEffect(() => { glossaryTerms().then(setData).catch((e) => setErr(e.message)) }, [])

  const terms = useMemo(() => [...(data?.terms || [])]
    .sort((a, b) => a.term.localeCompare(b.term, 'en', { sensitivity: 'base' })), [data])
  // A card's number is its place in the whole A-Z list, so a filter never renumbers it.
  const numberOf = useMemo(() => new Map(terms.map((t, i) => [t.slug, no(i)])), [terms])
  const cats = data?.categories || []
  const catName = Object.fromEntries(cats.map((c) => [c.key, c.name]))
  const perCat = useMemo(() => {
    const m = {}
    for (const t of terms) m[t.category] = (m[t.category] || 0) + 1
    return m
  }, [terms])

  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const rows = terms.filter((t) => (!cat || t.category === cat)
      && (!needle || [t.term, ...(t.aka || []), t.teaser].join(' ').toLowerCase().includes(needle)))
    const by = {}
    for (const t of rows) (by[letterOf(t.term)] ||= []).push(t)
    return Object.entries(by).sort(([a], [b]) => a.localeCompare(b))
  }, [terms, q, cat])

  const present = new Set(groups.map(([l]) => l))
  const shown = groups.reduce((n, [, ts]) => n + ts.length, 0)
  const setCat = (k) => {
    const next = new URLSearchParams(sp)
    if (k && k !== cat) next.set('cat', k)
    else next.delete('cat')
    setSp(next, { replace: true })
  }

  return (
    <>
      <section className="tpl-mx" aria-labelledby="gl-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/blogs">Blogs</Link></li>
                <li><span aria-current="page">Glossary</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="gl-title">AI <span className="mib-underline">glossary</span></h1>
            <p className="tpl-mx__meta">
              {data ? `${terms.length} terms · ${cats.length} subjects · A to Z` : 'Reading the glossary…'}
            </p>
            <p className="tpl-mx__lead">
              {/* The term count is said once, in the meta line above (slop audit,
                  2026-12-23: it appeared five times before the first term). */}
              Terms you meet when choosing, prompting and running AI, each defined in one plain paragraph:
              <span className="mib-highlight"> enough to get the idea</span>, with the related terms beside it.
            </p>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={cardsArt} tone="t2" small num="Plate 1"
                   caption="The card catalogue, filed A to Z and by subject." />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Plain words</span>
              A definition says what the term means, in one paragraph, without the maths. Where a term has
              another common name, the card gives it.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap">
        {err && <p className="mb-blogs__err">The glossary could not be read: {err}</p>}
        {!data && !err && <div className="mb-blogs__skel" aria-hidden="true" />}

        {data && (
          <>
            <div className="tpl-gtools">
              <div className="mib-field">
                <label className="mib-field__label" htmlFor="gl-q">Find a term</label>
                <div className="mib-search">
                  <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5"
                       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="7.5" cy="7.5" r="5" /><path d="m11.3 11.3 4.2 4.2" />
                  </svg>
                  <input className="mib-search__input" id="gl-q" type="search" autoComplete="off"
                         placeholder="Search terms" value={q} onChange={(e) => setQ(e.target.value)} />
                  {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
                </div>
              </div>
              {/* Speaks only when a search or subject narrows the list; the live
                  region stays in the page so a screen reader hears the change. */}
              <p className="tpl-gcount" role="status">{shown !== terms.length ? `${shown} of ${terms.length} terms` : ''}</p>
              <div className="mib-chip-group tpl-gcats" role="group" aria-label="Subject">
                {cats.map((c) => (
                  <button key={c.key} type="button" className="mib-chip mib-chip--sm"
                          aria-pressed={cat === c.key} onClick={() => setCat(c.key)}>
                    {c.name}<span className="mib-chip__count">{perCat[c.key] || 0}</span>
                  </button>
                ))}
              </div>
              <nav className="tpl-az" aria-label="Letters">
                <ol>
                  {LETTERS.map((l) => (
                    <li key={l}>
                      {present.has(l) ? <a href={`#gl-${l}`}>{l}</a> : <span aria-hidden="true">{l}</span>}
                    </li>
                  ))}
                </ol>
              </nav>
            </div>

            {shown === 0 && (
              <p className="tpl-nores__p">
                No term matches.{' '}
                <button type="button" className="mib-link" onClick={() => { setQ(''); setCat('') }}>
                  <span className="mib-link__text">Clear the search and the subject</span>
                </button>
              </p>
            )}

            {groups.map(([letter, ts]) => (
              <section key={letter} className="tpl-gletter" id={`gl-${letter}`} aria-labelledby={`glh-${letter}`}>
                <h2 className="tpl-gletter__h" id={`glh-${letter}`}>{letter}</h2>
                <ul className="tpl-gcards">
                  {ts.map((t) => (
                    <li key={t.slug}>
                      <article className="tpl-gcard">
                        <p className="tpl-gcard__no">{numberOf.get(t.slug)}</p>
                        <h3 className="tpl-gcard__t"><Link to={`/glossary/${t.slug}`}>{t.term}</Link></h3>
                        {t.aka?.length > 0 && <p className="tpl-gcard__al">also: {t.aka.join(', ')}</p>}
                        <p className="tpl-gcard__d">{t.teaser}</p>
                        <KitePulseTag piece={t} />
                        {catName[t.category] && (
                          <p className="tpl-gcard__cat">
                            <Link to={`/glossary?cat=${encodeURIComponent(t.category)}`}
                                  onClick={(e) => { e.preventDefault(); setCat(t.category) }}>
                              {catName[t.category]}
                            </Link>
                          </p>
                        )}
                      </article>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </>
        )}
      </div>
    </>
  )
}

function GlossaryTerm() {
  const { slug } = useParams()
  const [t, setT] = useState(null)
  const [all, setAll] = useState(null)
  const [missing, setMissing] = useState(false)
  const [err, setErr] = useState(null)
  useHead(t ? aiGlossaryTermHead(t) : null)
  useEffect(() => {
    setT(null); setMissing(false); setErr(null)
    glossaryTerm(slug).then(setT).catch((e) => (e.status === 404 ? setMissing(true) : setErr(e.message)))
  }, [slug])
  // The term's place in the A-Z list, for "term 012 of 186". Without the list
  // the line says nothing rather than guessing a number.
  // The same list gives the subjects' names for the related cards' labels.
  useEffect(() => { glossaryTerms().then(setAll).catch(() => setAll(null)) }, [])
  const place = useMemo(() => {
    if (!all) return null
    const sorted = [...(all.terms || [])].sort((a, b) => a.term.localeCompare(b.term, 'en', { sensitivity: 'base' }))
    const i = sorted.findIndex((x) => x.slug === slug)
    return i < 0 ? null : { n: no(i), of: sorted.length }
  }, [all, slug])
  const subject = Object.fromEntries((all?.categories || []).map((c) => [c.key, c.name]))

  if (missing) return <NotFound />
  const name = t?.term || slug
  return (
    <>
      <section className="tpl-mx tpl-mx--term" aria-labelledby="gt-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/glossary">Glossary</Link></li>
                <li><span aria-current="page">{name}</span></li>
              </ol>
            </nav>
            {t && (
              <p className="tpl-term__cat">
                {[t.category_name, t.aka?.length ? `also: ${t.aka.join(', ')}` : null].filter(Boolean).join(' · ')}
              </p>
            )}
            <h1 className="tpl-mx__title" id="gt-title">
              What is <span className="mib-underline mib-underline--wrap">{name}</span>?
            </h1>
            {place && <p className="tpl-mx__meta">Glossary term {place.n} of {place.of}</p>}
            {err && <p className="mb-blogs__err">This term could not be read: {err}</p>}
            {!t && !err && <div className="mb-blogs__skel" aria-hidden="true" />}
            {t && <KitePulseNote piece={t} kind="entry" />}
            {t && <p className="tpl-term__def">{t.teaser}</p>}
            {t && <p className="tpl-mx__lead mb-term__body">{t.definition}</p>}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={cardsArt} tone="t2" small num="Plate 1"
                   caption={t ? `One card pulled from the drawer: ${t.term}, filed under ${t.category_name}.` : 'One card pulled from the drawer.'} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Plain words</span>
              One paragraph on what the term means, without the maths. The related terms below fill in the
              ideas it leans on.
            </p>
          </aside>
        </div>
      </section>

      {t && (
        <div className="tpl-wrap tpl-term">
          {t.related?.length > 0 && (
            <section className="tpl-sec" aria-labelledby="gt-rel">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="Related" count={t.related.length} />
                  <h2 className="tpl-h2" id="gt-rel">Related terms</h2>
                </header>
              </div>
              <ul className="tpl-relterms">
                {t.related.map((r) => (
                  <li key={r.slug}>
                    <Link className="tpl-relterm" to={`/glossary/${r.slug}`}>
                      {subject[r.category] && <span className="tpl-relterm__k">{subject[r.category]}</span>}
                      <b>{r.term}</b>
                      <span>{r.teaser}</span>
                      <KitePulseTag piece={r} />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <nav className="mb-term__pager" aria-label="Previous and next term">
            {t.previous
              ? <Link className="mib-link mib-link--mono" to={`/glossary/${t.previous.slug}`}><span className="mib-link__arrow" aria-hidden="true">←</span><span className="mib-link__text">{t.previous.term}</span></Link>
              : <span />}
            <Link className="mib-link mib-link--mono" to="/glossary"><span className="mib-link__text">All terms</span></Link>
            {t.next
              ? <Link className="mib-link mib-link--mono" to={`/glossary/${t.next.slug}`}><span className="mib-link__text">{t.next.term}</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
              : <span />}
          </nav>
        </div>
      )}
    </>
  )
}
