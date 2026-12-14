import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { fmtPrice, localModels } from '../api'
import { modelPagePath } from '../catalog/format'
import { Notice } from '../components/ui'
import { IconAlert } from '../components/Icons'
import { useHead } from '../seo/head'
import { localVram } from '../seo/pages'
import { estimate, fmtGiB } from '../vram/estimate'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import workshopArt from '../design/art/tools-workshop.svg.html?raw'
import '../design/tools.css'

/**
 * "CAN I RUN IT?" (2026-10-23, docs/proposals/can-i-run-it.md): which open
 * models fit the reader's hardware, at 4-bit or 8-bit. On the team's library
 * since 2026-12-14 (T02, handover batch 05 `tools/memory-calculator.html`).
 *
 * ONE FIGURE PER ROW, AND IT IS MEASURED (rule 3): the size of the exact GGUF
 * file, read from Hugging Face. Whether it fits is a GROUP - a word - worked out
 * from that size plus the memory the chosen context needs and an allowance for
 * the runtime. Neither of those is shown as a number; the page says in words
 * what the group adds. Revised after review on #559, which found the first
 * draft's "≈ 6.58 GiB estimate" was a computed figure rule 3 does not allow.
 * (T02 prints a "needs N GiB" figure per row; this page prints the file's
 * measured size there instead, for that reason.)
 *
 * THE CHOICES LIVE IN THE ADDRESS (?hw=&n=&q=&ctx=&kv=), so a reader can
 * bookmark their own machine and a shared link opens on the same answer.
 */

// The words, shared with the Models hub's panel (2026-11-30): vram/words.js.
import { CACHE_WORDS, GROUPS, QUANT_WORDS } from '../vram/words'

const DEFAULT_HW = 'rtx-4060'
const fmtTokens = (n) => (n >= 1024 ? `${Math.round(n / 1024)}K` : String(n))
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
const NEW_TAB = <span className="mib-sr-only"> (opens in a new tab)</span>

// Each group's stamp in T02's words for it: ▲ fits, ◆ tight, ▼ won't. "Can't
// tell" has no T02 stamp; it takes the neutral one with a "?", so it can never
// be read as either answer (rule 4).
const STAMP = {
  fits: ['mib-stamp--working', '▲'],
  tight: ['mib-stamp--mixed', '◆'],
  unknown: ['mib-stamp--neutral', '?'],
  wont: ['mib-stamp--problems', '▼'],
}

/** A row of choices: the library's segmented control over radio inputs, so
 *  the arrow keys move the choice as a radio group's should (#559 review). */
