import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { fmtPrice, fmtTokens } from '../../api'
import { modelPagePath } from '../../catalog/format'
import { comparePath } from '../../compare/path'
import { Eyebrow } from '../../design/kit/Eyebrow'
import { nameOf, TYPES } from './Leaders'

/**
 * EVERY MODEL (T03 chapter 05): the whole catalogue as the library's results
 * layout - an index of facets, a search, a sortable ledger, pages, and a
 * compare tray that holds up to three.
 *
 * NO REPORTS YET IS ITS OWN GROUP (rule 4): under the reports order, models
 * nobody has reported on are listed last, by name, never as a low count.
 * NO LISTED PRICE IS NOT FREE (rule 6): it sorts last whichever way prices
 * are ordered, and a price cap that hides it says so beside the filters.
 */

const FEATURES = [
  ['tools', 'Tool use'],
  ['reasoning', 'Reasoning'],
  ['prompt_caching', 'Prompt caching'],
  ['vision_input', 'Image input'],
  ['structured_output', 'Structured output'],
]
// The price cap and the context floor move in steps a reader can name.
const PRICE_STEPS = [0.5, 1, 2, 5, 10, 20, 50, null]
const CONTEXT_STEPS = [0, 8000, 32000, 128000, 200000, 400000, 1000000, 2000000]
const PROVIDERS_SHOWN = 6
const SIZES = [10, 25, 50, 100]
const SLOTS = [['A', 'mib-marker--a', 'var(--compare-a)'], ['B', 'mib-marker--b', 'var(--compare-b)'], ['C', 'mib-marker--c', 'var(--compare-c)']]
const MAX_PICK = 3

const COLUMNS = [
  // key, label, unit, numeric, the direction a first click sorts
  ['name', 'Model', 'and provider', false, 'asc'],
  ['context', 'Context', 'tokens', true, 'desc'],
  ['in', 'Input', 'USD · 1M tok.', true, 'asc'],
  ['out', 'Output', 'USD · 1M tok.', true, 'asc'],
  ['people', 'Engineers', 'people', true, 'desc'],
  ['listed', 'Listed', 'date', false, 'desc'],
]
const ORDERS = [['people:desc', 'Most reports'], ['out:asc', 'Cheapest output'], ['listed:desc', 'Newest'], ['context:desc', 'Largest context']]
const SORT_WORDS = { name: 'Model', context: 'Context', in: 'Input price', out: 'Output price', people: 'Engineers', listed: 'Listed date' }

const day = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '—')
const priceCell = (v) => (v == null ? <span className="mb-ns" title="Not stated by the provider">n.s.</span> : fmtPrice(v))

/** A value for sorting, with the missing ones kept apart (null). */
function sortValue(m, key) {
  switch (key) {
    case 'name': return nameOf(m).toLowerCase()
    case 'context': return m.context || null
    case 'in': return m.price_in ?? null
    case 'out': return m.price_out ?? null
    case 'people': return m.voices || null
    case 'listed': return m.listed_at || null
    default: return null
  }
}

function ordered(rows, key, dir) {
  const sign = dir === 'asc' ? 1 : -1
  const has = rows.filter((m) => sortValue(m, key) != null)
  // Named `blank`, not `missing`: `...missing` reads to the field audit
  // (scripts/audit_api_fields.py) as the API field of that name.
  const blank = rows.filter((m) => sortValue(m, key) == null).sort((a, b) => nameOf(a).localeCompare(nameOf(b)))
  has.sort((a, b) => {
    const x = sortValue(a, key), y = sortValue(b, key)
    const c = typeof x === 'string' ? x.localeCompare(y) : x - y
    return c * sign || (b.reports || 0) - (a.reports || 0) || nameOf(a).localeCompare(nameOf(b))
  })
  return [...has, ...blank]
}

function Check({ checked, onChange, label, count, type = 'checkbox', name }) {
  return (
    <label className={type === 'radio' ? 'mib-check mib-check--radio' : 'mib-check'}>
      <input className="mib-check__input" type={type} name={name} checked={checked} onChange={onChange} />
      <span className="mib-check__box" aria-hidden="true" />
      <span className="mib-check__text">
        <span className="mib-leader mib-leader--tight">
          <span className="mib-leader__label">{label}</span>
          <span className="mib-leader__value"><span className="mib-check__count">{count}</span></span>
        </span>
      </span>
    </label>
  )
}

