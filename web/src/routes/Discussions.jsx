import { useEffect, useMemo, useRef, useState } from 'react'
import { discussionsPage, modelCatalog, postDiscussion } from '../api'
import { Art, Plate } from '../design/kit/Art'
import { Eyebrow } from '../design/kit/Eyebrow'
import tableArt from '../design/art/discussions-table.svg.html?raw'
import drawerArt from '../design/art/drawer-empty.svg.html?raw'
import { useHead } from '../seo/head'
import { discussionsIndex } from '../seo/pages'
import '../design/discussions.css'

/**
 * DISCUSSIONS (2026-10-20, Parvathi): readers' own experience with AI models,
 * by topic. A reader posts here; the post is stored PENDING and shown only once
 * a person approves it in Admin -> Discussions (judge/discussions.py). Nothing
 * typed is lost and nothing appears unreviewed. Discussions are shown beside
 * the reports and NEVER added to the counts.
 *
 * ON THE TEAM'S LIBRARY (T20, handover batch 06; anooj, 2026-12-15): the
 * masthead with the round-table plate, the three steps, the topic tiles with
 * the newest posts under them, and the form beside them. T20 draws only an
 * empty board; a post and its replies are the board's own card (`mb-dc__post`),
 * in the library's type and inks. T20's form asks the reader to sign in; ours
 * needs no account, so it keeps the board's fields: a name, an optional model,
 * and the hidden field a bot fills.
 *
 * THE TOPICS AND THEIR COPY ARE THE CONTRACT'S (contract/discussions.yaml),
 * served by `/discussions`, so the page is the same keywords the file names -
 * measured ones only - and a topic with no posts yet still has its tile.
 *
 * NEWEST FIRST, WITH REPLIES (2026-10-20): the server sends each topic's posts
 * newest first by when they were written, each with its approved replies
 * oldest first. Replies are typed in a box under the post and held for review
 * like a post.
 *
 * BODIES ARE PRINTED AS TEXT. React escapes them, and a link in a post is not
 * made clickable: a reader's post carries no link equity for whoever wrote it.
 */

const STEPS = [
  ['01', 'Pick a topic', 'Coding agents, AI agents, RAG, a model comparison, local LLMs, pricing, prompting or model drift.'],
  ['02', 'Say what you ran', 'The job, the model, and what happened - worked, failed, or somewhere in between.'],
  ['03', 'A person reviews it', 'Every post is read before it appears. It sits beside the reports and is never added to the counts.'],
]

const GUIDE = [
  'Write about your own use: what you ran, on which model, and what happened.',
  'Name the job - "a 40-file refactor", "RAG over contracts" - not just "it is good".',
  'No personal data, no one else\'s private messages, no advertising.',
  'Plain text. At most two links.',
]

// UTC, as every other date on the site (web/src/dates.js; 2026-12-07).
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '')
const plural = (n, one, many) => `${n.toLocaleString('en-GB')} ${n === 1 ? one : many}`

/**
 * REPLYING (2026-10-20): a box under a post, opened by its Reply button. A
 * reply is held for review like a post, so the box says so once it is sent
 * rather than showing the reply straight away.
 */
