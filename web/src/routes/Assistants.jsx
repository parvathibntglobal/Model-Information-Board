import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { assistantsPage, assistantDetail, modelPath, BoardUnreadable } from '../api'
import { useHead } from '../seo/head'
import { assistantsPage as assistantsHead } from '../seo/pages'
import { fmtDayUtc } from '../dates'
import NotFound from '../components/NotFound'
import KitePulseRoute, { KP_MAKER } from '../components/KitePulseRoute'
import { Posted, SourceLine } from '../evidence/parts'
import '../styles/evidence.css'
import { Art } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import { ToolMast } from '../design/kit/ToolMast'
import benchArt from '../design/art/tools-assistants.svg.html?raw'
import drawerArt from '../design/art/assistant-drawer.svg.html?raw'
import '../design/tools.css'

/**
 * AI ASSISTANTS (/ai-assistants) ON THE TEAM'S LIBRARY (anooj, 2026-12-15;
 * local draft). T02's assistants page (handover batch 05) draws it: the tool
 * masthead with the bench plate, §1 what counts, §2 the assistants in three
 * tabs, one per group of contract/assistant_groups.yaml. An assistant's own
 * page (Detail, below) is T08 (handover batch 02): its masthead, what was
 * reported, each job beside its reports, and the empty drawer when nothing
 * is counted.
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
        {a.provider_name}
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
    <span className="mib-tricount" role="group" aria-label={`${c.working} working, ${c.neutral} neutral, ${c.problems} ${c.problems === 1 ? 'problem' : 'problems'}`}>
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
 * THE LAST RUN, WHEN IT SAYS MORE THAN THE LAST COMPLETED SEARCH (#784). A run
 * in which one source fails does not count as completed, so the date above
 * stays where it was while documents are still being read. The run's own end,
 * how many assistants' runs ended with an error, and the sources that failed
 * are said beside it, so an old date is not read as "nothing was fetched".
 */
function lastRunLine(f) {
  const r = f.last_run
  if (!r) return null
  const newer = f.state !== 'ran' || utcDay(r.at) > utcDay(f.last_at)
  if (!newer && !r.not_ok) return null
  const when = `${fmtDayUtc(r.at)}${agoUtc(r.at)}`
  if (!r.not_ok) return <> The newest check ended on {when}.</>
  // In the reader's words (writing handover, 2026-12-22, 1E), the same facts:
  // when, how many, from where, and that their date stays the earlier one.
  const from = r.failed.length ? ` from ${r.failed.join(' and ')}` : ''
  return (
    <> On {when}, {plural(r.not_ok, 'assistant')} of {r.ended} could not be refreshed{from}, so{' '}
      {r.not_ok === 1 ? 'it keeps its' : 'they keep their'} earlier date. Their other sources were still read.</>
  )
}

/**
 * WHEN THE AGENTS WERE LAST FETCHED (#669 review, 2026-11-25). The agent fetch runs
 * only after a model fetch (daily since 2026-12-14; by hand only before that), so a
 * page that has stopped getting reports would otherwise read as a quiet one (rule 4). Switched off and never run are each said in words, never
 * shown as a date. THE NEWEST DATE IS NOT EVERY ASSISTANT'S DATE (#674 review): a
 * run can cover some agents only, so the line names how many of the tracked have a
 * fetch and, when they differ, the oldest of their dates beside the newest (rule 7).
 */
