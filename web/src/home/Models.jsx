/**
 * §2 MODELS: the line through the board's model pages.
 *
 *   newest listings + pairs to compare   the team's T01 §2 (`hv2-cat`)
 *   benchmarks, switchable               each leaderboard's figure as it prints it
 *   the tools desk                        T01 §3 (`hv2-panel`): two tools that answer here
 *   four panels                           evidence feed, model updates, essays on models, assistants
 *
 * THE BENCHMARK BARS draw the figure each leaderboard printed (`display`) at
 * its own scale out of 100 (`percent`), highest first, with the leaderboard,
 * its link and the date the board read it. The order is the printed figure's,
 * not a score of the board's (CLAUDE.md, the Benchmarks exception, item 4).
 */
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPagePath } from '../catalog/format'
import { comparePath } from '../compare/path'
import { popularPairs } from '../compare/facts'
import { MODEL_KICKERS, UPDATE_GROUPS, newest, useNear, useRead } from './data'
import { SecHead, shortDay, since } from './marks'
import { HeadlineList, headlines } from './Today'
import { KP_SITE } from './kitepulse'

const n = (v) => Number(v).toLocaleString('en-GB')
const usd = (v) => (v >= 100 ? `$${n(Math.round(v))}` : v >= 1 ? `$${v.toFixed(2)}` : v > 0 ? `$${v.toFixed(v < 0.01 ? 4 : 3)}` : '$0')

/* ----------------------------------------------------------- newest + pairs */

function Catalogue({ near }) {
  const r = useRead('catalog', near)
  const models = r.data?.models
  const byId = useMemo(() => new Map((models || []).map((m) => [m.id, m])), [models])
  const pairs = useMemo(() => (models ? popularPairs(models).slice(0, 4) : []), [models])
  const fresh = useMemo(() => (models || [])
    .filter((m) => m.in_registry && m.listed_at)
    .sort((a, b) => b.listed_at.localeCompare(a.listed_at) || a.name.localeCompare(b.name))
    .slice(0, 7), [models])
  const top = Math.max(1, ...pairs.flatMap((p) => p.ids.map((id) => byId.get(id)?.voices || 0)))

  if (r.error) return <p className="mb-quiet">The catalogue could not be read: {r.error}</p>
  if (!models) return <div className="mb-skel" style={{ height: 360 }} />
  return (
    <div className="hv2-cat">
      <div className="tpl-cmpd">
        <div className="tpl-cmpd__prov">
          <p className="tpl-cmpd__k"><b>{n(models.length)}</b> models listed · the newest</p>
          <ul className="tpl-cmpd__idx mb-fresh">
            {fresh.map((m) => (
              <li key={m.id}>
                <Link to={modelPagePath(m.id)}>{m.name}</Link>
                <small>{m.provider} · listed {shortDay(m.listed_at)} · {m.voices ? `${n(m.voices)} reporting` : 'no reports yet'}</small>
              </li>
            ))}
          </ul>
          <p className="tpl-cmpd__note">
            <Link className="mib-link mib-link--mono" to="/ai-models/latest"><span className="mib-link__text">Latest releases</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
            {' · '}
            <Link className="mib-link mib-link--mono" to="/ai-models"><span className="mib-link__text">Every model</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
          </p>
        </div>
        <div className="tpl-cmpd__pairs">
          <p className="tpl-figlabel"><b>List 1</b> Pairs to compare, each picked by the rule on its stamp</p>
          <ol className="tpl-vs__list">
            {pairs.map((p) => {
              const [a, b] = p.ids.map((id) => byId.get(id) || {})
              return (
                <li className="tpl-vs" key={p.ids.join('|')}>
                  <p className="tpl-vs__rule">
                    <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat" title={p.note}>
                      <span className="mib-stamp__glyph" aria-hidden="true">§</span>{p.kind}
                    </span>
                  </p>
                  <Link className="tpl-vs__a" to={comparePath(p.ids)}>
                    <span className="tpl-vs__m">
                      <span className="tpl-vs__dot" style={{ '--_c': 'var(--compare-a)' }} aria-hidden="true" />
                      {p.names[0]}<small>{a.provider} · {n(a.voices || 0)} reporting</small>
                    </span>
                    <span className="tpl-vs__x" aria-hidden="true">vs</span>
                    <span className="mib-sr-only">versus</span>
                    <span className="tpl-vs__m">
                      <span className="tpl-vs__dot" style={{ '--_c': 'var(--compare-b)' }} aria-hidden="true" />
                      {p.names[1]}<small>{b.provider} · {n(b.voices || 0)} reporting</small>
                    </span>
                  </Link>
                  <span className="hv2-tug" aria-hidden="true"
                        style={{ '--_a': ((a.voices || 0) / top) * 200, '--_b': ((b.voices || 0) / top) * 200 }}>
                    <i className="hv2-tug__a" /><i className="hv2-tug__b" />
                  </span>
                </li>
              )
            })}
          </ol>
          <p className="tpl-cmpd__all">
            <Link className="mib-link" to="/compare"><span className="mib-link__text">Compare any two models</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
          </p>
        </div>
      </div>
      <p className="tpl-caption mb-cap">
        Each bar under a pair is the number of engineers reporting on that model, counted by person, drawn against
        the most-reported model in this list.
      </p>
    </div>
  )
}

