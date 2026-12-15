import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { DAYS_PER_MONTH, fmtUsd, workloadRows } from './cost'
import { Cost, Fit } from './cells'
import { modelHref } from './links'
import PersonaPicker from './PersonaPicker'

/**
 * PRICE A WORKLOAD (2026-10-12): tokens in and out per call, calls per day,
 * and the share of the input read from a prompt cache - priced per call, per
 * day and per month on every model with the rates the workload needs.
 *
 * On the team's library since 2026-12-14 (T02 token counter, tab 02): the
 * four fields sit in the tab, the table below it, so the state lives in
 * `useWorkload` and the page places the two halves.
 *
 * WHAT IS NOT IN THE FIGURE, said on the page: cache WRITES (some providers
 * charge extra to store a prompt; the registry holds no write rate), batch
 * discounts (`batch_discount` holds values above 1 whose meaning is unsettled),
 * and per-message chat overhead.
 */

const FIRST_ROWS = 25

const int = (v, min = 0) => Math.max(min, Math.floor(Number(v) || 0))
const fmtInt = (n) => (n == null ? '—' : n.toLocaleString('en-US'))

/** The workload's four numbers and their setters. */
export function useWorkload() {
  const [inTok, setInTok] = useState(2000)
  const [outTok, setOutTok] = useState(500)
  const [perDay, setPerDay] = useState(1000)
  const [cachedPct, setCachedPct] = useState(0)
  // A PERSONA FILLS THE FOUR FIELDS (2026-10-14); editing any of them after
  // makes the numbers the reader's own. See tokens/personas.js.
  const pick = (v) => { setInTok(v.inTok); setOutTok(v.outTok); setPerDay(v.perDay); setCachedPct(v.cached) }
  return { inTok, outTok, perDay, cachedPct, setInTok, setOutTok, setPerDay, setCachedPct, pick }
}

/** The fields, in the tab. */
export function WorkloadForm({ wl, tokens }) {
  const { inTok, outTok, perDay, cachedPct } = wl
  return (
    <>
      <PersonaPicker value={{ inTok, outTok, perDay, cached: cachedPct }} onPick={wl.pick} />
      <div className="tpl-tokwl mb-tok__wl">
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="wi-t">Input tokens per call</label>
          <input className="mib-num" id="wi-t" type="number" min="0" value={inTok} onChange={(e) => wl.setInTok(int(e.target.value))} />
          {tokens > 0 && tokens !== inTok && (
            <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm mb-tok__use" onClick={() => wl.setInTok(tokens)}>
              Use my text ({fmtInt(tokens)})
            </button>
          )}
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="wo-t">Output tokens per call</label>
          <input className="mib-num" id="wo-t" type="number" min="0" value={outTok} onChange={(e) => wl.setOutTok(int(e.target.value))} />
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="wd-t">Calls per day</label>
          <input className="mib-num" id="wd-t" type="number" min="1" value={perDay} onChange={(e) => wl.setPerDay(int(e.target.value, 1))} />
        </div>
        <div className="mib-range">
          <div className="mib-range__top">
            <label className="mib-field__label" htmlFor="wc-t">Input read from cache</label>
            <output className="mib-range__out" htmlFor="wc-t">{cachedPct}%</output>
          </div>
          <div className="mib-range__track">
            <input type="range" id="wc-t" min="0" max="100" step="5" value={cachedPct}
                   aria-valuetext={`${cachedPct}% of the input read from cache`}
                   style={{ '--_pct': `${cachedPct}%` }}
                   onChange={(e) => wl.setCachedPct(int(e.target.value))} />
            <div className="mib-range__ruler" aria-hidden="true" />
          </div>
          <div className="mib-range__scale" aria-hidden="true"><span>0%</span><span>50%</span><span>100%</span></div>
        </div>
      </div>
    </>
  )
}

