import { Link } from 'react-router-dom'
import { fmtCtx, fmtDate, fmtUnitUsd, fmtUsd, modelPagePath } from '../catalog/format'
import { MODEL_TYPES, typeLabel } from '../catalog/types'
import { roundedTop } from './nearest'
import '../styles/models-pages.css'

/**
 * LATEST AI MODEL RELEASES (/ai-models/latest). Redrawn 2026-11-30 (anooj,
 * feat/models-pages, step 1) the way Artificial Analysis lays out model data:
 * a masthead, two charts, one table - not the site's card grid.
 *
 *   releases per week   every listed model counted by the Monday-starting
 *                       week OpenRouter first listed it, split by output type,
 *                       over WEEKS weeks
 *   who released        providers by models first listed in the last DAYS days
 *   the table           the newest listings (GET /model-catalog
 *                       `new_releases`), grouped by week: price, context,
 *                       type and engineer reports since
 *
 * Every figure is a count (listings, voices, reports) or a listed value
 * (price, context). A model listed with no date is not counted in the charts,
 * and the page says how many (rule 6).
 */

const WEEKS = 12
const DAYS = 30
const PROVIDERS = 10

function weekOf(iso) {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
  return d.toISOString().slice(0, 10)
}

/** NO PRICE IS INVENTED (rule 6): an unpublished price says so, a free model says free. */
function price(m, side) {
  if (m.price_state === 'free') return 'Free'
  const v = side === 'in' ? m.price_in : m.price_out
  if (m.price_state === 'not_published' || v == null) return null
  return fmtUsd(v)
}

