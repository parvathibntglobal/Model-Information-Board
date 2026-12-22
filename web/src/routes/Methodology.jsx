import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { faqPage } from '../api'
import { Plate } from '../design/kit/Art'
import useChapterSpy from '../design/kit/useChapterSpy'
import ledgerArt from '../design/art/methodology-ledger.svg.html?raw'
import { useHead } from '../seo/head'
import { methodologyPage } from '../seo/pages'
import '../design/methodology.css'

/**
 * METHODOLOGY (2026-10-21): how a report is found, checked and counted - for a
 * reader deciding whether to trust a count, and for a search engine or an AI
 * tool deciding whether to cite one.
 *
 * EVERY SENTENCE IS SOMETHING THE CODE DOES, and names where:
 *   - a model proposes, code checks the quote   judge/extract/runner.py (the
 *     quote must be in the thread text; board_entry CHECKs quote_verified)
 *   - what the code does NOT check              the same file: job and side are
 *     the model's choice, measured against a hand-labelled set
 *   - people and posts                          voices / reports (judge/reports.py)
 *   - 3 people by default; any, 2, 5 or 10      routes/ModelPicker.jsx (DEFAULTS.minV;
 *                                               the AI model reviews page that
 *                                               offered 3/5/10 was removed 2026-12-01)
 *   - the words                                 components/reportPicks.js `verdict`
 *   - the order inside a job                    judge/reports.py (groups, then
 *     the Wilson lower bound it never emits)
 *   - totals and withheld platforms             contract/publication.yaml
 *   - prices and specs                          advertised, never counted; a model's page
 *                                               reads OpenRouter's listing (judge/catalog.py)
 * Change one of those and this page changes with it. The margin notes are held
 * to the same rule: each restates or sharpens a sentence beside it.
 *
 * THE PLATFORMS ARE READ, NOT WRITTEN: from `/faq`, the public list the footer
 * and the FAQ also show, so the three cannot disagree.
 *
 * ON THE TEAM'S LIBRARY (T21, handover batch 06; anooj, 2026-12-15): the
 * masthead with the ledger plate, the section rail, and one numbered section
 * per heading with its note in the margin. T21's Fig. 1 is a bar of SAMPLE
 * counts; a methodology page that showed invented counts would contradict
 * itself (rule 3), so the one figure here is the table of words, which is the
 * rule as code applies it. T21's "last changed" date is not shown: nothing
 * records when this page last changed, and a typed date goes stale (rule 11).
 */

const WORDS = [
  ['Reported working, no problems reported', 'At least one person reported it working and nobody reported a problem.'],
  ['Mostly working', 'Working reports are at least three times the problem reports.'],
  ['Mixed reports', 'Neither side is three times the other.'],
  ['Mostly problems', 'Problem reports are at least three times the working reports.'],
  ['Problems reported, none working', 'At least one problem and no working report.'],
  ['No side taken', 'Every report was neutral.'],
]

const SECTIONS = [
  ['m-sources', 'Where the reports come from'],
  ['m-checked', 'How a statement is found and checked'],
  ['m-count', 'What we count'],
  ['m-shown', 'When a model is shown'],
  ['m-words', 'The words we use'],
  ['m-not', 'What is not counted'],
  ['m-dates', 'Dates'],
]

function Section({ n, children, note }) {
  const [id, title] = SECTIONS[n]
  return (
    <section className="tpl-msec" id={id} aria-labelledby={`${id}-h`}>
      <div className="mib-annotated">
        <div className="mib-annotated__row">
          <div>
            <h2 className="tpl-mh" id={`${id}-h`}><span className="tpl-mh__no">§{n + 1}</span>{title}</h2>
            {children}
          </div>
          <div className="mib-annotated__margin">
            <p className="mib-note mib-note--left"><span className="mib-note__label">{note[0]}</span>{note[1]}</p>
          </div>
        </div>
      </div>
    </section>
  )
}

