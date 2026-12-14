/**
 * THE HOME'S FIRST SCREEN (2026-12-14): the team's T01 masthead
 * (`tpl-mx--home`, home-v2's paper stage and kite), opening on the reader's
 * work rather than on the board.
 *
 * Under the headline and the plate, "what are you working on?" runs the full
 * width: five kinds of work, each with three places to start and, beside
 * them, a picture of that work drawn from what the board holds (the coding
 * tools Kite Pulse reads, the team's Office, the industries, list prices, the
 * newest headlines). Revised the same day on anooj's review: no edition date,
 * no lead in the prompt's words, less about models, no blank margin, and no
 * figure that reads as "most models have no reports".
 */
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Art, Plate } from '../design/kit/Art'
import deskArt from '../design/art/home-desk.svg.html?raw'
import officeArt from '../design/art/kp-office.svg.html?raw'
import { useRead } from './data'
import { KP_SITE, KP_TOOLS } from './kitepulse'
import { Kite, since } from './marks'
import { headlines } from './Today'

// The kinds of work, each with three places to start. A step with `href`
// leaves the board for Kite Pulse's own site.
const WORK = [
  {
    key: 'code', label: 'I build software with AI',
    title: 'Get more out of your coding assistant',
    side: 'tools',
    steps: [
      { t: 'Choose the assistant', d: 'Coding builders, workspaces and personal assistants side by side, with how many people reported on each.', to: '/ai-assistants', cta: 'See AI assistants' },
      { t: 'Learn the habits that work', d: 'Long-form guides for working with AI coding tools, from setup to review.', to: '/blogs/guides', cta: 'Read the guides' },
      { t: 'Pick the model behind it', d: 'Which models engineers reported working for agentic coding, and which failing.', to: '/best-ai-model/coding-agent', cta: 'Open the picker' },
    ],
  },
  {
    key: 'team', label: 'I lead an engineering team',
    title: 'See how your team really uses AI coding tools',
    side: 'office',
    steps: [
      { t: 'One view across ten coding tools', d: 'Kite Pulse, our product, reads the session history Claude Code, Cursor, Copilot and seven more already keep, and shows who is working on what.', href: KP_SITE, cta: 'Visit Kite Pulse' },
      { t: 'Catch stuck work early', d: 'Repeated failures, stuck agents and Claude plan limits show up while there is still time to act.', href: KP_SITE, cta: 'How it flags problems' },
      { t: 'Know what AI costs', d: 'Token use and estimated cost per tool, person and project, with a monthly budget per team and alerts.', href: KP_SITE, cta: 'AI spend and budgets' },
    ],
  },
  {
    key: 'industry', label: 'I use AI in my industry',
    title: 'See how AI is used in your field',
    side: 'industries',
    steps: [
      { t: 'Read AI in industries', d: 'Essays on AI across industries and roles.', to: '/blogs/ai-in-industries', cta: 'Read the essays' },
      { t: 'Follow the day’s news', d: 'Headlines from labs, news sites and newsletters, with our analysis each morning.', to: '/ai-news', cta: 'Open the news' },
      { t: 'Find a tool for the job', d: 'Start from the task and see what people reported doing it.', to: '/best-ai-model', cta: 'Start from the task' },
    ],
  },
  {
    key: 'budget', label: 'I want to spend less on AI',
    title: 'Pay less for the same work',
    side: 'prices',
    steps: [
      { t: 'Cost a prompt before you run it', d: 'Paste a prompt and see what it costs on every model with a listed price.', to: '/token-counter', cta: 'Open the cost calculator' },
      { t: 'Filter by what you need', d: 'Tick context, tools or vision, and the list narrows to what fits.', to: '/ai-model-pricing', cta: 'Open pricing & specs' },
      { t: 'Run it on your own machine', d: 'How much GPU memory a local model needs, by size and quantisation.', to: '/local-llm-vram-calculator', cta: 'Open the VRAM calculator' },
    ],
  },
  {
    key: 'news', label: 'I keep up with AI',
    title: 'Know what changed, and what it means',
    side: 'news',
    steps: [
      { t: 'Read our analysis', d: 'Short pieces each morning on what the day’s news means, each approved by a person.', to: '/ai-news', cta: 'Open the news' },
      { t: 'Check the launches', d: 'Launches, price changes and retirements, each approved by a person.', to: '/ai-news-headlines', cta: 'See model updates' },
      { t: 'Read what practitioners report', d: 'New reports from people using AI at work, as they are filed.', to: '/evidence', cta: 'Open the evidence feed' },
    ],
  },
]