/* ---------------------------------------------------------------- benchmarks */

// The leaderboards offered first, when the board holds them; any other axis is on /ai-benchmarks.
const AXES = [
  'swe_bench_verified_score', 'terminal_bench_4_score', 'livecodebench_score', 'gpqa_diamond_score',
  'arc_agi_2_score', 'hle_score', 'mmmu_pro_score', 'vibe_code_score',
]
const BARS = 8

function Benchmarks({ near }) {
  const r = useRead('axes', near)
  const axes = useMemo(() => {
    const all = r.data?.axes || []
    return AXES.map((k) => all.find((a) => a.key === k)).filter((a) => a?.values?.length)
  }, [r.data])
  const [key, setKey] = useState(null)
  const axis = axes.find((a) => a.key === key) || axes[0]

  if (r.error) return <p className="mb-quiet">The benchmarks could not be read: {r.error}</p>
  if (!r.data) return <div className="mb-skel" style={{ height: 380 }} />
  if (!axis) return <p className="mb-quiet">No leaderboard figure is held for these benchmarks yet.</p>

  const vals = axis.values.filter((v) => Number.isFinite(v.percent))
    .sort((a, b) => b.percent - a.percent || (Number(a.board_rank) || 1e9) - (Number(b.board_rank) || 1e9))
  const rows = vals.slice(0, BARS)
  const sources = [...new Map(rows.map((v) => [v.source_label, v])).values()]
  const read = rows.map((v) => v.collected_at).filter(Boolean).sort().pop()
  return (
    <figure className="tpl-fig mb-bench">
      <div className="mib-chip-group mb-bench__axes" role="group" aria-label="Benchmark">
        {axes.map((a) => (
          <button key={a.key} type="button" className="mib-chip mib-chip--sm" aria-pressed={a.key === axis.key}
                  onClick={() => setKey(a.key)}>
            {a.label}
          </button>
        ))}
      </div>
      <p className="tpl-figlabel"><b>Fig. 1</b> {axis.label}: the {rows.length} highest of {n(vals.length)} listed models with a figure</p>
      <ol className="mb-bars" key={axis.key}>
        {rows.map((v, i) => (
          <li key={v.id} style={{ '--_w': `${Math.max(0, Math.min(100, v.percent))}%`, '--_i': i }}>
            <Link className="mb-bars__name" to={modelPagePath(v.id)}>{v.label}</Link>
            <span className="mb-bars__track" aria-hidden="true"><i /></span>
            <b className="mb-bars__v">{v.display}</b>
            {v.board_rank && <small className="mb-bars__rank">#{v.board_rank} of {n(v.board_out_of)} on its leaderboard</small>}
          </li>
        ))}
      </ol>
      <figcaption className="tpl-caption">
        As {sources.map((s, i) => (
          <span key={s.source_label}>{i > 0 && (i === sources.length - 1 ? ' and ' : ', ')}
            <a href={s.url} target="_blank" rel="noopener noreferrer">{s.source_label}</a></span>
        ))} {sources.length > 1 ? 'print' : 'prints'} it, out of 100, {axis.better === 'higher' ? 'higher is better' : 'lower is better'}.
        {read && <> Read by the board {shortDay(read)}.</>} A leaderboard measures its own tasks, not your work.{' '}
        <Link to="/ai-benchmarks">Every benchmark</Link>
      </figcaption>
    </figure>
  )
}

/* ---------------------------------------------------------------- tools desk */

const FEATURES = [
  ['tools', 'Calls tools'], ['structured_output', 'Structured output'], ['reasoning', 'Reasoning'], ['vision_input', 'Reads images'],
]

function CostTool({ models }) {
  const priced = useMemo(() => models
    .filter((m) => m.price_state === 'priced' && Number.isFinite(m.price_in) && Number.isFinite(m.price_out) && (m.types || []).includes('text'))
    .sort((a, b) => (b.voices || 0) - (a.voices || 0) || a.name.localeCompare(b.name))
    .slice(0, 24), [models])
  const [id, setId] = useState(null)
  const [inTok, setIn] = useState(2000)
  const [outTok, setOut] = useState(500)
  const [calls, setCalls] = useState(1000)
  const m = priced.find((x) => x.id === id) || priced[0]
  if (!m) return <p className="tpl-tool__note">No model has a listed price to work from.</p>
  const call = (inTok * m.price_in + outTok * m.price_out) / 1e6
  const num = (set) => (e) => set(Math.max(0, Number(e.target.value) || 0))
  return (
    <form className="tpl-tool" aria-labelledby="tc-home" onSubmit={(e) => e.preventDefault()}>
      <h3 className="tpl-tool__title" id="tc-home">What would it cost?</h3>
      <div className="mib-field">
        <label className="mib-field__label" htmlFor="tcm-home">Model</label>
        <div className="mib-select">
          <select id="tcm-home" value={m.id} onChange={(e) => setId(e.target.value)}>
            {priced.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </div>
      </div>
      <div className="tpl-tool__nums">
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="tci-home">Input / call</label>
          <input className="mib-num" id="tci-home" type="number" min="0" step="100" value={inTok} onChange={num(setIn)} />
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="tco-home">Output / call</label>
          <input className="mib-num" id="tco-home" type="number" min="0" step="50" value={outTok} onChange={num(setOut)} />
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="tcn-home">Calls / day</label>
          <input className="mib-num" id="tcn-home" type="number" min="0" step="100" value={calls} onChange={num(setCalls)} />
        </div>
      </div>
      <p className="tpl-tool__out" aria-live="polite">
        <b key={`${m.id}${inTok}${outTok}${calls}`} className="hv2-bump">{usd(call * calls * 30)}</b> a month (30 days) · {usd(call)} a call
      </p>
      <p className="tpl-tool__note">
        At ${m.price_in} in and ${m.price_out} out per 1M tokens, the listed price; no caching assumed. Check the price with the provider.{' '}
        <Link className="mib-link mib-link--quiet" to="/token-counter"><span className="mib-link__text">Count your own text</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </form>
  )
}

function NeedTool({ models }) {
  const [need, setNeed] = useState(() => new Set(['tools']))
  const [long, setLong] = useState(false)
  const flip = (k) => setNeed((s) => { const t = new Set(s); if (t.has(k)) t.delete(k); else t.add(k); return t })
  const text = models.filter((m) => (m.types || []).includes('text'))
  // A feature the listing does not state is not "no" (rule 6): such a model is counted apart.
  const unknown = text.filter((m) => [...need].some((k) => m.features?.[k] == null)).length
  const hits = text.filter((m) => [...need].every((k) => m.features?.[k] === true) && (!long || (m.context || 0) >= 200000))
  const named = [...hits].sort((a, b) => (b.voices || 0) - (a.voices || 0)).slice(0, 4)
  return (
    <form className="tpl-tool" aria-labelledby="tn-home" onSubmit={(e) => e.preventDefault()}>
      <h3 className="tpl-tool__title" id="tn-home">Which models can do it?</h3>
      <div className="mib-chip-group" role="group" aria-label="Needs">
        {FEATURES.map(([k, label]) => (
          <button key={k} type="button" className="mib-chip" aria-pressed={need.has(k)} onClick={() => flip(k)}>{label}</button>
        ))}
        <button type="button" className="mib-chip" aria-pressed={long} onClick={() => setLong((v) => !v)}>200K+ context</button>
      </div>
      <p className="tpl-tool__out" aria-live="polite">
        <b key={`${[...need].join()}${long}`} className="hv2-bump">{n(hits.length)}</b> of {n(text.length)} listed text models
      </p>
      <p className="tpl-tool__note">
        {named.length > 0 && <>Most reported among them: {named.map((m) => m.name).join(', ')}. </>}
        {unknown > 0 && <>{n(unknown)} more do not say whether they can, and are not counted. </>}
        <Link className="mib-link mib-link--quiet" to="/ai-model-pricing"><span className="mib-link__text">Filter the full table</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </form>
  )
}

const MORE_TOOLS = [
  ['/best-ai-model', 'The model picker', 'by job, capability or budget'],
  ['/ai-model-pricing', 'Pricing & specs', 'every model in one table'],
  ['/token-counter', 'Cost calculator', 'price a prompt on each model'],
  ['/local-llm-vram-calculator', 'VRAM calculator', 'run a model on your own GPU'],
  ['/ai-benchmarks', 'Benchmarks', 'leaderboards, as printed'],
]

function Tools({ near }) {
  const r = useRead('catalog', near)
  const [tab, setTab] = useState('cost')
  const models = r.data?.models
  const TABS = [['cost', 'Price a workload'], ['need', 'Filter by need']]
  return (
    <section className="tpl-sec hv2-panel mib-tearband mib-tearband--both" aria-labelledby="h-home-tools">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <p className="mib-eyebrow mib-eyebrow--section"><span className="mib-eyebrow__num">§3</span>Tools</p>
          <h2 className="tpl-h2" id="h-home-tools" data-hv2-rise="">Pick, price and filter</h2>
          <p className="tpl-dek">Two quick answers here. Each opens into its full tool.</p>
        </header>
      </div>
      <div className="tpl-tooldesk">
        <div className="mib-tabs tpl-tooldesk__tabs">
          <div className="mib-tabs__list" role="tablist" aria-label="Tools">
            {TABS.map(([k, label], i) => (
              <button key={k} type="button" role="tab" className="mib-tab" id={`tt-${k}`} aria-controls={`tp-${k}`}
                      aria-selected={tab === k} tabIndex={tab === k ? 0 : -1} onClick={() => setTab(k)}>
                <span className="mib-tab__num">0{i + 1}</span><span className="mib-tab__label">{label}</span>
              </button>
            ))}
          </div>
          {TABS.map(([k]) => (
            <div key={k} className="mib-tabs__panel tpl-hometool" role="tabpanel" id={`tp-${k}`} aria-labelledby={`tt-${k}`}
                 tabIndex={0} hidden={tab !== k}>
              {r.error && <p className="tpl-tool__note">The prices could not be read: {r.error}</p>}
              {!r.error && !models && <div className="mb-skel" style={{ height: 220 }} />}
              {models && tab === k && (k === 'cost' ? <CostTool models={models} /> : <NeedTool models={models} />)}
            </div>
          ))}
        </div>
        <aside className="tpl-tooldesk__more" aria-label="More tools">
          <p className="tpl-tooldesk__k">The full tools</p>
          <ul className="tpl-tooldesk__list">
            {MORE_TOOLS.map(([to, t, s]) => <li key={to}><Link to={to}>{t}</Link><small>{s}</small></li>)}
          </ul>
        </aside>
      </div>
    </section>
  )
}

/* ------------------------------------------------------------- four panels */

const POLARITY = {
  positive: ['working', 'Working'], negative: ['problems', 'Problem'], neutral: ['neutral', 'Neutral'], both: ['mixed', 'Mixed'],
}

function Feed({ near }) {
  const r = useRead('feed', near)
  const [now] = useState(() => Date.now())
  const items = r.data?.items?.filter((x) => x.paraphrase).slice(0, 3)
  return (
    <div className="mb-panel mb-panel--feed">
      <h3 className="mb-colhead">Evidence feed <small>engineer reports, newest first</small></h3>
      {r.error && <p className="mb-quiet">The feed could not be read: {r.error}</p>}
      {!r.error && !items && <div className="mb-skel" style={{ height: 220 }} />}
      {items?.length === 0 && <p className="mb-quiet">No recent report has a summary yet.</p>}
      {items?.length > 0 && (
        <ol className="mb-feed">
          {items.map((x) => {
            const [cls, label] = POLARITY[x.polarity] || ['neutral', x.polarity]
            return (
              <li key={x.id}>
                <p className="mb-feed__k">
                  <span className={`mib-stamp mib-stamp--${cls} mib-stamp--sm`}>{label}</span>
                  <span>{(x.model?.label || '').replace(/^[^:]+:\s*/, '')}</span>
                  <time dateTime={x.posted_at}>{since(x.posted_at, now)}</time>
                </p>
                <p className="mb-feed__t">{x.paraphrase}</p>
                {x.tags?.length > 0 && <p className="mb-feed__tags">{x.tags.slice(0, 3).map((t) => t.name).join(' · ')}</p>}
              </li>
            )
          })}
        </ol>
      )}
      <p className="mb-more">
        <Link className="mib-link mib-link--mono" to="/evidence"><span className="mib-link__text">
          {r.data ? `All ${n(r.data.dated)} reports` : 'The evidence feed'}</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </div>
  )
}

function Updates({ near }) {
  const r = useRead('news', near)
  const [now] = useState(() => Date.now())
  const src = Object.fromEntries((r.data?.sources || []).map((s) => [s.key, s]))
  const all = headlines(r.data)?.filter((h) => UPDATE_GROUPS.has(src[h.source_key]?.group))
  return (
    <div className="mb-panel">
      <h3 className="mb-colhead">From the labs <small>releases and announcements, last 7 days</small></h3>
      {r.error && <p className="mb-quiet">The headlines could not be read: {r.error}</p>}
      {!r.error && !all && <div className="mb-skel" style={{ height: 220 }} />}
      {all?.length === 0 && <p className="mb-quiet">No lab or release post in the last 7 days.</p>}
      {all?.length > 0 && <HeadlineList items={all.slice(0, 5)} now={now} />}
      <p className="mb-more">
        <Link className="mib-link mib-link--mono" to="/ai-news-headlines"><span className="mib-link__text">Model updates</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </div>
  )
}

function ModelEssays({ near }) {
  const r = useRead('blogs', near)
  const posts = r.data?.posts?.filter((p) => MODEL_KICKERS.has(p.kicker)).sort(newest).slice(0, 4)
  return (
    <div className="mb-panel">
      <h3 className="mb-colhead">Essays on models <small>launches, head-to-heads, field reports</small></h3>
      {r.error && <p className="mb-quiet">The essays could not be read: {r.error}</p>}
      {!r.error && !posts && <div className="mb-skel" style={{ height: 220 }} />}
      {posts?.length === 0 && <p className="mb-quiet">No essay on a model is published yet.</p>}
      {posts?.length > 0 && (
        <ol className="tpl-nlist mb-elist">
          {posts.map((p) => (
            <li key={p.slug}>
              <span className="tpl-nlatest__k">{p.kicker}</span>
              <Link to={`/blogs/${encodeURIComponent(p.slug)}`}>{p.title}</Link>
              <time dateTime={p.published_at}>{shortDay(p.published_at)}</time>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

function Assistants() {
  return (
    <div className="mb-panel mb-panel--agents">
      <h3 className="mb-colhead">AI agents and assistants</h3>
      <p className="mb-agents__lead">Personal assistants, workspaces and coding builders, grouped, with how many people reported on each one.</p>
      <ul className="mb-agents">
        <li><Link to="/ai-assistants">AI assistants</Link><small>assistants, workspaces and coding builders</small></li>
        <li><Link to="/best-ai-model/coding-agent">Models for coding agents</Link><small>what engineers reported working</small></li>
        <li><a href={KP_SITE} target="_blank" rel="noopener">Kite Pulse ↗</a><small>our product: see how your team uses its AI coding tools</small></li>
      </ul>
    </div>
  )
}

export default function Models() {
  const [ref, near] = useNear()
  return (
    <>
      <section className="tpl-sec mb-models" aria-labelledby="h-home-2" id="models" ref={ref}>
        <SecHead num={3} label="Models" id="h-home-2" title="Every AI model, compared on the evidence"
                 dek="The newest listings, pairs worth comparing, and how each model does on the public leaderboards."
                 note={{ label: 'Rules, not taste', text: 'Each pair is chosen by the rule on its stamp, and each bar is a figure a leaderboard printed. The board does not pick a winner.' }} />
        <Catalogue near={near} />
        <h3 className="mb-subhead" id="leaderboards">Leaderboards, side by side</h3>
        <Benchmarks near={near} />
      </section>
      <Tools near={near} />
      <section className="tpl-sec mb-models-more" aria-label="Reports, updates and essays on models">
        <div className="mb-panels">
          <Feed near={near} />
          <Updates near={near} />
          <ModelEssays near={near} />
          <Assistants />
        </div>
      </section>
    </>
  )
}
