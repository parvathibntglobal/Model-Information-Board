import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { approvedUpdates, assistantsPage, benchmarkAxes, modelCatalog, modelPath, modelsHubBenchmarkReports, modelsHubGrid, modelsHubJobs, modelsHubMap, modelsHubReleases } from '../api'
import { modelPagePath } from '../catalog/format'
import Freshness from '../components/Freshness'
import { Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import useChapterSpy from '../design/kit/useChapterSpy'
import shelfArt from '../design/art/models-shelf.svg.html?raw'
import HubTools from '../models/HubTools'
import Catalogue from '../models/hub/Catalogue'
import BesideReports from '../models/hub/BesideReports'
import CategoryGrid from '../models/hub/CategoryGrid'
import Leaders, { nameOf } from '../models/hub/Leaders'
import ModelsMap from '../models/hub/ModelsMap'
import Releases from '../models/hub/Releases'
import Scatter from '../models/hub/Scatter'
import { useHead } from '../seo/head'
import { modelsHub } from '../seo/pages'
import { labelNow } from '../models/updateLabel'
import '../design/hub.css'

/**
 * THE MODELS HUB (/ai-models) ON THE TEAM'S LIBRARY (anooj, 2026-12-14; local
 * draft). T03 (handover batch 03) draws the page: masthead with the shelf
 * plate, a chapter strip, then
 *
 *   01 leaders       most reported · cheapest output · largest context, per type
 *   02 what changed  launches, retirements, benchmark results a person approved
 *   03 tools         the calculators and the picker, answered in place
 *   04 price/score   output price against ONE named benchmark, one board at a time
 *   05 jobs          each job's leading models in the board's own order, and the
 *                    assistants - the board's content the template has no slot for
 *   06 catalogue     every model, filterable, with a compare tray
 *   (later: the category grid, a benchmark beside reports, and the map -
 *   models, assistants and coding tools in one counts table, #798)
 *
 * RULE 3 HOLDS: no blended score anywhere. Figures are counts (people,
 * reports), measured values (price, context) or a benchmark as its source
 * prints it, beside its source. Every threshold comes from
 * contract/models_hub.yaml through the API (rule 12: none defaulted here).
 */

function useAll() {
  const [s, setS] = useState({ catalog: null, jobs: null, grid: null, beside: null, axes: null, updates: null, assistants: null, map: null, releases: null, errors: {} })
  useEffect(() => {
    let live = true
    const take = (key, p) => p.then((v) => { if (live) setS((o) => ({ ...o, [key]: v })) })
      .catch((e) => { if (live) setS((o) => ({ ...o, errors: { ...o.errors, [key]: e } })) })
    take('catalog', modelCatalog())
    take('jobs', modelsHubJobs())
    take('grid', modelsHubGrid())
    take('beside', modelsHubBenchmarkReports())
    take('axes', benchmarkAxes())
    take('updates', approvedUpdates())
    take('assistants', assistantsPage())
    take('map', modelsHubMap())
    take('releases', modelsHubReleases())
    return () => { live = false }
  }, [])
  return s
}

// UTC, as every other date on the site (web/src/dates.js, 2026-12-07).
const time = (iso) => (iso
  ? `${new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })} UTC`
  : 'date not recorded')
const short = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')

// The library's stamp for each kind of update, with the template's glyph.
const STAMP = {
  retiring: ['mib-stamp--retiring', '↓'],
  launch: ['mib-stamp--launch', '↑'],
  roundup: ['mib-stamp--roundup', '≡'],
  benchmark: ['mib-stamp--benchmark', '◇'],
}

const CHAPTERS = [
  ['s1-h', 'Leaders'],
  ['s2-h', 'What changed'],
  ['tools', 'Tools'],
  ['s4-h', 'Price against a benchmark'],
  ['s5-h', 'Best for a job'],
  ['sg-h', 'Reports by category'],
  ['sb-h', 'A benchmark beside reports'],
  ['sm-h', 'The map'],
  ['s6-h', 'The catalogue'],
]

function Changed({ changes, releases, catalog, releasesError }) {
  // The note leads with a retirement still to come, never one already done.
  const retiring = changes.find((u) => u.kind === 'retiring' && u.upcoming)
  return (
    <section className="tpl-sec tpl-sec--tight" aria-labelledby="s2-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={2} label="What changed" />
          <h2 className="tpl-h2" id="s2-h">Launches, retirements and new scores</h2>
        </header>
        {retiring && (
          <p className="mib-note mib-note--left">
            <span className="mib-note__label">Retiring first</span>{retiring.headline}
          </p>
        )}
      </div>
      <div>
        {changes.length > 0 && <>
        <ul className="mib-stories mib-stories--list tpl-changed__list">
          {changes.map((u) => {
            const [cls, glyph] = u.upcoming ? ['mib-stamp--upcoming', '→'] : STAMP[u.kind] || STAMP.roundup
            return (
              <li key={u.key}>
                <article className="mib-story mib-story--item">
                  <p className="mib-story__meta">
                    <span className={`mib-stamp ${cls} mib-stamp--sm mib-stamp--flat`}>
                      <span className="mib-stamp__glyph" aria-hidden="true">{glyph}</span>{labelNow(u)}
                    </span>
                    {u.date && <time dateTime={u.date}>{short(u.date)}</time>}
                  </p>
                  <h3 className="mib-story__title">
                    {u.models?.length === 1 ? <Link to={modelPagePath(u.models[0])}>{u.headline}</Link> : u.headline}
                  </h3>
                  {u.detail && <p className="mib-story__by">{u.detail}</p>}
                </article>
              </li>
            )
          })}
        </ul>
        <p className="tpl-changed__all">
          <Link className="mib-link mib-link--mono" to="/ai-news-headlines?tab=models">
            <span className="mib-link__text">All updates</span>
            <span className="mib-link__arrow" aria-hidden="true">→</span>
          </Link>
        </p>
        </>}
        {/* Phase 5 part C (#798): every release date, newest first, the undated named. */}
        <Releases releases={releases} catalog={catalog} error={releasesError} />
      </div>
    </section>
  )
}

/** Each job's leading models in the board's order, with the split counts the
 *  order was read from; and the assistants, most reported first. */
function JobsAndAssistants({ jobs, assistants, errors }) {
  const [key, setKey] = useState(null)
  const list = jobs?.jobs || []
  const job = list.find((j) => j.slug === key) || list[0]
  return (
    <section className="tpl-sec" aria-labelledby="s5-h">
      <div className="tpl-sec__head">
        <header className="tpl-chapter__head">
          <Eyebrow num={5} label="Best for a job" />
          <h2 className="tpl-h2" id="s5-h">Who engineers report doing the work</h2>
          <p className="tpl-dek">In the board&apos;s order for each job, with the counts beside every model.</p>
        </header>
      </div>
      <div className="mb-hub__two">
        <div>
          {errors.jobs ? <p className="mb-hub__wait">The jobs couldn&apos;t be loaded.</p>
            : !jobs ? <p className="mb-hub__wait" role="status">Loading jobs…</p> : !job ? <p className="mb-hub__wait">No job has enough reports yet.</p> : (
            <>
              <div className="mib-chip-group" role="group" aria-label="Jobs">
                {list.map((j) => (
                  <button key={j.slug} type="button" className="mib-chip mib-chip--sm" aria-pressed={j.slug === job.slug} onClick={() => setKey(j.slug)}>
                    {j.name} <span className="mib-chip__count">{j.voices}</span>
                  </button>
                ))}
              </div>
              <div className="mib-table-scroll mb-hub__jobs" role="region" aria-label={`Models for ${job.name}`} tabIndex={0}>
                <table className="mib-table">
                  <thead>
                    <tr>
                      <th scope="col">Model</th>
                      <th scope="col" className="is-num">Working<small className="mib-th__unit">reports</small></th>
                      <th scope="col" className="is-num">Problems<small className="mib-th__unit">reports</small></th>
                      <th scope="col" className="is-num">Neither<small className="mib-th__unit">reports</small></th>
                      <th scope="col" className="is-num">Engineers<small className="mib-th__unit">people</small></th>
                    </tr>
                  </thead>
                  <tbody>
                    {job.models.map((m) => (
                      <tr key={m.id}>
                        <th scope="row"><Link to={modelPagePath(m.id)}>{nameOf(m)}</Link></th>
                        <td className="is-num">{m.split.positive}</td>
                        <td className="is-num">{m.split.negative}</td>
                        <td className="is-num">{m.split.neutral}</td>
                        <td className="is-num">{m.voices}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="tpl-panelnote">
                {job.voices} people reported on {job.name.toLowerCase()} across {job.models_total} models. Models with at least one report of it
                working come first, ordered by how consistently reports say it works; then the rest.{' '}
                <Link className="mib-link mib-link--quiet" to={`/best-ai-model/${encodeURIComponent(job.slug)}`}>
                  <span className="mib-link__text">Pick a model for this job</span><span className="mib-link__arrow" aria-hidden="true">→</span>
                </Link>
              </p>
              <Freshness />
            </>
          )}
        </div>
        <div>
          <h3 className="mb-hub__h3">Assistants and coding agents</h3>
          {errors.assistants ? <p className="mb-hub__wait">The assistants couldn&apos;t be loaded.</p>
            : !assistants ? <p className="mb-hub__wait" role="status">Loading assistants…</p> : (
            <div className="mb-hub__asst">
              {assistants.groups.map((g) => (
                <div key={g.key}>
                  <h4 className="mb-hub__h4">{g.title}</h4>
                  <ul>
                    {[...g.assistants].sort((a, b) => (b.people || 0) - (a.people || 0)).slice(0, 4).map((a) => (
                      <li key={a.id} className="mib-leader mib-leader--tight">
                        <Link className="mib-leader__label" to={`/ai-assistants/${modelPath(a.canonical_id)}`}>{a.name}</Link>
                        <span className="mib-leader__value">{a.people ? `${a.people} people` : 'no reports yet'}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              <Link className="mib-link mib-link--mono" to="/ai-assistants">
                <span className="mib-link__text">All assistants</span><span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

export default function ModelsHub() {
  useHead(modelsHub())
  const { catalog, jobs, grid, beside, axes, updates, assistants, map, releases, errors } = useAll()
  // A LINK TO A SECTION LANDS ON IT (2026-11-30): /tools forwards to #tools, and
  // the section exists only once the catalogue has loaded, so scroll then.
  const { hash } = useLocation()
  useEffect(() => {
    if (!catalog || !hash) return
    document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ block: 'start' })
  }, [catalog, hash])
  const [params, setParams] = useSearchParams()
  const type = params.get('type') || 'text'
  const setType = useCallback((t) => setParams(t === 'text' ? {} : { type: t }, { replace: true }), [setParams])
  const rules = jobs?.rules
  useChapterSpy('.mb-hub .tpl-strip', catalog ? CHAPTERS.map((c) => c[0]) : [])

  // The catalogue names a provider by id; the list of providers names it.
  const providerName = useMemo(() => {
    const byId = new Map()
    for (const p of catalog?.providers || []) for (const id of p.ids) byId.set(id, p.name)
    return (id) => byId.get(id) || id
  }, [catalog])
  const changes = useMemo(() => (updates?.updates || []).slice()
    .sort((a, b) => Number(b.upcoming) - Number(a.upcoming) || (b.date || '').localeCompare(a.date || ''))
    .slice(0, rules?.changelog_max || 0), [updates, rules])

  return (
    <div className="mb-hub">
      <section className="tpl-mx tpl-mx--hub" aria-labelledby="h1-h">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/">Home</Link></li>
                <li><span aria-current="page">Models</span></li>
              </ol>
            </nav>
            {/* TITLED, NOT NAMED (writing handover, 2026-12-22, 1C), and each count
                said once in words (1D): the total here, the reported ones in the
                lead. The figures box below shows both as figures. */}
            <h1 className="tpl-mx__title" id="h1-h">
              Compare {catalog ? `${catalog.listed} ` : ''}<span className="mib-underline mib-underline--ink">AI models</span> by price, benchmarks and engineer reports
            </h1>
            {catalog && (
              <>
                <p className="tpl-mx__meta">Prices read {time(catalog.polled_at)}</p>
                <p className="tpl-mx__lead">
                  {/* A noun before the figure (Parvathi, #834 review): "431 have
                      reports" after the h1 left the number with nothing to count. */}
                  Of these, <span className="mib-highlight">{catalog.voiced} {catalog.voiced === 1 ? 'has' : 'have'} reports from engineers</span>, counted by person.
                  Compare them by job, price and benchmark below; a model with no reports yet is listed with its price and specs.
                </p>
                <dl className="mib-databox mib-databox--compact tpl-hub__figs" style={{ '--_min': '150px' }}>
                  <div className="mib-databox__item">
                    <dt>Models listed</dt>
                    <dd className="mib-databox__value">{catalog.listed}</dd>
                    <dd className="mib-databox__sub">the whole catalogue</dd>
                  </div>
                  <div className="mib-databox__item">
                    <dt>With engineer reports</dt>
                    <dd className="mib-databox__value">{catalog.voiced}</dd>
                    <dd className="mib-databox__sub">counted by person</dd>
                  </div>
                  <div className="mib-databox__item">
                    <dt>Providers</dt>
                    <dd className="mib-databox__value">{(catalog.providers || []).length}</dd>
                    <dd className="mib-databox__sub">with at least one model listed</dd>
                  </div>
                </dl>
              </>
            )}
            {errors.catalog && <p className="tpl-mx__meta" role="alert">The models couldn&apos;t be loaded: {errors.catalog.message}</p>}
            {!catalog && !errors.catalog && <p className="tpl-mx__meta" role="status">Loading models…</p>}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={shelfArt} num="Plate 1"
                   caption="The shelf." />
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Read this way</span>
              Prices and specs are as each provider lists them. Engineer counts are people, not posts.
              No reports yet means nobody has written about it, not that it is bad.
            </p>
          </aside>
        </div>
      </section>

      {catalog && (
        <div className="tpl-wrap">
          <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Chapters of this page">
            <p className="mib-rail__title">On this page</p>
            <ol>
              {CHAPTERS.map(([id, label], i) => (
                <li key={id}><a href={`#${id}`}><span className="mib-rail__num">{String(i + 1).padStart(2, '0')}</span>{label}</a></li>
              ))}
            </ol>
          </nav>

          {rules ? <Leaders catalog={catalog} rules={rules} type={type} setType={setType} providerName={providerName} />
            : <p className="mb-hub__wait" role="status">{errors.jobs ? 'The leaders couldn’t be loaded.' : 'Loading leaders…'}</p>}

          <Changed changes={changes} releases={releases} catalog={catalog} releasesError={errors.releases} />

          {/* THE TOOLS, IN PLACE (2026-11-30): each a short form of a full tool. */}
          <section id="tools" className="tpl-sec v2-panel mib-tearband mib-tearband--both mb-hub__anchor" aria-labelledby="s3-h">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={3} label="Tools" />
                <h2 className="tpl-h2" id="s3-h">Three questions, answered in place</h2>
                <p className="tpl-dek">Each tool is a short form of a full tool, one link away.</p>
              </header>
            </div>
            <HubTools catalog={catalog} jobs={jobs} />
          </section>

          {errors.axes ? <p className="mb-hub__wait">The benchmark values couldn&apos;t be loaded.</p>
            : !axes || !rules ? <p className="mb-hub__wait" role="status">Loading benchmark values…</p>
              : <Scatter axes={axes} catalog={catalog} minValues={rules.scatter_min_values} />}

          {/* THE EVIDENCE FEED LIVES ON EACH MODEL'S PAGE (anooj, 2026-11-30):
              one place per piece of data, so not here too. */}
          <JobsAndAssistants jobs={jobs} assistants={assistants} errors={errors} />

          <CategoryGrid grid={grid} error={errors.grid} />

          <BesideReports axes={axes} beside={beside} catalog={catalog} error={errors.axes || errors.beside} />

          {/* Phase 6 part E (#798, Option A): one counts table of models, assistants and coding tools. */}
          <ModelsMap map={map} catalog={catalog} error={errors.map} />

          <div className="mib-tear mib-tearband tpl-tear" aria-hidden="true" />

          <Catalogue catalog={catalog} providerName={providerName} />
        </div>
      )}
    </div>
  )
}