const n = (v) => Number(v).toLocaleString('en-GB')

/** The headline, one span per word for home-v2's word-by-word entrance. */
function Title({ id }) {
  let i = 0
  const w = (word) => <span className="hv2-w" key={i}><span style={{ '--_i': i++ }}>{word}</span></span>
  const words = (s) => s.split(' ').flatMap((x, k, all) => (k < all.length - 1 ? [w(x), ' '] : [w(x)]))
  return (
    <h1 className="tpl-mx__title hv2-words" id={id}>
      {words('Make AI')} <span className="hv2-w"><span style={{ '--_i': i++ }}><span className="mib-underline mib-underline--ink">work</span></span></span>{' '}
      {words('for the job in front of you')}
    </h1>
  )
}

function Go({ s }) {
  const inner = <><span className="mib-link__text">{s.cta}</span><span className="mib-link__arrow" aria-hidden="true">{s.href ? '↗' : '→'}</span></>
  return s.href
    ? <a className="mib-link" href={s.href} target="_blank" rel="noopener">{inner}</a>
    : <Link className="mib-link" to={s.to}>{inner}</Link>
}

/* ---- the picture beside each kind of work ---- */

function SideTools() {
  return (
    <figure className="mb-side">
      <p className="mb-side__k">The coding tools in one view</p>
      <ul className="mb-toolchips">
        {KP_TOOLS.map((t, i) => <li key={t} style={{ '--_i': i }}>{t}</li>)}
      </ul>
      <div className="mb-day" aria-hidden="true">
        <p className="mb-day__k">One developer’s day, one timeline</p>
        <div className="mb-day__bar">
          <i style={{ '--_s': '4%', '--_e': '46%' }}>Claude Code</i>
          <i className="is-b" style={{ '--_s': '56%', '--_e': '96%' }}>Cursor</i>
        </div>
        <div className="mb-day__ticks"><span>morning</span><span>lunch</span><span>afternoon</span></div>
      </div>
      <figcaption>
        The ten AI coding tools Kite Pulse reads, so a developer who uses Claude Code in the morning and Cursor
        in the afternoon shows up in one place. <a href={KP_SITE} target="_blank" rel="noopener">Kite Pulse ↗</a>
      </figcaption>
    </figure>
  )
}

function SideOffice() {
  return (
    <figure className="mb-side mb-side--art">
      <Art className="mb-side__art" svg={officeArt} />
      <figcaption>
        Kite Pulse’s Office: each developer’s AI agent at its desk, with what it is doing, where it is stuck and
        how much of the plan is used. An illustration, not customer data.
      </figcaption>
    </figure>
  )
}

function SideIndustries() {
  const r = useRead('industries')
  const ds = r.data?.domains
  return (
    <figure className="mb-side">
      <p className="mb-side__k">The industries we follow{ds ? ` · ${ds.length}` : ''}</p>
      {r.error && <p className="mb-quiet">The industries could not be read: {r.error}</p>}
      {!r.error && !ds && <div className="mb-skel" style={{ height: 140 }} />}
      {ds && (
        <ul className="mb-toolchips mb-toolchips--soft">
          {ds.map((d, i) => <li key={d.key} style={{ '--_i': i }}>{d.name}</li>)}
        </ul>
      )}
      <figcaption><Link to="/blogs/ai-in-industries">AI in industries</Link>, essays by field and role.</figcaption>
    </figure>
  )
}

function SidePrices() {
  const r = useRead('catalog')
  const rows = useMemo(() => (r.data?.models || [])
    .filter((m) => m.price_state === 'priced' && Number.isFinite(m.price_out) && (m.types || []).includes('text') && m.voices > 0)
    .sort((a, b) => b.voices - a.voices)
    .slice(0, 6)
    .sort((a, b) => a.price_out - b.price_out), [r.data])
  const top = Math.max(1, ...rows.map((m) => m.price_out))
  return (
    <figure className="mb-side">
      <p className="mb-side__k">Output price per 1M tokens</p>
      {r.error && <p className="mb-quiet">The prices could not be read: {r.error}</p>}
      {!r.error && !r.data && <div className="mb-skel" style={{ height: 160 }} />}
      {rows.length > 0 && (
        <ol className="mb-minibars">
          {rows.map((m, i) => (
            <li key={m.id} style={{ '--_w': `${(m.price_out / top) * 100}%`, '--_i': i }}>
              <span>{m.name}</span><i aria-hidden="true" /><b>${m.price_out}</b>
            </li>
          ))}
        </ol>
      )}
      <figcaption>The six most-reported text models with a listed price, cheapest first. Check prices with the provider.</figcaption>
    </figure>
  )
}

