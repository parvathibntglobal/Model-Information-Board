import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelCatalog } from '../api'
import { MODEL_TYPES } from '../catalog/types'
import { modelPagePath } from '../catalog/format'
import { Plate } from '../design/kit/Art'
import balanceArt from '../design/art/compare-balance.svg.html?raw'
import { comparePath } from './path'
import { day, popularPairs, tokens, usd } from './facts'

/**
 * /compare WITH NOTHING CHOSEN: the comparison launcher, in the design
 * library's tool template (T02, templates/batch-05/tools/compare.html,
 * feat/design-phase-01). A tool header with its margin notes, then: pick two
 * models of one type, pairs to start with, the most-reported models at a
 * glance, and every pair among the six most-reported. Every pair offered is
 * chosen by a stated rule over the catalogue (compare/facts.js popularPairs),
 * never an editor's "flagship" or "best value".
 *
 * Left out of the template on purpose: its sample tag and proof slip (this
 * page prints live data), and a modality the catalogue has no tracked model
 * of (a choice that can only say "none" is not offered).
 *
 * A comparison is of models this board collects reports for (`in_registry`),
 * as before: a model it does not track would be an empty column. Up to three
 * models; the third is added on the comparison itself.
 */

// Input types in one fixed order, whatever order a listing gives them in.
const INPUT_ORDER = ['text', 'image', 'file', 'audio', 'video']
const ROLE = ['Model A', 'Model B']

// The board's tools, in the order the Models menu lists them.
const TOOLS = [
  { to: '/ai-model-pricing', label: 'Pricing & specs' },
  { to: '/ai-benchmarks', label: 'Benchmarks' },
  { to: '/ai-models/latest', label: 'Latest releases' },
  { to: '/token-counter', label: 'Cost calculator' },
  { to: '/local-llm-vram-calculator', label: 'VRAM calculator' },
  { to: '/compare', label: 'Compare', here: true },
  { to: '/ai-assistants', label: 'AI assistants' },
]

const engineers = (n) => (n ? `${n} engineer${n === 1 ? '' : 's'} reporting` : 'no engineer reports yet')

function Eyebrow({ num, label, count }) {
  return (
    <p className="mib-eyebrow mib-eyebrow--section">
      <span className="mib-eyebrow__num">§{num}</span>{label}
      {count != null && <><span className="mib-eyebrow__sep" aria-hidden="true">·</span><span className="mib-eyebrow__count">{count}</span></>}
    </p>
  )
}

/** One slot of the library's two-model picker (batch-02 `mib-picker`), its
 *  behaviour ported from batch-02.js: the card opens a search, the options
 *  list every tracked model of the chosen type, a model taken by the other
 *  slot is disabled, Escape closes and returns focus to the card. */