function Facet({ num, name, hint, children }) {
  return (
    <fieldset className="mib-facet">
      <legend className="mib-facet__legend">
        <span className="mib-facet__num">{String(num).padStart(2, '0')}</span>
        <span className="mib-facet__name">{name}</span>
        {hint && <span className="mib-facet__hint">{hint}</span>}
      </legend>
      {children}
    </fieldset>
  )
}

/** A stepped range: the library's slider, ruler and scale, over named steps. */
function Steps({ id, label, steps, at, setAt, show, scale }) {
  const pct = (at / (steps.length - 1)) * 100
  return (
    <div className={`mib-range${steps[0] === 0 ? ' mib-range--min' : ''}`}>
      <div className="mib-range__top">
        <label className="mib-field__label" htmlFor={id}>{label}</label>
        <output className="mib-range__out" htmlFor={id}>{show(steps[at])}</output>
      </div>
      <div className="mib-range__track">
        <input type="range" id={id} min={0} max={steps.length - 1} step={1} value={at}
               aria-valuetext={show(steps[at])} style={{ '--_pct': `${pct}%` }}
               onChange={(e) => setAt(Number(e.target.value))} />
        <div className="mib-range__ruler" aria-hidden="true" />
      </div>
      <div className="mib-range__scale" aria-hidden="true">{scale.map((s) => <span key={s}>{s}</span>)}</div>
    </div>
  )
}

