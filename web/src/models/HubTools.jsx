import { useEffect, useId, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import SplitBar from '../components/SplitBar'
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
 * Since 2026-12-14 the markup is the team's T03 `tpl-tool` form (anooj: the
 * whole platform on the design library).
 */

const nameOf = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

function More({ to, children }) {
  return (
    <Link className="mib-link mib-link--quiet" to={to}>
      <span className="mib-link__text">{children}</span><span className="mib-link__arrow" aria-hidden="true">→</span>
    </Link>
  )
}

/** One labelled select, in the library's field. */
function Pick({ id, label, value, onChange, children }) {
  return (
    <div className="mib-field">
      <label className="mib-field__label" htmlFor={id}>{label}</label>
      <div className="mib-select">
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>{children}</select>
      </div>
    </div>
  )
}

function CostPanel({ models }) {
  const uid = useId()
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
  const field = (k, label) => (
    <div className="mib-field">
      <label className="mib-field__label" htmlFor={`${uid}-${k}`}>{label}</label>
      <input className="mib-num" id={`${uid}-${k}`} type="number" min="0" step="50" value={w[k]} onChange={num(k)} />
    </div>
  )
  return (
    <form className="tpl-tool" aria-labelledby={`${uid}-h`} onSubmit={(e) => e.preventDefault()}>
      <h3 className="tpl-tool__title" id={`${uid}-h`}>What would it cost?</h3>
      <Pick id={`${uid}-m`} label="Model" value={m.id} onChange={setId}>
        {priced.map((x) => <option key={x.id} value={x.id}>{nameOf(x)}</option>)}
      </Pick>
      <div className="tpl-tool__nums">
        {field('inTok', 'Input / call')}
        {field('outTok', 'Output / call')}
        {field('perDay', 'Calls / day')}
      </div>
      <p className="tpl-tool__out" aria-live="polite">
        <b>{fmtUsd(cost.perMonth)}</b> a month ({DAYS_PER_MONTH} days) · {fmtUsd(cost.perCall)} a call
      </p>
      <p className="tpl-tool__note">
        At {fmtPrice(m.price_in)} in and {fmtPrice(m.price_out)} out per 1M tokens, OpenRouter&apos;s list price; no caching
        assumed. <More to={modelPagePath(m.id)}>With caching, on its page</More> · <More to="/token-counter">Count your own text</More>
      </p>
    </form>
  )
}

/** The fit group's colour: the library has a yes and a no; tight and
 *  can't-tell keep the plain ink, because they are neither. */
const VERDICT = { fits: ' is-yes', wont: ' is-no' }

function LocalPanel() {
  const uid = useId()
  const [data, setData] = useState(null)
  const [hw, setHw] = useState(null)
  const [mid, setMid] = useState(null)
  const [quant, setQuant] = useState(null)
  useEffect(() => {
    let live = true
    localModels().then((d) => { if (live) setData(d) }).catch(() => { if (live) setData({ models: [], hardware: [] }) })
    return () => { live = false }
  }, [])
  const title = <h3 className="tpl-tool__title" id={`${uid}-h`}>Can I run it locally?</h3>
  if (!data) {
    return <div className="tpl-tool" aria-labelledby={`${uid}-h`}>{title}<p className="tpl-tool__note" role="status">Loading measured sizes…</p></div>
  }
  const c = data.constants
  const devices = data.hardware || []
  const models = (data.models || []).filter((m) => Object.values(m.quants || {}).some((q) => q.bytes != null))
  if (!c || !devices.length || !models.length) {
    return <div className="tpl-tool" aria-labelledby={`${uid}-h`}>{title}<p className="tpl-tool__note">The measured sizes could not be read, so there is nothing to check against.</p></div>
  }
  const device = devices.find((d) => d.id === hw) || devices[0]
  const model = models.find((m) => m.id === mid) || models[0]
  const q = c.quants.includes(quant) ? quant : c.quants[0]
  const tokens = c.contexts[1] ?? c.contexts[0]
  const got = estimate(model, { quant: q, tokens, cacheType: 'f16', device, cards: 1 }, c)
  const group = got && GROUPS.find(([k]) => k === got.group)
  return (
    <form className="tpl-tool" aria-labelledby={`${uid}-h`} onSubmit={(e) => e.preventDefault()}>
      {title}
      <Pick id={`${uid}-hw`} label="Hardware" value={device.id} onChange={setHw}>
        {devices.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.memory_gib} GiB</option>)}
      </Pick>
      <div className="tpl-tool__nums tpl-tool__nums--2">
        <Pick id={`${uid}-m`} label="Open-weights model" value={model.id} onChange={setMid}>
          {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Pick>
        <Pick id={`${uid}-q`} label="Precision" value={q} onChange={setQuant}>
          {c.quants.map((k) => <option key={k} value={k}>{QUANT_WORDS[k] || k}</option>)}
        </Pick>
      </div>
      <p className="tpl-tool__out" aria-live="polite">
        {got
          ? <><span className={`tpl-verdict${VERDICT[got.group] || ''}`}>{group ? group[1] : got.group}</span> <span>· the {QUANT_WORDS[q] || q} file is {fmtGiB(got.fileBytes)}, for a context of {tokens.toLocaleString('en-GB')} tokens</span></>
          : <>No measured {QUANT_WORDS[q] || q} file for {model.name}: we don&apos;t guess one.</>}
      </p>
      <p className="tpl-tool__note">
        {group ? `${group[2]} ` : ''}
        <More to={`/local-llm-vram-calculator?hw=${encodeURIComponent(device.id)}&find=${encodeURIComponent(model.name)}`}>More contexts and cards</More>
      </p>
    </form>
  )
}

function JobPanel({ jobs }) {
  const uid = useId()
  const list = jobs?.jobs || []
  const [slug, setSlug] = useState(null)
  const job = list.find((j) => j.slug === slug) || list[0]
  if (!job) return null
  return (
    <form className="tpl-tool" aria-labelledby={`${uid}-h`} onSubmit={(e) => e.preventDefault()}>
      <h3 className="tpl-tool__title" id={`${uid}-h`}>Which model for my task?</h3>
      <Pick id={`${uid}-j`} label="Job" value={job.slug} onChange={setSlug}>
        {list.map((j) => <option key={j.slug} value={j.slug}>{j.name} ({j.voices} people)</option>)}
      </Pick>
      <ol className="tpl-tool__list" aria-live="polite">
        {job.models.slice(0, 3).map((m) => (
          <li key={m.id}>
            <div style={{ display: 'grid', gap: 4 }}>
              <span>
                <Link to={modelPagePath(m.id)}><b>{nameOf(m)}</b></Link>{' '}
                {m.split.positive} working · {m.split.negative} {m.split.negative === 1 ? 'problem' : 'problems'}
              </span>
              {/* No legend: its items would take this list's numbering, and the counts are above. */}
              <SplitBar split={m.split} legend={false} />
            </div>
          </li>
        ))}
      </ol>
      <p className="tpl-tool__note">
        In the board&apos;s order for this job.{' '}
        <More to={`/best-ai-model/${encodeURIComponent(job.slug)}`}>Narrow it by budget and needs</More>
      </p>
    </form>
  )
}

export default function HubTools({ catalog, jobs }) {
  return (
    <div className="tpl-tools">
      <CostPanel models={catalog?.models || []} />
      <LocalPanel />
      <JobPanel jobs={jobs} />
    </div>
  )
}
