import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { BoardUnreadable, adminPriceChanges } from '../api'
import { modelPagePath } from '../catalog/format'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import ledgerArt from '../design/art/methodology-ledger.svg.html?raw'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import '../design/price-changes.css'

/**
 * PRICE CHANGELOG (2026-10-27, Parvathi): signed in. Every OpenRouter list-price
 * change the registry poll has seen (judge/price_changes.py), newest first, with
 * fixed flags and a `newsworthy` mark - a short list to check before writing a
 * headline, never the headline itself.
 *
 * ONE SOURCE, UNCONFIRMED. Every price is OpenRouter's list price; OpenRouter can
 * move it without the provider changing anything. So a row says "seen on
 * OpenRouter", and the date is when the poll saw it, not when it changed.
 * Confirm on the provider's own page before using a change anywhere public.
 *
 * THE VIEW (`show`) works like Benchmarks' changelog: the kinds of news (cuts,
 * rises, now free), and every change with the kinds that are never news on
 * their own (settling, no longer polled, bounced, provider waves). Counts follow
 * the provider and size filters, so a count is what clicking it shows.
 *
 * A PROVIDER WAVE IS A LABEL (review on #579, 2026-10-28): it mostly measures
 * OpenRouter repricing a provider's models in bulk, so it adds context ("wave
 * of 5") and never makes a change news-worthy.
 *
 * Filters live in the address (`?show=cut&provider=qwen&min=20&days=30`),
 * so a view can be sent to somebody.
 *
 * ON THE TEAM'S LIBRARY (P26, handover batch 07, provisional; anooj,
 * 2026-12-15): the masthead with the ledger plate, the count, and the ledger as
 * a table with the old price beside the new. P26 assumed one price per row and
 * a filter by direction; the live page has up to three prices per change, two
 * bases for a newsworthy move, flags and four filters, so a change is one group
 * of rows (Input, Output, and Cached read when stated) and every filter stays.
 * The newsworthy menu became a chip group beside the others, and each flag's
 * definition, which was a hover only, is also written out under the table.
 * P26's "announced" pencil price is not here: the poll sees only prices in
 * effect.
 */

const WINDOWS = [7, 30, 90, 365]
// THE FIRST CHANGES, THEN "SHOW ALL" (2026-12-15): every change in 90 days is
// about 900 groups of rows, which took a second to draw on each filter click.
const FIRST = 60
// Stamp ink, text and definition; the numbers are the server's (contract).
const UNPOLLED = (r) => `The poll stopped seeing this model. Its last poll is over ${r.unpolled_hours} hours older than the newest poll, so this change can never settle. It may have left OpenRouter's list.`
const FLAG = {
  cut: ['launch', () => 'Cut', (r) => `Input or output price fell at least ${r.big_change_pct}%`],
  rise: ['retiring', () => 'Rise', (r) => `Input or output price rose at least ${r.big_change_pct}%`],
  free: ['benchmark', () => 'Now free', () => 'Both prices went to 0 from a paid price'],
  wave: ['neutral', (c) => `Wave of ${c.wave_size}`,
    (r, c) => (c ? `Part of ${c.wave_size} ${c.provider} price changes the same day (UTC). Context only, never news on its own.`
      : `Part of ${r.wave_min_models} or more of one provider's price changes the same day (UTC). Context only, never news on its own.`)],
  settling: ['upcoming', () => 'Settling', (r) => `Not yet held ${r.hold_hours} hours without another change. It may still revert`],
  unpolled: ['upcoming', () => 'No longer polled', UNPOLLED],
  bounced: ['neutral', () => 'Bounced', (r) => `Back to the previous price within ${r.bounce_days} days. It was likely a host switch or an ended promotion`],
  // THE SETTLED PRICE (2026-10-29): newsworthy is judged from the price that
  // held settle_days before, not the price just before (judge/price_changes.py).
  unstable: ['upcoming', () => 'Unstable', (r) => `${r.unstable_changes} or more changes in ${r.unstable_days} days. The listed price is flipping between hosts or promotions, so no single change is news`],
  reverted: ['neutral', () => 'Did not last', (r) => `A later price within ${r.settle_days} days came back near the settled price. The move did not last`],
  superseded: ['neutral', () => 'Continued later', () => 'A later change moved on from the same settled price; that later change tells the move'],
}

