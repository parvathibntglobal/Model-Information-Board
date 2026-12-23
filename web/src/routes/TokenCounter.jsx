import { useDeferredValue, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { listRegistry, fetchAll, fmtPrice, BoardUnreadable } from '../api'
import { Notice, Unreadable } from '../components/ui'
import KitePulseRoute from '../components/KitePulseRoute'
import { IconAlert } from '../components/Icons'
import { countLines, countWords, priceRows } from '../tokens/cost'
import { Cost, Fit } from '../tokens/cells'
import { useWorkload, WorkloadForm, WorkloadTable } from '../tokens/Workload'
import { modelHref } from '../tokens/links'
import { useHead } from '../seo/head'
import { tokenCounter } from '../seo/pages'
import { ENCODING, loadTokenizer, pieces } from '../tokens/tokenizer'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import workshopArt from '../design/art/tools-workshop.svg.html?raw'
import '../design/tools.css'

/**
 * THE TOKEN COUNTER (2026-10-12), on the team's library since 2026-12-14
 * (T02, handover batch 05 `tools/token-counter.html`). Paste text, count its
 * tokens in the browser, see what it costs to send or generate on each model
 * at its advertised rate.
 *
 * NOT EVIDENCE. Like the models list, a rate is what a provider says about
 * itself; nothing here says which model is better, and the table is in name
 * order until the reader asks for cost order. (T02 also orders by "Most
 * reported"; the registry roster carries no report counts, so that order is
 * not offered rather than offered over nothing.)
 *
 * NOTHING YOU TYPE LEAVES THE PAGE. The only request is the model roster; the
 * text is counted by a tokenizer running here.
 */

//: How many rows the table shows before "Show all". A reading cap, not a filter:
//: the count of the rest is always on the button.
const FIRST_ROWS = 25
//: How many tokens the "show tokens" view colours. Past this the view would
//: re-render thousands of spans on every keystroke; the count above is never capped.
const PIECE_LIMIT = 2000
//: The four tints a token takes in turn, written out so every class is literal.
const PIECE_TINT = ['mb-tok__piece--0', 'mb-tok__piece--1', 'mb-tok__piece--2', 'mb-tok__piece--3']

const SAMPLE =
  'You are a code reviewer. Read the diff below and list every bug, with the line it is on and why it is wrong. ' +
  'If the diff looks correct, say so in one sentence.\n\n' +
  '- if (user.age > 18) {\n+ if (user.age >= 18) {'

const fmtInt = (n) => (n == null ? '—' : n.toLocaleString('en-US'))

/** A library segmented control over radio inputs. */
function Segmented({ name, value, options, onChange, small = true, legend }) {
  return (
    <div className={`mib-segmented${small ? ' mib-segmented--sm' : ''}`} role="radiogroup" aria-label={legend}>
      {options.map(([k, label]) => (
        <label key={k} className="mib-segmented__opt">
          <input type="radio" name={name} value={k} checked={value === k} onChange={() => onChange(k)} />
          <span>{label}</span>
        </label>
      ))}
    </div>
  )
}

export default function TokenCounter() {
  useHead(tokenCounter())
  const [text, setText] = useState('')
  const deferred = useDeferredValue(text)
  const [tok, setTok] = useState(null)
  const [tokErr, setTokErr] = useState(null)

  const [models, setModels] = useState(null)
  const [pricedAt, setPricedAt] = useState(null)
  const [err, setErr] = useState(null)
  const [unreadable, setUnreadable] = useState(null)

  const [direction, setDirection] = useState('input')
  const [calls, setCalls] = useState(1000)
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('name')
  const [showAll, setShowAll] = useState(false)
  const [showPieces, setShowPieces] = useState(false)
  const [mode, setMode] = useState('text')
  const [fitsOnly, setFitsOnly] = useState(false)
  const wl = useWorkload()

  useEffect(() => {
    let alive = true
    loadTokenizer().then((t) => { if (alive) setTok(t) }, (e) => { if (alive) setTokErr(e.message) })
    ;(async () => {
      try {
        const list = await fetchAll((l, o) => listRegistry(l, o))
        if (!alive) return
        setModels(list.models)
        setPricedAt(list.priced_at)
      } catch (e) {
        if (!alive) return
        if (e instanceof BoardUnreadable) setUnreadable(e.message)
        else setErr(e.message)
      }
    })()
    return () => { alive = false }
  }, [])

  // NULL UNTIL THE TOKENIZER IS HERE, never 0: "not counted yet" and "no
  // tokens" are different, and every cost below inherits whichever this is.
  const ids = useMemo(() => (tok ? tok.encode(deferred) : null), [tok, deferred])
  const tokens = ids ? ids.length : null
  const chars = [...deferred].length

  const rows = useMemo(
    () => priceRows(models, { tokens, direction, calls, query, sort, encodingNameFor: tok?.encodingNameFor }),
    [models, tokens, direction, calls, query, sort, tok],
  )
  const exactCount = rows.priced.filter((r) => r.exactness === 'exact').length
  // "ONLY WHERE IT FITS" HIDES ROWS, AND SAYS HOW MANY AND WHY: a model with no
  // published limit is hidden as unknown, never counted as too short (rule 6).
  const hidden = { over: 0, unknown: 0 }
  for (const r of rows.priced) if (r.fit && r.fit.state !== 'fits') hidden[r.fit.state] += 1
  const visible = fitsOnly && tokens > 0 ? rows.priced.filter((r) => r.fit?.state === 'fits') : rows.priced
  const shown = showAll ? visible : visible.slice(0, FIRST_ROWS)

  const split = useMemo(
    () => (showPieces && tok && ids ? pieces(tok, ids, PIECE_LIMIT) : null),
    [showPieces, tok, ids],
  )

  // `priced_at` is the newest pricing_history row, and a row is written only
  // when a price CHANGES - so it dates the last change seen, not the last
  // poll. Labelled as what it is.
  const priceDay = pricedAt ? String(pricedAt).slice(0, 10) : null
  const verb = direction === 'output' ? 'generate' : 'send'
  const pricedN = models ? rows.priced.length + rows.unpriced.length : null
  const limitWord = direction === 'output' ? 'output limit' : 'context window'

  const tabs = [['text', 'This text'], ['workload', 'A workload, per month']]

  return (
    <div className="mb-tool mb-tok">
      <ToolMast
        id="h1-t"
        current="/token-counter"
        title={['LLM cost calculator', ' & token counter']}
        meta="Every model that publishes a per-token price · counted in your browser"
        lead={(
          <>
            Count tokens and see the LLM API cost of a prompt or a document on every model that publishes a
            per-token price. <span className="mib-highlight">Counted in your browser; your text never leaves the page.</span>
          </>
        )}
        updated={priceDay ? <>List prices · latest change recorded {priceDay}. As providers list them, not as engineers found them.</> : null}
        plate={{ svg: workshopArt, caption: 'The workshop. A ruler for the text, a balance for the price.' }}
        notes={[
          ['Your text stays here', 'The page asks the server for the model list only. The tokenizer runs in your browser.'],
          ['≈ means estimate', `The count uses OpenAI's ${ENCODING} encoding; on a model with another tokenizer the cost is an estimate, marked ≈.`],
        ]}
      />

      <div className="tpl-wrap tpl-tools5">
        {tokErr && (
          <Notice icon={<IconAlert />}>
            The tokenizer did not load ({tokErr}), so nothing is counted and no cost is shown.
            Reload the page to try again.
          </Notice>
        )}

        <section className="tpl-sec v2-panel mib-tearband mib-tearband--both" aria-labelledby="h-t-1">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="Count" />
              <h2 className="tpl-h2 mb-tool__anchor" id="h-t-1">Paste your text</h2>
            </header>
          </div>
          <div className="tpl-tokdesk">
            <div className="tpl-tokdesk__in">
              <div className="mib-field">
                <label className="mib-field__label" htmlFor="tt-t">
                  Your text <small>counted on this page; nothing you type is sent</small>
                </label>
                <textarea className="tpl-tokarea" id="tt-t" rows={9} spellCheck="false" value={text}
                          onChange={(e) => setText(e.target.value)} placeholder="Paste or type here…" />
              </div>
              <div className="tpl-tokbtns">
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setText(SAMPLE)}>
                  Use the sample prompt
                </button>
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setText('')} disabled={!text}>
                  Clear
                </button>
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-pressed={showPieces}
                        onClick={() => setShowPieces((v) => !v)} disabled={!text}>
                  {showPieces ? 'Hide how it splits' : 'Show how it splits'}
                </button>
              </div>
              {split && (
                <div className="mb-tok__pieces" aria-label="The text, one colour per token">
                  {split.map((p, i) => (
                    <span key={i} className={`mb-tok__piece ${PIECE_TINT[i % 4]}`}
                          title={p.n > 1 ? `${p.n} tokens (one character spread over several)` : undefined}>
                      {p.text.replace(/\n/g, '↵\n')}
                    </span>
                  ))}
                  {ids.length > PIECE_LIMIT && (
                    <p className="mb-tok__note">
                      Colouring the first {fmtInt(PIECE_LIMIT)} of {fmtInt(ids.length)} tokens. The count covers all of them.
                    </p>
                  )}
                </div>
              )}
            </div>
            <div className="tpl-tokdesk__out">
              <dl className="tpl-tokstats" aria-live="polite">
                <div className="tpl-tokstats__key"><dt>Tokens · {ENCODING}</dt><dd>{tok ? fmtInt(tokens) : '…'}</dd></div>
                <div><dt>Characters</dt><dd>{fmtInt(chars)}</dd></div>
                <div><dt>Words</dt><dd>{fmtInt(countWords(deferred))}</dd></div>
                <div><dt>Lines</dt><dd>{fmtInt(countLines(deferred))}</dd></div>
                <div><dt>Characters per token</dt><dd>{tokens ? (chars / tokens).toFixed(1) : '—'}</dd></div>
              </dl>
              <fieldset className="tpl-tokside">
                <legend className="mib-field__label">
                  Price this text as <small>input is a prompt you send; output, an answer it writes</small>
                </legend>
                <Segmented name="side-t" value={direction} onChange={setDirection} legend="Price this text as"
                           options={[['input', 'Input'], ['output', 'Output']]} />
              </fieldset>
              <div className="mib-field tpl-tokcalls">
                <label className="mib-field__label" htmlFor="tc-t">Calls</label>
                <input className="mib-num" id="tc-t" type="number" min="1" step="1" value={calls}
                       onChange={(e) => setCalls(Math.max(1, Math.floor(Number(e.target.value) || 1)))} />
              </div>
            </div>
          </div>
        </section>

        <div className="mib-tear mib-tearband tpl-tear" aria-hidden="true" />

        <section className="tpl-sec" aria-labelledby="h-t-2">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={2} label="Price" count={pricedN != null ? pricedN.toLocaleString('en-GB') : undefined} />
              <h2 className="tpl-h2 mb-tool__anchor" id="h-t-2">
                {mode === 'text' ? `What this text costs to ${verb}, model by model` : 'What a workload costs, model by model'}
              </h2>
            </header>
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Same prices</span>
              The same list prices as the <Link to="/ai-model-pricing">pricing table</Link>.
            </p>
          </div>

          {unreadable && <Unreadable detail={unreadable} />}
          {err && <Notice icon={<IconAlert />}>{err}</Notice>}
          {!models && !err && !unreadable && <p className="mb-tool__wait" role="status">Reading the model list…</p>}

          {models && (
            <>
              <div className="mib-tabs">
                <div className="mib-tabs__list" role="tablist" aria-label="What to price">
                  {tabs.map(([k, label], i) => (
                    <button key={k} type="button" role="tab" className="mib-tab" id={`tk-t-${k}`}
                            aria-selected={mode === k} aria-controls={`tkp-t-${k}`} tabIndex={mode === k ? 0 : -1}
                            onClick={() => setMode(k)}
                            onKeyDown={(e) => {
                              if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
                              const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length][0]
                              setMode(next)
                              document.getElementById(`tk-t-${next}`)?.focus()
                            }}>
                      <span className="mib-tab__num">{String(i + 1).padStart(2, '0')}</span>
                      <span className="mib-tab__label">{label}</span>
                    </button>
                  ))}
                </div>
                <div className="mib-tabs__panel" role="tabpanel" id={`tkp-t-${mode}`} aria-labelledby={`tk-t-${mode}`} tabIndex={0}>
                  {mode === 'text' ? (
                    <p className="tpl-tokline">
                      Priced for <b>{fmtInt(calls)}</b> {calls === 1 ? 'call' : 'calls'} of this text as <b>{direction}</b>
                      {tok ? <>, {fmtInt(tokens)} {tokens === 1 ? 'token' : 'tokens'} each</> : null}.
                      Change either beside the count above.
                    </p>
                  ) : (
                    <WorkloadForm wl={wl} tokens={tokens} />
                  )}
                </div>
              </div>

              <p className="mb-tok__note mb-tok__basis">
                {tok && exactCount === 0
                  ? <>The count uses OpenAI's published {ENCODING} encoding, and the tokenizer library
                      lists none of the models below as using it - newer models included - so every
                      cost and fit here is an estimate (≈).</>
                  : <>The count is exact for models the tokenizer library lists as {ENCODING}
                      {tok ? ` (${exactCount} of the ${rows.priced.length} below)` : ''}.
                      Every other row, marked ≈, applies the same count as an estimate.</>}
                {' '}Models split text with their own tokenizers, and how far their counts differ from
                this one has not been measured here. The count is of the text alone; a chat API adds a
                few tokens per message.
              </p>

              <figure className="tpl-fig tpl-tokfig">
                  <div className="tpl-tokfig__head">
                    <p className="tpl-figlabel"><b>Table 1</b>{mode === 'text' ? 'What this text costs on each model' : 'What the workload costs on each model'}</p>
                    <fieldset className="mib-orderby">
                      <legend className="mib-orderby__label">Ordered by</legend>
                      <Segmented name="tko-t" value={sort} onChange={setSort} legend="Ordered by"
                                 options={[['name', 'Name'], ['cost', mode === 'text' ? `Lowest ${direction} rate` : 'Lowest monthly cost']]} />
                    </fieldset>
                  </div>
                  <div className="mb-tok__bar">
                    <div className="mib-search mb-tok__search" data-filled={query ? '' : undefined}>
                      <svg className="mib-search__icon" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
                        <circle cx="7.5" cy="7.5" r="5" /><path d="M11.5 11.5 16 16" />
                      </svg>
                      <label className="mib-sr-only" htmlFor="tq-t">Search models</label>
                      <input className="mib-search__input" id="tq-t" type="search" value={query} placeholder="Search models"
                             onChange={(e) => setQuery(e.target.value)} autoComplete="off" spellCheck="false" />
                    </div>
                    {mode === 'text' && (
                      <label className="mib-check">
                        <input className="mib-check__input" type="checkbox" checked={fitsOnly} disabled={!tokens}
                               onChange={() => setFitsOnly((v) => !v)} />
                        <span className="mib-check__box" aria-hidden="true" />
                        <span className="mib-check__text">Only where it fits</span>
                      </label>
                    )}
                  </div>
                  {mode === 'workload' ? (
                    <WorkloadTable models={models} wl={wl} encodingNameFor={tok?.encodingNameFor} query={query} sort={sort} />
                  ) : (
                  <>
                  {fitsOnly && tokens > 0 && (hidden.over + hidden.unknown) > 0 && (
                    <p className="tpl-panelnote">
                      Hiding {hidden.over + hidden.unknown}: {hidden.over} this text is too long for
                      {hidden.unknown ? `, and ${hidden.unknown} that publish no ${limitWord}, so whether it fits is unknown` : ''}.
                    </p>
                  )}
                  <div className="tpl-tablewrap">
                    <table className="mib-table tpl-toktable">
                      <thead>
                        <tr>
                          <th scope="col">Model</th>
                          <th scope="col">Fits?</th>
                          <th scope="col" className="is-num">{direction === 'output' ? 'Output' : 'Input'} · 1M</th>
                          <th scope="col" className="is-num">1 call</th>
                          <th scope="col" className="is-num">{fmtInt(calls)} {calls === 1 ? 'call' : 'calls'}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {shown.map((r) => (
                          <tr key={r.id}>
                            <th scope="row">
                              <Link to={modelHref(r.mvId)}>{r.name}</Link>
                              <small>{r.provider || 'provider not recorded'}</small>
                            </th>
                            <Fit fit={r.fit} what={limitWord} />
                            <td className="is-num">{fmtPrice(r.rate)}</td>
                            <Cost row={r} value={r.one} />
                            <Cost row={r} value={r.many} strong />
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {visible.length === 0 && (
                      <p className="mb-tool__empty">
                        {query ? `No priced model matches “${query}”.`
                          : fitsOnly ? 'This text fits no priced model.' : 'No model in the registry publishes a rate.'}
                      </p>
                    )}
                  </div>
                  </>
                  )}
                  <figcaption className="tpl-caption">
                    List prices per 1M tokens{priceDay ? `, latest change recorded ${priceDay}` : ''}.
                    {mode === 'text' ? ' No caching or batch discount applied.' : ' Cached reads at the published cached-read rate; no batch discount.'}
                    {' '}Tokens counted with {ENCODING}; a row marked ≈ is an estimate.
                  </figcaption>
                </figure>
              {mode === 'text' && visible.length > FIRST_ROWS && (
                <div className="mib-showmore">
                  <span className="mib-showmore__status" aria-live="polite">Showing {fmtInt(shown.length)} of {fmtInt(visible.length)} models</span>
                  <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setShowAll((v) => !v)}>
                    {showAll ? `Show the first ${FIRST_ROWS}` : `Show all ${fmtInt(visible.length)} models`}
                  </button>
                </div>
              )}

              {mode === 'text' && rows.unpriced.length > 0 && (
                <details className="mib-details mb-tok__unpriced">
                  <summary>
                    <span className="mib-details__num">?</span>
                    <span>{rows.unpriced.length} {rows.unpriced.length === 1 ? 'model publishes' : 'models publish'} no {direction} rate</span>
                  </summary>
                  <div className="mib-details__body">
                    <p className="mb-tok__note">
                      Not free, and not left out: these have no per-token {direction} rate in the registry,
                      so this text cannot be priced on them. A router bills at the rate of whichever
                      model it picks; an image, video or speech model is priced per image, second or character.
                    </p>
                    <p className="mb-tok__list">
                      {rows.unpriced.map((r, i) => (
                        <span key={r.id}>{i ? ', ' : ''}<Link to={modelHref(r.mvId)}>{r.name}</Link></span>
                      ))}
                    </p>
                  </div>
                </details>
              )}

              {/* AFTER THE WHOLE RESULT (writing handover, 2026-12-22, 6I;
                  Parvathi, #830 review): below the table, its pager and the
                  unpriced list, so it never reads as part of them. Kite Pulse
                  estimates cost per tool, by person, project and model
                  (overview §2), so the line says "estimates", as it does. */}
              <KitePulseRoute>
                {mode === 'text' ? 'This prices one prompt.' : 'This prices one workload.'} Kite Pulse estimates what AI coding costs across your team.
              </KitePulseRoute>
            </>
          )}
        </section>
      </div>
    </div>
  )
}