function SideNews() {
  const r = useRead('news')
  const items = headlines(r.data)?.slice(0, 4)
  const [now] = useState(() => Date.now())
  return (
    <figure className="mb-side">
      <p className="mb-side__k">Just in</p>
      {r.error && <p className="mb-quiet">The headlines could not be read: {r.error}</p>}
      {!r.error && !items && <div className="mb-skel" style={{ height: 160 }} />}
      {items && (
        <ol className="mb-justin">
          {items.map((h) => (
            <li key={h.id}><Link to={`/news/${encodeURIComponent(h.id)}`}>{h.title}</Link><small>{h.label} · {since(h.at, now)}</small></li>
          ))}
        </ol>
      )}
      <figcaption>The newest headlines from the {r.data ? n(r.data.population.sources_listed) : ''} sources we read.</figcaption>
    </figure>
  )
}

const SIDES = { tools: SideTools, office: SideOffice, industries: SideIndustries, prices: SidePrices, news: SideNews }

function WorkBoard() {
  const [at, setAt] = useState(WORK[0].key)
  const pick = WORK.find((x) => x.key === at)
  const Side = SIDES[pick.side]
  return (
    <div className="mb-work">
      <p className="mb-work__q" id="work-q">What are you working on?</p>
      <div className="mib-chip-group mb-work__chips" role="group" aria-labelledby="work-q">
        {WORK.map((x) => (
          <button key={x.key} type="button" className="mib-chip" aria-pressed={x.key === at} aria-controls="work-path"
                  onClick={() => setAt(x.key)}>
            {x.label}
          </button>
        ))}
      </div>
      <div className="mb-work__board" id="work-path" aria-live="polite" key={pick.key}>
        <div className="mb-work__path">
          <p className="mb-work__title">{pick.title}</p>
          <div className="mib-steps mb-work__steps">
            <ol className="mib-steps__list">
              {pick.steps.map((s) => (
                <li className="mib-step" key={s.t}>
                  <span className="mib-step__num" aria-hidden="true" />
                  <h3 className="mib-step__title">{s.t}</h3>
                  <div className="mib-step__body"><p>{s.d}</p><p><Go s={s} /></p></div>
                </li>
              ))}
            </ol>
          </div>
        </div>
        <Side />
      </div>
    </div>
  )
}

function Figures() {
  const cat = useRead('catalog')
  const news = useRead('news')
  const models = cat.data?.models
  const pop = news.data?.population
  const wait = (r) => (r.error ? 'could not be read' : 'counting…')
  return (
    <dl className="mib-databox mib-databox--compact tpl-home__figs">
      <div className="mib-databox__item">
        <dt>AI coding tools</dt>
        <dd className="mib-databox__value">{KP_TOOLS.length}</dd>
        <dd className="mib-databox__sub">read into one view by Kite Pulse</dd>
      </div>
      <div className="mib-databox__item">
        <dt>Models to compare</dt>
        <dd className="mib-databox__value">{models ? n(models.length) : '–'}</dd>
        <dd className="mib-databox__sub">{models ? 'with specs, and prices where listed' : wait(cat)}</dd>
      </div>
      <div className="mib-databox__item">
        <dt>Headlines this week</dt>
        <dd className="mib-databox__value">{pop ? n(pop.items_in_window) : '–'}</dd>
        <dd className="mib-databox__sub">{pop ? `from the ${n(pop.sources_listed)} sources we read` : wait(news)}</dd>
      </div>
    </dl>
  )
}

export default function Hook() {
  return (
    <section className="tpl-mx tpl-mx--home" aria-labelledby="h1-home">
      <div className="tpl-mx__inner">
        <div className="tpl-mx__main">
          <Title id="h1-home" />
          <p className="tpl-mx__lead">
            A new model, agent or coding tool arrives every week. Tell us the work you do and we’ll show you{' '}
            <span className="mib-highlight">what to use, what it costs, and how your team keeps track of it</span>.
          </p>
          <Figures />
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <Kite />
          <Plate svg={deskArt} tone="t3" className="hv2-bench" num="Plate 1"
                 caption="The desk. A model, a tool and a platform for each job." />
        </aside>
      </div>
      <WorkBoard />
    </section>
  )
}