// NEWS-WORTHY KINDS: each is a newsworthy change carrying that flag. The numbers
// in the hints are the server's (contract/price_changes.yaml), never a copy here.
const NEWS_RULE = (r) => `Held, still polled, and a move of at least ${r.big_change_pct}% from the settled price (what held ${r.settle_days} days before), or now free. Never when the price is unstable, did not last, or continued in a later change`
const NEWS = [
  { key: 'news', label: 'All newsworthy', hint: NEWS_RULE },
  { key: 'cut', label: 'Cuts', hint: (r) => `Input or output price down at least ${r.big_change_pct}%` },
  { key: 'rise', label: 'Rises', hint: (r) => `Input or output price up at least ${r.big_change_pct}%` },
  { key: 'free', label: 'Now free', hint: () => 'Both prices went to 0 from a paid price' },
]
// EVERY CHANGE, and the kinds that are never news on their own.
const PILLS = [
  { key: 'all', label: 'All changes', hint: () => 'Every price change seen in the window, newsworthy or not' },
  { key: 'settling', label: 'Settling', hint: (r) => `Not yet held ${r.hold_hours} hours without another change. It may still revert` },
  { key: 'unpolled', label: 'No longer polled', hint: UNPOLLED },
  { key: 'bounced', label: 'Bounced', hint: (r) => `Back to the previous price within ${r.bounce_days} days. It was likely a host switch or an ended promotion` },
  { key: 'unstable', label: 'Unstable', hint: (r) => `${r.unstable_changes} or more changes in ${r.unstable_days} days. The price is flipping, so no single change is news` },
  { key: 'reverted', label: 'Did not last', hint: (r) => `Came back near the settled price within ${r.settle_days} days` },
  { key: 'wave', label: 'Provider waves', hint: (r) => `${r.wave_min_models} or more of one provider's models changed the same day (UTC). Context only, never news on its own.` },
]
const PILL_KEYS = new Set(PILLS.map((f) => f.key))
const SHOWS = new Set([...NEWS, ...PILLS].map((f) => f.key))
const matches = (c, show) => (
  show === 'all' ? true
    : PILL_KEYS.has(show) ? c.flags.includes(show)
      : c.newsworthy && (show === 'news' || c.flags.includes(show)))