function agentFetchLine(f) {
  if (!f) return null
  // IN THE READER'S WORDS (writing handover, 2026-12-22, 1E): "agent fetch" and
  // "completed a search" are build words. The facts stay - switched off and never
  // checked are said, never shown as a date (rule 4), and the oldest date sits
  // beside the newest when they differ (rule 7).
  if (f.state === 'off') return 'New reports for these assistants are not being collected at the moment.'
  if (f.state === 'never') return <>These assistants have not been checked for new reports yet, so any reports here came in with other searches.{lastRunLine(f)}</>
  const when = (iso) => `${fmtDayUtc(iso)}${agoUtc(iso)}`
  const sameDay = utcDay(f.oldest_at) === utcDay(f.last_at)
  const unchecked = f.tracked - f.fetched
  return (
    <>
      {sameDay
        ? <>Last checked {when(f.last_at)}.</>
        : <>Last checked {when(f.last_at)}; some assistants were last checked on {when(f.oldest_at)}.</>}
      {unchecked > 0 && <> {plural(unchecked, 'assistant')} of the {f.tracked} we follow {unchecked === 1 ? 'has' : 'have'} not been checked yet.</>}
      {lastRunLine(f)}
      {' '}Checks run each night, so a date more than a day old means a night was missed.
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
      {/* The reader first, not the database (writing handover, 2026-12-22, 1D):
          the totals are in the meta line above. */}
      {leaders.length === 1 && <>{leaders[0].name} has the most reports, from <span className="mib-circle">{plural(most, 'person', 'people')}</span>. </>}
      {leaders.length > 1 && <>{leaders.length} assistants share the most reports, from <span className="mib-circle">{plural(most, 'person', 'people')}</span> each. </>}
      Pick a group to see what people say about each assistant.
      {untracked > 0 && <> <span className="mib-highlight">{untracked} {untracked === 1 ? 'is' : 'are'} not tracked yet</span>, which says nothing about how good they are.</>}
    </>
  )

  return (
    <div className="mb-tool mb-as">
      <ToolMast
        id="h1-a"
        current="/ai-assistants"
        title={['AI assistants', ' compared by what people report']}
        crumb="AI assistants"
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
              {/* WHO MAKES THIS BOARD, said where the page describes itself
                  (writing handover, 2026-12-22, 6I). */}
              <KitePulseRoute>{KP_MAKER}</KitePulseRoute>
            </section>

            <section className="tpl-sec" aria-labelledby="h-a-2">
              <div className="tpl-sec__head">
                <header className="tpl-chapter__head">
                  <Eyebrow num={2} label="The assistants" count={everyone.length} />
                  <h2 className="tpl-h2" id="h-a-2">By how they work</h2>
                </header>
                <p className="mib-note mib-note--left">
                  <span className="mib-note__label">Group order</span>Listed in no particular order.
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
              {/* After the coding builders only: a team running several of
                  them is who Kite Pulse is for (overview §5.1, one timeline). */}
              {shown?.key === 'coding-builders' && (
                <KitePulseRoute>Using more than one of these? Kite Pulse puts ten AI coding tools in one timeline.</KitePulseRoute>
              )}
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
                  {data.unclassified.map((u) => <li key={u.canonical_id}>{u.name}{u.provider_name && <small> {u.provider_name}</small>}</li>)}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  )
}

// A report's side, in the template's words and shapes. The extractor's label,
// never ours; an unknown label says so rather than borrowing a side (rule 12).
const SIDE = {
  positive: ['is-working', '▲', 'Positive'],
  negative: ['is-problems', '▼', 'Negative'],
  both: ['is-mixed', '◆', 'Mixed'],
  neutral: ['is-neutral', '–', 'Neutral'],
}
const FIRST_TASKS = 10
const FIRST_CAPS = 25

/** One report, as T08's quote card; the source is the evidence feed's own SourceLine. */
function Quote({ it }) {
  const [cls, mark, word] = SIDE[it.polarity] || ['is-neutral', '○', 'Unlabelled']
  return (
    <li className={`tpl-quote ${cls}`}>
      <p className="tpl-quote__meta">
        <Posted at={it.posted_at} />
        <span className="tpl-quote__sent"><span aria-hidden="true">{mark}</span> {word}</span>
      </p>
      {it.text && <blockquote className="tpl-quote__text"><p>{it.text}</p></blockquote>}
      <SourceLine source={it.source} />
    </li>
  )
}

