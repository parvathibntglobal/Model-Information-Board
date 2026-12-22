import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { fmtPrice, fmtTokens } from '../../api'
import { modelPagePath } from '../../catalog/format'
import { Eyebrow } from '../../design/kit/Eyebrow'

/**
 * THE HUB'S LEADERS (T03 chapter 01): one tab per model type, three standings
 * per tab - most reported, cheapest output, largest context - each list one
 * rule, stated under its title. Counts are people (rule 3); prices and context
 * are as listed. Thresholds come from contract/models_hub.yaml via the API
 * (`rules`), never defaulted here (rule 12).
 */

// The type tabs, in the catalogue's order. Each dot is the library's series
// colour for that type, written out so every custom property is literal.
export const TYPES = [
  ['text', 'Text', 'var(--series-text)'],
  ['image', 'Image', 'var(--series-image)'],
  ['video', 'Video', 'var(--series-video)'],
  ['speech', 'Speech', 'var(--series-speech)'],
  ['audio', 'Audio', 'var(--series-audio)'],
  ['transcription', 'Transcription', 'var(--series-transcription)'],
  ['decisions', 'Decision', 'var(--series-decision)'],
]

export const nameOf = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]
const two = (i) => String(i + 1).padStart(2, '0')

/** A round top for an axis: 1, 2, 2.5 or 5 times a power of ten. */
function niceTop(v) {
  if (!(v > 0)) return 1
  const p = 10 ** Math.floor(Math.log10(v))
  for (const s of [1, 2, 2.5, 5, 10]) if (s * p >= v) return s * p
  return 10 * p
}

/** The library's standings: rank, name and provider, a bar on a shared axis,
 *  the value the list is ranked by. */