// Per million tokens, as OpenRouter lists it. A price not stated stays "—".
const fmtPrice = (v) => (v == null ? '—' : `$${v < 0.01 && v > 0 ? v.toPrecision(2) : +v.toFixed(4)}`)
const fmtPct = (p) => (p == null ? '' : `${p > 0 ? '+' : ''}${p}%`)
const fmtSeen = (iso) => new Date(iso).toLocaleString('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
}) + ' UTC'
const fmtDay = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const fmtTime = (iso) => new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }) + ' UTC'
const plural = (n, one, many) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`

/** Whether the settled price differs from the one just before the change. */
const settledDiffers = (c) => c.settled_before.price_in !== c.before.price_in
  || c.settled_before.price_out !== c.before.price_out

/**
 * HOW A MOVE IS WRITTEN (2026-10-29, Parvathi): a figure a reader can take in,
 * never "+2784.6%". The exact percentage stays in the hover.
 *   old price under near_zero_price   "from near-zero" (a promotion ending)
 *   a rise of 100% or more            "3× higher", "2.5× higher"
 *   anything else                     a whole percent, "18%", "35%" (a cut
 *                                     never passes −100%, so it always reads)
 * The direction is the arrow and a word beside it (P26), so the percent carries
 * no sign of its own.
 */
function moveText(before, after, pct, nearZero) {
  if (pct == null || before == null || after == null) return null
  if (before > 0 && before < nearZero) return 'from near-zero'
  if (pct >= 100) {
    const x = after / before
    return `${x < 10 ? +x.toFixed(1) : Math.round(x)}× higher`
  }
  const whole = Math.round(pct)
  return whole === 0 ? '<1%' : `${Math.abs(whole)}%`
}

/** A move: arrow, figure and the word for screen readers; the exact percent on hover. */
function Move({ before, after, pct, nearZero }) {
  if (before === after) return <span className="mb-pc__same">unchanged</span>
  const text = moveText(before, after, pct, nearZero)
  if (!text) return <span className="mb-pc__same" title="A price that was 0 or not stated has no percentage">no figure</span>
  const down = pct < 0
  return (
    <span className={`tpl-pc__ch ${down ? 'tpl-pc__ch--dn' : 'tpl-pc__ch--up'}`} title={`Exactly ${fmtPct(pct)}`}>
      <span aria-hidden="true">{down ? '↓' : '↑'}</span> {text}<span className="mib-sr-only">{down ? ' down' : ' up'}</span>
    </span>
  )
}

function Flag({ kind, rules, change }) {
  const f = FLAG[kind]
  if (!f) return null
  return <span className={`mib-stamp mib-stamp--${f[0]} mib-stamp--sm mib-stamp--flat`} title={f[2](rules, change)}>{f[1](change)}</span>
}

/** One change: a row per price, the seen date, model and flags spanning them. */
function ChangeRows({ c, rules }) {
  const settled = c.newsworthy && settledDiffers(c)
  const lines = [
    ['Input', 'price_in'],
    ['Output', 'price_out'],
    ...(c.before.price_cached_read != null || c.after.price_cached_read != null ? [['Cached read', 'price_cached_read']] : []),
  ]
  return lines.map(([label, k], i) => {
    const showSettled = settled && k !== 'price_cached_read'
    return (
      <tr key={k} className={i ? 'mb-pc__cont' : undefined}>
        {i === 0 && (
          <>
            <td rowSpan={lines.length}>
              <time dateTime={c.seen_at} title={`Seen on OpenRouter at the poll at ${fmtSeen(c.seen_at)}`}>{fmtDay(c.seen_at)}</time>
              <small className="mb-pc__time">{fmtTime(c.seen_at)}</small>
            </td>
            <th scope="rowgroup" rowSpan={lines.length} tabIndex={-1}>
              {c.canonical_id ? <Link to={modelPagePath(c.canonical_id)}>{c.name}</Link> : c.name}
              <small>{c.provider || 'provider not stated'}</small>
            </th>
          </>
        )}
        <td>{label}</td>
        <td className="is-num">
          {fmtPrice(c.before[k])}
          {showSettled && <small className="mb-pc__settled">settled {fmtPrice(c.settled_before[k])}</small>}
        </td>
        <td className="is-num">{fmtPrice(c.after[k])}</td>
        <td className="is-num">
          <Move before={c.before[k]} after={c.after[k]} pct={c.change_pct[k]} nearZero={rules.near_zero_price} />
          {showSettled && (
            <small className="mb-pc__settled">
              since settled{' '}
              <Move before={c.settled_before[k]} after={c.after[k]} pct={c.settled_pct[k]} nearZero={rules.near_zero_price} />
            </small>
          )}
        </td>
        {i === 0 && (
          <td rowSpan={lines.length}>
            <div className="mb-pc__flags">
            {c.newsworthy && (
              <span className="mib-stamp mib-stamp--launch mib-stamp--sm mib-stamp--flat"
                    title={`${NEWS_RULE(rules)}. Judged from the settled price, not the last step. Still unconfirmed.`}>
                Newsworthy
              </span>
            )}
            {c.flags.map((f) => <Flag key={f} kind={f} rules={rules} change={c} />)}
            </div>
          </td>
        )}
      </tr>
    )
  })
}

function Chips({ id, label, items, show, counts, rules, onPick }) {
  return (
    <div className="mib-chip-group" role="group" aria-labelledby={id}>
      <span className="mib-chip mib-chip--tag" id={id}>{label}</span>
      {items.map((f) => (
        <button key={f.key} type="button" className="mib-chip mib-chip--sm" aria-pressed={show === f.key}
                disabled={!counts[f.key]} title={f.hint(rules)} onClick={() => onPick(f.key)}>
          {f.label}<span className="mib-chip__count">{counts[f.key]}</span>
        </button>
      ))}
    </div>
  )
}

export default function PriceChanges() {
  useHead(PRIVATE.priceChanges)
  const [sp, setSp] = useSearchParams()
  const days = Number(sp.get('days')) || null
  const show = SHOWS.has(sp.get('show')) ? sp.get('show') : 'news'
  const provider = sp.get('provider') || ''
  const min = Number(sp.get('min')) || 0
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    setData(null)
    setErr(null)
    adminPriceChanges(days).then(setData).catch(setErr)
  }, [days])

  const set = (k, v) => {
    const next = new URLSearchParams(sp)
    if (v === '' || v == null || v === false) next.delete(k)
    else next.set(k, v === true ? '1' : String(v))
    setSp(next, { replace: true })
  }

  const providers = useMemo(
    () => [...new Set((data?.changes || []).map((c) => c.provider).filter(Boolean))].sort(),
    [data])
  const scoped = useMemo(() => (data?.changes || []).filter((c) => (
    (!provider || c.provider === provider)
    && (!min || (c.largest_pct != null && Math.abs(c.largest_pct) >= min))
  )), [data, provider, min])
  const counts = useMemo(() => Object.fromEntries(
    [...SHOWS].map((k) => [k, scoped.filter((c) => matches(c, k)).length])), [scoped])
  const rows = useMemo(() => scoped.filter((c) => matches(c, show)), [scoped, show])
  const showing = [...NEWS, ...PILLS].find((f) => f.key === show)
  // "Show all" holds for the view it was pressed on; any filter change starts at FIRST again.
  const view = `${show}|${provider}|${min}|${days}`
  const [allFor, setAllFor] = useState(null)
  const shown = allFor === view ? rows : rows.slice(0, FIRST)
  const showAll = () => {
    setAllFor(view)
    // the button goes; focus goes to the first change it brought in
    requestAnimationFrame(() => {
      const th = document.querySelectorAll('.mb-pc .tpl-pc th[scope="rowgroup"]')[FIRST]
      ;(th?.querySelector('a') || th)?.focus()
    })
  }

  return (
    <div className="mb-pc">
      <section className="tpl-mx tpl-mx--price" aria-labelledby="h1-pc">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li>Signed in</li>
                <li aria-current="page">Price changelog</li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-pc">Price <span className="mib-underline mib-underline--ink">changelog</span></h1>
            <p className="tpl-mx__meta">
              {data && <>{plural(data.counts.changes, 'change', 'changes')} in {data.window_days} days · </>}
              OpenRouter list price, USD per 1M tokens · signed-in page
            </p>
            {data ? (
              <p className="tpl-mx__lead">
                <span className="mib-circle">{data.counts.changes.toLocaleString('en-GB')}</span>{' '}
                {data.counts.changes === 1 ? 'change' : 'changes'} to a tracked model&apos;s OpenRouter list price in the
                last {data.window_days} days: {data.counts.newsworthy.toLocaleString('en-GB')} newsworthy, across{' '}
                {plural(data.counts.models, 'model', 'models')}. <span className="mib-highlight">One source, not
                confirmed</span>: check the provider&apos;s own pricing page before using a change anywhere public.
              </p>
            ) : (
              <p className="tpl-mx__lead">
                Every change to a tracked model&apos;s OpenRouter list price, as the registry poll saw it, per million
                tokens.
              </p>
            )}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={ledgerArt} tone="t2" small num="Plate 1" caption="The ledger. Each change with the old price beside the new." />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">One source</span>OpenRouter can change its listed price without the
              provider changing theirs: a different host, a promotion, a re-listing. Only input, output and cached-read
              prices are tracked.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Public page</span>Today&apos;s prices are on the{' '}
              <Link to="/ai-model-pricing">AI model pricing &amp; specs table</Link>. No Admin section holds prices.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-pcw">
        {err && (
          <p className="mb-pc__wait" role="alert">
            {err instanceof BoardUnreadable ? <><b>The board cannot be read.</b> {err.message}</> : err.message}
          </p>
        )}
        {!data && !err && <p className="mb-pc__wait">Reading the price changes…</p>}

        {data && (
          <>
            <section className="tpl-sec" aria-labelledby="h-pc-1">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="The count" />
                  <h2 className="tpl-h2" id="h-pc-1">Changes in the last {data.window_days} days</h2>
                </header>
              </div>
              <dl className="tpl-ustats mb-pc__stats">
                {[
                  ['Changes', data.counts.changes],
                  ['Newsworthy', data.counts.newsworthy, NEWS_RULE(data.rules)],
                  ['Models changed', data.counts.models],
                ].map(([l, n, title]) => (
                  <div key={l} className={`tpl-ustat${n ? '' : ' is-zero'}`} title={title}>
                    <dt>{l}</dt><dd>{n.toLocaleString('en-GB')}</dd>
                  </div>
                ))}
                {data.newest_seen_at && (
                  <div className="tpl-ustat"><dt>Newest seen</dt><dd>{fmtDay(data.newest_seen_at)}</dd></div>
                )}
              </dl>
              {/* Rule 7: what these counts are counted over. */}
              <p className="tpl-caption">
                Counted over the registry&apos;s {data.population.models_with_history.toLocaleString('en-GB')} models with
                price history (of {data.population.registry_models.toLocaleString('en-GB')} registry models). The rest of
                the catalogue keeps only current prices, so its changes are not here.
                {data.newest_poll_at && <> Newest poll: {fmtSeen(data.newest_poll_at)}.</>} A zero is printed in grey,
                not hidden.
              </p>
            </section>

            <section className="tpl-sec" aria-labelledby="h-pc-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="The ledger" count={rows.length} />
                  <h2 className="tpl-h2" id="h-pc-2">Every change, with the old price beside the new</h2>
                </header>
              </div>

              {/* THE DETAIL, FOLDED (2026-10-29): it was seven lines above the list. */}
              <details className="mib-details mb-pc__howto">
                <summary><span className="mib-details__num" aria-hidden="true">?</span><span>How to read the dates and figures</span></summary>
                <div className="mib-details__body">
                  <ul className="mb-pc__list">
                    <li>
                      A date is the poll that <em>saw</em> the change. It happened some time after the poll before, and a
                      poll can start hours late, so there is no fixed bound.
                    </li>
                    <li>
                      A move is a whole percent with an arrow for its direction. A price that doubled or more shows how
                      many times higher (&ldquo;3× higher&rdquo;), and one that started under ${data.rules.near_zero_price} per
                      million reads &ldquo;from near-zero&rdquo;, usually a promotion ending. Hover a figure for the exact
                      percentage. A price that was 0 or not stated has none.
                    </li>
                    <li>
                      Each row shows the step <strong>since the last poll</strong>. A newsworthy row also shows the move{' '}
                      <strong>since the settled price</strong> (what held {data.rules.settle_days} days before), which is
                      what makes it news.
                    </li>
                  </ul>
                </div>
              </details>

              <div className="mb-pc__bar">
                <Chips id="pc-news" label="Newsworthy" items={NEWS} show={show} counts={counts} rules={data.rules}
                       onPick={(k) => set('show', k === 'news' ? '' : k)} />
                <Chips id="pc-every" label="Every change" items={PILLS} show={show} counts={counts} rules={data.rules}
                       onPick={(k) => set('show', k)} />
                <div className="mb-pc__sels">
                  <div className="mib-field">
                    <label className="mib-field__label" htmlFor="pc-provider">Provider</label>
                    <div className="mib-select mib-select--sm">
                      <select id="pc-provider" value={provider} onChange={(e) => set('provider', e.target.value)}>
                        <option value="">All</option>
                        {providers.map((p) => <option key={p} value={p}>{p}</option>)}
                      </select>
                    </div>
                  </div>
                  <div className="mib-field">
                    <label className="mib-field__label" htmlFor="pc-min">At least</label>
                    <div className="mib-select mib-select--sm">
                      <select id="pc-min" value={min} onChange={(e) => set('min', Number(e.target.value))}>
                        {[0, 10, 20, 50].map((n) => <option key={n} value={n}>{n ? `${n}%` : 'any size'}</option>)}
                      </select>
                    </div>
                  </div>
                  <div className="mib-field">
                    <label className="mib-field__label" htmlFor="pc-days">Window</label>
                    <div className="mib-select mib-select--sm">
                      <select id="pc-days" value={data.window_days} onChange={(e) => set('days', Number(e.target.value))}>
                        {WINDOWS.map((n) => <option key={n} value={n}>{n} days</option>)}
                      </select>
                    </div>
                  </div>
                  <p className="mb-pc__count" role="status">
                    {plural(rows.length, 'change', 'changes')}: {showing.label.toLowerCase()}
                  </p>
                </div>
              </div>

              {rows.length === 0 ? (
                <p className="tpl-nores__p">No change matches these filters in the last {data.window_days} days.</p>
              ) : (
                <figure className="tpl-fig">
                  <p className="tpl-figlabel"><b>Table 1</b>{showing.label}, newest first</p>
                  <div className="tpl-tablewrap mib-table-scroll" role="region" aria-label="Price changes" tabIndex={0}>
                    <table className="mib-table tpl-pc">
                      <thead>
                        <tr>
                          <th scope="col">Seen</th><th scope="col">Model</th><th scope="col">Price</th>
                          <th scope="col" className="is-num">Was</th><th scope="col" className="is-num">Now</th>
                          <th scope="col" className="is-num">Change</th><th scope="col">Flags</th>
                        </tr>
                      </thead>
                      {shown.map((c) => (
                        <tbody key={`${c.model_version_id}-${c.seen_at}`}>
                          <ChangeRows c={c} rules={data.rules} />
                        </tbody>
                      ))}
                    </table>
                  </div>
                  {shown.length < rows.length && (
                    <div className="mib-showmore">
                      <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={showAll}>
                        Show all {plural(rows.length, 'change', 'changes')}
                      </button>
                      <span className="mib-showmore__status" aria-live="polite">Showing {FIRST} of {rows.length.toLocaleString('en-GB')}</span>
                    </div>
                  )}
                  <figcaption className="tpl-caption">
                    OpenRouter list prices, USD per 1M tokens. An arrow and a word as well as a colour mark each
                    direction.
                  </figcaption>
                </figure>
              )}

              <details className="mib-details mb-pc__defs">
                <summary><span className="mib-details__num" aria-hidden="true">≡</span><span>What the flags mean</span></summary>
                <div className="mib-details__body">
                  <dl className="mb-pc__dl">
                    <div><dt>Newsworthy</dt><dd>{NEWS_RULE(data.rules)}. Judged from the settled price, not the last step. Still unconfirmed.</dd></div>
                    {Object.keys(FLAG).map((k) => (
                      <div key={k}><dt>{k === 'wave' ? 'Wave of N' : FLAG[k][1]()}</dt><dd>{FLAG[k][2](data.rules, null)}</dd></div>
                    ))}
                  </dl>
                </div>
              </details>
            </section>
          </>
        )}
      </div>
    </div>
  )
}
