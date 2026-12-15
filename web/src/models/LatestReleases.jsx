import { Link } from 'react-router-dom'
import { evidencePath, fmtDate, fmtUnitUsd, fmtUsd, modelPagePath } from '../catalog/format'
import { MODEL_TYPES, typeLabel } from '../catalog/types'
import FeedLink from '../components/FeedLink'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import calendarArt from '../design/art/tools-calendar.svg.html?raw'
import '../design/tools.css'

/**
 * LATEST AI MODEL RELEASES (/ai-models/latest) ON THE TEAM'S LIBRARY (anooj,
 * 2026-12-15; local draft). T02's latest-releases page (handover batch 05)
 * draws it: the tool masthead with the calendar plate, then
 *
 *   §1 by week     Fig. 1, listings per week stacked by type, and Fig. 2, who
 *                  listed them, over the SAME WEEKS weeks (was 30 days for the
 *                  providers, 12 weeks for the weeks; the template pairs them
 *                  on one window, so the two figures now add up to one total)
 *   §2 the list    the newest listings (GET /model-catalog `new_releases`),
 *                  grouped by the week OpenRouter first listed them
 *
 * Every figure is a count (listings, people, reports) or a listed value
 * (price). A model listed with no date is in no chart, and the caption says
 * how many (rule 6). An unpublished price says so, never $0 (rule 6).
 *
 * NOT CARRIED OVER from the board's own page: the input price and context
 * columns. T02's table has output price only; both are one click away on
 * Pricing & specs, and the caption says so.
 */

const WEEKS = 12
const PROVIDERS = 10

// Each type's series colour, written out so every custom property is literal.
const DOT = {
  text: 'var(--series-text)',
  image: 'var(--series-image)',
  video: 'var(--series-video)',
  speech: 'var(--series-speech)',
  audio: 'var(--series-audio)',
  transcription: 'var(--series-transcription)',
  decisions: 'var(--series-decision)',
  other: 'var(--series-9)',
}
const kindLabel = (t) => (t === 'other' ? 'Other or none' : typeLabel(t))