function Slot({ i, value, models, taken, open, setOpen, onPick }) {
  const [q, setQ] = useState('')
  const box = useRef(null)
  const input = useRef(null)
  const card = useRef(null)
  useEffect(() => { if (open) { setQ(''); input.current?.focus() } }, [open])
  const needle = q.trim().toLowerCase()
  const hits = (models || []).filter((m) => !needle || `${m.name} ${m.provider_name} ${m.id}`.toLowerCase().includes(needle))
  const close = (focus) => { setOpen(false); if (focus) card.current?.focus() }
  const keys = (e) => {
    const items = [...box.current.querySelectorAll('.mib-picker__option:not(:disabled)')]
    const at = items.indexOf(document.activeElement)
    if (e.key === 'Escape') { e.preventDefault(); close(true) }
    else if (e.key === 'ArrowDown') { e.preventDefault(); (items[at + 1] || items[0] || input.current)?.focus() }
    else if (e.key === 'ArrowUp') { e.preventDefault(); (at <= 0 ? input.current : items[at - 1])?.focus() }
  }
  return (
    <div className="mib-picker__slot" data-slot={i ? 'b' : 'a'} ref={box}
         onBlur={(e) => { if (e.relatedTarget && !box.current.contains(e.relatedTarget)) setOpen(false) }}>
      <span className="mib-picker__role">
        <span className={`mib-marker mib-marker--${i ? 'b' : 'a'}`} aria-hidden="true">{i ? 'B' : 'A'}</span>{ROLE[i]}
      </span>
      <button type="button" ref={card} className="mib-picker__card" data-empty={value ? undefined : ''}
              aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)}
              onKeyDown={(e) => { if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true) } }}>
        <span className="mib-sr-only">{ROLE[i]}: </span>
        <span className="mib-picker__name">{value ? value.name : 'Choose a model'}</span>
        <span className="mib-picker__meta">
          {value ? `${value.provider_name} · ${engineers(value.voices)}` : models ? `Search ${models.length} tracked models` : 'Loading the models…'}
        </span>
        {value && <span className="mib-sr-only">. Change model</span>}
        <svg className="mib-picker__chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
          <path d="m4 6 4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      <div className="mib-picker__pop" hidden={!open} onKeyDown={keys}>
        <div className="mib-search mib-search--sm">
          <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <circle cx="7.5" cy="7.5" r="5" /><path d="m11.3 11.3 4.2 4.2" />
          </svg>
          <input ref={input} className="mib-search__input" type="search" value={q} onChange={(e) => setQ(e.target.value)}
                 placeholder="Name or provider" aria-label={`Find a model for ${ROLE[i]}`} />
        </div>
        {models == null && <div className="skel" style={{ height: 120 }} />}
        {models && (
          <ul className="mib-picker__options" aria-label="Models">
            {hits.map((m) => (
              <li key={m.id}>
                <button type="button" className="mib-picker__option" aria-pressed={value?.id === m.id}
                        disabled={taken === m.id} onClick={() => { onPick(m); close(true) }}>
                  <span>{m.name}<br /><small>{m.provider_name} · {engineers(m.voices)}</small></span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {models && !hits.length && <p className="mib-picker__none">No tracked model matches “{q}”.</p>}
      </div>
    </div>
  )
}

/** The template's empty drawer, for a model type with one tracked model. */
function Absence({ label }) {
  return (
    <div className="tpl-absence" role="note">
      <svg className="tpl-sketch tpl-absence__art" viewBox="0 0 280 170" role="img" aria-label="Pencil sketch: an open drawer with no cards in it.">
        <g filter="url(#mib-pencil)" fill="none" strokeLinecap="round" strokeLinejoin="round">
          <path className="sk-ink" d="M40 60 L240 58 L244 140 L44 142 Z" />
          <path className="sk-light" d="M40 60 L70 40 L264 38 L240 58" />
          <path className="sk-light" d="M244 140 L266 118 L264 38" />
          <path className="sk-ink" d="M120 96 q20 -10 40 0" />
        </g>
        <text x="140" y="140" textAnchor="middle" className="sk-label" transform="rotate(-2 140 140)">drawer empty</text>
      </svg>
      <div>
        <p className="tpl-absence__k">None yet</p>
        <p className="tpl-absence__t">One {label} model tracked: nothing to compare it with yet.</p>
        <p className="tpl-absence__p">A comparison needs two models this board collects reports for. When a second {label} model is tracked, it can be picked here.</p>
      </div>
    </div>
  )
}

export default function CompareLanding({ picked, onCompare }) {
  const [cat, setCat] = useState(null)
  const [type, setType] = useState('text')
  const [chosen, setChosen] = useState([null, null])
  const [openSlot, setOpenSlot] = useState(-1)
  const [said, setSaid] = useState('')
  const pickerRef = useRef(null)
  useEffect(() => {
    let alive = true
    modelCatalog().then((v) => alive && setCat(v)).catch(() => alive && setCat({ models: [] }))
    return () => { alive = false }
  }, [])
  useEffect(() => {
    if (openSlot < 0) return undefined
    const away = (e) => { if (pickerRef.current && !pickerRef.current.contains(e.target)) setOpenSlot(-1) }
    document.addEventListener('mousedown', away)
    return () => document.removeEventListener('mousedown', away)
  }, [openSlot])
  const names = useMemo(() => Object.fromEntries((cat?.providers || []).flatMap((p) => p.ids.map((i) => [i, p.name]))), [cat])
  const tracked = useMemo(() => (cat?.models || []).filter((m) => m.in_registry)
    .map((m) => ({ ...m, provider_name: names[m.provider] || m.provider }))
    .sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name)), [cat, names])
  // A model page's "Compare with" arrives with one model already chosen.
  useEffect(() => {
    if (!tracked.length || !picked?.length) return
    const found = picked.map((id) => tracked.find((m) => m.id === id)).filter(Boolean)
    if (found.length) setChosen([found[0] || null, found[1] || null])
  }, [tracked, picked])
  const types = MODEL_TYPES.map((t) => ({ ...t, n: tracked.filter((m) => (m.types || []).includes(t.key)).length })).filter((t) => t.n > 0)
  const ofType = tracked.filter((m) => (m.types || []).includes(type))
  const typeLabel = (MODEL_TYPES.find((t) => t.key === type)?.label || 'text').toLowerCase()
  const textN = types.find((t) => t.key === 'text')?.n

  const pick = (i, m) => {
    const next = [...chosen]
    next[i] = m
    setChosen(next)
    setSaid(`${ROLE[i]}: ${m.name}`)
  }
  const swap = () => {
    setChosen([chosen[1], chosen[0]])
    setSaid(`Swapped. Model A: ${chosen[1]?.name || 'none'}. Model B: ${chosen[0]?.name || 'none'}`)
  }
  const ready = Boolean(chosen[0] && chosen[1])
  const pairs = useMemo(() => popularPairs(tracked), [tracked])
  const glance = ofType.filter((m) => m.voices > 0).slice(0, 8)
  const top = ofType.filter((m) => m.voices > 0).slice(0, 6)
  const matchups = top.flatMap((a, i) => top.slice(i + 1).map((b) => [a, b])).slice(0, 12)
  const slot = (i) => (
    <Slot key={i} i={i} value={chosen[i]} models={cat ? ofType : null} taken={chosen[1 - i]?.id}
          open={openSlot === i} setOpen={(v) => setOpenSlot(v ? i : -1)} onPick={(m) => pick(i, m)} />
  )
  let n = 1

  return (
    <article aria-labelledby="cl-title">
      <section className="tpl-mx tpl-mx--tool" aria-labelledby="cl-title">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                <li><span aria-current="page">Compare</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="cl-title">
              AI model comparison: <span className="mib-underline mib-underline--ink">two models</span> side by side
            </h1>
            {tracked.length > 0 && (
              <p className="tpl-mx__meta">
                {tracked.length} models tracked{textN ? ` · ${textN} text` : ''} · engineers counted once per model
              </p>
            )}
            <p className="tpl-mx__lead">
              Compare AI models, such as Claude vs GPT: <span className="mib-highlight">what the engineers who use
              each one report</span>, their published benchmark scores, price per token, context window, inputs
              and release date. Missing figures are said, never estimated, and no overall winner is picked.
            </p>
            <nav className="tpl-toolnav" aria-label="Tools">
              <p className="tpl-toolnav__k">Tools</p>
              <ul>
                {TOOLS.map((t) => (
                  <li key={t.to}>
                    <Link className="tpl-toolnav__a" to={t.to} aria-current={t.here ? 'page' : undefined}>{t.label}</Link>
                  </li>
                ))}
              </ul>
            </nav>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={balanceArt} tone="t2" small num="Plate 1"
                   caption={`The balance. Two models on the scale at once${textN ? `; ${textN} text models to choose from` : ''}.`} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Side by side, not ranked</span>A comparison prints both models in
              parallel and marks where they differ. It never names a winner.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Up to three</span>Add a third model on the comparison page itself.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-tools5">
        <section className="tpl-sec" aria-labelledby="cl-pick">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={n++} label="Choose" />
              <h2 className="tpl-h2" id="cl-pick">Pick two models</h2>
            </header>
          </div>
          {types.length > 1 && (
            <fieldset className="tpl-cmpseg">
              <legend className="mib-field__label">Model type</legend>
              <div className="mib-segmented">
                {types.map((t) => (
                  <label key={t.key} className="mib-segmented__opt">
                    <input type="radio" name="cl-type" value={t.key} checked={type === t.key}
                           onChange={() => { setType(t.key); setChosen([null, null]); setOpenSlot(-1) }} />
                    <span>{t.label}<small>{t.n}</small></span>
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {cat && ofType.length === 1 ? <Absence label={typeLabel} /> : (
            <div className="tpl-cmpstage">
              <div className="mib-picker" ref={pickerRef}>
                <div className="mib-picker__slots">
                  {slot(0)}
                  <span className="mib-picker__vs" aria-hidden="true">versus</span>
                  {slot(1)}
                </div>
                <div className="mib-picker__actions">
                  <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={swap}
                          disabled={!chosen[0] && !chosen[1]}>
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true" width="16" height="16">
                      <path d="M3 5.5h9.5M10 3l2.5 2.5L10 8M13 10.5H3.5M6 8l-2.5 2.5L6 13" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>Swap A and B
                  </button>
                  <button type="button" className="mib-btn mib-btn--primary mib-btn--sm" disabled={!ready}
                          onClick={() => ready && onCompare([chosen[0].id, chosen[1].id])}>Compare</button>
                  <span className="mib-sr-only" aria-live="polite">{said}</span>
                </div>
              </div>
            </div>
          )}
        </section>

        {pairs.length > 0 && (
          <section className="tpl-sec" aria-labelledby="cl-pairs">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={n++} label="Pairs" count={pairs.length} />
                <h2 className="tpl-h2" id="cl-pairs">Pairs to start with</h2>
              </header>
              <p className="mib-note mib-note--left">
                <span className="mib-note__label">Rules, not taste</span>Each pair is chosen by the rule on its stamp.
              </p>
            </div>
            <ol className="tpl-pairs">
              {pairs.map((p) => (
                <li key={p.ids.join('|')} className="tpl-pair">
                  <p className="tpl-vs__rule">
                    <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat">
                      <span className="mib-stamp__glyph" aria-hidden="true">§</span>{p.kind}
                    </span>
                  </p>
                  <Link className="tpl-pair__a" to={comparePath(p.ids)}>
                    <span className="tpl-pair__m"><span className="tpl-vs__dot" style={{ '--_c': 'var(--compare-a)' }} aria-hidden="true" />{p.names[0]}</span>
                    <span className="tpl-vs__x">vs</span>
                    <span className="tpl-pair__m"><span className="tpl-vs__dot" style={{ '--_c': 'var(--compare-b)' }} aria-hidden="true" />{p.names[1]}</span>
                    {p.line && <span className="tpl-pair__meta">{p.line}</span>}
                    <span className="tpl-pair__meta">Rule: {p.note}</span>
                  </Link>
                </li>
              ))}
            </ol>
          </section>
        )}

        {glance.length > 0 && (
          <section className="tpl-sec" aria-labelledby="cl-glance">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={n++} label="At a glance" count={glance.length} />
                <h2 className="tpl-h2" id="cl-glance">The most-reported {typeLabel} models</h2>
              </header>
            </div>
            <p className="tpl-figlabel"><b>Table 1</b> Most engineers first · list prices from each provider</p>
            <div className="mib-table-scroll">
              <table className="mib-table">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th scope="col" className="is-num">Engineers</th>
                    <th scope="col" className="is-num">Input / output, per 1M</th>
                    <th scope="col" className="is-num">Context</th>
                    <th scope="col">Takes in</th>
                    <th scope="col">Listed</th>
                  </tr>
                </thead>
                <tbody>
                  {glance.map((m) => (
                    <tr key={m.id}>
                      <th scope="row"><Link to={modelPagePath(m.id)}>{m.name}</Link> <small className="mb-row-sub">{m.provider_name}</small></th>
                      <td className="is-num">{m.voices}</td>
                      <td className="is-num">{m.price_in == null ? <span className="mb-none">not published</span> : `${usd(m.price_in)} / ${usd(m.price_out)}`}</td>
                      <td className="is-num">{m.context == null ? <span className="mb-none">not published</span> : tokens(m.context)}</td>
                      <td>{INPUT_ORDER.filter((k) => (m.inputs || []).includes(k)).join(', ') || <span className="mb-none">not listed</span>}</td>
                      <td>{day(m.listed_at) || <span className="mb-none">not listed</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {matchups.length > 0 && (
          <section className="tpl-sec" aria-labelledby="cl-match">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={n++} label="Matchups" count={matchups.length} />
                <h2 className="tpl-h2" id="cl-match">Every pair among the six most-reported {typeLabel} models</h2>
              </header>
            </div>
            <nav className="mib-related" aria-label="Matchups">
              <ol className="mib-related__list mb-matchups">
                {matchups.map(([a, b]) => (
                  <li key={`${a.id}|${b.id}`}>
                    <Link className="mib-related__item" to={comparePath([a.id, b.id])}><b>{a.name} vs {b.name}</b></Link>
                  </li>
                ))}
              </ol>
            </nav>
          </section>
        )}
      </div>
    </article>
  )
}
