import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { assistantsPage, assistantDetail, modelPath, BoardUnreadable } from '../api'
import { Badge, Notice, Unreadable } from '../components/ui'
import { useHead } from '../seo/head'
import { assistantsPage as assistantsHead } from '../seo/pages'
import { fmtDayUtc } from '../dates'
import NotFound from '../components/NotFound'
import { Posted, PolarityChip, SourceLine } from '../evidence/parts'
import '../styles/evidence.css'
import '../styles/models-pages.css'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import benchArt from '../design/art/tools-assistants.svg.html?raw'
import '../design/tools.css'

/**
 * AI ASSISTANTS (/ai-assistants) ON THE TEAM'S LIBRARY (anooj, 2026-12-15;
 * local draft). T02's assistants page (handover batch 05) draws it: the tool
 * masthead with the bench plate, §1 what counts, §2 the assistants in three
 * tabs, one per group of contract/assistant_groups.yaml. An assistant's own
 * page (Detail, below) is T08 and not ported yet: it keeps the board's styles.
 *
 * THE LIST IS COUNTS ONLY: people and reports, no quote, link, handle or
 * platform name. NOTHING IS A SCORE OR A RANK: a card is two counts, the order
 * of a group is the contract file's, a comparison cell is three counts.
 *
 * NOT DRAWN: T02's working / mixed / problems bar on each card. The payload
 * carries no such split per assistant, only per job in the comparison table,
 * and a bar without its counts would be a number we do not have.
 *
 * SILENCE IS NOT CRITICISM (rule 4): an assistant nobody has reported on is
 * named, never a card of zeros, and in one of three lines because they are
 * different absences: "No reports yet" (searched, nobody reported), "Search
 * starting" (added, first search not finished - #634 review) and "Not tracked
 * yet" (we don't search for it - a gap in our coverage). T02 gives each a
 * stamped card; a group of 31 with 23 untracked would then be mostly stamps,
 * so the board's lines are kept, each under its stamp. A member the registry
 * does not hold yet is COUNTED, never dropped (rule 6).
 *
 * AN ASSISTANT'S OWN PAGE ALSO SHOWS THE REPORTS BEHIND ITS JOBS AND PROBLEMS,
 * as judge/assistants.py sends them under the publication rules: a verified
 * quote with its platform and a link for most sources; Reddit and X ONLY as the
 * platform's own embed, loaded when the reader clicks (evidence/parts.jsx
 * SourceLine, the evidence feed's); a withheld source is not shown and is
 * counted ("N reports from sources we don't show publicly"). No paraphrase yet.
 */

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
const idPath = (canonical) => `/ai-assistants/${modelPath(canonical)}`
const SHOWN = 3

function Tags({ tags }) {
  if (!tags || !tags.length) return null
  return <>{tags.map((t) => <Badge key={t.key} tone="info">{t.label}</Badge>)}</>
}

function NoReports({ state }) {
  if (state === 'not_tracked') {
    return <p className="dim as-empty">Not tracked yet: we don&apos;t search for this assistant yet, so nothing has been counted. That&apos;s a gap in our coverage, not a judgement on the assistant.</p>
  }
  if (state === 'search_starting') {
    return <p className="dim as-empty">Search starting: we&apos;ve added this assistant to our search, and the first search hasn&apos;t finished yet, so nothing has been counted. That&apos;s not a judgement on the assistant.</p>
  }
  return <p className="dim as-empty">No reports yet: we&apos;ve searched for this assistant, and nobody has reported on it so far. That&apos;s an absence, not a judgement on the assistant.</p>
}

// The three absences, each with its stamp and its words.
const SILENT = [
  ['no_reports', 'No reports yet', 'neutral', 'We’ve searched for these, and nobody has reported on them so far. That’s an absence, not a judgement on these assistants.'],
  ['search_starting', 'Search starting', 'upcoming', 'We’ve added these to our search, and the first search hasn’t finished yet, so nothing has been counted. That’s not a judgement on these assistants.'],
  ['not_tracked', 'Not tracked yet', 'neutral', 'We don’t search for these yet, so nothing has been counted. That’s a gap in our coverage, not a judgement on these assistants.'],
]
const STAMP_CLASS = { neutral: 'mib-stamp mib-stamp--neutral mib-stamp--sm', upcoming: 'mib-stamp mib-stamp--upcoming mib-stamp--sm' }

