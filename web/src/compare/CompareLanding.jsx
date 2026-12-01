import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelCatalog } from '../api'
import { MODEL_TYPES } from '../catalog/types'
import { modelPagePath } from '../catalog/format'
import { IconSearch } from '../components/Icons'
import { comparePath } from './path'
import { day, popularPairs, tokens, usd } from './facts'

/**
 * /compare WITH NOTHING CHOSEN (feat/models-pages, 2026-12-01): the
 * llm-stats.com comparison landing - a centred title, "Choose two models" with
 * a model type switch and two search boxes, popular comparisons, the
 * most-reported models at a glance, and more matchups. Every pair offered is
 * chosen by a stated rule over the catalogue (compare/facts.js popularPairs),
 * never an editor's "flagship" or "best value".
 *
 * A comparison is of models this board collects reports for (`in_registry`),
 * as before: a model it does not track would be an empty column. Up to three
 * models; the third is added on the comparison itself.
 */

const PLACE = ['Choose first model', 'Choose second model']
// Input types in one fixed order, whatever order a listing gives them in.
const INPUT_ORDER = ['text', 'image', 'file', 'audio', 'video']

function Slot({ i, value, models, exclude, onPick, onClear, typeLabel }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const box = useRef(null)
  const input = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    input.current?.focus()
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const needle = q.trim().toLowerCase()
  const matches = (models || [])
    .filter((m) => !exclude.includes(m.id))
    .filter((m) => !needle || m.name.toLowerCase().includes(needle) || m.id.toLowerCase().includes(needle))
    .slice(0, 10)
  return (
    <div className={`cp-slot${open ? ' open' : ''}`} ref={box}>
      <button type="button" className="cp-slot-btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="cp-slot-ic" aria-hidden="true"><IconSearch width={16} height={16} /></span>
        <span className="cp-slot-txt">
          <b>{value ? value.name : PLACE[i]}</b>
          <small>{value ? `${value.provider_name || value.provider} · ${value.voices ? `${value.voices} engineers reporting` : 'no engineer reports yet'}` : `Search ${typeLabel} models`}</small>
        </span>
        <i className={`cp-dot s${i + 1}`} aria-hidden="true" />
      </button>
      {value && (
        <button type="button" className="cp-slot-x" onClick={onClear} aria-label={`Clear ${value.name}`}>×</button>
      )}
      {open && (
        <div className="cp-slot-pop" role="listbox">
          <input ref={input} type="search" className="cp-slot-in" value={q} onChange={(e) => setQ(e.target.value)}
                 placeholder={`Type a model name, such as ${(models || [])[0]?.name || 'Claude Opus 5'}`} />
          {models == null && <div className="skel" style={{ height: 120 }} />}
          {models && matches.map((m) => (
            <button key={m.id} type="button" role="option" aria-selected="false" className="cp-opt"
                    onClick={() => { onPick(m); setOpen(false); setQ('') }}>
              <span>{m.name} <small>{m.provider_name || m.provider}</small></span>
              <small className="tnum">{m.voices ? `${m.voices} engineers` : 'no reports yet'}</small>
            </button>
          ))}
          {models && !matches.length && <p className="cp-fine" style={{ padding: '8px 10px' }}>No tracked model matches “{q}”.</p>}
        </div>
      )}
    </div>
  )
}