function weekOf(iso) {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
  return d.toISOString().slice(0, 10)
}
const dayMonth = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const longDay = (iso) => new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`

/** The first of a model's types this page knows, else "other": a model is counted once. */
function kindOf(m) {
  return MODEL_TYPES.map((t) => t.key).find((k) => (m.types || []).includes(k)) || 'other'
}

/** The window, the per-week counts by type, and the providers, from one pass. */
function tally(models, names) {
  const last = weekOf(new Date().toISOString())
  const weeks = []
  for (let i = WEEKS - 1; i >= 0; i -= 1) {
    const d = new Date(`${last}T00:00:00Z`)
    d.setUTCDate(d.getUTCDate() - 7 * i)
    weeks.push(d.toISOString().slice(0, 10))
  }
  const byWeek = Object.fromEntries(weeks.map((w) => [w, {}]))
  const byKind = {}
  const byProvider = {}
  let inWindow = 0
  for (const m of models) {
    if (!m.listed_at) continue
    const w = weekOf(m.listed_at)
    if (!byWeek[w]) continue
    const k = kindOf(m)
    byWeek[w][k] = (byWeek[w][k] || 0) + 1
    byKind[k] = (byKind[k] || 0) + 1
    const p = names[m.provider] || m.provider || 'provider not recorded'
    byProvider[p] = (byProvider[p] || 0) + 1
    inWindow += 1
  }
  const totals = weeks.map((w) => Object.values(byWeek[w]).reduce((a, b) => a + b, 0))
  const kinds = [...MODEL_TYPES.map((t) => t.key), 'other'].filter((k) => byKind[k])
  const providers = Object.entries(byProvider).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  return { weeks, byWeek, byKind, kinds, totals, providers, inWindow, undated: models.filter((m) => !m.listed_at).length }
}

/** Fig. 1: listings per week, stacked by type. */
function PerWeek({ t }) {
  const max = Math.max(1, ...t.totals)
  const step = max <= 6 ? 1 : Math.ceil(max / 4)
  const top = Math.ceil(max / step) * step
  const X0 = 34, X1 = 630, BASE = 184, TOP = 14
  const band = (X1 - X0) / t.weeks.length
  const cw = band * 0.82
  const y = (v) => BASE - (v / top) * (BASE - TOP)
  const grid = []
  for (let v = 0; v <= top; v += step) grid.push(v)
  return (
    <figure className="tpl-fig">
      <p className="tpl-figlabel"><b>Fig. 1</b>New listings each week, by type</p>
      <ul className="tpl-wk__keys" aria-label="Key">
        {t.kinds.map((k) => (
          <li key={k}><span className="tpl-wk__key" style={{ '--_c': DOT[k] }} aria-hidden="true" />{kindLabel(k)} <b>{t.byKind[k]}</b></li>
        ))}
      </ul>
      <svg className="tpl-sc" viewBox="0 0 640 220" role="img"
           aria-label={`New listings per week by type, ${WEEKS} weeks from ${longDay(t.weeks[0])}; the newest are listed in Table 1.`}>
        {grid.map((v) => (
          <g key={v}>
            <line x1="30" x2={X1} y1={y(v)} y2={y(v)} className="tpl-sc__grid" />
            <text x="22" y={y(v) + 4} textAnchor="end" className="tpl-sc__tick">{v}</text>
          </g>
        ))}
        {t.weeks.map((w, i) => {
          const x = X0 + i * band + (band - cw) / 2
          let run = 0
          return (
            <g key={w}>
              {t.kinds.filter((k) => t.byWeek[w][k]).map((k) => {
                const n = t.byWeek[w][k]
                const r = <rect key={k} x={x} y={y(run + n)} width={cw} height={y(run) - y(run + n)} className="tpl-wk__seg" style={{ '--_c': DOT[k] }}>
                  <title>{`Week of ${dayMonth(w)}: ${n} ${kindLabel(k).toLowerCase()}`}</title>
                </rect>
                run += n
                return r
              })}
              {i % 2 === 0 && <text x={x + cw / 2} y="200" textAnchor="middle" className="tpl-sc__tick">{dayMonth(w)}</text>}
            </g>
          )
        })}
      </svg>
      <figcaption className="tpl-caption">
        By the week OpenRouter first listed each model, {dayMonth(t.weeks[0])} to {longDay(t.weeks[t.weeks.length - 1])}; a model with several types is counted once, under its first.
        {t.undated ? ` ${plural(t.undated, 'listed model has', 'listed models have')} no listing date and ${t.undated === 1 ? 'is' : 'are'} not counted.` : ''} Colour marks type only.
      </figcaption>
    </figure>
  )
}

/** Fig. 2: who listed them, the same weeks. Ties share a place. */
function WhoListed({ t }) {
  const rows = t.providers.slice(0, PROVIDERS)
  const max = Math.max(1, ...rows.map(([, n]) => n))
  return (
    <figure className="tpl-fig">
      <p className="tpl-figlabel"><b>Fig. 2</b>Who listed them, same {WEEKS} weeks</p>
      {rows.length === 0 ? <p className="tpl-caption">No model was listed in these {WEEKS} weeks.</p> : (
        <div className="tpl-std">
          <div className="mib-standings">
            <div className="mib-standings__axis" aria-hidden="true">
              <span>models</span>
              <span className="mib-standings__ticks"><span style={{ '--_at': '0%' }}>0</span><span style={{ '--_at': '100%' }}>{max}</span></span>
            </div>
            <ol className="mib-standings__list" aria-label="Listings by provider">
              {rows.map(([p, n]) => (
                <li key={p} className="mib-standings__row">
                  <span className="mib-standings__rank">{String(1 + t.providers.filter(([, c]) => c > n).length).padStart(2, '0')}</span>
                  <span className="mib-standings__name">{p}<small>{n} listed</small></span>
                  <span className="mib-standings__track" aria-hidden="true"><span className="mib-standings__bar" style={{ '--_v': n / max }} /></span>
                  <span className="mib-standings__value">{n}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
      <figcaption className="tpl-caption">
        Models listed per provider in the same weeks; places share a number when the counts tie. Bars start at zero.
        {t.providers.length > PROVIDERS ? ` ${plural(t.providers.length - PROVIDERS, 'more provider', 'more providers')} listed fewer.` : ''}
      </figcaption>
    </figure>
  )
}

/** Output price per 1M tokens, or the model's own unit; never an invented $0 (rule 6). */
function Output({ m }) {
  const other = m.type_price
    ? <small>{fmtUsd(m.type_price.usd_per_million)} / 1M {m.type_price.label.toLowerCase()}</small>
    : m.unit_price
      ? <small title={`LiteLLM's community list, host ${m.unit_price.source_key}, read ${m.unit_price.retrieved_at}`}>{m.unit_price.figures[0].label}: {fmtUnitUsd(m.unit_price.figures[0].usd)} (LiteLLM)</small>
      : null
  if (m.price_state === 'free') return <>Free{other}</>
  // A $0 output beside a priced input is a model billed on what it reads
  // (transcription, routing): the input price says so, or "$0" reads as free.
  const paidIn = m.price_out === 0 && m.price_in > 0 ? <small>input {fmtUsd(m.price_in)} / 1M</small> : null
  if (m.price_state !== 'not_published' && m.price_out != null) return <>{fmtUsd(m.price_out)}{paidIn}{other}</>
  return other ? <>{other}</> : <span className="tpl-pencil">no price listed</span>
}

