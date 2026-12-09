import { Fragment, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { comparePath } from './path'
import { ago, day, releasedOn, short, tokens, usd } from './facts'

/**
 * THE COMPARISON'S SECTIONS (feat/models-pages, 2026-12-01), laid out the way
 * llm-stats.com lays out one pair: a "how they differ" card, a sticky section
 * bar, an at-a-glance table, then one section per kind of fact, an FAQ and
 * more comparisons. What this board does NOT copy, and why, is in
 * compare/facts.js: no overall score, no "Best" badge, no ratio, no "choose X".
 *
 * Each model keeps one colour everywhere on the page (`s1`..`s3`, the
 * validated series palette, tokens.css), and is ALSO named in every row, so
 * identity is never colour alone.
 */

const dotClass = (i) => `cp-dot s${i + 1}`

/** The sticky bar of section links; marks the section in view. */
export function SectionNav({ sections }) {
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
    <nav className="cp-tabs" aria-label="Sections of this comparison">
      <div className="shell cp-tabs-in">
        {sections.map((s) => (
          <a key={s.id} href={`#${s.id}`} className={`cp-tab${on === s.id ? ' on' : ''}`}>{s.label}</a>
        ))}
      </div>
    </nav>
  )
}

/** A section with its heading and one line saying what it holds. */
export function Section({ id, title, note, children }) {
  return (
    <section id={id} className="cp-sec">
      <h2 className="cp-h2">{title}</h2>
      {note && <p className="cp-note">{note}</p>}
      {children}
    </section>
  )
}

/** HOW THEY DIFFER: the opening facts and, per model, what only it has. */
export function Apart({ lede, apart }) {
  return (
    <div className="cp-apart" style={{ '--n': apart.length }}>
      <div className="cp-apart-main">
        <h2 className="cp-h2">How they differ</h2>
        <p className="cp-apart-lede">{lede}</p>
        <p className="cp-fine">
          Facts from each provider&apos;s listing, the leaderboards this board reads, and engineers&apos; reports.
          No overall winner is picked: which matters depends on your work.
        </p>
      </div>
      {apart.map((a, i) => (
        <div key={a.id} className="cp-apart-card">
          <h3 className="cp-apart-h"><i className={dotClass(i)} aria-hidden="true" />Where {a.name} differs</h3>
          {a.points.length ? (
            <ul className="cp-apart-list">{a.points.map((p) => <li key={p}>{p}</li>)}</ul>
          ) : (
            <p className="cp-fine">No published figure here sets it apart from the {apart.length === 2 ? 'other' : 'others'}.</p>
          )}
        </div>
      ))}
    </div>
  )
}

/** The model names as a header row with their colour dots. */
function NamesRow({ models, listings, first = '' }) {
  return (
    <div className="cp-tr cp-th">
      <span>{first}</span>
      {models.map((m, i) => (
        <span key={m.model_version_id} className="cp-who">
          <i className={dotClass(i)} aria-hidden="true" />
          <span>
            <b>{short(m.display_name)}</b>
            <small>{listings[i]?.provider_name || m.provider}</small>
          </span>
        </span>
      ))}
    </div>
  )
}

function Row({ label, sub, cells, models }) {
  return (
    <div className="cp-tr">
      <span className="cp-rl">{label}{sub && <small>{sub}</small>}</span>
      {cells.map((c, i) => (
        <span key={models[i].model_version_id} className="cp-td">
          <span className="cp-td-name">{short(models[i].display_name)}</span>
          {c == null ? <span className="cp-none">Not published</span> : c}
        </span>
      ))}
    </div>
  )
}

/**
 * AT A GLANCE: the rows most readers came for, grouped. Every cell is a
 * count or a published figure; NONE is highlighted - the reader compares
 * along the row (tests/test_category_scores.py refuses a marked winner).
 */