export default function Methodology() {
  useHead(methodologyPage())
  const [platforms, setPlatforms] = useState(null)
  useEffect(() => {
    let alive = true
    faqPage().then((f) => alive && setPlatforms(f?.platforms || [])).catch(() => alive && setPlatforms([]))
    return () => { alive = false }
  }, [])
  useChapterSpy('.mb-mt .tpl-strip', SECTIONS.map((s) => s[0]))

  return (
    <div className="mb-mt">
      <section className="tpl-mx tpl-mx--method" aria-labelledby="h1-mt">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/discussions">Community</Link></li>
                <li aria-current="page">How we count reports</li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-mt">How we count engineer <span className="mib-underline mib-underline--ink">reports</span></h1>
            <p className="tpl-mx__meta">{SECTIONS.length} sections · each one describes what the board&apos;s code does</p>
            <p className="tpl-mx__lead">
              We read what engineers write publicly about the AI models they use, <span className="mib-highlight">check every
              quoted line against the post it came from</span>, and count how many different people reported each model
              working, failing or neither for each job. This page sets out how, in{' '}
              <span className="mib-circle">{SECTIONS.length}</span> short sections.
            </p>
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={ledgerArt} tone="t2" small num="Plate 1" caption="The ledger. Tally marks kept by person, not by post." />
            <p className="mib-note mib-note--left"><span className="mib-note__label">Plain rules</span>Every count on the board follows one of these sections. None of them is a rating.</p>
            <p className="mib-note"><span className="mib-note__label">More questions</span>Questions this page does not answer may be in the <Link to="/#faq">FAQ</Link>.</p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-methodpage">
        <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Sections">
          <p className="mib-rail__title">The method</p>
          <ol>
            {SECTIONS.map(([id, title], i) => (
              <li key={id}><a href={`#${id}`}><span className="mib-rail__num">§{i + 1}</span>{title}</a></li>
            ))}
          </ol>
        </nav>

        <div className="tpl-method__col">
          <Section n={0} note={['Never named', 'A withheld platform is counted in the totals and is never quoted, linked or named on a page.']}>
            <p>
              Public posts by engineers about AI models they used in real work
              {platforms && platforms.length > 0 ? <>, on platforms including {platforms.length > 1 ? `${platforms.slice(0, -1).join(', ')} and ${platforms[platforms.length - 1]}` : platforms[0]}</> : null}.
              Some platforms we read are never named, quoted or linked on this site. Their reports count towards the
              totals, so a model with 20 people behind it shows 20, but for those platforms nothing on a page says
              where a report came from.
            </p>
          </Section>

          <Section n={1} note={['Proposes, never decides', 'The AI model proposes the words; plain code checks them. No model checks another model.']}>
            <p>
              An AI model reads each post and proposes what it says: which model, which job, capability or metric,
              and whether the experience was positive, negative or neutral, with the words that say so. Code then
              checks that those exact words appear in the post. A statement whose quote is not found in the post is
              never counted.
            </p>
            <p>
              What code cannot check is the AI model&apos;s judgement: which job a post is about and which side it takes.
              That is measured against a set of posts labelled by hand, rather than taken on trust.
            </p>
          </Section>

          <Section n={2} note={['Two counts', 'People and reports are both counts. Neither is turned into a rating.']}>
            <p>
              Two numbers: <b>people</b>, the different engineers who reported on a model, and <b>reports</b>, the
              posts they did it in. A person is counted once for a job however many times they posted about it, so
              one loud voice cannot outweigh several quiet ones.
            </p>
          </Section>

          <Section n={3} note={['Silence', 'A model nobody has written about yet shows no reports, never problems.']}>
            <p>
              In the <Link to="/best-ai-model">best AI model picker</Link>, a model appears for a job or capability once
              at least <b>3 different people</b> have reported on it; you can change that to 2, 5 or 10 people, or show
              every model with any report. Each model&apos;s own page lists everything it was reported on. Fewer
              reports is not a low score: it means not enough engineers have written about that model for that job
              yet.
            </p>
          </Section>

          <Section n={4} note={['Never a rating', 'The words come from a fixed rule over two counts: working reports and problem reports.']}>
            <p>
              The words beside a model follow a fixed rule over its working and problem reports. They are never a
              rating.
            </p>
            <figure className="tpl-fig tpl-mfig mb-mt__fig">
              <p className="tpl-figlabel"><b>Fig. 1</b>The words beside a model, and when each is used</p>
              <div className="mib-table-scroll" role="region" aria-label="The words we use" tabIndex={0}>
                <table className="mib-table">
                  <thead><tr><th scope="col">Words</th><th scope="col">When</th></tr></thead>
                  <tbody>{WORDS.map(([w, when]) => <tr key={w}><th scope="row">{w}</th><td>{when}</td></tr>)}</tbody>
                </table>
              </div>
            </figure>
            <p>
              Within a job, models are grouped by what was reported, then ordered by how firmly their counts point
              that way, so a model with many consistent reports sits above one with a few. That ordering number is
              never shown as a score.
            </p>
          </Section>

          <Section n={5} note={['Advertised', 'Prices and specs are what providers publish, shown beside the reports and never added to them.']}>
            <p>
              Prices, context windows and features are what providers advertise; each model&apos;s page shows{' '}
              <a href="https://openrouter.ai/models" target="_blank" rel="noreferrer">OpenRouter</a>&apos;s listing. They are
              shown beside the reports and never mixed into them. There is no overall score for a model, no paid
              placement, and the site sells no model. The <Link to="/compare">comparison page</Link> works out one
              figure per category from these counts, and shows the counts beside it.
            </p>
          </Section>

          <Section n={6} note={['No running average', 'When a model changes, it shows as newer reports saying something different.']}>
            <p>
              Every report keeps its date. Newer reports sit beside older ones rather than being folded into a running
              average, so when a model changes, it shows as newer reports saying something different.
            </p>
          </Section>
        </div>
      </div>
    </div>
  )
}