/** Listings per week, stacked by output type, over the last WEEKS weeks. */
function PerWeek({ models }) {
  const dated = models.filter((m) => m.listed_at)
  const last = weekOf(new Date().toISOString())
  const weeks = []
  for (let i = WEEKS - 1; i >= 0; i -= 1) {
    const d = new Date(`${last}T00:00:00Z`)
    d.setUTCDate(d.getUTCDate() - 7 * i)
    weeks.push(d.toISOString().slice(0, 10))
  }
  const types = MODEL_TYPES.map((t) => t.key)
  const count = Object.fromEntries(weeks.map((w) => [w, {}]))
  for (const m of dated) {
    const w = weekOf(m.listed_at)
    if (!count[w]) continue
    const t = types.find((k) => (m.types || []).includes(k)) || 'other'
    count[w][t] = (count[w][t] || 0) + 1
  }
  const totals = weeks.map((w) => Object.values(count[w]).reduce((a, b) => a + b, 0))
  const max = Math.max(1, ...totals)
  const used = types.filter((t) => weeks.some((w) => count[w][t]))
  const W = 560, H = 230, L = 30, B = 30, T = 20
  const bw = (W - L) / weeks.length
  return (
    <section className="mx-chart">
      <h2 className="mx-chart-h">
        Models listed per week
        <span className="mx-chart-note">
          {totals.reduce((a, b) => a + b, 0)} listed in the last {WEEKS} weeks, by the week OpenRouter first listed them
          {models.length - dated.length ? ` · ${models.length - dated.length} with no listing date, not counted` : ''}
        </span>
      </h2>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Models listed per week, by output type">
        {[0, 0.5, 1].map((f) => {
          const y = T + (1 - f) * (H - T - B)
          return <g key={f}><line x1={L} x2={W} y1={y} y2={y} className="mx-grid" /><text x={L - 6} y={y + 4} textAnchor="end" className="mx-tick">{Math.round(max * f)}</text></g>
        })}
        {weeks.map((w, i) => {
          let y = H - B
          // Columns are capped at 24px with the band's leftover as air; each
          // segment above the first leaves a 2px gap over the one below, and
          // the top one ends rounded (dataviz mark spec, 2026-12-01).
          const cw = Math.min(24, bw - 6)
          const cx = L + i * bw + (bw - cw) / 2
          const segs = used.filter((t) => count[w][t])
          return (
            <g key={w}>
              {segs.map((t, k) => {
                const n = count[w][t]
                const h = (n / max) * (H - T - B)
                y -= h
                const hh = Math.max(0, h - (k > 0 ? 2 : 0))
                const tip = <title>{`Week of ${fmtDate(w)}: ${n} ${typeLabel(t)}`}</title>
                return k === segs.length - 1
                  ? <path key={t} d={roundedTop(cx, y, cw, hh)} className={`mx-seg t-${t}`}>{tip}</path>
                  : <rect key={t} x={cx} y={y} width={cw} height={hh} className={`mx-seg t-${t}`}>{tip}</rect>
              })}
              {i % 2 === weeks.length % 2 && <text x={L + i * bw + bw / 2} y={H - B + 14} textAnchor="middle" className="mx-tick">{new Date(`${w}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</text>}
              <text x={L + i * bw + bw / 2} y={H - B - (totals[i] / max) * (H - T - B) - 4} textAnchor="middle" className="mx-tick">{totals[i] || ''}</text>
            </g>
          )
        })}
      </svg>
      <p className="mx-chart-foot mx-legend">
        {used.map((t) => <span key={t}><i className={`mx-key mx-seg t-${t}`} /> {typeLabel(t)}</span>)}
      </p>
    </section>
  )
}

/** Providers by models first listed in the last DAYS days. */
function WhoReleased({ models, names }) {
  const since = Date.now() - DAYS * 864e5
  const counts = {}
  for (const m of models) {
    if (!m.listed_at || new Date(m.listed_at).getTime() < since) continue
    const p = names[m.provider] || m.provider || 'provider not recorded'
    counts[p] = (counts[p] || 0) + 1
  }
  const rows = Object.entries(counts).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  const top = rows.slice(0, PROVIDERS)
  const max = Math.max(1, ...top.map(([, n]) => n))
  return (
    <section className="mx-chart">
      <h2 className="mx-chart-h">
        Who released models
        <span className="mx-chart-note">
          models first listed in the last {DAYS} days, by provider{rows.length > PROVIDERS ? ` · ${rows.length - PROVIDERS} more providers with fewer` : ''}
        </span>
      </h2>
      {top.length === 0 ? <p className="mx-empty">No model was listed in the last {DAYS} days.</p> : (
        <ol className="mx-bars">
          {top.map(([p, n]) => (
            <li key={p}>
              <span className="mx-bar-name">{p}</span>
              <span className="mx-bar-track"><i className="mx-bar is-out" style={{ width: `${(n / max) * 100}%` }} /></span>
              <span className="mx-bar-val tnum">{n}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

/** A price that is not per token (an image, a second of video) is the model's own unit. */
function OtherPrice({ m }) {
  if (m.type_price) return <span className="mx-dim">{fmtUsd(m.type_price.usd_per_million)} / 1M {m.type_price.label.toLowerCase()}</span>
  if (m.unit_price) {
    const f = m.unit_price.figures[0]
    return <span className="mx-dim" title={`LiteLLM's community list, host ${m.unit_price.source_key}, read ${m.unit_price.retrieved_at}`}>{f.label}: {fmtUnitUsd(f.usd)} (LiteLLM)</span>
  }
  return null
}

export default function LatestReleases({ view, byId, names }) {
  const newest = (view.new_releases || []).map((id) => byId[id]).filter(Boolean)
  const groups = []
  for (const m of newest) {
    const w = m.listed_at ? weekOf(m.listed_at) : 'undated'
    if (!groups.length || groups[groups.length - 1].week !== w) groups.push({ week: w, models: [] })
    groups[groups.length - 1].models.push(m)
  }
  return (
    <div className="mx">
      <header className="mx-mast">
        <div className="shell mx-mast-row">
          <nav className="mx-trail" aria-label="Breadcrumb"><Link to="/ai-models">Models</Link> /</nav>
          <h1 className="mx-name">Latest AI model releases</h1>
          <span className="mx-mast-meta">
            the {newest.length} most recently listed of {view.listed} models from {view.providers.length} providers ·
            listings read {fmtDate(view.polled_at.slice(0, 10))} from OpenRouter
          </span>
        </div>
      </header>
      <div className="shell mx-body">
        <div className="mx-charts">
          <PerWeek models={view.models || []} />
          <WhoReleased models={view.models || []} names={names} />
        </div>

        <section aria-labelledby="lr-table">
          <div className="mx-tablebar">
            <h2 id="lr-table" className="mx-count">Newest listings <span className="mx-dim">{newest.length}</span></h2>
            <span className="mx-dim">newest first · engineer voices and reports counted on this board since each was listed</span>
          </div>
          <div className="mx-table-wrap">
            <table className="mx-table">
              <thead>
                <tr>
                  <th>Listed</th><th>Model</th><th>Type</th>
                  <th className="is-num">Input / 1M</th><th className="is-num">Output / 1M</th>
                  <th className="is-num">Context</th><th className="is-num">Engineer reports</th>
                </tr>
              </thead>
              {groups.map((g) => (
                <tbody key={g.week}>
                  <tr className="mx-group">
                    <th colSpan={7}>
                      {g.week === 'undated' ? 'No listing date' : `Week of ${fmtDate(g.week)}`}
                      <span className="mx-dim"> · {g.models.length} {g.models.length === 1 ? 'model' : 'models'}</span>
                    </th>
                  </tr>
                  {g.models.map((m) => (
                    <tr key={m.id}>
                      <td className="tnum mx-dim">{m.listed_at ? fmtDate(m.listed_at.slice(0, 10)) : 'not recorded'}</td>
                      <td className="mx-model">
                        <Link to={modelPagePath(m.id)}>{m.name.split(': ').slice(-1)[0]}</Link>
                        <span className="mx-dim">{names[m.provider] || m.provider}</span>
                        <OtherPrice m={m} />
                      </td>
                      <td className="mx-io">{(m.types || []).map(typeLabel).join(', ')}{m.inputs?.some((i) => i !== 'text') ? ` · reads ${m.inputs.filter((i) => i !== 'text').join(', ')}` : ''}</td>
                      <td className="is-num tnum">{price(m, 'in') ?? <span className="mx-dim">not published</span>}</td>
                      <td className="is-num tnum">{price(m, 'out') ?? <span className="mx-dim">not published</span>}</td>
                      <td className="is-num tnum">{m.context ? fmtCtx(m.context) : <span className="mx-dim">not stated</span>}</td>
                      <td className="is-num tnum">
                        {m.voices
                          ? <Link to={modelPagePath(m.id)}>{m.reports} <span className="mx-dim">from {m.voices} {m.voices === 1 ? 'voice' : 'voices'}</span></Link>
                          : <span className="mx-dim">none yet</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
          <p className="mx-foot">
            Listed by <a href="https://openrouter.ai/models" target="_blank" rel="noreferrer">OpenRouter</a>. A type is the
            output it lists; prices are list prices. A voice is one person, however often they posted.
            {view.aliases_left_out ? ` ${view.aliases_left_out} "latest" aliases are left out, each a pointer to a model listed under its own name.` : ''}
          </p>
        </section>
      </div>
    </div>
  )
}
