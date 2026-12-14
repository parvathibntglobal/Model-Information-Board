import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { evidencePath, fmtCtx, fmtDate, fmtUnitUsd, fmtUsd, modelPagePath } from '../catalog/format'
import { MODEL_TYPES, typeLabel } from '../catalog/types'
import FeedLink from '../components/FeedLink'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import shelfArt from '../design/art/models-shelf.svg.html?raw'
import '../design/listing.css'

/**
 * ONE TYPE OF MODEL (/ai-models/<type>, ?provider=<id>) ON THE TEAM'S LIBRARY
 * (anooj, 2026-12-14; local draft). T12 (handover batch 03) draws the page:
 * masthead with the shelf plate, the type chips, the provider cloud, then the
 * models as the library's records.
 *
 * WHAT IS LISTED is unchanged from the board's page (2026-10-14): the models
 * engineers have reported on, most distinct people first - a COUNT, shown on
 * every record beside the order it makes (rule 3). The others of this type are
 * counted and one click away, so the shorter list is never read as all of them.
 *
 * NOT DRAWN: the template's split bar (working / mixed / problems / neutral by
 * person). The catalogue carries no such split per model, and a bar without
 * its counts would be a number we do not have. The record says how many people
 * reported, and links to their reports.
 */

// Each type's series colour, written out so every custom property is literal.
const DOT = {
  text: 'var(--series-text)',
  image: 'var(--series-image)',
  video: 'var(--series-video)',
  speech: 'var(--series-speech)',
  audio: 'var(--series-audio)',
  transcription: 'var(--series-transcription)',
  decisions: 'var(--series-decision)',
}
const FEATURED = 3

/** NO PRICE IS INVENTED (rule 6): an unpublished price says so, a free model says free. */
function price(m, side) {
  if (m.price_state === 'free') return 'Free'
  const v = side === 'in' ? m.price_in : m.price_out
  if (m.price_state === 'not_published' || v == null) return 'No price listed'
  return fmtUsd(v)
}

