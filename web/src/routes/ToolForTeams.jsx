import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { assistantsPage, modelPath } from '../api'
import { KP_HOME } from '../components/KitePulseRoute'
import { fmtDayUtc } from '../dates'
import { useHead } from '../seo/head'
import '../design/tool-for-teams.css'

/**
 * ONE PAGE PER AI CODING TOOL THAT KITE PULSE READS (writing handover,
 * 2026-12-22, item 23; anooj chose the addresses and the action link the same
 * day). Each page makes one promise, says in one line what setting it up
 * takes, and then says what Kite Pulse reads from that tool and what it never
 * reads. routes/ClaudeCodeForTeams.jsx and routes/CodexForTeams.jsx hold each
 * tool's text; this file is the page they share.
 *
 * THE BOARD COMES FIRST. The first section is what engineers report about the
 * tool on this board, read from `/assistants` (the same cached answer the AI
 * assistants page reads), as counts with what they were counted over (rule 7).
 * A tool nobody has reported on says so, and a failed read says it failed:
 * neither reads as a verdict (rule 4).
 *
 * EVERY PRODUCT CLAIM IS FROM THE PRODUCT'S OWN OVERVIEW
 * (web/src/kitepulse/docs/Kite Pulse — Complete Product Overview.md); each
 * line in the tool files names the overview section it restates. Kite Pulse is
 * platform management for teams, never a coding tool, and there is no public
 * Kite Pulse site: the action is the home page's Kite Pulse section (KP_HOME).
 */

const plural = (n, one, many) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

function findAssistant(page, canonical) {
  for (const g of page?.groups || []) {
    const a = (g.assistants || []).find((x) => x.canonical_id === canonical)
    if (a) return a
  }
  return null
}

function BoardCounts({ tool }) {
  const [state, setState] = useState({ status: 'loading' })
  useEffect(() => {
    let alive = true
    assistantsPage()
      .then((p) => alive && setState({ status: 'ok', a: findAssistant(p, tool.canonical) }))
      .catch(() => alive && setState({ status: 'failed' }))
    return () => { alive = false }
  }, [tool.canonical])

  if (state.status === 'loading') return <p className="mb-tft__muted">Loading the board&apos;s counts…</p>
  if (state.status === 'failed') {
    return <p className="mb-tft__muted">The board&apos;s counts for {tool.name} could not be loaded just now. That is a failed read, not an absence of reports.</p>
  }
  const a = state.a
  if (!a || a.state !== 'reports' || !a.reports) {
    return (
      <p>
        Nobody has reported on {tool.name} on this board yet. That is an absence of reports, not a verdict on the
        tool.
      </p>
    )
  }
  const job = (a.top_jobs || [])[0]
  return (
    <>
      <p className="mb-tft__counts">
        <b>{plural(a.reports, 'report', 'reports')}</b> from <b>{plural(a.people, 'engineer', 'engineers')}</b>
        {a.newest && <>, the newest on {fmtDayUtc(a.newest)}</>}.
      </p>
      <p>
        Counted from the public posts this board collected, where an engineer wrote about using {tool.name} in their
        own work. {job && <>The job they wrote about most is <b>{job.name.toLowerCase()}</b>, by {plural(job.people, 'person', 'people')}.</>}
      </p>
      <p>
        <Link to={`/ai-assistants/${modelPath(tool.canonical)}`}>Read what engineers report about {tool.name}</Link>, job
        by job, with each report linked to its source.
      </p>
    </>
  )
}

function Section({ id, title, note, children }) {
  return (
    <section className="tpl-msec" id={id} aria-labelledby={`${id}-h`}>
      <div className="mib-annotated">
        <div className="mib-annotated__row">
          <div>
            <h2 className="tpl-mh" id={`${id}-h`}>{title}</h2>
            {children}
          </div>
          {note && (
            <div className="mib-annotated__margin">
              <p className="mib-note mib-note--left"><span className="mib-note__label">{note[0]}</span>{note[1]}</p>
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

const List = ({ items }) => <ul className="mb-tft__list">{items.map((t) => <li key={t}>{t}</li>)}</ul>

export default function ToolForTeams({ tool, head }) {
  useHead(head)
  return (
    <div className="mb-tft">
      <section className="tpl-mx tpl-mx--method" aria-labelledby="h1-tft">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><a href={KP_HOME}>Kite Pulse</a></li>
                <li aria-current="page">{tool.name} for teams</li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-tft">{tool.promise}</h1>
            <p className="tpl-mx__lead">{tool.effort}</p>
            <p className="mb-tft__action"><a href={KP_HOME}>See Kite Pulse on our home page</a></p>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <p className="mib-note mib-note--left"><span className="mib-note__label">Who makes it</span>Kite Pulse is made by the company behind this board.</p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap mb-tft__body">
        <Section id="tft-board" title={`What engineers report about ${tool.name}`}
          note={['Counts only', 'The figures count engineers and reports. None is turned into a score.']}>
          <BoardCounts tool={tool} />
        </Section>

        <Section id="tft-shows" title={`What Kite Pulse shows for ${tool.name}`} note={tool.showsNote}>
          <List items={tool.shows} />
        </Section>

        <Section id="tft-reads" title="What it reads" note={['Consent first', 'Nothing from a session is sent until the developer confirms their projects.']}>
          <List items={tool.reads} />
        </Section>

        <Section id="tft-not" title="What it never reads" note={['Masked twice', 'Session records can include parts of code the AI read or wrote, so secrets are masked on the computer and again on the server.']}>
          <List items={tool.notRead} />
        </Section>

        <Section id="tft-stop" title="Where its figures stop">
          <List items={tool.limits} />
          <p className="mb-tft__action"><a href={KP_HOME}>See Kite Pulse on our home page</a></p>
        </Section>
      </div>
    </div>
  )
}