/** "A, B and C" */
const andList = (xs) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`)

export default function LatestReleases({ view, byId, names }) {
  const t = tally(view.models || [], names)
  const newest = (view.new_releases || []).map((id) => byId[id]).filter(Boolean)
  const groups = []
  for (const m of newest) {
    const w = m.listed_at ? weekOf(m.listed_at) : 'undated'
    if (!groups.length || groups[groups.length - 1].week !== w) groups.push({ week: w, models: [] })
    groups[groups.length - 1].models.push(m)
  }
  const unreported = newest.filter((m) => !m.voices).length
  const busiest = Math.max(0, ...t.totals)
  const busyWeeks = t.weeks.filter((w, i) => busiest && t.totals[i] === busiest)
  const most = t.providers[0]?.[1] || 0
  const leaders = t.providers.filter(([, n]) => n === most).map(([p]) => p)
  const read = view.polled_at ? fmtDate(view.polled_at.slice(0, 10)) : 'date not recorded'

  const lead = t.inWindow ? (
    <>
      <span className="mib-circle">{t.inWindow}</span> models were listed in the {WEEKS} weeks from {longDay(t.weeks[0])}
      {t.byKind.text ? `, ${t.byKind.text} of them text` : ''}.{' '}
      <span className="mib-highlight">
        {busyWeeks.length === 1
          ? `The busiest week was ${longDay(busyWeeks[0])}, with ${plural(busiest, 'listing', 'listings')}`
          : `${busyWeeks.length} weeks tied as the busiest, with ${plural(busiest, 'listing', 'listings')} each`}
      </span>
      {leaders.length === 1
        ? `; ${leaders[0]} listed the most, ${most}.`
        : leaders.length <= 3
          ? `; ${andList(leaders)} listed the most, ${most} each.`
          : `; ${leaders.length} providers tied for the most, ${most} each.`}
    </>
  ) : `No model was listed in the ${WEEKS} weeks from ${longDay(t.weeks[0])}.`

  return (
    <div className="mb-tool mb-latest">
      <ToolMast
        id="h1-n"
        current="/ai-models/latest"
        title={['Latest', ' releases']}
        meta={`${plural(t.inWindow, 'listing', 'listings')} · ${WEEKS} weeks from ${dayMonth(t.weeks[0])} · ${plural(t.providers.length, 'provider', 'providers')} · newest first`}
        lead={lead}
        updated={<>Listings read {read} from <a href="https://openrouter.ai/models" target="_blank" rel="noreferrer">OpenRouter</a>, of {view.listed} models from {view.providers.length} providers.</>}
        plate={{ svg: calendarArt, caption: `The calendar. ${plural(t.inWindow, 'listing', 'listings')} over ${WEEKS} weeks.` }}
        notes={[
          ['Listed is not launched', 'The date OpenRouter first listed a model, which can follow its announcement by days.'],
          ['Reports lag listings', newest.length ? `${unreported} of the ${newest.length} newest have no engineer reports yet.` : 'No listing has had time to gather reports.'],
        ]}
      />

      <div className="tpl-wrap tpl-tools5">
        <section className="tpl-sec" aria-labelledby="h-n-1">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="By week" />
              <h2 className="tpl-h2" id="h-n-1">When models were listed</h2>
            </header>
          </div>
          <div className="tpl-figpair">
            <PerWeek t={t} />
            <WhoListed t={t} />
          </div>
        </section>

        <section className="tpl-sec" aria-labelledby="h-n-2">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={2} label="The list" count={newest.length} />
              <h2 className="tpl-h2" id="h-n-2">Newest listings</h2>
            </header>
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Grouped by week</span>Each week is a printed group heading in the table, so it reads in order on a phone too.
            </p>
          </div>
          <figure className="tpl-fig">
            <p className="tpl-figlabel"><b>Table 1</b>Newest listings, grouped by week</p>
            <div className="tpl-tablewrap">
              <table className="mib-table tpl-newest">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th scope="col">Type</th>
                    <th scope="col" className="is-num">Output · 1M</th>
                    <th scope="col" className="is-num">People reporting</th>
                    <th scope="col">Listed</th>
                  </tr>
                </thead>
                {groups.map((g) => (
                  <tbody key={g.week}>
                    <tr className="tpl-wkrow">
                      <th scope="rowgroup" colSpan={5}>
                        {g.week === 'undated' ? 'No listing date' : `Week of ${longDay(g.week)}`} · {g.models.length} listed
                      </th>
                    </tr>
                    {g.models.map((m) => (
                      <tr key={m.id}>
                        <th scope="row">
                          <Link to={modelPagePath(m.id)}>{m.name.split(': ').slice(-1)[0]}</Link>
                          <small>{names[m.provider] || m.provider}</small>
                        </th>
                        <td>
                          {(m.types || []).length
                            ? m.types.map((k) => <span key={k} className="mib-modality" style={{ '--_c': DOT[k] || DOT.other }}>{typeLabel(k)}</span>)
                            : <span className="tpl-pencil">none listed</span>}
                        </td>
                        <td className="is-num"><Output m={m} /></td>
                        <td className="is-num">
                          {m.voices
                            ? (
                              <FeedLink to={evidencePath(m.id)} title={`Read the ${plural(m.reports, 'report', 'reports')} behind this count`}
                                        fallback={<>{m.voices}</>}>
                                {m.voices}
                              </FeedLink>
                            )
                            : <span className="tpl-pencil">none yet</span>}
                          {m.voices > 0 && <small>{plural(m.reports, 'report', 'reports')}</small>}
                        </td>
                        <td>{m.listed_at ? <time dateTime={m.listed_at.slice(0, 10)}>{dayMonth(m.listed_at)}</time> : <span className="tpl-pencil">not recorded</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                ))}
              </table>
            </div>
            <figcaption className="tpl-caption">
              Newest first. &ldquo;None yet&rdquo; means no engineer has reported, not a verdict. People are counted by person:
              someone who posted about a model several times counts once. Prices are OpenRouter&rsquo;s list prices; input prices and
              context windows are on <Link to="/ai-model-pricing">Pricing &amp; specs</Link>.
              {view.aliases_left_out ? ` ${view.aliases_left_out} "latest" aliases are left out, each a pointer to a model listed under its own name.` : ''}
            </figcaption>
          </figure>
        </section>
      </div>
    </div>
  )
}
