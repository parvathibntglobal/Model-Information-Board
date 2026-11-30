import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { fmtPrice, localModels } from '../api'
import { modelPagePath } from '../catalog/format'
import { DAYS_PER_MONTH, fmtUsd, workloadCost } from '../tokens/cost'
import { PERSONAS } from '../tokens/personas'
import { estimate, fmtGiB } from '../vram/estimate'
import { GROUPS, QUANT_WORDS } from '../vram/words'

/**
 * THE TOOLS, IN PLACE (2026-11-30, anooj: Tools folded into Models). Three
 * working panels on the Models hub, each the full tool's own arithmetic on a
 * smaller form, and each a link on to the full tool:
 *
 *   cost     tokens/cost.js workloadCost on a model's listed prices
 *   local    vram/estimate.js on /local-models' measured sizes - a group in
 *            words and the measured file size, never a computed figure (rule 3)
 *   job      each job's leading models, as the hub's jobs list has them
 *
 * Nothing here is new arithmetic: what the full tools compute, the same way.
 */

const nameOf = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

function CostPanel({ models }) {
  const priced = useMemo(() => models.filter((m) => m.price_state === 'priced' && m.price_in != null && m.price_out > 0)
    .sort((a, b) => b.voices - a.voices || nameOf(a).localeCompare(nameOf(b))), [models])
  const first = PERSONAS[0]
  const [id, setId] = useState(null)
  const [w, setW] = useState({ inTok: first.inTok, outTok: first.outTok, perDay: first.perDay })
  const m = priced.find((x) => x.id === id) || priced[0]
  if (!m) return null
  const cost = workloadCost({ price_in: m.price_in, price_out: m.price_out, price_cached_read: m.price_cached_read },
    { inTok: w.inTok, outTok: w.outTok, callsPerDay: w.perDay, cachedShare: 0 })
  const num = (k) => (e) => setW({ ...w, [k]: Math.max(0, Math.floor(Number(e.target.value) || 0)) })
  return (
    <section className="mh-tool">
      <h3 className="mh-tool-h">What would it cost?</h3>
      <label className="mh-field"><span>Model</span>
        <select value={m.id} onChange={(e) => setId(e.target.value)}>
          {priced.map((x) => <option key={x.id} value={x.id}>{nameOf(x)}</option>)}
        </select>
      </label>
      <div className="mh-fields3">
        <label className="mh-field"><span>Input / call</span><input type="number" min="0" value={w.inTok} onChange={num('inTok')} /></label>
        <label className="mh-field"><span>Output / call</span><input type="number" min="0" value={w.outTok} onChange={num('outTok')} /></label>
        <label className="mh-field"><span>Calls / day</span><input type="number" min="0" value={w.perDay} onChange={num('perDay')} /></label>
      </div>
      <p className="mh-tool-out"><b>{fmtUsd(cost.perMonth)}</b> a month ({DAYS_PER_MONTH} days) · {fmtUsd(cost.perCall)} a call</p>
      <p className="mh-tool-note">At {fmtPrice(m.price_in)} in and {fmtPrice(m.price_out)} out per 1M tokens, OpenRouter&apos;s list price; no caching assumed.{' '}
        <Link to={modelPagePath(m.id)}>With caching, on its page →</Link> · <Link to="/token-counter">count your own text →</Link></p>
    </section>
  )
}

function LocalPanel() {
  const [data, setData] = useState(null)
  const [hw, setHw] = useState(null)
  const [mid, setMid] = useState(null)
  const [quant, setQuant] = useState(null)
  useEffect(() => {
    let live = true
    localModels().then((d) => { if (live) setData(d) }).catch(() => { if (live) setData({ models: [], hardware: [] }) })
    return () => { live = false }
  }, [])
  if (!data) return <section className="mh-tool"><h3 className="mh-tool-h">Can I run it locally?</h3><div className="nx-loading">Loading measured sizes…</div></section>
  const c = data.constants
  const devices = data.hardware || []
  const models = (data.models || []).filter((m) => Object.values(m.quants || {}).some((q) => q.bytes != null))
  if (!c || !devices.length || !models.length) return null
  const device = devices.find((d) => d.id === hw) || devices[0]
  const model = models.find((m) => m.id === mid) || models[0]
  const q = c.quants.includes(quant) ? quant : c.quants[0]
  const tokens = c.contexts[1] ?? c.contexts[0]
  const got = estimate(model, { quant: q, tokens, cacheType: 'f16', device, cards: 1 }, c)
  const group = got && GROUPS.find(([k]) => k === got.group)
  return (
    <section className="mh-tool">
      <h3 className="mh-tool-h">Can I run it locally?</h3>
      <label className="mh-field"><span>Hardware</span>
        <select value={device.id} onChange={(e) => setHw(e.target.value)}>
          {devices.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.memory_gib} GiB</option>)}
        </select>
      </label>
      <div className="mh-fields2">
        <label className="mh-field"><span>Open-weights model</span>
          <select value={model.id} onChange={(e) => setMid(e.target.value)}>
            {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
        <label className="mh-field"><span>Precision</span>
          <select value={q} onChange={(e) => setQuant(e.target.value)}>
            {c.quants.map((k) => <option key={k} value={k}>{QUANT_WORDS[k] || k}</option>)}
          </select>
        </label>
      </div>
      {got ? (
        <p className={`mh-tool-out is-${got.group}`}><b>{group ? group[1] : got.group}</b> · the {q} file is {fmtGiB(got.fileBytes)}, at a {tokens.toLocaleString()}-token context</p>
      ) : <p className="mh-tool-out">No measured {q} file for {model.name}: we don&apos;t guess one.</p>}
      <p className="mh-tool-note">{group ? group[2] : ''}{' '}
        <Link to={`/local-llm-vram-calculator?hw=${encodeURIComponent(device.id)}&find=${encodeURIComponent(model.name)}`}>More contexts and cards →</Link></p>
    </section>
  )
}

function JobPanel({ jobs }) {
  const list = jobs?.jobs || []
  const [slug, setSlug] = useState(null)
  const job = list.find((j) => j.slug === slug) || list[0]
  if (!job) return null
  return (
    <section className="mh-tool">
      <h3 className="mh-tool-h">Which model for my task?</h3>
      <label className="mh-field"><span>Job</span>
        <select value={job.slug} onChange={(e) => setSlug(e.target.value)}>
          {list.map((j) => <option key={j.slug} value={j.slug}>{j.name} ({j.voices} people)</option>)}
        </select>
      </label>
      <ol className="mh-tool-list">
        {job.models.slice(0, 3).map((m) => (
          <li key={m.id}><Link to={modelPagePath(m.id)}>{nameOf(m)}</Link> <span className="nx-dim">{m.split.positive} working · {m.split.negative} problems</span></li>
        ))}
      </ol>
      <p className="mh-tool-note">In the board&apos;s order for this job.{' '}
        <Link to={`/best-ai-model/${encodeURIComponent(job.slug)}`}>Narrow it by budget and needs →</Link></p>
    </section>
  )
}

export default function HubTools({ catalog, jobs }) {
  return (
    <div className="mh-toolgrid">
      <CostPanel models={catalog?.models || []} />
      <LocalPanel />
      <JobPanel jobs={jobs} />
    </div>
  )
}