/** The reports behind one job's or problem's counts: 3 at first, the rest on request. */
function Support({ ev }) {
  const [all, setAll] = useState(false)
  if (!ev) return null
  const list = all ? ev.items : ev.items.slice(0, SHOWN)
  return (
    <div className="mb-ad__support">
      {list.length > 0 && <ol className="tpl-task__quotes">{list.map((it, i) => <Quote key={i} it={it} />)}</ol>}
      {ev.items.length > SHOWN && (
        <button type="button" className="mib-btn mib-btn--quiet mib-btn--sm mb-ad__more" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show ${ev.items.length - SHOWN} more`}
        </button>
      )}
      {ev.omitted > 0 && (
        <p className="mb-ad__aside">{plural(ev.omitted, 'report')} from sources we don&apos;t show publicly: counted, not shown.</p>
      )}
      {ev.unlinked > 0 && (
        <p className="mb-ad__aside">{plural(ev.unlinked, 'report')} with no link to the original: counted, not shown, because we show a quote only with its link.</p>
      )}
    </div>
  )
}

/** A list of T08 task rows, the first FIRST_TASKS shown and the rest one click away. */
function Tasks({ rows, count, label }) {
  const [all, setAll] = useState(false)
  const list = all ? rows : rows.slice(0, FIRST_TASKS)
  return (
    <>
      <ol className="tpl-tasks">
        {list.map((r, i) => (
          <li key={r.slug} className="tpl-task">
            <div className="tpl-task__label">
              <p className="tpl-task__no">{String(i + 1).padStart(2, '0')}</p>
              <h3 className="tpl-task__title">{r.name}</h3>
              <p className="tpl-task__count">{count(r)}</p>
            </div>
            <Support ev={r.evidence} />
          </li>
        ))}
      </ol>
      {rows.length > FIRST_TASKS && (
        <div className="mib-showmore">
          <span className="mib-showmore__status" aria-live="polite">Showing {list.length} of {rows.length} {label}</span>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? `Show the first ${FIRST_TASKS}` : `Show all ${rows.length}`}
          </button>
        </div>
      )}
    </>
  )
}

function Capabilities({ rows }) {
  const [all, setAll] = useState(false)
  if (!rows.length) return <p>No capabilities reported yet. That&apos;s a gap in what we&apos;ve collected, not a judgement on the assistant.</p>
  const list = all ? rows : rows.slice(0, FIRST_CAPS)
  return (
    <figure className="tpl-fig">
      <p className="tpl-figlabel"><b>Table 1</b>Every capability reported, most people first</p>
      <div className="tpl-tablewrap">
        <table className="mib-table">
          <thead>
            <tr>
              <th scope="col">Capability</th>
              <th scope="col" className="is-num">People</th><th scope="col" className="is-num">Reports</th>
              <th scope="col" className="is-num">Working</th><th scope="col" className="is-num">Neutral</th><th scope="col" className="is-num">Problems</th>
            </tr>
          </thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.slug}>
                <th scope="row">{r.name}</th>
                <td className="is-num">{r.people}</td>
                <td className="is-num">{r.reports}</td>
                <td className="is-num">{r.working}</td>
                <td className="is-num">{r.neutral}</td>
                <td className="is-num">{r.problems}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > FIRST_CAPS && (
        <div className="mib-showmore">
          <span className="mib-showmore__status" aria-live="polite">Showing {list.length} of {rows.length} capabilities</span>
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" aria-expanded={all} onClick={() => setAll(!all)}>
            {all ? `Show the first ${FIRST_CAPS}` : `Show all ${rows.length}`}
          </button>
        </div>
      )}
      <figcaption className="tpl-caption">Working, neutral and problems count reports; one report can say more than one. Counts, not a ranking.</figcaption>
    </figure>
  )
}

// SILENCE IS NOT CRITICISM (rule 4): three absences, three panels. Only "not
// tracked yet" has T08's drawer sketch, because its tab is drawn reading that.
const ABSENT = {
  not_tracked: {
    kicker: 'Not tracked yet',
    title: 'Nothing has been counted, because we have not looked yet.',
    lead: 'We don’t search for this assistant yet, so nothing has been counted.',
    mark: 'That’s a gap in our coverage, not a judgement on the assistant.',
    none: 'means no one has been asked. It does not mean that people found nothing to say.',
  },
  search_starting: {
    kicker: 'Search starting',
    title: 'Nothing has been counted yet: the first search is still running.',
    lead: 'We’ve added this assistant to our search, and the first search hasn’t finished yet, so nothing has been counted.',
    mark: 'That’s not a judgement on the assistant.',
    none: 'means the search has not finished. It does not mean that people found nothing to say.',
  },
  no_reports: {
    kicker: 'No reports yet',
    title: 'We have looked, and nobody has reported on it so far.',
    lead: 'We’ve searched for this assistant, and nobody has reported on it so far.',
    mark: 'That’s an absence, not a judgement on the assistant.',
    none: 'means nobody has written about it where we look. It is not a verdict either way.',
  },
}

function Absent({ state, name }) {
  const t = ABSENT[state] || ABSENT.no_reports
  return (
    <section className={state === 'not_tracked' ? 'tpl-untracked' : 'tpl-untracked mb-ad__textonly'} aria-labelledby="nt-a">
      {state === 'not_tracked' && <Art svg={drawerArt} className="tpl-untracked__art" />}
      <div className="tpl-untracked__text">
        <p className="tpl-kicker">{t.kicker}</p>
        <h2 className="tpl-untracked__title" id="nt-a">{t.title}</h2>
        <p className="tpl-untracked__lead">{t.lead} <span className="mib-highlight">{t.mark}</span></p>
        <dl className="tpl-means">
          <div><dt>No reports</dt><dd>{t.none}</dd></div>
          <div><dt>No verdict</dt><dd>There is no score, rank or rating for {name} on this board, good or bad.</dd></div>
          <div><dt>No evaluation</dt><dd>The board has not tested {name}, and does not test assistants itself.</dd></div>
        </dl>
      </div>
    </section>
  )
}

function Detail({ id }) {
  const [state, setState] = useState({ data: null, err: null, notFound: false })
  useHead(assistantsHead(state.data?.assistant?.name || null, id))
  useEffect(() => {
    let alive = true
    setState({ data: null, err: null, notFound: false })
    assistantDetail(id)
      .then((d) => alive && setState({ data: d, err: null, notFound: false }))
      .catch((e) => alive && setState({
        data: null,
        notFound: e.status === 404,
        err: e.status === 404 ? null : e instanceof BoardUnreadable ? `The board could not be read: ${e.message}` : e.message,
      }))
    return () => { alive = false }
  }, [id])
  const { data, err, notFound } = state
  if (notFound) return <NotFound />
  if (!data) {
    return (
      <div className="mb-tool mb-ad">
        <p className="mb-ad__wait" role={err ? 'alert' : 'status'}>{err || 'Loading the assistant…'}</p>
      </div>
    )
  }
  const a = data.assistant
  const e = data.evidence
  const reported = data.state === 'reports'
  return (
    <article className="tpl-assist mb-tool mb-ad" aria-labelledby="h1-ad">
      <section className="tpl-mx tpl-mx--assistant" aria-labelledby="h1-ad">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/ai-models">Models</Link></li>
                <li><Link to="/ai-assistants">AI assistants</Link></li>
                <li><span aria-current="page">{a.name}</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-ad">{a.name}</h1>
            <p className="tpl-mx__meta">
              {a.provider_name && <>{a.provider_name} · </>}{data.group.title}
              {data.freshness.updated_at && <> · updated {fmtDayUtc(data.freshness.updated_at)}</>}
              {data.freshness.newest_report_at && <> · newest report written {fmtDayUtc(data.freshness.newest_report_at)}</>}
            </p>
            <p className="tpl-mx__lead">
              {data.group.what}
              {(data.tags || []).map((t) => <small key={t.key} className="tpl-sample-tag mb-as__tag">{t.label}</small>)}
            </p>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <p className="mib-note mib-note--left">
              <span className="mib-note__label">Counted, not rated</span>
              {reported
                ? 'Every figure here is a count of what people reported. The page gives no verdict on the assistant.'
                : 'Nothing about this assistant is counted yet, and the page gives no verdict on it.'}
            </p>
          </aside>
        </div>
      </section>

      <div className="tpl-assist__body">
        {!reported ? <Absent state={data.state} name={a.name} /> : (
          <>
            <section className="tpl-asec tpl-reported" aria-labelledby="wr-a">
              <h2 className="tpl-h2" id="wr-a">What was reported</h2>
              <p className="tpl-reported__line">
                <span>
                  <b>{plural(e.people, 'person', 'people')}</b>, <b>{plural(e.reports, 'report')}</b>, from <b>{plural(e.platforms, 'platform')}</b>
                  {e.newest && <> · newest report {fmtDayUtc(e.newest)}</>}
                </span>
              </p>
              <div className="mib-annotated">
                <div className="mib-annotated__row">
                  <div className="mib-prose">
                    <p>Each person is counted once, however often they posted; a report is one post or article. Platforms we don&apos;t name publicly aren&apos;t in the platform count.</p>
                    <p>{data.quotes_note}</p>
                  </div>
                  <div className="mib-annotated__margin">
                    <p className="mib-note mib-note--left">
                      <span className="mib-note__label">Not a rating</span>
                      These are counts of what people said, sorted by job. A count is not a verdict, and the page does not give one.
                    </p>
                  </div>
                </div>
              </div>
            </section>

            <section className="tpl-asec" aria-labelledby="bt-a">
              <h2 className="tpl-h2" id="bt-a">Best tasks</h2>
              <p className="tpl-dek">What people used it for, most people first. Each count is of reports that say it worked, was neutral, or had problems; the reports are listed beside them.</p>
              {data.best_for.length === 0
                ? <p>No jobs reported yet. That&apos;s a gap in what we&apos;ve collected, not a judgement on the assistant.</p>
                : <Tasks rows={data.best_for} label="tasks"
                         count={(r) => <><b>{plural(r.people, 'person', 'people')}</b>, <b>{plural(r.reports, 'report')}</b>: {r.working} working, {r.neutral} neutral, {r.problems} {r.problems === 1 ? 'problem' : 'problems'}</>} />}
            </section>

            <section className="tpl-asec" aria-labelledby="pr-a">
              <h2 className="tpl-h2" id="pr-a">Problems reported</h2>
              {data.problems.length > 0 ? (
                <>
                  <p className="tpl-dek">Capabilities where at least {data.problems_min_people} different people reported problems, most people first.</p>
                  <Tasks rows={data.problems} label="capabilities"
                         count={(p) => <><b>{plural(p.people_with_problems, 'person', 'people')}</b> reported problems ({plural(p.people_it_works_for, 'person', 'people')} reported it working){p.latest && <>, latest {fmtDayUtc(p.latest)}</>}</>} />
                </>
              ) : (
                <p className="tpl-dek">No capability has problems reported by {data.problems_min_people ?? 'enough'} or more people. That is a count against a threshold, not a clean bill of health.</p>
              )}
            </section>

            <section className="tpl-asec" aria-labelledby="cp-a">
              <h2 className="tpl-h2" id="cp-a">Capabilities</h2>
              <Capabilities rows={data.capabilities} />
            </section>
          </>
        )}

        <div className="tpl-assist__pair">
          <section className="tpl-asec" aria-labelledby="hg-a">
            <h2 className="tpl-h3 tpl-asec__title" id="hg-a">How-to guides</h2>
            {data.guides.length > 0
              ? <ul className="mb-ad__guides">{data.guides.map((g) => <li key={g.path}><Link className="tpl-a" to={g.path}>{g.title}</Link></li>)}</ul>
              : <p>{data.guides_note}</p>}
          </section>
          <section className="tpl-asec" aria-labelledby="fe-a">
            <h2 className="tpl-h3 tpl-asec__title" id="fe-a">The full evidence</h2>
            <p>Signed in, you also see reports from sources we don&apos;t show publicly.</p>
            <p>
              <Link className="mib-link mib-link--mono" to={`/models/${modelPath(a.canonical_id)}`} rel="nofollow">
                <span className="mib-link__text">See the quoted evidence (sign-in required)</span>
                <span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </p>
          </section>
        </div>
      </div>
    </article>
  )
}

export default function Assistants() {
  const rest = useParams()['*'] || ''
  const id = rest.split('/').filter(Boolean).map(decodeURIComponent).join('/')
  return id ? <Detail id={id} /> : <List />
}
