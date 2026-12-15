import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { comparePath } from './path'
import { ago, day, releasedOn, short, tokens, usd } from './facts'

/**
 * THE COMPARISON'S SECTIONS (feat/models-pages, 2026-12-01), in the design
 * library's markup since 2026-12-11 (template T05, "Compare detail": the
 * versus header, "How they differ", a section strip, one chapter per kind of
 * fact, an FAQ and more comparisons). What this board does NOT do, and why,
 * is in compare/facts.js: no overall score, no "Best" badge, no ratio, no
 * "choose X".
 *
 * Each model keeps one letter everywhere on the page (the library's A / B / C
 * markers), and is ALSO named in every row and column, so identity is never
 * the marker alone.
 */

const LETTERS = ['a', 'b', 'c']

/** A model's letter mark (A, B, C), the same on every part of the page. */
export function Marker({ i, size }) {
  const l = LETTERS[i] || 'c'
  return (
    <span className={`mib-marker mib-marker--${l}${size ? ` mib-marker--${size}` : ''}`} aria-hidden="true">
      {l.toUpperCase()}
    </span>
  )
}

/** The strip of section links, with each model's letter; marks the section in view. */
export function SectionNav({ sections, names }) {
  const [on, setOn] = useState(sections[0]?.id)
  useEffect(() => {
    const els = sections.map((s) => document.getElementById(s.id)).filter(Boolean)
    if (!els.length || typeof IntersectionObserver === 'undefined') return undefined
    const io = new IntersectionObserver((entries) => {
      const seen = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
      if (seen[0]) setOn(seen[0].target.id)
    }, { rootMargin: '-120px 0px -60% 0px' })
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [sections])
  return (
    <div className="tpl-cmpnav">
      <nav className="mib-rail mib-rail--strip" aria-label="Sections of this comparison">
        <p className="mib-rail__title">On this page</p>
        <ol>
          {sections.map((s, i) => (
            <li key={s.id}>
              <a href={`#${s.id}`} aria-current={on === s.id ? 'location' : undefined}>
                <span className="mib-rail__num">§{i + 1}</span>{s.label}
              </a>
            </li>
          ))}
        </ol>
      </nav>
      <p className="tpl-cmpnav__key" aria-hidden="true">
        {names.map((n, i) => <Fragment key={n + i}><Marker i={i} size="sm" />{n} </Fragment>)}
      </p>
    </div>
  )
}

/** One chapter: its number and short name, a heading, one line saying what it holds. */
export function Section({ id, num, label, title, note, wide = false, children }) {
  return (
    <section id={id} className={`tpl-chapter tpl-cmp__sec${wide ? ' tpl-cmp__sec--wide' : ''}`} aria-labelledby={`h-${id}`}>
      <header className="tpl-chapter__head">
        {label && (
          <p className="mib-eyebrow mib-eyebrow--section">
            {num != null && <span className="mib-eyebrow__num">§{num}</span>}{label}
          </p>
        )}
        <h2 className="tpl-h2" id={`h-${id}`}>{title}</h2>
        {note && <p className="tpl-dek">{note}</p>}
      </header>
      {children}
    </section>
  )
}

/** A torn-paper break between groups of chapters. */
export function Tear() {
  return <div className="mib-tear mib-tearband tpl-tear" aria-hidden="true" />
}

/** HOW THEY DIFFER: the opening facts and, per model, what only it has. */
export function Apart({ lede, apart }) {
  return (
    <section className="tpl-howdiffer" aria-labelledby="cp-differ">
      <div className="tpl-howdiffer__lead">
        <p className="tpl-kicker">How they differ</p>
        <h2 className="tpl-h2" id="cp-differ">What sets each one apart</h2>
        <p>{lede}</p>
        <p className="tpl-caption">
          Facts from each provider&apos;s listing, the leaderboards this board reads, and engineers&apos; reports.
          No overall winner is picked: which matters depends on your work.
        </p>
      </div>
      <div className="tpl-differs mb-differs" style={{ '--n': apart.length }}>
        {apart.map((a, i) => (
          <section key={a.id} className="tpl-differs__col" aria-labelledby={`cp-df-${i}`}>
            <h3 className="tpl-differs__head" id={`cp-df-${i}`}><Marker i={i} />Where {a.name} differs</h3>
            {a.points.length ? (
              <ul>
                {a.points.map((p) => (
                  <li key={p} className="tpl-differs__item">
                    <span className="tpl-differs__glyph" aria-hidden="true">–</span>
                    <span>{p}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="tpl-caption">No published figure here sets it apart from the {apart.length === 2 ? 'other' : 'others'}.</p>
            )}
          </section>
        ))}
      </div>
    </section>
  )
}

/** A value the provider or the board does not have: said, never drawn as zero (rule 6). */
const NONE = <span className="mb-none">Not published</span>

/**
 * A comparison table in the library's style: models across the top, facts
 * down the side. `rows` are `{ group, note }` group headings or
 * `{ label, sub, cells }` rows, one cell per model (null: not published).
 */
function PairTable({ models, listings = [], first = '', label, rows }) {
  return (
    <div className="mib-table-scroll" role="region" aria-label={label} tabIndex={0}>
      <table className="mib-table mb-pairtable">
        <thead>
          <tr>
            <th scope="col">{first}</th>
            {models.map((m, i) => (
              <th key={m.model_version_id} scope="col">
                <span className="tpl-spine__who"><Marker i={i} /><b>{short(m.display_name)}</b></span>
                <small className="mb-who-by">{listings[i]?.provider_name || m.provider}</small>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (r.group ? (
            <tr key={`g-${r.group}`} className="mib-table__grouprow">
              <th scope="colgroup" colSpan={models.length + 1}>{r.group}{r.note && <small>{r.note}</small>}</th>
            </tr>
          ) : (
            <tr key={r.key || r.label}>
              <th scope="row">{r.label}{r.sub && <small className="mb-row-sub">{r.sub}</small>}</th>
              {r.cells.map((c, i) => (
                <td key={models[i].model_version_id}>{c == null ? NONE : c}</td>
              ))}
            </tr>
          )))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * TWO MODELS: the library's spine. Each row puts the two values either side
 * of what is compared. `differs` is code comparing the two printed values,
 * nothing more: it marks a row where they are not the same, never which is
 * better (tests/test_category_scores.py refuses a marked winner).
 */
function Spine({ models, rows }) {
  const [onlyDiffer, setOnlyDiffer] = useState(false)
  const names = models.map((m) => short(m.display_name))
  const shown = rows.filter((r) => r.group || !onlyDiffer || r.differs)
  const hidden = rows.filter((r) => !r.group).length - shown.filter((r) => !r.group).length
  return (
    <div className="tpl-spinewrap">
      <div className="mib-compare__bar">
        <label className="mib-check" style={{ display: 'inline-grid' }}>
          <input className="mib-check__input" type="checkbox" checked={onlyDiffer}
                 onChange={(e) => setOnlyDiffer(e.target.checked)} />
          <span className="mib-check__box" aria-hidden="true" />
          <span className="mib-check__text">Only show where they differ</span>
        </label>
        <p className="mib-compare__status" aria-live="polite">
          {onlyDiffer ? (hidden ? `${hidden} rows where they are the same are hidden.` : 'They differ on every row.') : ''}
        </p>
      </div>
      <table className="mib-table tpl-spine" aria-label={`At a glance: ${names.join(' versus ')}`}>
        <thead>
          <tr>
            <th scope="col" className="tpl-spine__a"><span className="tpl-spine__who"><Marker i={0} size="lg" /><b>{names[0]}</b></span></th>
            <th scope="col" className="tpl-spine__label">Compared</th>
            <th scope="col" className="tpl-spine__b"><span className="tpl-spine__who"><Marker i={1} size="lg" /><b>{names[1]}</b></span></th>
          </tr>
        </thead>
        <tbody>
          {shown.map((r) => (r.group ? (
            <tr key={`g-${r.group}`} className="mib-table__grouprow">
              <th scope="colgroup" colSpan={3}>{r.group}{r.note && <small>{r.note}</small>}</th>
            </tr>
          ) : (
            <tr key={r.label} data-differs={r.differs ? '' : undefined}>
              <td className="tpl-spine__a"><span className="tpl-spine__val">{r.cells[0] == null ? NONE : r.cells[0]}</span></td>
              <th scope="row" className="tpl-spine__label">
                {r.label}
                {r.differs && <span className="tpl-spine__ne" aria-hidden="true">≠</span>}
                {r.sub && <small>{r.sub}</small>}
                {r.differs && <span className="mib-sr-only"> — the two differ</span>}
              </th>
              <td className="tpl-spine__b"><span className="tpl-spine__val">{r.cells[1] == null ? NONE : r.cells[1]}</span></td>
            </tr>
          )))}
        </tbody>
      </table>
    </div>
  )
}

/** Mark a row whose printed values are not all the same (`keys`: what is printed, as text). */
const row = (label, sub, cells, keys) => ({
  label, sub, cells, differs: keys ? new Set(keys.map((k) => (k == null ? '' : String(k)))).size > 1 : false,
})

/**
 * AT A GLANCE: the rows most readers came for, grouped. Every cell is a
 * count or a published figure; NONE is highlighted - the reader compares
 * along the row (tests/test_category_scores.py refuses a marked winner).
 */
export function Glance({ models, listings, shared, now }) {
  const sided = (m) => (m.reported?.categories || []).filter((c) => c.state === 'scored').length
  const pol = (m) => m.reported?.polarity || {}
  const voices = listings.map((l) => (l ? l.voices || 0 : null))
  const reports = models.map((m) => pol(m).documents ?? pol(m).entries ?? 0)
  const scored = models.map((m) => `${sided(m)} of ${(m.reported?.categories || []).length}`)
  const rel = listings.map((l) => releasedOn(l))
  const n = (v) => (v == null ? null : <span className="tnum">{v}</span>)
  const rows = [
    { group: 'What engineers report' },
    row('Engineers reporting', 'different people', voices.map(n), voices),
    row('Reports', 'posts they wrote', reports.map(n), reports),
    row('Categories scored', 'of the eight, from those reports', scored.map(n), scored),
    { group: 'Benchmarks' },
    row('Published scores', 'on the leaderboards this board reads', shared.counts.map(n), shared.counts),
    row('Shared', 'same benchmark, same leaderboard', models.map(() => n(shared.rows.length)), null),
    { group: 'Price and limits', note: "the provider's listing, not measured here" },
    row('Input price', 'per 1M tokens', models.map((m) => usd(m.advertised?.price_in)), models.map((m) => m.advertised?.price_in)),
    row('Output price', 'per 1M tokens', models.map((m) => usd(m.advertised?.price_out)), models.map((m) => m.advertised?.price_out)),
    row('Context window', 'tokens', models.map((m) => tokens(m.advertised?.context)), models.map((m) => m.advertised?.context)),
    row('Max output', 'tokens', models.map((m) => tokens(m.advertised?.max_output_tokens)), models.map((m) => m.advertised?.max_output_tokens)),
    { group: 'Release' },
    row('Released', null, rel.map((d) => (d ? <>{day(d)}<small className="mb-row-sub">{ago(d, now)}</small></> : null)), rel),
  ]
  if (models.length === 2) return <Spine models={models} rows={rows} />
  return <PairTable models={models} listings={listings} label="At a glance" rows={rows} />
}

/**
 * THE BENCHMARKS BOTH HAVE (compare/facts.js `sharedBenchmarks`): each score as
 * its leaderboard prints it, the leaderboard named and linked. No rank of
 * ours, no win count: two harnesses' numbers are only comparable on one board,
 * and even there the board's own order is on /ai-benchmarks.
 */
export function SharedBenchmarks({ models, listings = [], shared }) {
  const names = models.map((m) => short(m.display_name))
  if (!shared.rows.length) {
    return (
      <p className="tpl-caption">
        No benchmark has a published score for {models.length === 2 ? 'both' : 'all of them'} on the same leaderboard.{' '}
        {shared.counts.map((c, i) => `${names[i]}: ${c} published`).join(' · ')}.{' '}
        <Link to="/ai-benchmarks">Every benchmark →</Link>
      </p>
    )
  }
  let section = null
  const rows = []
  for (const r of shared.rows) {
    if (r.section !== section) { section = r.section; rows.push({ group: section }) }
    rows.push({
      key: r.key,
      label: r.label,
      sub: <>{r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.source}</a> : r.source}{r.better === 'lower' ? ' · lower is better' : ''}</>,
      cells: r.values.map((v) => <><span className="tnum">{v.display}</span>{v.setting && <small className="mb-row-sub">{v.setting}</small>}</>),
    })
  }
  return (
    <>
      <p className="tpl-caption">
        {shared.counts.map((c, i) => `${c} published for ${names[i]}`).join(' · ')} · <b>{shared.rows.length} shared</b>.
        A score from a named setting (for example a higher reasoning effort) says so beside it.
      </p>
      <PairTable models={models} listings={listings} first="Benchmark · leaderboard" label="Published benchmark scores" rows={rows} />
      <p className="tpl-caption">Each leaderboard&apos;s full order, and every other benchmark: <Link to="/ai-benchmarks">AI benchmarks →</Link></p>
    </>
  )
}

const INPUTS = [['text', 'Text'], ['image', 'Images'], ['file', 'Files (PDF and others)'], ['audio', 'Audio'], ['video', 'Video']]
/** What each model takes in and gives back (tool calling, vision, structured
 *  output and caching are in "Every listed spec", from the registry). */
export function Inputs({ models, listings }) {
  // A modality absent from a listing is "not listed", never "No" (rule 6):
  // the listing is the provider's, and it may simply not say.
  const has = (list, k) => (list == null ? null : list.includes(k) ? 'Yes' : <span className="mb-none">Not listed</span>)
  const feat = (l, k) => (l?.features?.[k] == null ? null : l.features[k] ? 'Yes' : 'No')
  const rows = [
    { group: 'Takes in' },
    ...INPUTS.map(([k, label]) => ({ key: `i-${k}`, label, cells: listings.map((l) => has(l?.inputs, k)) })),
    { group: 'Gives back' },
    ...INPUTS.filter(([k]) => k !== 'file').map(([k, label]) => ({ key: `o-${k}`, label, cells: listings.map((l) => has(l?.outputs, k)) })),
    { label: 'Reasoning', sub: 'a thinking mode, as listed', cells: listings.map((l) => feat(l, 'reasoning')) },
  ]
  return <PairTable models={models} listings={listings} label="Inputs and outputs" rows={rows} />
}

/** Release, listing and knowledge cutoff, each as published or "not published". */
export function Release({ models, listings, now }) {
  const lc = (l) => l?.lifecycle || {}
  const rows = [
    { label: 'Released', cells: listings.map((l) => (releasedOn(l) ? <>{day(releasedOn(l))}<small className="mb-row-sub">{ago(releasedOn(l), now)}</small></> : null)) },
    { label: 'Listed on OpenRouter', cells: listings.map((l) => day(l?.listed_at)) },
    { label: 'Knowledge cutoff', sub: 'when its training data ends', cells: listings.map((l) => (lc(l).knowledge_cutoff ? day(lc(l).knowledge_cutoff) : null)) },
    {
      label: 'Newer from the same provider',
      cells: listings.map((l) => ((lc(l).newer_from_provider || []).length
        ? <span>{lc(l).newer_from_provider.slice(0, 2).map((x) => x.name || x.id || x).join(', ')}</span>
        : (l ? 'None listed' : null))),
    },
  ]
  return <PairTable models={models} listings={listings} label="Release and knowledge cutoff" rows={rows} />
}

/** The FAQ (compare/facts.js `faq`), open by default so a reader and a crawler both see the answers. */
export function Faq({ items }) {
  return (
    <div className="tpl-faq">
      {items.map((it, i) => (
        <details key={it.q} className="mib-details" open>
          <summary>
            <span className="mib-details__num">Q{i + 1}</span>
            <h3 className="mb-faq-q">{it.q}</h3>
          </summary>
          <div className="mib-details__body"><p>{it.a}</p></div>
        </details>
      ))}
    </div>
  )
}

/** MORE COMPARISONS, one list per model on the page (compare/facts.js `relatedTo`). */
export function Related({ models, lists }) {
  return (
    <div className="tpl-morecmp">
      {models.map((m, i) => (
        <nav key={m.model_version_id} className="mib-related" aria-label={`With ${short(m.display_name)}`}>
          <h3 className="mib-related__title">More {short(m.display_name)} comparisons</h3>
          <ol className="mib-related__list">
            {(lists[i] || []).map((o) => (
              <li key={o.id}>
                <Link className="mib-related__item" to={comparePath([m.canonical_id || m.model_version_id, o.id])}>
                  <b>{short(m.display_name)} vs {o.name}</b>
                </Link>
              </li>
            ))}
            {!(lists[i] || []).length && <li className="tpl-caption">No other model of its type has engineer reports yet.</li>}
          </ol>
        </nav>
      ))}
    </div>
  )
}