const initials = (name) => name.split(/[\s.]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('')

function Record({ m, type, providerName, rank }) {
  const reads = m.inputs.filter((i) => i !== 'text')
  const reports = `${m.voices} ${m.voices === 1 ? 'person' : 'people'} reporting`
  return (
    <>
      <article className="mib-record">
        <p className="mib-record__no"><span>{m.id}</span></p>
        <h3 className="mib-record__name"><Link to={modelPagePath(m.id)}>{m.name}</Link></h3>
        <p className="mib-record__by">
          by {providerName}{' '}
          {m.types.map((t) => <span key={t} className="mib-modality" style={{ '--_c': DOT[t] }}>{typeLabel(t)}</span>)}
          {m.listed_at && <span className="mib-masthead__dateline tpl-listed">Listed <time dateTime={m.listed_at}>{fmtDate(m.listed_at)}</time></span>}
        </p>
        <dl className="mib-record__figs">
          <div className="mib-leader"><dt className="mib-leader__label">Input · 1M</dt><dd className="mib-leader__value">{price(m, 'in')}</dd></div>
          <div className="mib-leader"><dt className="mib-leader__label">Output · 1M</dt><dd className="mib-leader__value">{price(m, 'out')}</dd></div>
          <div className="mib-leader"><dt className="mib-leader__label">Context</dt><dd className="mib-leader__value">{m.context ? fmtCtx(m.context) : 'Not stated'}</dd></div>
          {m.type_price && (
            <div className="mib-leader"><dt className="mib-leader__label">{m.type_price.label} · 1M</dt><dd className="mib-leader__value">{fmtUsd(m.type_price.usd_per_million)}</dd></div>
          )}
          {!m.type_price && m.unit_price && (
            // ONE figure - the base one - and its source; the model's page lists the tiers.
            <div className="mib-leader" title={`LiteLLM's community list, host ${m.unit_price.source_key}, read ${m.unit_price.retrieved_at}`}>
              <dt className="mib-leader__label">{m.unit_price.figures[0].label} (LiteLLM)</dt>
              <dd className="mib-leader__value">{fmtUnitUsd(m.unit_price.figures[0].usd)}</dd>
            </div>
          )}
        </dl>
        <div className="mib-record__status">
          <span className="mib-evidence mib-evidence--checked">
            <span className="mib-evidence__glyph" aria-hidden="true">✓</span>
            <FeedLink to={evidencePath(m.id)} className="mib-evidence__text"
                      title={`Read the ${m.reports} ${m.reports === 1 ? 'report' : 'reports'} behind this count`}
                      fallback={<span className="mib-evidence__text">{reports}</span>}>
              {reports}
            </FeedLink>
          </span>
        </div>
        <p className="tpl-reads">
          {reads.length ? `Also reads ${reads.join(', ')}` : 'Reads text only'} · writes {m.outputs.join(', ') || typeLabel(type).toLowerCase()}
        </p>
      </article>
      {rank != null && (
        <p className="mib-note mib-note--inline">
          <span className="mib-note__label">#{rank} by people reporting</span>
          {m.voices} {m.voices === 1 ? 'person' : 'people'} · {m.reports} {m.reports === 1 ? 'report' : 'reports'}
        </p>
      )}
    </>
  )
}

export default function TypeListing({ view, names, type }) {
  const [sp, setSp] = useSearchParams()
  const provider = sp.get('provider') || ''
  const label = typeLabel(type)
  const all = useMemo(() => view.models.filter((m) => m.types.includes(type)), [view, type])
  const voiced = useMemo(() => all.filter((m) => m.voices > 0), [all])
  // A provider chip may stand for several provider ids (Meta: `meta`, `meta-llama`).
  const providers = useMemo(() => {
    const n = {}
    for (const m of voiced) n[m.provider] = (n[m.provider] || 0) + 1
    return view.providers
      .map((p) => ({ ...p, shown: p.ids.reduce((t, i) => t + (n[i] || 0), 0) }))
      .filter((p) => p.shown)
      .sort((a, b) => b.shown - a.shown || a.name.localeCompare(b.name))
  }, [view, voiced])
  const providersOfType = useMemo(() => new Set(all.map((m) => m.provider)), [all])
  const chosen = view.providers.find((p) => p.id === provider)
  const listed = (chosen ? voiced.filter((m) => chosen.ids.includes(m.provider)) : voiced)
    .slice().sort((a, b) => b.voices - a.voices || b.reports - a.reports || a.name.localeCompare(b.name))
  const setProvider = (id) => {
    const next = new URLSearchParams(sp)
    if (id) next.set('provider', id); else next.delete('provider')
    setSp(next, { replace: true })
  }
  const top = listed[0]
  const tie = top && listed[1] && listed[1].voices === top.voices
  const cheapest = listed.filter((m) => m.price_out > 0).sort((a, b) => a.price_out - b.price_out)[0]
  const provCount = view.providers.filter((p) => p.ids.some((i) => providersOfType.has(i))).length
  const read = view.polled_at ? fmtDate(view.polled_at.slice(0, 10)) : 'date not recorded'

  return (
    <div className="mb-listing">
      <section className="tpl-mx tpl-mx--listing" aria-labelledby="h1-xt">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                {chosen
                  ? <><li><Link to={`/ai-models/${type}`}>{label}</Link></li><li><span aria-current="page">{chosen.name}</span></li></>
                  : <li><span aria-current="page">{label}</span></li>}
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-xt">
              <span className="mib-underline mib-underline--ink">{chosen ? `${chosen.name} ${label.toLowerCase()} models` : `${label} models`}</span>
            </h1>
            <p className="tpl-mx__meta">{all.length} {label.toLowerCase()} models listed · {voiced.length} with engineer reports · {provCount} providers · prices read {read}</p>
            <p className="tpl-mx__lead">
              {voiced.length
                ? `${label} AI models engineers have reported on, by provider, with price and context window.`
                : `No ${label.toLowerCase()} AI model has an engineer report yet. The ${all.length} listed are in the catalogue, with price and context window.`}
              {top && <> <span className="mib-highlight">{tie ? `${top.name} and ${listed[1].name} are the most reported` : `${top.name} is the most reported`}</span>, at {top.voices} {top.voices === 1 ? 'person' : 'people'}{tie ? ' each' : ''}</>}
              {cheapest && <>; the cheapest output above $0 among them is {cheapest.name} at <span className="mib-circle">{fmtUsd(cheapest.price_out)}</span> per 1M tokens</>}
              {top && '.'}
            </p>
            <nav className="tpl-seglinks" aria-label={`${label} models: views`}>
              <ul>
                <li><Link className="tpl-seglinks__a" to="/ai-models">All models</Link></li>
                <li><Link className="tpl-seglinks__a" to="/ai-models/latest">Latest AI model releases</Link></li>
                <li><Link className="tpl-seglinks__a" to="/compare">AI model comparison</Link></li>
                <li><Link className="tpl-seglinks__a" to="/evidence">Evidence feed</Link></li>
              </ul>
            </nav>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={shelfArt} tone="t2" small num="Plate 1"
                   caption={`The shelf. ${all.length} ${label.toLowerCase()} models on it, from ${provCount} providers; ${voiced.length} with engineer reports.`} />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Order</span>
              Most engineer voices first, counted by person: someone who posted about a model several times counts once.
            </p>
            <p className="mib-note">
              <span className="mib-note__label">Prices</span>
              Per 1M tokens, as each provider lists them on OpenRouter. &ldquo;No price listed&rdquo; means none is published, not free.
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-listing">
        <nav aria-label="Model types">
          <ul className="tpl-types">
            <li>
              <Link className="mib-chip mib-chip--sm tpl-type" to="/ai-models">
                All types <span className="mib-chip__count">{view.voiced}</span>
              </Link>
            </li>
            {MODEL_TYPES.map((t) => {
              const n = view.types_voiced?.[t.key] || 0
              const inner = <><span className="mib-chip__dot" style={{ '--_dot': DOT[t.key] }} aria-hidden="true" />{t.label} <span className="mib-chip__count">{n}</span></>
              return (
                <li key={t.key}>
                  {n
                    ? <Link className="mib-chip mib-chip--sm tpl-type" to={`/ai-models/${t.key}`} aria-current={t.key === type ? 'page' : undefined}>{inner}</Link>
                    : (
                      <span className="mib-chip mib-chip--sm tpl-type is-none" aria-disabled="true" title={`No ${t.label.toLowerCase()} model has an engineer report yet`}>
                        {inner}<span className="mib-sr-only"> (no engineer reports yet)</span>
                      </span>
                    )}
                </li>
              )
            })}
          </ul>
        </nav>

        {providers.length > 0 && (
          <div>
            <p className="tpl-provs__k">{providers.length} providers with engineer reports on {label.toLowerCase()} models</p>
            <ul className="tpl-provs__cloud" aria-label="Filter by provider">
              {providers.map((p) => (
                <li key={p.id}>
                  <button type="button" className="mib-chip mib-chip--sm tpl-prov" aria-pressed={provider === p.id}
                          title={p.ids.length > 1 ? `OpenRouter ids: ${p.ids.join(', ')}` : undefined}
                          onClick={() => setProvider(provider === p.id ? '' : p.id)}>
                    <span className="tpl-prov__i" aria-hidden="true">{initials(p.name)}</span>{p.name} <span className="mib-chip__count">{p.shown}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="tpl-listing__head">
          <Eyebrow num={1} label="The listing" count={listed.length} />
          <h2 className="tpl-listing__h2"><span className="tpl-tabno">Table 1</span>{chosen ? `${chosen.name} ${label.toLowerCase()} models` : `${label} models`}, by people reporting</h2>
          <p className="tpl-listing__count" role="status">{listed.length} of {voiced.length} models, most engineer voices first</p>
        </div>
        <div className="mib-active" data-empty={chosen ? undefined : ''}>
          <span className="mib-active__label">Showing</span>
          <div className="mib-chip-group" role="list" aria-label="Active filters">
            {chosen && (
              <span className="mib-chip mib-chip--removable mib-chip--sm" role="listitem">
                Provider: {chosen.name}
                <button type="button" className="mib-chip__remove" aria-label={`Remove provider ${chosen.name}`} onClick={() => setProvider('')}>×</button>
              </span>
            )}
          </div>
          <span className="mib-active__none">
            {/* AN UNKNOWN PROVIDER SAYS SO (rule 12): an old or mistyped link
                would otherwise show every provider as if it had worked. */}
            {provider && !chosen ? `every provider: no provider “${provider}” on this list` : 'every provider'}
          </span>
          <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mib-active__clear" onClick={() => setProvider('')}>Clear all</button>
        </div>

        {listed.length ? (
          <ul className="mib-records mib-records--adapt tpl-listing__cards">
            {listed.map((m, i) => (
              <li key={m.id} className={!chosen && i < FEATURED ? 'is-feature' : undefined}>
                <Record m={m} type={type} providerName={names[m.provider] || m.provider} rank={!chosen && i < FEATURED ? i + 1 : null} />
              </li>
            ))}
          </ul>
        ) : (
          <div className="mib-empty mib-empty--inline">
            <p className="mib-empty__kicker">Empty drawer</p>
            <p className="mib-empty__title">No {label.toLowerCase()} model {chosen ? `from ${chosen.name} ` : ''}has an engineer report yet.</p>
            <p className="mib-empty__text">Nobody reporting is not a verdict on these models: they are listed in the catalogue with their prices.</p>
            {chosen && (
              <div className="mib-empty__actions">
                <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => setProvider('')}>Every provider</button>
              </div>
            )}
          </div>
        )}

        <p className="tpl-tabcap">
          <b>Table 1</b>
          {voiced.length
            ? `These are the ${voiced.length} ${label.toLowerCase()} models engineers have reported on. OpenRouter lists ${all.length - voiced.length} more with no engineer report yet; they are in `
            : `OpenRouter lists ${all.length} ${label.toLowerCase()} ${all.length === 1 ? 'model' : 'models'}, none with an engineer report yet; they are in `} <Link to="/ai-models#s6-h">the catalogue on the Models page</Link> and each has its own page.
          Listed by <a href="https://openrouter.ai/models" target="_blank" rel="noreferrer">OpenRouter</a>, read {read}; prices are its list prices.
          People count what engineers posted publicly, from every source this site reads.
        </p>
      </div>
    </div>
  )
}