function Card({ a }) {
  return (
    <article className="tpl-acard">
      <p className="tpl-acard__maker">
        {a.provider || 'maker not recorded'}
        {(a.tags || []).map((t) => <span key={t.key} className="tpl-sample-tag mb-as__tag">{t.label}</span>)}
      </p>
      <h3 className="tpl-acard__name"><Link to={idPath(a.canonical_id)}>{a.name}</Link></h3>
      {a.top_jobs.length > 0 && (
        <p className="tpl-acard__desc">Most discussed: {a.top_jobs.map((j) => `${j.name} (${plural(j.people, 'person', 'people')})`).join(', ')}</p>
      )}
      <div className="tpl-acard__ev">
        <p className="tpl-acard__n"><b>{a.people}</b> {a.people === 1 ? 'person' : 'people'} reporting</p>
        <p className="tpl-acard__split">{plural(a.reports, 'report')}{a.newest && <> · newest {fmtDayUtc(a.newest)}</>}</p>
      </div>
    </article>
  )
}

function Silent({ list, label, tone, note }) {
  if (!list.length) return null
  return (
    <div className="mb-as__silent">
      <p className="mb-as__silent-k">
        <span className={STAMP_CLASS[tone]}><span className="mib-stamp__glyph" aria-hidden="true">–</span>{label}</span>
        <span className="mb-as__silent-n">{list.length}</span>
      </p>
      <p className="mb-as__silent-names">
        {list.map((a, i) => <span key={a.canonical_id}>{i > 0 && ', '}<Link to={idPath(a.canonical_id)}>{a.name}</Link></span>)}
      </p>
      <p className="tpl-acard__none">{note}</p>
    </div>
  )
}

/** One comparison cell: three counts, never a share or a score. */
function Cell({ c }) {
  if (!c || !c.reports) return <span className="tpl-pencil">no reports</span>
  return (
    <span className="mib-tricount" role="group" aria-label={`${c.working} working, ${c.neutral} neutral, ${c.problems} problems`}>
      <span className="mib-tricount__item mib-tribar__key--working"><span aria-hidden="true">▲</span>{c.working}</span>
      <span className="mib-tricount__item mib-tribar__key--neutral"><span aria-hidden="true">○</span>{c.neutral}</span>
      <span className="mib-tricount__item mib-tribar__key--problems"><span aria-hidden="true">▼</span>{c.problems}</span>
    </span>
  )
}