/** The priced rows: the table, its note, "show all" and the models it cannot price. */
export function WorkloadTable({ models, wl, encodingNameFor, query, sort }) {
  const { inTok, outTok, perDay, cachedPct } = wl
  const [showAll, setShowAll] = useState(false)
  const rows = useMemo(
    () => workloadRows(models, { inTok, outTok, callsPerDay: perDay, cachedShare: cachedPct / 100, query, sort, encodingNameFor }),
    [models, inTok, outTok, perDay, cachedPct, query, sort, encodingNameFor],
  )
  const shown = showAll ? rows.priced : rows.priced.slice(0, FIRST_ROWS)
  const noCache = rows.priced.filter((r) => r.cache === 'none').length

  return (
    <>
      <p className="tpl-panelnote">
        A month is {DAYS_PER_MONTH} days. The cached share is priced at the model's cached-read rate
        where one is published, and "Saved by caching" is what that takes off the month - an upper
        bound, since cache writes (which some providers charge extra for) and a cache's expiry are not
        in the registry. Batch discounts are not included either.
        {cachedPct > 0 && noCache > 0 && ` ${noCache} of these models publish no cached-read rate, so their rows are priced without caching and marked.`}
      </p>

      <div className="tpl-tablewrap">
        <table className="mib-table tpl-toktable">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Fits?</th>
              <th scope="col" className="is-num">Per call</th>
              <th scope="col" className="is-num">Per day</th>
              <th scope="col" className="is-num">Per month</th>
              {cachedPct > 0 && <th scope="col" className="is-num">Saved by caching</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id}>
                <th scope="row">
                  <Link to={modelHref(r.mvId)}>{r.name}</Link>
                  <small>
                    {r.provider || 'provider not recorded'}
                    {r.cache === 'none' && (
                      <span className="mb-tok__tag is-warn" title="No cached-read rate is published, so this row is priced without caching">
                        no cache rate
                      </span>
                    )}
                  </small>
                </th>
                <Fit fit={r.fit} what="context window or output limit" />
                <Cost row={r} value={r.perCall} />
                <Cost row={r} value={r.perDay} />
                <Cost row={r} value={r.perMonth} strong />
                {cachedPct > 0 && (
                  <td className="is-num" title="Per month, against the same workload with no caching">
                    {r.savedPerMonth != null ? fmtUsd(r.savedPerMonth)
                      : <span className="mb-tok__dim">{r.cache === 'none' ? 'no cache rate' : '—'}</span>}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.priced.length === 0 && (
          <p className="mb-tool__empty">
            {query ? `No priced model matches “${query}”.` : 'No model publishes the rates this workload needs.'}
          </p>
        )}
      </div>

      {rows.priced.length > FIRST_ROWS && (
        <div className="mib-showmore">
          <span className="mib-showmore__status" aria-live="polite">Showing {fmtInt(shown.length)} of {fmtInt(rows.priced.length)} priced models</span>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setShowAll((v) => !v)}>
            {showAll ? `Show the first ${FIRST_ROWS}` : `Show all ${fmtInt(rows.priced.length)} priced models`}
          </button>
        </div>
      )}

      {rows.unpriced.length > 0 && (
        <details className="mib-details mb-tok__unpriced">
          <summary>
            <span className="mib-details__num">?</span>
            <span>{rows.unpriced.length} {rows.unpriced.length === 1 ? 'model is' : 'models are'} missing a rate this workload needs</span>
          </summary>
          <div className="mib-details__body">
            <p className="mb-tok__note">
              Not free, and not left out: each lacks a per-token input or output rate in the registry,
              so this workload cannot be priced on it.
            </p>
            <p className="mb-tok__list">
              {rows.unpriced.map((r, i) => (
                <span key={r.id}>{i ? ', ' : ''}<Link to={modelHref(r.mvId)}>{r.name}</Link></span>
              ))}
            </p>
          </div>
        </details>
      )}
    </>
  )
}