function Seg({ id, label, options, value, onChange }) {
  return (
    <fieldset className="tpl-memf">
      <legend className="mib-field__label">{label}</legend>
      <div className="mib-segmented mib-segmented--sm">
        {options.map((o) => (
          <label key={String(o.value)} className="mib-segmented__opt">
            <input type="radio" name={id} value={String(o.value)} checked={value === o.value} onChange={() => onChange(o.value)} />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export default function VramCalculator() {
  useHead(localVram())
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [sp, setSp] = useSearchParams()
  // `?find=` starts the search filled in (2026-11-30): a model page links here
  // with its own name, so the reader lands on that model's rows.
  const [q, setQ] = useState(() => sp.get('find') || '')

  useEffect(() => {
    let alive = true
    localModels()
      .then((d) => alive && setData(d))
      .catch((e) => alive && setErr(e.message || 'The measured sizes could not be read.'))
    return () => { alive = false }
  }, [])

  const c = data && data.constants
  const devices = (data && data.hardware) || []
  const device = devices.find((d) => d.id === sp.get('hw')) || devices.find((d) => d.id === DEFAULT_HW) || devices[0]
  const cards = device && device.kind === 'discrete' ? Math.min(4, Math.max(1, Number(sp.get('n')) || 1)) : 1
  const quant = c && c.quants.includes(sp.get('q')) ? sp.get('q') : c && c.quants[0]
  const tokens = c && c.contexts.includes(Number(sp.get('ctx'))) ? Number(sp.get('ctx')) : c && c.contexts[1]
  const cacheType = c && sp.get('kv') in (c.kv_cache_bytes || {}) ? sp.get('kv') : 'f16'

  const set = (patch) => {
    const next = new URLSearchParams(sp)
    for (const [k, v] of Object.entries(patch)) next.set(k, String(v))
    setSp(next, { replace: true })
  }

  const rows = useMemo(() => {
    if (!data || !device) return null
    const ql = q.trim().toLowerCase()
    return data.models
      .filter((m) => !ql || `${m.name} ${m.family}`.toLowerCase().includes(ql))
      .map((m) => ({ m, e: estimate(m, { quant, tokens, cacheType, device, cards }, c) }))
  }, [data, device, cards, quant, tokens, cacheType, q, c])

  const grouped = useMemo(() => {
    const out = { fits: [], tight: [], unknown: [], wont: [], unmeasured: [] }
    for (const r of rows || []) (r.e ? out[r.e.group] : out.unmeasured).push(r)
    // Largest file first - the measured figure each row shows, so the order can
    // be checked against it: the biggest model that fits is usually the one wanted.
    for (const k of ['fits', 'tight', 'unknown', 'wont']) out[k].sort((a, b) => b.e.fileBytes - a.e.fileBytes)
    return out
  }, [rows])

  // Not shown, in words: a listed file gone from its repo is not "not measured yet".
  const notShown = data ? [
    ...grouped.unmeasured.map(({ m }) => ((m.quants[quant] && m.quants[quant].missing_files.length)
      ? `${m.name} (its ${quant} file is no longer in its repository)`
      : `${m.name} (not measured yet)`)),
    ...data.not_measured.map((m) => `${m.name} (not measured yet)`),
  ] : []

  const shownGroups = GROUPS.filter(([key]) => key !== 'unknown' || grouped.unknown.length)
  const measuredDay = data?.measured_at ? String(data.measured_at).slice(0, 10) : null

  return (
    <div className="mb-tool mb-vram">
      <ToolMast
        id="h1-v"
        current="/local-llm-vram-calculator"
        title={['Can I run it?', ' Local LLM VRAM calculator']}
        meta={data ? `${plural(data.models.length, 'open model')} with a measured file size · ${plural(devices.length, 'card or Mac', 'cards and Macs')}` : 'Measured model file sizes · the memory your context length needs, counted'}
        lead={(
          <>
            Pick your graphics card or Mac and see which open models fit in its memory at 4-bit or 8-bit.{' '}
            <span className="mib-highlight">Every size shown is the measured size of the actual model file</span>;
            whether it fits also counts the memory your context length needs.
          </>
        )}
        updated={measuredDay ? <>Sizes measured {measuredDay} from each model&apos;s files on Hugging Face; re-measured weekly.</> : null}
        plate={{ svg: workshopArt, caption: 'The workshop. A file weighed against the memory it has to fit in.' }}
        notes={[
          ['Measured, not estimated', 'The one figure on each row is the file’s size. The context and the runtime are counted into the group, never printed as a number.'],
          ['Can’t tell', 'When a model’s context memory is unknown it gets its own group. It is never counted as needing nothing.'],
        ]}
      />

      <div className="tpl-wrap tpl-tools5 tpl-memwrap">
        {err && <Notice icon={<IconAlert />}>The measured sizes could not be read ({err}). Nothing is shown rather than a guess.</Notice>}
        {!data && !err && <p className="mb-tool__wait" role="status">Reading the measured sizes…</p>}

        {data && device && (
          <>
            <section className="tpl-sec v2-panel mib-tearband mib-tearband--both" aria-labelledby="h-v-1">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="Your machine" />
                  <h2 className="tpl-h2 mb-tool__anchor" id="h-v-1">Set the machine and the precision</h2>
                </header>
              </div>
              <form className="tpl-memctl" onSubmit={(e) => e.preventDefault()}>
                <div className="mib-field">
                  <label className="mib-field__label" htmlFor="mh-v">Hardware</label>
                  <div className="mib-select">
                    <select id="mh-v" value={device.id} onChange={(e) => set({ hw: e.target.value, n: 1 })}>
                      {[...new Set(devices.map((d) => d.group))].map((g) => (
                        <optgroup key={g} label={g}>
                          {devices.filter((d) => d.group === g).map((d) => (
                            <option key={d.id} value={d.id}>{d.name} · {d.memory_gib} GiB{d.checked ? '' : ' (not yet checked)'}</option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                  </div>
                </div>
                {device.kind === 'discrete' && (
                  <Seg id="mn-v" label="How many" value={cards} onChange={(n) => set({ n })}
                       options={[1, 2, 3, 4].map((n) => ({ value: n, label: `${n}×` }))} />
                )}
                <Seg id="mp-v" label="Quantization" value={quant} onChange={(k) => set({ q: k })}
                     options={c.quants.map((k) => ({ value: k, label: `${QUANT_WORDS[k] || k} · ${k}` }))} />
                <Seg id="mc-v" label="Context length" value={tokens} onChange={(t) => set({ ctx: t })}
                     options={c.contexts.map((t) => ({ value: t, label: fmtTokens(t) }))} />
                <Seg id="mk-v" label="KV cache" value={cacheType} onChange={(k) => set({ kv: k })}
                     options={Object.keys(c.kv_cache_bytes).map((k) => ({ value: k, label: CACHE_WORDS[k] || k }))} />
                <div className="mib-field tpl-memq">
                  <label className="mib-field__label" htmlFor="mq-v">Find a model</label>
                  <div className="mib-search mib-search--sm" data-filled={q ? '' : undefined}>
                    <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                      <circle cx="7.5" cy="7.5" r="5" /><path d="M11.5 11.5 16 16" />
                    </svg>
                    <input className="mib-search__input" id="mq-v" type="search" value={q} onChange={(e) => setQ(e.target.value)}
                           placeholder="Llama, Qwen, Gemma…" autoComplete="off" spellCheck="false" />
                    {q && <button type="button" className="mib-search__clear" aria-label="Clear search" onClick={() => setQ('')}>×</button>}
                  </div>
                </div>
              <p className="mb-vram__budget">
                {device.kind === 'unified'
                  ? <>macOS lets the GPU use only part of a Mac&apos;s unified memory, and a smaller part on smaller Macs. The groups below count only that part.</>
                  : <>{cards > 1 ? `${cards} × ${device.memory_gib} GiB, split by layer across the cards.` : `${device.memory_gib} GiB of graphics memory.`}</>}
                {!device.checked && (
                  <> This card&apos;s memory is the size it is sold with, not yet checked against <a href={device.source} target="_blank" rel="noopener noreferrer">the maker&apos;s page{NEW_TAB}</a>.</>
                )}
              </p>
              </form>
            </section>

            <section className="tpl-sec" aria-labelledby="h-v-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="What fits" count={rows ? rows.length.toLocaleString('en-GB') : undefined} />
                  <h2 className="tpl-h2 mb-tool__anchor" id="h-v-2">Every model, grouped by whether it fits</h2>
                </header>
                <p className="mib-note mib-note--left">
                  <span className="mib-note__label">Largest first</span>
                  Within a group, models are ordered by the file size each row shows.
                </p>
              </div>
              <div className="tpl-memres">
                <p className="tpl-memres__sum" aria-live="polite">
                  On {cards > 1 ? `${cards} × ` : ''}{device.name} at {QUANT_WORDS[quant] || quant}, context {fmtTokens(tokens)}:{' '}
                  {shownGroups.map(([key, title]) => `${title.toLowerCase()} ${grouped[key].length}`).join(' · ')}
                  {q ? `, among models matching “${q}”` : ''}.
                </p>
                {shownGroups.map(([key, title, note]) => (
                  <section key={key} className="tpl-memgrp" aria-labelledby={`mg-v-${key}`}>
                    <h3 className="tpl-memgrp__h" id={`mg-v-${key}`}>
                      <span className={`mib-stamp ${STAMP[key][0]} mib-stamp--sm mib-stamp--flat`}>
                        <span className="mib-stamp__glyph" aria-hidden="true">{STAMP[key][1]}</span>{title}
                      </span>
                      <span>{plural(grouped[key].length, 'model')}</span>
                    </h3>
                    <p className="mb-vram__gnote">{note}</p>
                    {grouped[key].length
                      ? <ul className="tpl-memlist">{grouped[key].map(({ m, e }) => <Row key={m.id} m={m} e={e} quant={quant} />)}</ul>
                      : <p className="mb-tool__empty">None of the models{q ? ` matching “${q}”` : ''}.</p>}
                  </section>
                ))}
                {notShown.length > 0 && (
                  <p className="tpl-panelnote mb-vram__notshown">
                    Not shown, because their {quant} size is not known: {notShown.join(', ')}.
                    A missing size is never estimated.
                  </p>
                )}
              </div>
            </section>

            <section className="tpl-sec" aria-labelledby="h-v-3">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={3} label="Method" />
                  <h2 className="tpl-h2 mb-tool__anchor" id="h-v-3">How this is worked out</h2>
                </header>
              </div>
              <div className="mb-vram__method">
                <p>
                  <strong>The size shown is measured:</strong> the size of the model&apos;s actual {quant} GGUF file
                  on Hugging Face, summed over its parts, in GiB (a graphics card&apos;s &quot;8 GB&quot; is 8 GiB).
                  Each row links the repository and the commit it was measured at.
                </p>
                <p>
                  <strong>The group adds what the file does not hold:</strong> the memory your context length needs,
                  worked out from the layers and attention heads stated in the file&apos;s own header, and an
                  allowance for the runtime{c.overhead_per_card ? ' on each card' : ''}. A model fits when all of that
                  leaves room to spare, and is tight when it only just fits. Where the header does not say exactly
                  which layers keep the context, the context is counted as if every layer did - enough to show a
                  model fits, never to show it does not, so such a model that does not fit at its most is
                  &quot;can&apos;t tell&quot;. Where the context cannot be worked out at all, the model is
                  &quot;can&apos;t tell&quot; too, rather than counted as needing nothing.
                </p>
                {measuredDay && <p className="mb-vram__dim">Sizes measured {measuredDay}; re-measured weekly.</p>}
                {/* When the "Via API" prices were read (2026-12-07): the catalogue's last poll. */}
                {data.prices_read_at && <p className="mb-vram__dim">API prices read {String(data.prices_read_at).slice(0, 10)}.</p>}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  )
}

function Row({ m, e, quant }) {
  const f = m.quants[quant]
  const tree = `https://huggingface.co/${m.gguf_repo}/tree/${f.repo_sha || 'main'}`
  const boundOver = e.group === 'unknown' && e.cacheKnown && e.upperBound
  return (
    <li className="tpl-memrow">
      <p className="tpl-memrow__name">
        {m.on_catalog ? <Link to={modelPagePath(m.openrouter)}>{m.name}</Link> : <b>{m.name}</b>}
        <small>{m.family}</small>
      </p>
      <p className="tpl-memrow__need"><b>{fmtGiB(e.fileBytes)}</b> file</p>
      <p className="tpl-memrow__src">
        {quant}, measured · <a href={tree} target="_blank" rel="noopener noreferrer">{m.gguf_repo}{NEW_TAB}</a>
      </p>
      <div className="tpl-memrow__note">
        <p>
          {e.cacheKnown
            ? `Plus the memory a ${e.context.capped ? '' : fmtTokens(e.context.tokens) + ' '}context needs, and the runtime.`
            : "How much memory this model's context needs is unknown."}
        </p>
        {boundOver && <p>Counted at its most, the context does not fit; this model&apos;s real need is smaller, so it may.</p>}
        {e.upperBound && <p>Context counted at its most: {m.cache.why}.</p>}
        {!e.cacheKnown && m.cache.why && <p>{m.cache.why}.</p>}
        {e.context.capped && <p>This model takes at most {fmtTokens(e.context.tokens)} tokens, so that is what is counted.</p>}
        {m.on_catalog && (m.price_in != null || m.price_out != null) && (
          <p className="mb-vram__api">Via API: {fmtPrice(m.price_in)} in / {fmtPrice(m.price_out)} out per 1M tokens</p>
        )}
      </div>
    </li>
  )
}
