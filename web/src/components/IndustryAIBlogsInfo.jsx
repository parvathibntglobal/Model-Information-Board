import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ADMIN } from './PageLinks'
import { industryAiBlogsWriting } from '../api'
import Markdown from '../industry-ai/markdown'

/**
 * "HOW THEY ARE WRITTEN" in Admin -> AI in industries blogs (`&ib=writing`; 2026-12-07,
 * Parvathi: "a separate section, easy to read"; the old AI in industries Info view's
 * second part until 2026-12-15).
 *
 * How the AI in industries stories are made from the kept posts, for a reader who
 * might otherwise take the collecting's "code only" to cover the stories too. It
 * carries NO FIGURES: the Overview has the live counts, so nothing here goes stale
 * (rule 11). The writing rules themselves are read from industry_blogs/WRITING.md on
 * each visit (GET /industry-ai/blogs/writing), never copied here.
 */

const FACTS = [
  { title: 'A person approves every story', text: 'A language model drafts each story. Nothing is public until a person approves it in Admin.' },
  { title: "Written from AI Watch's kept posts", text: 'The posts AI Watch keeps from its watch lists, chosen for substance, each read in full before it is used.' },
  { title: 'In our own words', text: "Never a source's wording. A number, a name or a claim always comes from a source the story cites." },
  { title: 'X and Reddit only as embeds', text: 'Shown as the platforms’ own posts, never quoted. Other sources are numbered references.' },
]

const STEPS = [
  { title: 'Choose the posts', text: "From AI Watch's kept posts filed under the industry, plus posts filed under another industry that also match it. A flag lowers a post's priority but never rules it out. Substance outranks engagement." },
  { title: 'Write the story', text: "In the format the material suits: field report, guide, tutorial, explainer, debate, myth versus reality and others. GitHub, Hacker News, dev.to and Bluesky posts are numbered references; Instagram is not used." },
  { title: 'Check and store', text: "Code checks the structure (every part present, allowed markup only, embeds as embeds, the reference count, a well-formed cover) and stores the story waiting. Numbers, copying and faithfulness are checked by the approver for now." },
  { title: 'Approve', text: 'A person approves, rejects or moves back each story. Only approved stories appear under Blogs → AI in industries.' },
]

/** The first sentence of a section, as plain text, for its one-line preview. */
function preview(body) {
  const line = (body || '').split('\n').find((l) => {
    const t = l.trim()
    return t && !t.startsWith('|') && !t.startsWith('#') && !t.startsWith('```') && !/^(-|\d+\.)\s/.test(t)
  }) || ''
  const plain = line.replace(/[*`]/g, '').trim()
  const cut = plain.search(/[.:](\s|$)/)
  return cut > 0 ? plain.slice(0, cut + 1) : plain
}

function Rules() {
  const [guide, setGuide] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let alive = true
    industryAiBlogsWriting().then((g) => alive && setGuide(g)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [])
  if (err) return <p className="iai-error">The writing rules could not be read: {err}</p>
  if (!guide) return <p className="dim">Reading the writing rules…</p>
  const parts = [
    ...(guide.intro ? [{ title: 'Why these rules exist', body: guide.intro }] : []),
    ...guide.sections,
  ]
  return (
    <div className="iai-rules">
      {parts.map((p, i) => (
        <details key={p.title} className="iai-rule">
          <summary>
            <span className="iai-rule-n tnum">{String(i + 1).padStart(2, '0')}</span>
            <span className="iai-rule-head">
              <b>{p.title}</b>
              <span className="dim">{preview(p.body)}</span>
            </span>
          </summary>
          <div className="iai-prose"><Markdown text={p.body} /></div>
        </details>
      ))}
    </div>
  )
}

export default function IndustryAIBlogsInfo() {
  return (
    <div className="stack iai-blogsinfo">
      <section className="stack stack-2">
        <h2 className="iai-h2">How the AI in industries blogs are written</h2>
        <p className="iai-lede-lg">
          The posts collected here are also the material for{' '}
          <Link to="/blogs/ai-in-industries">Blogs → AI in industries</Link>: reported stories on AI in one industry
          each, written for the people who work in it. Unlike the collecting, which is code only, each story is
          drafted with a language model, by hand for now, and approved by a person before anyone else sees it.
        </p>
      </section>

      <section className="stack stack-2" aria-labelledby="bi-glance">
        <h3 id="bi-glance" className="iai-kicker">At a glance</h3>
        <div className="iai-facts">
          {FACTS.map((f) => (
            <div key={f.title} className="card iai-fact">
              <b>{f.title}</b>
              <p className="dim">{f.text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="stack stack-2" aria-labelledby="bi-steps">
        <h3 id="bi-steps" className="iai-kicker">From posts to a published story</h3>
        <ol className="iai-flowcards">
          {STEPS.map((s, i) => (
            <li key={s.title} className="card iai-flowcard">
              <span className="iai-flowcard-n tnum">{i + 1}</span>
              <b>{s.title}</b>
              <p className="dim">{s.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="stack stack-2" aria-labelledby="bi-where">
        <h3 id="bi-where" className="iai-kicker">Where to see them</h3>
        <div className="iai-facts">
          <Link className="card iai-fact iai-card-link" to={`${ADMIN.section('industry-blogs')}&ib=overview`}>
            <b>Overview <span className="iai-go" aria-hidden="true">→</span></b>
            <p className="dim">Stories per industry and their state, formats used, posts used beside AI Watch posts filed, and the industries with no story yet.</p>
          </Link>
          <Link className="card iai-fact iai-card-link" to={`${ADMIN.section('industry-blogs')}&ib=overview&blogs=posts`}>
            <b>Posts by story <span className="iai-go" aria-hidden="true">→</span></b>
            <p className="dim">Each story with the posts it used, embedded or cited, and the other stories using the same post.</p>
          </Link>
          <Link className="card iai-fact iai-card-link" to={ADMIN.section('industry-blogs')}>
            <b>Admin <span className="iai-go" aria-hidden="true">→</span></b>
            <p className="dim">Preview every stored story and approve, reject or move it back.</p>
          </Link>
          <Link className="card iai-fact iai-card-link" to="/blogs/ai-in-industries">
            <b>The public pages <span className="iai-go" aria-hidden="true">→</span></b>
            <p className="dim">Blogs → AI in industries, as readers see it: approved stories only.</p>
          </Link>
        </div>
      </section>

      <section className="stack stack-2" aria-labelledby="bi-rules">
        <h3 id="bi-rules" className="iai-kicker">The writing rules</h3>
        <p className="dim iai-note">
          Read as they stand from <span className="mono">industry_blogs/WRITING.md</span>, the single source the
          writer follows: the voice of each format, the story template, headlines, language, choosing posts, the final
          read and the brief each story starts from. Open one to read it.
        </p>
        <Rules />
      </section>
    </div>
  )
}