function ReplyBox({ post, limits, onClose }) {
  const [f, setF] = useState({ body: '', author_name: '', website: '' })
  const [state, setState] = useState({ sending: false, sent: false, err: null })
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const L = limits || { reply_min: 10, body_max: 4000, name_min: 2, name_max: 40 }
  const ready = f.body.trim().length >= (L.reply_min || 10) && f.author_name.trim().length >= (L.name_min || 2)

  const send = async (e) => {
    e.preventDefault()
    setState({ sending: true, sent: false, err: null })
    try {
      await postDiscussion({ parent_id: post.id, ...f })
      setState({ sending: false, sent: true, err: null })
      setF({ body: '', author_name: '', website: '' })
    } catch (err) {
      setState({ sending: false, sent: false, err: err.message })
    }
  }

  if (state.sent) {
    return (
      <div className="mb-dc__replybox">
        <p className="tpl-dform__msg" role="status">Thank you - your reply is waiting for review. It appears under this post once a person has read it.</p>
        <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={onClose}>Close</button>
      </div>
    )
  }
  return (
    <form className="mb-dc__replybox" onSubmit={send} aria-label={`Reply to ${post.title}`}>
      <label className="mib-sr-only" htmlFor={`dcr-${post.id}`}>Your reply</label>
      <textarea className="tpl-tokarea mb-dc__replyta" id={`dcr-${post.id}`} value={f.body} onChange={set('body')} maxLength={L.body_max}
                rows={3} required autoFocus placeholder="Write a reply - what did you find on the same job?" />
      <div className="mb-dc__replyrow">
        <label className="mib-sr-only" htmlFor={`dcn-${post.id}`}>Your name</label>
        <input className="mib-num tpl-dform__in mb-dc__replyname" id={`dcn-${post.id}`} value={f.author_name} onChange={set('author_name')}
               maxLength={L.name_max} required placeholder="Your name" />
        {/* the honeypot, as on the post form */}
        <label className="mb-dc__trap" aria-hidden="true">
          Website <input tabIndex={-1} autoComplete="off" value={f.website} onChange={set('website')} />
        </label>
        <button type="submit" className="mib-btn mib-btn--primary mib-btn--sm" disabled={!ready || state.sending}>
          {state.sending ? 'Sending…' : 'Reply for review'}
        </button>
        <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={onClose}>Cancel</button>
      </div>
      {state.err && <p className="tpl-dform__msg mb-dc__err" role="alert">{state.err}</p>}
    </form>
  )
}

function Post({ p, modelName, limits, topicName }) {
  const [replying, setReplying] = useState(false)
  const replies = p.replies || []
  return (
    <article className="mb-dc__post" aria-labelledby={`dcp-${p.id}`}>
      <p className="mb-dc__meta">
        {topicName && <span className="mb-dc__topic">{topicName}</span>}
        {p.created_at && <time dateTime={p.created_at}>{fmtDay(p.created_at)}</time>}
      </p>
      <h3 className="mb-dc__t" id={`dcp-${p.id}`}>{p.title}</h3>
      <p className="mb-dc__body">{p.body}</p>
      <p className="mb-dc__by">
        <span>{p.author_name || 'A reader'}</span>
        {p.model_id && <span>on <b>{modelName(p.model_id)}</b></span>}
        <span>{replies.length ? plural(replies.length, 'reply', 'replies') : 'No replies yet'}</span>
        {!replying && <button type="button" className="mb-dc__replybtn" onClick={() => setReplying(true)}>Reply</button>}
      </p>
      {replies.length > 0 && (
        <ol className="mb-dc__replies" aria-label="Replies">
          {replies.map((r) => (
            <li key={r.id} className="mb-dc__reply">
              <p className="mb-dc__body">{r.body}</p>
              <p className="mb-dc__by">
                <span>{r.author_name || 'A reader'}</span>
                {r.created_at && <time dateTime={r.created_at}>{fmtDay(r.created_at)}</time>}
              </p>
            </li>
          ))}
        </ol>
      )}
      {replying && <ReplyBox post={p} limits={limits} onClose={() => setReplying(false)} />}
    </article>
  )
}