export function Glance({ models, listings, shared, now }) {
  const n = models.length
  const sided = (m) => (m.reported?.categories || []).filter((c) => c.state === 'scored').length
  const pol = (m) => m.reported?.polarity || {}
  return (
    <div className="cp-table" style={{ '--n': n }}>
      <NamesRow models={models} listings={listings} />
      <div className="cp-group">What engineers report</div>
      <Row label="Engineers reporting" sub="different people" models={models}
           cells={listings.map((l) => (l ? <span className="tnum">{l.voices || 0}</span> : null))} />
      <Row label="Reports" sub="posts they wrote" models={models}
           cells={models.map((m) => <span className="tnum">{pol(m).documents ?? pol(m).entries ?? 0}</span>)} />
      <Row label="Categories scored" sub="of the eight, from those reports" models={models}
           cells={models.map((m) => <span className="tnum">{sided(m)} of {(m.reported?.categories || []).length}</span>)} />
      <div className="cp-group">Benchmarks</div>
      <Row label="Published scores" sub="on the leaderboards this board reads" models={models}
           cells={shared.counts.map((c) => <span className="tnum">{c}</span>)} />
      <Row label="Shared" sub="same benchmark, same leaderboard" models={models}
           cells={models.map(() => <span className="tnum">{shared.rows.length}</span>)} />
      <div className="cp-group">Price and limits <span className="cp-group-note">the provider&apos;s listing, not measured here</span></div>
      <Row label="Input price" sub="per 1M tokens" models={models} cells={models.map((m) => usd(m.advertised?.price_in))} />
      <Row label="Output price" sub="per 1M tokens" models={models} cells={models.map((m) => usd(m.advertised?.price_out))} />
      <Row label="Context window" sub="tokens" models={models} cells={models.map((m) => tokens(m.advertised?.context))} />
      <Row label="Max output" sub="tokens" models={models} cells={models.map((m) => tokens(m.advertised?.max_output_tokens))} />
      <div className="cp-group">Release</div>
      <Row label="Released" models={models}
           cells={listings.map((l) => (releasedOn(l) ? <>{day(releasedOn(l))}<small className="cp-sub">{ago(releasedOn(l), now)}</small></> : null))} />
    </div>
  )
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
      <p className="cp-fine">
        No benchmark has a published score for {models.length === 2 ? 'both' : 'all of them'} on the same leaderboard.{' '}
        {shared.counts.map((c, i) => `${names[i]}: ${c} published`).join(' · ')}.{' '}
        <Link to="/ai-benchmarks">Every benchmark →</Link>
      </p>
    )
  }
  let section = null
  return (
    <>
      <p className="cp-fine">
        {shared.counts.map((c, i) => `${c} published for ${names[i]}`).join(' · ')} · <b>{shared.rows.length} shared</b>.
        A score from a named setting (for example a higher reasoning effort) says so beside it.
      </p>
      <div className="cp-table" style={{ '--n': models.length }}>
        <NamesRow models={models} listings={listings} first="Benchmark · leaderboard" />
        {shared.rows.map((r) => {
          const head = r.section !== section ? (section = r.section) : null
          return (
            <Fragment key={r.key}>
              {head && <div className="cp-group">{head}</div>}
              <div className="cp-tr">
                <span className="cp-rl">
                  {r.label}
                  <small>
                    {r.url ? <a href={r.url} target="_blank" rel="noopener noreferrer">{r.source}</a> : r.source}
                    {r.better === 'lower' ? ' · lower is better' : ''}
                  </small>
                </span>
                {r.values.map((v, i) => (
                  <span key={models[i].model_version_id} className="cp-td">
                    <span className="cp-td-name">{names[i]}</span>
                    <span className="tnum">{v.display}</span>
                    {v.setting && <small className="cp-sub">{v.setting}</small>}
                  </span>
                ))}
              </div>
            </Fragment>
          )
        })}
      </div>
      <p className="cp-fine">Each leaderboard&apos;s full order, and every other benchmark: <Link to="/ai-benchmarks">AI benchmarks →</Link></p>
    </>
  )
}