export default function Catalogue({ catalog, providerName }) {
  const navigate = useNavigate()
  const models = catalog.models || []
  const [q, setQ] = useState('')
  const [provs, setProvs] = useState([])
  const [moreProvs, setMoreProvs] = useState(false)
  const [kind, setKind] = useState('all')
  const [priceAt, setPriceAt] = useState(PRICE_STEPS.length - 1)
  const [ctxAt, setCtxAt] = useState(0)
  const [voicedOnly, setVoicedOnly] = useState(false)
  const [feats, setFeats] = useState([])
  const [sort, setSort] = useState({ key: 'people', dir: 'desc' })
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(25)
  const [picked, setPicked] = useState([])
  const [drawer, setDrawer] = useState(false)
  const [trayOpen, setTrayOpen] = useState(false)
  const trayRef = useRef(null)

  const providers = useMemo(() => [...(catalog.providers || [])].sort((a, b) => b.models - a.models || a.name.localeCompare(b.name)), [catalog])
  const cap = PRICE_STEPS[priceAt]
  const floor = CONTEXT_STEPS[ctxAt]
  const needle = q.trim().toLowerCase()

  // A FEATURE NOBODY PUBLISHED IS NOT A "NO" (rule 6): the catalogue sends
  // each feature as true, false or null (judge/catalog.py, _features). Only a
  // listed false rules a model out; a null one is held back while the filter
  // is on and counted beside the filters, as a missing price is.
  const { rows, hiddenNoPrice, hiddenNoFeature } = useMemo(() => {
    const provIds = new Set(providers.filter((p) => provs.includes(p.id)).flatMap((p) => p.ids))
    let noPrice = 0
    let noFeature = 0
    const out = models.filter((m) => {
      if (needle && !`${nameOf(m)} ${providerName(m.provider)} ${m.id}`.toLowerCase().includes(needle)) return false
      if (provIds.size && !provIds.has(m.provider)) return false
      if (kind !== 'all' && !(m.types || []).includes(kind)) return false
      if (voicedOnly && !m.voices) return false
      if (floor && !(m.context >= floor)) return false
      if (feats.some((f) => m.features?.[f] === false)) return false
      if (cap != null && m.price_out != null && m.price_out > cap) return false
      // Below here a model fails only for want of a published value.
      if (feats.some((f) => m.features?.[f] !== true)) { noFeature += 1; return false }
      if (cap != null && m.price_out == null) { noPrice += 1; return false }
      return true
    })
    return { rows: out, hiddenNoPrice: noPrice, hiddenNoFeature: noFeature }
  }, [models, providers, provs, needle, kind, voicedOnly, feats, floor, cap, providerName])

  const sorted = useMemo(() => ordered(rows, sort.key, sort.dir), [rows, sort])
  const pages = Math.max(1, Math.ceil(sorted.length / size))
  const at = Math.min(page, pages)
  const shown = sorted.slice((at - 1) * size, at * size)
  useEffect(() => { setPage(1) }, [needle, provs, kind, voicedOnly, feats, priceAt, ctxAt, size, sort])

  // The tray's height, for the space the page keeps clear under it.
  useEffect(() => {
    const set = () => document.documentElement.style.setProperty('--mib-tray-h', picked.length && trayRef.current ? `${trayRef.current.offsetHeight + 24}px` : '0px')
    set()
    return () => document.documentElement.style.removeProperty('--mib-tray-h')
  }, [picked, trayOpen])

  const active = [
    ...(needle ? [{ label: `“${q.trim()}”`, clear: () => setQ('') }] : []),
    ...provs.map((id) => ({ label: providers.find((p) => p.id === id)?.name || id, clear: () => setProvs((v) => v.filter((x) => x !== id)) })),
    ...(kind !== 'all' ? [{ label: TYPES.find(([t]) => t === kind)?.[1] || kind, clear: () => setKind('all') }] : []),
    ...(cap != null ? [{ label: `Output ≤ ${fmtPrice(cap)}`, clear: () => setPriceAt(PRICE_STEPS.length - 1) }] : []),
    ...(floor ? [{ label: `Context ≥ ${fmtTokens(floor)}`, clear: () => setCtxAt(0) }] : []),
    ...(voicedOnly ? [{ label: 'Has engineer reports', clear: () => setVoicedOnly(false) }] : []),
    ...feats.map((f) => ({ label: FEATURES.find(([k]) => k === f)?.[1] || f, clear: () => setFeats((v) => v.filter((x) => x !== f)) })),
  ]
  const clearAll = () => { setQ(''); setProvs([]); setKind('all'); setPriceAt(PRICE_STEPS.length - 1); setCtxAt(0); setVoicedOnly(false); setFeats([]) }
  const toggle = (set, v) => set((xs) => (xs.includes(v) ? xs.filter((x) => x !== v) : [...xs, v]))
  const pick = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length >= MAX_PICK ? p : [...p, id]))
  const byId = (id) => models.find((m) => m.id === id) || { id }
  const sortBy = (key, first) => setSort((s) => (s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: first }))
  const nums = []
  for (let p = 1; p <= pages; p += 1) if (p === 1 || p === pages || Math.abs(p - at) <= 1) nums.push(p)
  const typeCount = (t) => catalog.types?.[t] ?? 0

  return (
    <section className="tpl-sec" aria-labelledby="s6-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={6} label="Every model" />
          <h2 className="tpl-h2" id="s6-h">The catalogue, filterable</h2>
          <p className="tpl-dek">{catalog.listed} models, most engineer reports first. Tick up to three to compare.</p>
        </header>
      </div>
      <div className="mib-results">
        <aside className={`mib-filters${drawer ? ' is-open' : ''}`} id="hub-filters" aria-label="Filters">
          <div className="mib-filters__head">
            <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>Index</p>
            <h2 className="mib-filters__title">Refine the catalogue</h2>
            <span className="mib-filters__count" role="status">{sorted.length} of {models.length} models</span>
          </div>
          <div className="mib-filters__facets">
            <Facet num={1} name="Provider">
              <ul className="mib-facet__list" id="hub-prov">
                {providers.map((p, i) => (
                  <li key={p.id} hidden={!moreProvs && i >= PROVIDERS_SHOWN && !provs.includes(p.id)}>
                    <Check checked={provs.includes(p.id)} onChange={() => toggle(setProvs, p.id)} label={p.name} count={p.models} />
                  </li>
                ))}
              </ul>
              {providers.length > PROVIDERS_SHOWN && (
                <button type="button" className="mib-facet__more" aria-controls="hub-prov" aria-expanded={moreProvs}
                        onClick={() => setMoreProvs((v) => !v)}>
                  {moreProvs ? 'Show fewer' : `Show ${providers.length - PROVIDERS_SHOWN} more`}
                </button>
              )}
            </Facet>
            <Facet num={2} name="Type">
              <ul className="mib-facet__list">
                <li><Check type="radio" name="hub-kind" checked={kind === 'all'} onChange={() => setKind('all')} label="All" count={models.length} /></li>
                {TYPES.filter(([t]) => typeCount(t) > 0).map(([t, label, dot]) => (
                  <li key={t}>
                    <Check type="radio" name="hub-kind" checked={kind === t} onChange={() => setKind(t)} count={typeCount(t)}
                           label={<><span className="mib-check__dot" style={{ '--_dot': dot }} aria-hidden="true" /> {label}</>} />
                  </li>
                ))}
              </ul>
            </Facet>
            <Facet num={3} name="Output price" hint="per 1M tokens">
              <ul className="mib-facet__list"><li>
                <Steps id="hub-price" label="Most you will pay per 1M" steps={PRICE_STEPS} at={priceAt} setAt={setPriceAt}
                       show={(v) => (v == null ? 'Any price' : `≤ ${fmtPrice(v)}`)} scale={['$0.50', '$5', 'any']} />
              </li></ul>
            </Facet>
            <Facet num={4} name="Context window" hint="tokens">
              <ul className="mib-facet__list"><li>
                <Steps id="hub-ctx" label="At least" steps={CONTEXT_STEPS} at={ctxAt} setAt={setCtxAt}
                       show={(v) => (v ? `≥ ${fmtTokens(v)}` : 'Any context')} scale={['any', '200k', '2M']} />
              </li></ul>
            </Facet>
            <Facet num={5} name="Evidence">
              <ul className="mib-facet__list">
                <li><Check checked={voicedOnly} onChange={() => setVoicedOnly((v) => !v)} label="Has engineer reports" count={catalog.voiced} /></li>
              </ul>
            </Facet>
            <Facet num={6} name="Features" hint="as listed">
              <ul className="mib-facet__list">
                {FEATURES.map(([k, label]) => (
                  <li key={k}>
                    <Check checked={feats.includes(k)} onChange={() => toggle(setFeats, k)} label={label}
                           count={models.filter((m) => m.features?.[k]).length} />
                  </li>
                ))}
              </ul>
            </Facet>
          </div>
        </aside>

        <div className="mib-results__main">
          <div className="mib-toolbar">
            <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm mib-filters-toggle" aria-controls="hub-filters"
                    aria-expanded={drawer} onClick={() => setDrawer((v) => !v)}>
              Index <span className="mib-badge-count" data-zero={active.length ? undefined : ''}>{active.length || ''}</span>
            </button>
            <div className="mib-field">
              <label className="mib-field__label" htmlFor="hub-q">Find a model</label>
              <div className="mib-search mib-search--sm" data-filled={q ? '' : undefined}>
                <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                  <circle cx="7.5" cy="7.5" r="5" /><path d="M11.5 11.5 16 16" />
                </svg>
                <input className="mib-search__input" id="hub-q" type="search" placeholder="Name or provider" autoComplete="off"
                       value={q} onChange={(e) => setQ(e.target.value)} />
                {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
              </div>
            </div>
            <fieldset className="mib-orderby">
              <legend className="mib-orderby__label">Ordered by</legend>
              <div className="mib-segmented mib-segmented--sm">
                {ORDERS.map(([v, label]) => (
                  <label className="mib-segmented__opt" key={v}>
                    <input type="radio" name="hub-order" value={v} checked={`${sort.key}:${sort.dir}` === v}
                           onChange={() => { const [key, dir] = v.split(':'); setSort({ key, dir }) }} />
                    <span>{label}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          </div>

          <div className="mib-active" data-empty={active.length ? undefined : ''}>
            <span className="mib-active__label">Filed under</span>
            <div className="mib-chip-group" role="list" aria-label="Active filters">
              {active.map((f) => (
                <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" key={String(f.label)}>
                  {f.label}
                  <button type="button" className="mib-chip__remove" aria-label={`Remove ${f.label}`} onClick={f.clear}>×</button>
                </span>
              ))}
            </div>
            <span className="mib-active__none">nothing yet: every model is shown</span>
            <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-active__clear" onClick={clearAll}>Clear all</button>
          </div>
          {hiddenNoPrice > 0 && (
            <p className="tpl-panelnote">
              {hiddenNoPrice} {hiddenNoPrice === 1 ? 'model has' : 'models have'} no listed price, so a price cap cannot say whether {hiddenNoPrice === 1 ? 'it fits' : 'they fit'}; not shown while the cap is on.
            </p>
          )}
          {hiddenNoFeature > 0 && (
            <p className="tpl-panelnote">
              {hiddenNoFeature} {hiddenNoFeature === 1 ? 'model does' : 'models do'} not publish whether {hiddenNoFeature === 1 ? 'it supports' : 'they support'} every feature ticked, so {hiddenNoFeature === 1 ? 'it is' : 'they are'} not shown while those filters are on. Not published is not a no.
            </p>
          )}

          {sorted.length === 0 ? (
            <div className="mib-empty mib-empty--inline">
              <p className="mib-empty__kicker">Empty drawer</p>
              <p className="mib-empty__title">No models are filed under every one of these filters.</p>
              <p className="mib-empty__text">Nothing is wrong with the data: the combination is simply empty. Remove one filter, or clear them all.</p>
              <div className="mib-empty__actions">
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={clearAll}>Clear all filters</button>
              </div>
            </div>
          ) : (
            <figure className="mib-ledger">
              <div className="mib-ledger__head">
                <div className="mib-ledger__titles">
                  <span className="mib-ledger__num">Table 1</span>
                  <p className="mib-ledger__title" id="hub-t">AI model pricing &amp; specs</p>
                  <p className="mib-ledger__dek">As each provider lists them on OpenRouter. Engineer counts are people, not posts.</p>
                </div>
              </div>
              <p className="mib-table-scroll__hint">The table scrolls sideways; the model column stays in place.</p>
              <div className="mib-table-scroll" role="region" aria-labelledby="hub-t" tabIndex={0}>
                <table className="mib-table mib-table--sticky" aria-labelledby="hub-t">
                  <thead>
                    <tr>
                      {COLUMNS.map(([key, label, unit, numeric, first]) => (
                        <th key={key} scope="col" className={numeric ? 'is-num' : undefined}
                            aria-sort={sort.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
                          <button type="button" className="mib-sort" onClick={() => sortBy(key, first)}>
                            <span className="mib-sort__label">{label}</span><span className="mib-sort__icon" aria-hidden="true" />
                          </button>
                          <small className="mib-th__unit">{unit}</small>
                        </th>
                      ))}
                      <th scope="col">Reads → writes<small className="mib-th__unit">types</small></th>
                      <th scope="col" className="is-num">Compare<small className="mib-th__unit">up to {MAX_PICK}</small></th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((m, i) => {
                      const firstQuiet = sort.key === 'people' && !m.voices && (i === 0 ? at === 1 || sorted[(at - 1) * size - 1]?.voices : shown[i - 1].voices)
                      const on = picked.includes(m.id)
                      return (
                        <tr key={m.id} className={firstQuiet ? 'mb-quiet-first' : undefined}>
                          <th scope="row">
                            <div className="mib-cell-model">
                              <Link to={modelPagePath(m.id)}>{nameOf(m)}</Link>
                              <small>{providerName(m.provider)}</small>
                            </div>
                          </th>
                          <td className="is-num">{fmtTokens(m.context)}</td>
                          <td className="is-num">{priceCell(m.price_in)}</td>
                          <td className="is-num">{priceCell(m.price_out)}</td>
                          <td className="is-num">{m.voices || '—'}</td>
                          <td className="is-date">{day(m.listed_at)}</td>
                          <td>{(m.inputs || []).join(', ')} → {(m.outputs || []).join(', ')}</td>
                          <td className="is-num">
                            <label className="mib-compare-add" title={!on && picked.length >= MAX_PICK ? `Compare holds up to ${MAX_PICK} models` : undefined}>
                              <input type="checkbox" aria-label={`Compare ${nameOf(m)}`} checked={on}
                                     disabled={!on && picked.length >= MAX_PICK} onChange={() => pick(m.id)} />
                              <span className="mib-check__box" aria-hidden="true" />
                            </label>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <div className="mib-ledger__foot">
                <p className="mib-sort-status" aria-live="polite">
                  Sorted by {SORT_WORDS[sort.key]}, {sort.dir === 'asc' ? (sort.key === 'name' ? 'A to Z' : 'lowest first') : (sort.key === 'name' ? 'Z to A' : 'highest first')}
                  {sort.key === 'people' ? '; models nobody has reported on yet are listed last, by name: no reports is not a low score' : ''}
                </p>
                <p className="mib-provenance">
                  <span><b>Source</b></span>
                  <span><a href={catalog.source} target="_blank" rel="noopener noreferrer">OpenRouter&apos;s model list</a></span>
                  <span>Engineers: reports counted by person</span>
                  <span>n.s. = no price stated</span>
                  <span><Link to="/methodology">How we count</Link></span>
                </p>
              </div>
              <nav className="mib-pagination" aria-label="Pages">
                <span className="mib-pagination__range" aria-live="polite">
                  {(at - 1) * size + 1}–{Math.min(at * size, sorted.length)} of {sorted.length} models
                </span>
                <div className="mib-pagination__nav">
                  <button type="button" className="mib-pagination__step" disabled={at <= 1} onClick={() => setPage(at - 1)}>
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="M10 3 5 8l5 5" /></svg>
                    <span>Previous</span>
                  </button>
                  <ul className="mib-pagination__list">
                    {nums.map((p, i) => (
                      <li key={p} style={{ display: 'contents' }}>
                        {i > 0 && p - nums[i - 1] > 1 && <span className="mib-pagination__gap" aria-hidden="true">…</span>}
                        <button type="button" className="mib-page" aria-label={`Page ${p}`} aria-current={p === at ? 'page' : undefined}
                                onClick={() => setPage(p)}>{p}</button>
                      </li>
                    ))}
                  </ul>
                  <span className="mib-pagination__compact" aria-hidden="true">Page {at} of {pages}</span>
                  <button type="button" className="mib-pagination__step" disabled={at >= pages} onClick={() => setPage(at + 1)}>
                    <span>Next</span>
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="m6 3 5 5-5 5" /></svg>
                  </button>
                </div>
                <label className="mib-pagination__size">Per page{' '}
                  <span className="mib-select mib-select--sm">
                    <select value={size} onChange={(e) => setSize(Number(e.target.value))}>
                      {SIZES.map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </span>
                </label>
              </nav>
            </figure>
          )}
        </div>

        {picked.length > 0 && (
          <div className={`mib-tray${trayOpen ? ' is-expanded' : ''}`} role="region" aria-label="Compare" ref={trayRef}>
            <span className="mib-tray__count">Compare <b>{picked.length}</b>/{MAX_PICK}</span>
            <div className="mib-tray__items" role="list" aria-label="Chosen models">
              {picked.map((id, i) => {
                const name = nameOf(byId(id))
                return (
                  <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem" key={id} style={{ '--_c': SLOTS[i][2] }}>
                    <span className={`mib-chip__dot mib-marker mib-marker--sm ${SLOTS[i][1]}`} aria-hidden="true">{SLOTS[i][0]}</span>
                    {name}
                    <button type="button" className="mib-chip__remove" aria-label={`Remove ${name} from compare`} onClick={() => pick(id)}>×</button>
                  </span>
                )
              })}
            </div>
            <div className="mib-tray__actions">
              <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-tray__expand" aria-expanded={trayOpen}
                      onClick={() => setTrayOpen((v) => !v)}>{trayOpen ? 'Hide' : 'Show'}</button>
              <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm" onClick={() => setPicked([])}>Clear</button>
              <button type="button" className="mib-btn mib-btn--primary mib-btn--sm" disabled={picked.length < 2}
                      aria-disabled={picked.length < 2} onClick={() => navigate(comparePath(picked))}>Compare</button>
            </div>
            <p className="mib-tray__msg" aria-live="polite">
              {picked.length >= MAX_PICK ? `Compare holds up to ${MAX_PICK} models. Remove one to add another.` : picked.length === 1 ? 'Add one more model to compare.' : ''}
            </p>
          </div>
        )}
      </div>
      <div className="mib-tray-space" aria-hidden="true" />
    </section>
  )
}