function Compose({ topics, models, topic, setTopic, limits, formRef }) {
  const [f, setF] = useState({ title: '', body: '', author_name: '', model_id: '', website: '' })
  const [state, setState] = useState({ sending: false, sent: false, err: null })
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const L = limits || { title_min: 8, title_max: 120, body_min: 30, body_max: 4000, name_min: 2, name_max: 40, links_max: 2 }
  // the name is required (2026-10-20): every post is signed
  const ready = topic && f.title.trim().length >= L.title_min && f.body.trim().length >= L.body_min
    && f.author_name.trim().length >= (L.name_min || 2)

  const submit = async (e) => {
    e.preventDefault()
    setState({ sending: true, sent: false, err: null })
    try {
      await postDiscussion({ topic, ...f, model_id: f.model_id || null })
      setState({ sending: false, sent: true, err: null })
      setF({ title: '', body: '', author_name: '', model_id: '', website: '' })
    } catch (err) {
      setState({ sending: false, sent: false, err: err.message })
    }
  }

  const bodyLen = f.body.trim().length
  return (
    <aside className="tpl-dform" id="dc-form" aria-labelledby="dc-form-h" ref={formRef} tabIndex={-1}>
      <h2 className="tpl-dform__h" id="dc-form-h">Start a discussion</h2>
      <form onSubmit={submit}>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="dcf-title">Title</label>
          <input className="mib-num tpl-dform__in" id="dcf-title" type="text" value={f.title} onChange={set('title')}
                 maxLength={L.title_max} required placeholder="e.g. Opus 5 held the plan across a 40-file refactor" />
          <span className="mib-field__hint">{f.title.trim().length}/{L.title_max}</span>
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="dcf-topic">Topic</label>
          <div className="mib-select">
            <select id="dcf-topic" value={topic} onChange={(e) => setTopic(e.target.value)} required>
              <option value="" disabled>Choose a topic</option>
              {topics.map((t) => <option key={t.slug} value={t.slug}>{t.name}</option>)}
            </select>
          </div>
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="dcf-model">Model, if it is about one</label>
          <div className="mib-select">
            <select id="dcf-model" value={f.model_id} onChange={set('model_id')}>
              <option value="">Not about one model</option>
              {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </div>
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="dcf-body">What happened</label>
          <textarea className="tpl-tokarea tpl-dform__ta" id="dcf-body" value={f.body} onChange={set('body')} maxLength={L.body_max} rows={6} required
                    placeholder="What was the job, which model did you use, and what happened? What would you tell someone choosing a model for the same work?" />
          <span className="mib-field__hint">{bodyLen < L.body_min ? `At least ${L.body_min} characters` : `${bodyLen}/${L.body_max}`}</span>
        </div>
        <div className="mib-field">
          <label className="mib-field__label" htmlFor="dcf-name">Name</label>
          <input className="mib-num tpl-dform__in" id="dcf-name" type="text" value={f.author_name} onChange={set('author_name')}
                 maxLength={L.name_max} required placeholder="Shown with your post: a first name or a handle" />
        </div>
        {/* THE HONEYPOT: hidden from people and from screen readers; a bot that
            fills every field fills this one, and the server refuses the post. */}
        <label className="mb-dc__trap" aria-hidden="true">
          Website <input tabIndex={-1} autoComplete="off" value={f.website} onChange={set('website')} />
        </label>
        <p className="tpl-dform__msg" role="status">
          {state.sent && 'Thank you - your post is waiting for review. It appears here once a person has read it.'}
        </p>
        {state.err && <p className="tpl-dform__msg mb-dc__err" role="alert">{state.err}</p>}
        <button type="submit" className="mib-btn mib-btn--primary" disabled={!ready || state.sending}>
          {state.sending ? 'Sending…' : 'Post for review'}
        </button>
        <p className="tpl-dform__note">No account needed. We store no email and no address.</p>
      </form>
      <h3 className="mb-dc__gh">Posting guidelines</h3>
      <ul className="mb-dc__guide">{GUIDE.map((g) => <li key={g}>{g}</li>)}</ul>
    </aside>
  )
}

export default function Discussions() {
  useHead(discussionsIndex())
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  const [models, setModels] = useState([])
  const [topic, setTopic] = useState('')
  const [filter, setFilter] = useState('')
  const formRef = useRef(null)

  useEffect(() => {
    let alive = true
    discussionsPage().then((d) => alive && setData(d)).catch((e) => alive && setErr(e.message))
    // the most-reported models first, so the list starts with what people use
    modelCatalog().then((c) => {
      if (!alive || c?.reason) return
      setModels((c.models || []).filter((m) => m.voices > 0)
        .sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name)).slice(0, 120))
    }).catch(() => {})
    return () => { alive = false }
  }, [])

  const names = useMemo(() => Object.fromEntries(models.map((m) => [m.id, m.name])), [models])
  const modelName = (id) => names[id] || id
  const startOn = (slug) => {
    if (slug) setTopic(slug)
    const el = formRef.current
    if (!el) return
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    el.focus({ preventScroll: true })
  }

  const topics = data?.topics || []
  // EVERY TOPIC'S POSTS IN ONE LIST, NEWEST FIRST by when they were written,
  // each knowing its topic's name for the label on the card.
  const feed = useMemo(() => topics
    .flatMap((t) => t.posts.map((p) => ({ ...p, topic: t.slug, topicName: t.name })))
    .sort((x, y) => String(y.created_at).localeCompare(String(x.created_at))), [topics])
  const replyCount = feed.reduce((n, p) => n + (p.replies || []).length, 0)
  const withPosts = topics.filter((t) => t.posts.length).length
  const current = topics.find((t) => t.slug === filter) || null
  const shown = filter ? feed.filter((p) => p.topic === filter) : feed

  return (
    <div className="mb-dc">
      <section className="tpl-mx tpl-mx--disc" aria-labelledby="h1-dc">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li>Community</li>
                <li><span aria-current="page">Discussions</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-dc">AI model discussions from <span className="mib-underline mib-underline--ink">real work</span></h1>
            {data && (
              <p className="tpl-mx__meta">
                {plural(topics.length, 'topic', 'topics')} · {plural(feed.length, 'post', 'posts')} · {plural(replyCount, 'reply', 'replies')} · every one read by a person first
              </p>
            )}
            {data && (feed.length ? (
              <p className="tpl-mx__lead">
                <span className="mib-circle">{feed.length.toLocaleString('en-GB')}</span> {feed.length === 1 ? 'discussion' : 'discussions'} in{' '}
                {plural(withPosts, 'topic', 'topics')} of {topics.length}; the newest written on <span className="mib-highlight">{fmtDay(feed[0].created_at)}</span>.
              </p>
            ) : (
              <p className="tpl-mx__lead">
                <span className="mib-circle">{topics.length}</span> topics, <span className="mib-highlight">none with a post yet</span>: the discussions
                board is new. Start one, and it appears here once a person has read it.
              </p>
            ))}
            {err && <p className="mb-dc__wait" role="alert">The discussions could not be read: {err}</p>}
            {!data && !err && <p className="mb-dc__wait" role="status">Reading the discussions…</p>}
            {data && (
              <p className="tpl-dstart">
                <a href="#dc-form" className="mib-btn mib-btn--primary" onClick={(e) => { e.preventDefault(); startOn(topic) }}>Start a discussion</a>
              </p>
            )}
          </div>
          <aside className="tpl-mx__margin" aria-label="Notes">
            <Plate svg={tableArt} tone="t2" small num="Plate 1"
                   caption={data ? `The round table. ${plural(topics.length, 'topic', 'topics')} laid out, ${feed.length ? plural(feed.length, 'post', 'posts') : 'no posts yet'}.` : 'The round table.'} />
            <p className="mib-note mib-note--left"><span className="mib-note__label">Not a report</span>A discussion is a conversation. It sits beside the counted reports and is never added to them.</p>
            <p className="mib-note"><span className="mib-note__label">Read first</span>A person reads every post and reply before it appears. Nothing typed is lost, and nothing appears unread.</p>
          </aside>
        </div>
      </section>

      <div className="tpl-wrap tpl-disc">
        <section className="tpl-sec" aria-labelledby="h-dc-1">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="How it works" />
              <h2 className="tpl-h2" id="h-dc-1">Three steps to a first post</h2>
            </header>
          </div>
          <ol className="tpl-dsteps">
            {STEPS.map(([n, t, d]) => (
              <li key={n} className="tpl-dstep">
                <p className="tpl-dstep__n">{n}</p>
                <h3 className="tpl-dstep__t">{t}</h3>
                <p className="tpl-dstep__d">{d}</p>
              </li>
            ))}
          </ol>
        </section>

        {data && (
          <section className="tpl-sec" aria-labelledby="h-dc-2">
            <div className="tpl-sec__head">
              <header className="tpl-chapter__head">
                <Eyebrow num={2} label="Topics" count={topics.length} />
                <h2 className="tpl-h2" id="h-dc-2">Choose a topic</h2>
              </header>
              <p className="tpl-dek">
                {/* Written for a reader, not stitched from search terms (writing
                    handover, 2026-12-22). */}
                Talk to other engineers about the AI models you use: which one codes well on your codebase, which
                agents held up, how retrieval behaved on your documents, whether a local or open model was enough,
                and what the API cost you. A comparison from your own runs helps the next person more than any
                ranking.
              </p>
            </div>
            <div className="tpl-dgrid">
              <div className="mb-dc__main">
                {/* THE TILES ARE THE FILTER (2026-10-20): "All" and one per topic, each
                    with its count. Below them ONE list, newest first across every
                    topic - a topic with no posts adds no empty card. */}
                <ul className="tpl-dtiles" aria-label="Topics">
                  <li>
                    <button type="button" className="tpl-dtile" aria-pressed={!filter} onClick={() => setFilter('')}>
                      <b>All topics</b><span>Every discussion, newest first</span>
                      <small>{feed.length ? plural(feed.length, 'post', 'posts') : 'No posts yet'}</small>
                    </button>
                  </li>
                  {topics.map((t) => (
                    <li key={t.slug}>
                      <button type="button" className="tpl-dtile" aria-pressed={filter === t.slug}
                              onClick={() => setFilter(filter === t.slug ? '' : t.slug)}>
                        <b>{t.name}</b>
                        <small>{t.posts.length ? plural(t.posts.length, 'post', 'posts') : '0 posts · Be the first to post'}</small>
                      </button>
                    </li>
                  ))}
                </ul>
                {current && (
                  <div className="mb-dc__intro">
                    <p className="mb-dc__blurb">{current.blurb}</p>
                    <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={() => startOn(current.slug)}>Post on this topic</button>
                  </div>
                )}
                {shown.length ? (
                  <ol className="mb-dc__posts" aria-label={current ? `Discussions on ${current.name}` : 'Discussions, newest first'}>
                    {shown.map((p) => (
                      <li key={p.id}><Post p={p} modelName={modelName} limits={data.limits} topicName={filter ? null : p.topicName} /></li>
                    ))}
                  </ol>
                ) : (
                  // ABSENCE IS SAID (rule 4): an empty topic is a new board, not a quiet one.
                  <div className="tpl-absence" role="note">
                    <Art className="mb-dc__sketch" svg={drawerArt} />
                    <div>
                      <p className="tpl-absence__k">No posts yet</p>
                      <p className="tpl-absence__t">{current ? <>Nobody has started a discussion in {current.name}.</> : 'Nobody has started a discussion yet.'}</p>
                      <p className="tpl-absence__p">
                        Be the first:{' '}
                        <a href="#dc-form" className="mib-link" onClick={(e) => { e.preventDefault(); startOn(current ? current.slug : '') }}>start a discussion</a>.
                        An empty topic is a new board, not a quiet one.
                      </p>
                    </div>
                  </div>
                )}
              </div>
              <Compose topics={topics} models={models} topic={topic} setTopic={setTopic} limits={data.limits} formRef={formRef} />
            </div>
          </section>
        )}
      </div>
    </div>
  )
}