function Standings({ label, unit, rows, value, tick, providerName }) {
  if (!rows.length) return <p className="tpl-rank__dek">None in this type yet.</p>
  const top = niceTop(Math.max(...rows.map(value)))
  return (
    <div className="mib-standings">
      <div className="mib-standings__axis" aria-hidden="true">
        <span>{unit}</span>
        <span className="mib-standings__ticks">
          {[0, 0.5, 1].map((f) => <span key={f} style={{ '--_at': `${f * 100}%` }}>{tick(top * f)}</span>)}
        </span>
      </div>
      <ol className="mib-standings__list" aria-label={label}>
        {rows.map((m, i) => (
          <li className="mib-standings__row" key={m.id}>
            <span className="mib-standings__rank">{two(i)}</span>
            <span className="mib-standings__name">
              <Link to={modelPagePath(m.id)}>{nameOf(m)}</Link>
              <small>{providerName(m.provider)}</small>
            </span>
            <span className="mib-standings__track" aria-hidden="true">
              <span className="mib-standings__bar" style={{ '--_v': (value(m) / top).toFixed(4) }} />
            </span>
            <span className="mib-standings__value">{tick(value(m), true)}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}

function Panel({ type, label, catalog, rules, providerName }) {
  const models = useMemo(() => (catalog.models || []).filter((m) => (m.types || []).includes(type)), [catalog, type])
  const n = rules.panel_max
  const reported = models.filter((m) => m.voices >= rules.panel_min_voices)
    .sort((a, b) => b.voices - a.voices || b.reports - a.reports || nameOf(a).localeCompare(nameOf(b))).slice(0, n)
  const cheapest = models.filter((m) => m.price_out > 0)
    .sort((a, b) => a.price_out - b.price_out || a.price_in - b.price_in).slice(0, n)
  // NOT THE ROUTERS: a model with no rate dispatches to other models, so its
  // "context" is theirs, not its own.
  const context = models.filter((m) => m.context && m.price_out != null).sort((a, b) => b.context - a.context).slice(0, n)
  const priced = models.filter((m) => m.price_out > 0).length
  const free = models.filter((m) => m.price_out === 0).length
  const routers = models.filter((m) => m.price_out == null).length
  const voiced = catalog.types_voiced?.[type] ?? 0
  return (
    <>
      <p className="tpl-panelnote">{label}: {models.length} in the catalogue · {voiced} with engineer reports</p>
      {!reported.length && !cheapest.length && !context.length ? (
        <div className="tpl-rank-empty">
          <p className="tpl-rank-empty__title">Nothing to rank in this type yet.</p>
          <p>No {label.toLowerCase()} model has a listed price, a listed context or {rules.panel_min_voices} people reporting on it.</p>
        </div>
      ) : (
        <div className="tpl-ranks">
          <div className="tpl-rank">
            <h3 className="tpl-rank__title">Most reported</h3>
            <p className="tpl-rank__dek">By distinct people who reported on it; {rules.panel_min_voices} or more.</p>
            <Standings label="Most reported" unit="people" rows={reported} value={(m) => m.voices}
                       tick={(v, full) => (full ? `${v} people` : String(Math.round(v)))} providerName={providerName} />
          </div>
          <div className="tpl-rank">
            <h3 className="tpl-rank__title">Cheapest output</h3>
            <p className="tpl-rank__dek">
              USD per 1M output tokens, lower is cheaper; of {priced} priced{free ? `, ${free} free not ranked` : ''}.
            </p>
            <Standings label="Cheapest output" unit="per 1M" rows={cheapest} value={(m) => m.price_out}
                       tick={(v) => (v === 0 ? '$0' : fmtPrice(v))} providerName={providerName} />
          </div>
          <div className="tpl-rank">
            <h3 className="tpl-rank__title">Largest context</h3>
            <p className="tpl-rank__dek">
              Tokens a request can hold, as listed{routers ? `; ${routers} routers with no rate of their own left out` : ''}.
            </p>
            <Standings label="Largest context" unit="tokens" rows={context} value={(m) => m.context}
                       tick={(v) => (v === 0 ? '0' : fmtTokens(v))} providerName={providerName} />
          </div>
        </div>
      )}
    </>
  )
}

/** Chapter 01. `type` and `setType` are the page's (?type=), so a link to a
 *  type still opens on it. */
export default function Leaders({ catalog, rules, type, setType, providerName }) {
  const shown = TYPES.filter(([t]) => (catalog.types?.[t] ?? 0) > 0)
  const current = shown.find(([t]) => t === type) || shown[0]
  // The note beside the heading names who leads the chosen type, from the same
  // rule as the list under it.
  const lead = useMemo(() => {
    if (!current || !rules) return null
    const rows = (catalog.models || []).filter((m) => (m.types || []).includes(current[0]) && m.voices >= rules.panel_min_voices)
      .sort((a, b) => b.voices - a.voices || b.reports - a.reports)
    if (!rows.length) return null
    const level = rows.filter((m) => m.voices === rows[0].voices)
    return { rows: level.slice(0, 3), tied: level.length, people: rows[0].voices }
  }, [catalog, current, rules])
  const onKey = (e) => {
    const i = shown.findIndex(([t]) => t === current[0])
    const to = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? shown.length - 1 : null
    if (to == null) return
    e.preventDefault()
    const next = shown[(to + shown.length) % shown.length][0]
    setType(next)
    requestAnimationFrame(() => document.getElementById(`mt-${next}`)?.focus())
  }
  return (
    <div className="tpl-hub__leaders mib-tabs">
      <section className="tpl-sec" aria-labelledby="s1-h">
        <div className="tpl-sec__head">
          <header className="tpl-chapter__head">
            <Eyebrow num={1} label="Leaders" />
            <h2 className="tpl-h2" id="s1-h">Three ways to rank the catalogue</h2>
            <p className="tpl-dek">Choose a type. Each list is one rule, stated under its title; the tab counts are the whole catalogue&apos;s.</p>
          </header>
          {lead && (
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">{lead.rows.length > 1 ? 'A tie at the top' : 'At the top'}</span>
              {lead.rows.length > 1
                // Said as a reader would say it, with the count formatted
                // ("leads text at 1280 people" read as a template; writing
                // handover, 2026-12-22).
                // More than three tied: say how many, never name three as if
                // they were all (#828 review).
                ? `${lead.tied > 3 ? `${lead.tied} models` : lead.rows.map(nameOf).join(' and ')} share first place among ${current[1].toLowerCase()} models, with ${lead.people.toLocaleString('en-GB')} people reporting on each.`
                : `${nameOf(lead.rows[0])} has the most people reporting of any ${current[1].toLowerCase()} model: ${lead.people.toLocaleString('en-GB')}.`}
            </p>
          )}
        </div>
        <div className="mib-tabs__list tpl-modtabs" role="tablist" aria-label="Model type" onKeyDown={onKey}>
          {shown.map(([t, label, dot]) => (
            <button key={t} type="button" role="tab" className="mib-tab" id={`mt-${t}`} aria-controls="mp-type"
                    aria-selected={t === current[0]} tabIndex={t === current[0] ? 0 : -1} onClick={() => setType(t)}>
              <span className="mib-tab__label"><span className="mib-chip__dot" style={{ '--_dot': dot }} aria-hidden="true" />{label}</span>
              <span className="mib-tab__count">{catalog.types[t]}</span>
            </button>
          ))}
        </div>
        {current && rules && (
          <div className="mib-tabs__panel" role="tabpanel" id="mp-type" aria-labelledby={`mt-${current[0]}`} tabIndex={0}>
            <Panel type={current[0]} label={current[1]} catalog={catalog} rules={rules} providerName={providerName} />
          </div>
        )}
      </section>
    </div>
  )
}