function Compare({ group, reported, n }) {
  if (!reported.length || !group.compare.length) return null
  return (
    <figure className="tpl-fig mb-as__compare">
      <p className="tpl-figlabel"><b>Table {n}</b>{group.title}: what reports say about each job</p>
      <div className="tpl-tablewrap">
        <table className="mib-table">
          <thead>
            <tr>
              <th scope="col">Assistant</th>
              {group.compare.map((r) => <th scope="col" key={`${r.kind}-${r.slug}`}>{r.name} <small>{r.kind}</small></th>)}
            </tr>
          </thead>
          <tbody>
            {reported.map((a) => (
              <tr key={a.canonical_id}>
                <th scope="row"><Link to={idPath(a.canonical_id)}>{a.name}</Link></th>
                {group.compare.map((r) => (
                  <td key={`${r.kind}-${r.slug}`}><Cell c={r.cells.find((c) => c.canonical_id === a.canonical_id)} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <figcaption className="tpl-caption">
        ▲ working, ○ neutral, ▼ problems: reports that say the job worked, was neutral, or had problems; one report can say more than one.
        Counts, not a ranking. Assistants with no reports aren&rsquo;t listed.
      </figcaption>
    </figure>
  )
}

function Group({ g, n }) {
  const reported = g.assistants.filter((a) => a.state === 'reports')
  return (
    <>
      <p className="mb-as__what">{g.what}</p>
      {reported.length > 0 && (
        <ul className="tpl-acards">{reported.map((a) => <li key={a.canonical_id}><Card a={a} /></li>)}</ul>
      )}
      {SILENT.map(([state, label, tone, note]) => (
        <Silent key={state} list={g.assistants.filter((a) => a.state === state)} label={label} tone={tone} note={note} />
      ))}
      {g.not_in_registry > 0 && (
        <p className="tpl-acard__none">
          {plural(g.not_in_registry, 'more assistant', 'more assistants')} in this group {g.not_in_registry === 1 ? 'isn’t' : 'aren’t'} in our registry yet.
        </p>
      )}
      <Compare group={g} reported={reported} n={n} />
    </>
  )
}

/** The UTC calendar day of an ISO time, as a day number; null when unreadable. */
function utcDay(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) / 86400000
}

/**
 * " (today)", " (N days ago)": UTC CALENDAR days, the same days `fmtDayUtc` prints
 * (#674 review). Counting 24-hour spans put "(today)" beside yesterday's date.
 */
function agoUtc(iso) {
  const then = utcDay(iso)
  if (then == null) return ''
  // At least 0: a server clock a few seconds ahead of the reader's across UTC
  // midnight would otherwise print "(-1 day ago)" (#674 review).
  const days = Math.max(0, utcDay(new Date().toISOString()) - then)
  return days === 0 ? ' (today)' : ` (${plural(days, 'day')} ago)`
}

/**
 * WHEN THE AGENTS WERE LAST FETCHED (#669 review, 2026-11-25). The agent fetch is
 * started by hand, so a page that has stopped getting reports would otherwise read
 * as a quiet one (rule 4). Switched off and never run are each said in words, never
 * shown as a date. THE NEWEST DATE IS NOT EVERY ASSISTANT'S DATE (#674 review): a
 * run can cover some agents only, so the line names how many of the tracked have a
 * fetch and, when they differ, the oldest of their dates beside the newest (rule 7).
 */
function agentFetchLine(f) {
  if (!f) return null
  if (f.state === 'off') return 'The agent fetch is switched off, so no new reports are being collected for these assistants.'
  if (f.state === 'never') return 'The agent fetch hasn’t completed a search yet, so any reports here come from other fetches.'
  const when = (iso) => `${fmtDayUtc(iso)}${agoUtc(iso)}`
  const who = f.fetched === f.tracked ? `all ${f.tracked} tracked assistants` : `${f.fetched} of the ${f.tracked} tracked assistants`
  const sameDay = utcDay(f.oldest_at) === utcDay(f.last_at)
  return (
    <>
      {sameDay
        ? <>The agent fetch last completed a search on {when(f.last_at)}, for {who}.</>
        : <>The agent fetch has completed a search for {who}: most recently on {when(f.last_at)}, and longest ago on {when(f.oldest_at)}.</>}
      {f.fetched < f.tracked && <> The others haven&rsquo;t been searched yet.</>}
      {' '}It is started by hand, so these dates can fall behind.
    </>
  )
}

function List() {
  const [state, setState] = useState({ data: null, err: null })
  const [params, setParams] = useSearchParams()
  useHead(assistantsHead())
  useEffect(() => {
    let alive = true
    assistantsPage()
      .then((d) => alive && setState({ data: d, err: null }))
      // An unreadable board says so in its own words (BoardUnreadable), as any refusal does.
      .catch((e) => alive && setState({ data: null, err: e instanceof BoardUnreadable ? `The board could not be read: ${e.message}` : e.message }))
    return () => { alive = false }
  }, [])
  const { data, err } = state
  const groups = data ? data.groups : []
  // An unknown ?group= opens the first group rather than an empty panel.
  const asked = params.get('group')
  const active = (groups.find((g) => g.key === asked) || groups[0] || {}).key
  const at = Math.max(0, groups.findIndex((g) => g.key === active))
  const shown = groups[at]
  const pick = (key) => {
    setParams(key === groups[0].key ? {} : { group: key }, { replace: true })
    document.getElementById(`at-a-${key}`)?.focus()
  }
  const move = (e, i) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    const to = e.key === 'Home' ? 0 : e.key === 'End' ? groups.length - 1 : step ? (i + step + groups.length) % groups.length : null
    if (to === null) return
    e.preventDefault()
    pick(groups[to].key)
  }

  // DISTINCT, by id: one assistant can sit in two groups.
  const everyone = [...new Map(groups.flatMap((g) => g.assistants).map((a) => [a.canonical_id || a.name, a])).values()]
  const withReports = everyone.filter((a) => a.state === 'reports')
  const untracked = everyone.filter((a) => a.state === 'not_tracked').length
  const most = Math.max(0, ...withReports.map((a) => a.people))
  const leaders = withReports.filter((a) => a.people === most)

  const lead = data && (
    <>
      The board lists {everyone.length} assistants in {plural(groups.length, 'group')}; {withReports.length} have reports.
      {leaders.length === 1 && <> {leaders[0].name} has the most, <span className="mib-circle">{plural(most, 'person', 'people')}</span></>}
      {leaders.length > 1 && <> {leaders.length} share the most, <span className="mib-circle">{plural(most, 'person', 'people')}</span> each</>}
      {untracked > 0
        ? <>{leaders.length ? ', and ' : ' '}<span className="mib-highlight">{untracked} {untracked === 1 ? 'is' : 'are'} not tracked yet</span>, which says nothing about how good they are.</>
        : leaders.length ? '.' : ''}
    </>
  )

  return (
    <div className="mb-tool mb-as">
      <ToolMast
        id="h1-a"
        current="/ai-assistants"
        title={['AI assistants', '']}
        meta={data ? `${plural(everyone.length, 'assistant')} · ${withReports.length} with reports · counted by person` : 'counted by person'}
        lead={lead || 'Assistants that work for you, with you, or code with you, and what people report about each.'}
        updated={data ? agentFetchLine(data.agent_fetch) : null}
        plate={{ svg: benchArt, caption: data ? `The bench. ${withReports.length} of ${everyone.length} assistants have reports; the rest still wait.` : 'The bench.' }}
        notes={[
          ['Not the model', 'An assistant is counted apart from the models it runs on: the same model can behave differently inside two products.'],
          ['Counts here, reports there', 'This page shows counts only; an assistant’s own page shows the reports behind them.'],
        ]}
      />

      <div className="tpl-wrap tpl-tools5">
        {!data && <p className="mb-as__wait" role={err ? 'alert' : 'status'}>{err || 'Loading the assistants…'}</p>}

        {data && (
          <>
            <section className="tpl-sec" aria-labelledby="h-a-1">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={1} label="What counts" />
                  <h2 className="tpl-h2" id="h-a-1">Assistants, apart from their models</h2>
                </header>
              </div>
              <div className="mib-prose tpl-aexplain">
                <p>
                  An AI assistant is a product built on one or more models: it adds memory, tools and a way of working. The board counts
                  what people report about the assistant itself, separately from the models underneath.
                </p>
                <p>{data.unit_note}</p>
                <p>Assistants are grouped by how they work: on your behalf in the background, inside a workspace, or building software for you.</p>
              </div>
            </section>

            <section className="tpl-sec" aria-labelledby="h-a-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="The assistants" count={everyone.length} />
                  <h2 className="tpl-h2" id="h-a-2">By how they work</h2>
                </header>
                <p className="mib-note mib-note--left">
                  <span className="mib-note__label">Group order</span>Within a group, assistants keep the order of our grouping file, never a ranking.
                </p>
              </div>
              <div className="mib-tabs">
                <div className="mib-tabs__list" role="tablist" aria-label="Kind of assistant">
                  {groups.map((g, i) => (
                    <button key={g.key} type="button" role="tab" className="mib-tab" id={`at-a-${g.key}`}
                            aria-selected={g.key === active} aria-controls="ap-a" tabIndex={g.key === active ? 0 : -1}
                            onClick={() => pick(g.key)} onKeyDown={(e) => move(e, i)}>
                      <span className="mib-tab__num">{String(i + 1).padStart(2, '0')}</span>
                      <span className="mib-tab__label">{g.title}</span>
                      <span className="mib-tab__count" title="with reports">{g.assistants.filter((a) => a.state === 'reports').length}</span>
                    </button>
                  ))}
                </div>
                <div className="mib-tabs__panel" role="tabpanel" id="ap-a" aria-labelledby={`at-a-${active}`} tabIndex={0} key={active}>
                  {shown && <Group g={shown} n={1} />}
                </div>
              </div>
            </section>

            {data.unclassified.length > 0 && (
              <section className="tpl-sec" aria-labelledby="h-a-3">
                <div className="tpl-sec__head">
                  <header className="tpl-chapter__head">
                    <Eyebrow num={3} label="Unsorted" count={data.unclassified.length} />
                    <h2 className="tpl-h2" id="h-a-3">Not sorted into a group yet</h2>
                  </header>
                </div>
                <p className="mb-as__what">We track these, but haven&rsquo;t placed them in a group, so none is guessed.</p>
                <ul className="mb-as__unsorted">
                  {data.unclassified.map((u) => <li key={u.canonical_id}>{u.name}{u.provider && <small> {u.provider}</small>}</li>)}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  )
}

/** The reports behind one job's or problem's counts: 3 at first, the rest on request. */
function Support({ ev }) {
  const [all, setAll] = useState(false)
  if (!ev) return null
  const list = all ? ev.items : ev.items.slice(0, SHOWN)
  return (
    <div className="stack stack-2 as-support">
      {list.map((it, i) => (
        <article className="ev-item" key={i}>
          <div className="ev-meta">
            <Posted at={it.posted_at} />
            <PolarityChip polarity={it.polarity} />
          </div>
          {it.text && <blockquote className="ev-text as-quote">{it.text}</blockquote>}
          <SourceLine source={it.source} />
        </article>
      ))}
      {ev.items.length > SHOWN && (
        <button type="button" className="btn btn-ghost" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show ${ev.items.length - SHOWN} more`}
        </button>
      )}
      {ev.omitted > 0 && (
        <p className="dim as-omitted">{plural(ev.omitted, 'report')} from sources we don&apos;t show publicly: counted above, not shown.</p>
      )}
      {ev.unlinked > 0 && (
        <p className="dim as-omitted">{plural(ev.unlinked, 'report')} with no link to the original: counted above, not shown, because we show a quote only with its link.</p>
      )}
    </div>
  )
}

function Rows({ rows, empty }) {
  if (!rows.length) return <p className="dim">{empty}</p>
  return (
    <div className="tablewrap">
      <table>
        <thead><tr><th scope="col">Name</th><th scope="col">People</th><th scope="col">Reports</th><th scope="col">Working</th><th scope="col">Neutral</th><th scope="col">Problems</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.slug}>
              <th scope="row">{r.name}</th>
              <td className="tnum">{r.people}</td>
              <td className="tnum">{r.reports}</td>
              <td className="tnum">{r.working}</td>
              <td className="tnum">{r.neutral}</td>
              <td className="tnum">{r.problems}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Detail({ id }) {
  const [state, setState] = useState({ data: null, err: null, unreadable: null, notFound: false })
  useHead(assistantsHead(state.data?.assistant?.name || null, id))
  useEffect(() => {
    let alive = true
    setState({ data: null, err: null, unreadable: null, notFound: false })
    assistantDetail(id)
      .then((d) => alive && setState({ data: d, err: null, unreadable: null, notFound: false }))
      .catch((e) => alive && setState({
        data: null,
        notFound: e.status === 404,
        err: e.status === 404 || e instanceof BoardUnreadable ? null : e.message,
        unreadable: e instanceof BoardUnreadable ? e.message : null,
      }))
    return () => { alive = false }
  }, [id])
  const { data, err, unreadable, notFound } = state
  if (notFound) return <NotFound />
  if (!data) {
    return (
      <div className="shell section-tight stack stack-4">
        {unreadable && <Unreadable detail={unreadable} />}
        {err && <Notice>{err}</Notice>}
        {!unreadable && !err && <p className="dim">Loading.</p>}
      </div>
    )
  }
  const a = data.assistant
  const e = data.evidence
  return (
    <div className="mx">
    {/* THE MODELS PAGES' MASTHEAD (feat/models-pages, 2026-11-30). */}
    <header className="mx-mast">
      <div className="shell mx-mast-row">
        <nav className="mx-trail" aria-label="Breadcrumb"><Link to="/ai-models">Models</Link> / <Link to="/ai-assistants">AI assistants</Link> /</nav>
        <h1 className="mx-name">{a.name}</h1>
        <span className="mx-mast-meta">
          {a.provider && <>{a.provider} · </>}{data.group.title}
          {data.freshness.updated_at && <> · updated {fmtDayUtc(data.freshness.updated_at)}</>}
          {data.freshness.newest_report_at && <> · newest report written {fmtDayUtc(data.freshness.newest_report_at)}</>}
        </span>
        <p className="mx-lede">{data.group.what}</p>
        <div className="as-tags"><Tags tags={data.tags} /></div>
      </div>
    </header>
    <div className="shell section-tight stack stack-4">

      {data.state !== 'reports' ? <NoReports state={data.state} /> : (
        <section className="stack stack-2">
          <h2>What was reported</h2>
          <p className="tnum">
            <b>{plural(e.people, 'person', 'people')}</b>, <b>{plural(e.reports, 'report')}</b>, from <b>{plural(e.platforms, 'platform')}</b>
            {e.newest && <span className="dim"> · newest report {fmtDayUtc(e.newest)}</span>}
          </p>
          <p className="dim">Each person is counted once, however often they posted; a report is one post or article. Platforms we don&apos;t name publicly aren&apos;t in the platform count.</p>
          <p className="dim">{data.quotes_note}</p>
        </section>
      )}

      {data.state === 'reports' && (
        <>
          <section className="stack stack-3">
            <h2>Best tasks</h2>
            <p className="dim">What people used it for, most people first. Each count is of reports that say it worked, was neutral, or had problems; the reports are listed below.</p>
            {data.best_for.length === 0 && <p className="dim">No jobs reported yet. That&apos;s a gap in what we&apos;ve collected, not a judgement on the assistant.</p>}
            {data.best_for.map((r) => (
              <article key={r.slug} className="card card-body stack stack-2">
                <h3>{r.name}</h3>
                <p className="tnum">
                  <b>{plural(r.people, 'person', 'people')}</b>, <b>{plural(r.reports, 'report')}</b>: {r.working} working, {r.neutral} neutral, {r.problems} problems
                </p>
                <Support ev={r.evidence} />
              </article>
            ))}
          </section>

          <section className="stack stack-3">
            <h2>Problems reported</h2>
            {data.problems.length > 0 ? (
              <>
                <p className="dim">Capabilities where at least {data.problems_min_people} different people reported problems.</p>
                {data.problems.map((p) => (
                  <article key={p.slug} className="card card-body stack stack-2">
                    <h3>{p.name}</h3>
                    <p className="tnum">
                      <b>{plural(p.people_with_problems, 'person', 'people')}</b> reported problems
                      {' '}({plural(p.people_it_works_for, 'person', 'people')} reported it working){p.latest && <span className="dim">, latest {fmtDayUtc(p.latest)}</span>}
                    </p>
                    <Support ev={p.evidence} />
                  </article>
                ))}
              </>
            ) : (
              <p className="dim">No capability has problems reported by {data.problems_min_people ?? 'enough'} or more people. That is a count against a threshold, not a clean bill of health.</p>
            )}
          </section>

          <section className="stack stack-2">
            <h2>Capabilities</h2>
            <Rows rows={data.capabilities} empty="No capabilities reported yet. That's a gap in what we've collected, not a judgement on the assistant." />
          </section>
        </>
      )}

      <section className="stack stack-2">
        <h2>How-to guides</h2>
        {data.guides.length > 0
          ? <ul>{data.guides.map((g) => <li key={g.path}><Link to={g.path}>{g.title}</Link></li>)}</ul>
          : <p className="dim">{data.guides_note}</p>}
      </section>

      <section className="stack stack-2">
        <h2>The full evidence</h2>
        <p className="dim">Signed in, you also see reports from sources we don&apos;t show publicly.</p>
        <p><Link to={`/models/${modelPath(a.canonical_id)}`} rel="nofollow">See the quoted evidence (sign-in required)</Link></p>
      </section>
    </div>
    </div>
  )
}

export default function Assistants() {
  const rest = useParams()['*'] || ''
  const id = rest.split('/').filter(Boolean).map(decodeURIComponent).join('/')
  return id ? <Detail id={id} /> : <List />
}