export default function CompareLanding({ picked, onCompare }) {
  const [cat, setCat] = useState(null)
  const [type, setType] = useState('text')
  const [chosen, setChosen] = useState([null, null])
  useEffect(() => {
    let alive = true
    modelCatalog().then((v) => alive && setCat(v)).catch(() => alive && setCat({ models: [] }))
    return () => { alive = false }
  }, [])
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

  const pick = (i, m) => {
    const next = [...chosen]
    next[i] = m
    setChosen(next)
    if (next[0] && next[1]) onCompare([next[0].id, next[1].id])
  }
  const pairs = useMemo(() => popularPairs(tracked), [tracked])
  const glance = ofType.filter((m) => m.voices > 0).slice(0, 8)
  const top = ofType.filter((m) => m.voices > 0).slice(0, 6)
  const matchups = top.flatMap((a, i) => top.slice(i + 1).map((b) => [a, b])).slice(0, 12)

  return (
    <div className="mx cp">
      <header className="cp-hero">
        <div className="shell cp-hero-in">
          <nav className="mx-trail" aria-label="Breadcrumb"><Link to="/ai-models">Models</Link> /</nav>
          <span className="cp-eyebrow">Engineer reports · published benchmarks · list prices</span>
          <h1 className="cp-hero-h">AI Model Comparison</h1>
          <p className="cp-hero-lede">
            Compare AI models side by side, such as Claude vs GPT: what engineers reported about each, their
            published benchmark scores, price per token, context window, inputs and release date. Missing
            figures are said, never estimated, and no overall winner is picked.
          </p>
        </div>
      </header>

      <div className="shell cp-body">
        <section className="cp-sec cp-choose">
          <div className="cp-choose-head">
            <div>
              <h2 className="cp-h2">Choose two models</h2>
              <p className="cp-note">Pick a model type, then the two models. The comparison opens as soon as both are chosen.</p>
            </div>
            <div className="cp-types" role="tablist" aria-label="Model type">
              {types.map((t) => (
                <button key={t.key} type="button" role="tab" aria-selected={type === t.key}
                        className={`cp-type${type === t.key ? ' on' : ''}`}
                        onClick={() => { setType(t.key); setChosen([null, null]) }}>
                  {t.label} <span className="tnum">{t.n}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="cp-slots">
            {[0, 1].map((i) => (
              <div key={i} className="cp-slot-wrap">
                {i === 1 && <span className="cp-slot-vs" aria-hidden="true">vs</span>}
                <Slot i={i} value={chosen[i]} models={cat ? ofType : null} typeLabel={typeLabel}
                      exclude={chosen.filter(Boolean).map((m) => m.id)}
                      onPick={(m) => pick(i, m)} onClear={() => pick(i, null)} />
              </div>
            ))}
          </div>
        </section>

        {pairs.length > 0 && (
          <section className="cp-sec">
            <div className="cp-sec-row">
              <h2 className="cp-h2">Start with a popular comparison</h2>
              <span className="cp-note">each pair picked by the rule on its card</span>
            </div>
            <div className="cp-pairs">
              {pairs.map((p) => (
                <Link key={p.ids.join('|')} to={comparePath(p.ids)} className="cp-pair">
                  <span className="cp-pair-kind">{p.kind}</span>
                  <span className="cp-pair-names">{p.names[0]} <em>vs</em> {p.names[1]}</span>
                  <span className="cp-pair-line">{p.line}</span>
                  <span className="cp-pair-rule">{p.note}</span>
                </Link>
              ))}
            </div>
          </section>
        )}

        {glance.length > 0 && (
          <section className="cp-sec">
            <div className="cp-sec-row">
              <h2 className="cp-h2">At a glance</h2>
              <span className="cp-note">the most-reported {typeLabel} models, most engineers first · list prices from each provider</span>
            </div>
            <div className="mx-table-wrap">
              <table className="mx-table">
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
                      <td className="cp-model"><Link to={modelPagePath(m.id)}>{m.name}</Link> <small className="cp-sub">{m.provider_name}</small></td>
                      <td className="is-num tnum">{m.voices}</td>
                      <td className="is-num tnum">{m.price_in == null ? <span className="cp-none">not published</span> : `${usd(m.price_in)} / ${usd(m.price_out)}`}</td>
                      <td className="is-num tnum">{m.context == null ? <span className="cp-none">not published</span> : tokens(m.context)}</td>
                      <td>{INPUT_ORDER.filter((k) => (m.inputs || []).includes(k)).join(', ') || <span className="cp-none">not listed</span>}</td>
                      <td>{day(m.listed_at) || <span className="cp-none">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {matchups.length > 0 && (
          <section className="cp-sec">
            <h2 className="cp-h2">Popular matchups</h2>
            <p className="cp-note">Every pair among the six most-reported {typeLabel} models.</p>
            <ul className="cp-matchups">
              {matchups.map(([a, b]) => (
                <li key={`${a.id}|${b.id}`}><Link to={comparePath([a.id, b.id])}>{a.name} vs {b.name}</Link></li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  )
}