const INPUTS = [['text', 'Text'], ['image', 'Images'], ['file', 'Files (PDF and others)'], ['audio', 'Audio'], ['video', 'Video']]
/** What each model takes in and gives back (tool calling, vision, structured
 *  output and caching are in "Every listed spec", from the registry). */
export function Inputs({ models, listings }) {
  // A modality absent from a listing is "not listed", never "No" (rule 6):
  // the listing is the provider's, and it may simply not say.
  const has = (list, k) => (list == null ? null : list.includes(k) ? 'Yes' : <span className="cp-none">Not listed</span>)
  const feat = (l, k) => (l?.features?.[k] == null ? null : l.features[k] ? 'Yes' : 'No')
  return (
    <div className="cp-table" style={{ '--n': models.length }}>
      <NamesRow models={models} listings={listings} />
      <div className="cp-group">Takes in</div>
      {INPUTS.map(([k, label]) => (
        <Row key={k} label={label} models={models} cells={listings.map((l) => has(l?.inputs, k))} />
      ))}
      <div className="cp-group">Gives back</div>
      {INPUTS.filter(([k]) => k !== 'file').map(([k, label]) => (
        <Row key={`o-${k}`} label={label} models={models} cells={listings.map((l) => has(l?.outputs, k))} />
      ))}
      <Row label="Reasoning" sub="a thinking mode, as listed" models={models} cells={listings.map((l) => feat(l, 'reasoning'))} />
    </div>
  )
}

/** Release, listing and knowledge cutoff, each as published or "not published". */
export function Release({ models, listings, now }) {
  const lc = (l) => l?.lifecycle || {}
  return (
    <div className="cp-table" style={{ '--n': models.length }}>
      <NamesRow models={models} listings={listings} />
      <Row label="Released" models={models}
           cells={listings.map((l) => (releasedOn(l) ? <>{day(releasedOn(l))}<small className="cp-sub">{ago(releasedOn(l), now)}</small></> : null))} />
      <Row label="Listed on OpenRouter" models={models} cells={listings.map((l) => day(l?.listed_at))} />
      <Row label="Knowledge cutoff" sub="when its training data ends" models={models}
           cells={listings.map((l) => (lc(l).knowledge_cutoff ? day(lc(l).knowledge_cutoff) : null))} />
      <Row label="Newer from the same provider" models={models}
           cells={listings.map((l) => ((lc(l).newer_from_provider || []).length
             ? <span>{lc(l).newer_from_provider.slice(0, 2).map((x) => x.name || x.id || x).join(', ')}</span>
             : (l ? 'None listed' : null)))} />
    </div>
  )
}

/** The FAQ (compare/facts.js `faq`), open by default so a reader and a crawler both see the answers. */
export function Faq({ items }) {
  return (
    <div className="cp-faq">
      {items.map((it) => (
        <details key={it.q} className="cp-faq-item" open>
          <summary><h3 className="cp-faq-q">{it.q}</h3></summary>
          <p className="cp-faq-a">{it.a}</p>
        </details>
      ))}
    </div>
  )
}

/** MORE COMPARISONS, one list per model on the page (compare/facts.js `relatedTo`). */
export function Related({ models, lists }) {
  return (
    <div className="cp-related">
      {models.map((m, i) => (
        <div key={m.model_version_id} className="cp-related-col">
          <h3 className="cp-apart-h"><i className={dotClass(i)} aria-hidden="true" />More {short(m.display_name)} comparisons</h3>
          <ul className="cp-related-list">
            {(lists[i] || []).map((o) => (
              <li key={o.id}>
                <Link to={comparePath([m.canonical_id || m.model_version_id, o.id])}>
                  {short(m.display_name)} vs {o.name}
                </Link>
              </li>
            ))}
            {!(lists[i] || []).length && <li className="cp-fine">No other model of its type has engineer reports yet.</li>}
          </ul>
        </div>
      ))}
    </div>
  )
}
