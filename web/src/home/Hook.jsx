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
import { PhotoPlate } from '../design/kit/Art'
import deskPic from '../design/art/home/hero-desk.webp'
import teamPic from '../design/art/home/side-team.webp'
import { useRead } from './data'
import FlyKite from './FlyKite'
import { KP_SECTION, KP_TOOLS, isInPage } from './kitepulse'
import { since } from './marks'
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
      { t: 'Pick the model behind it', d: 'Which models engineers said worked for agentic coding, and which failed.', to: '/best-ai-model/coding-agent', cta: 'Open the picker' },
    ],
  },
  {
    key: 'team', label: 'I lead an engineering team',
    title: 'See how your team really uses AI coding tools',
    side: 'office',
    steps: [
      { t: 'One view across ten coding tools', d: 'Kite Pulse, our product, reads the session history Claude Code, Cursor, Copilot and seven more already keep, and shows who is working on what.', href: KP_SECTION, cta: 'Kite Pulse, further down this page' },
      { t: 'Catch stuck work early', d: 'Repeated failures, stuck agents and Claude plan limits show up while there is still time to act.', href: KP_SECTION, cta: 'What each role sees' },
      { t: 'Know what AI costs', d: 'Token use and estimated cost per tool, person and project, with a monthly budget per team and alerts.', href: KP_SECTION, cta: 'A week with Kite Pulse' },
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

/**
 * The headline, one span per word for home-v2's word-by-word entrance. Board
 * first (writing handover, 2026-12-22, 1C): what a reader can do here, AI models
 * and coding tools, counted from engineers' reports. seo/keyword_plan.yaml
 * `page: home` records the same h1. Was "Skip the hype. Find the best AI model
 * for the job", a stock phrase that left out news, assistants and Kite Pulse.
 */
function Title({ id }) {
  let i = 0
  const w = (word) => <span className="hv2-w" key={i}><span style={{ '--_i': i++ }}>{word}</span></span>
  const words = (s) => s.split(' ').flatMap((x, k, all) => (k < all.length - 1 ? [w(x), ' '] : [w(x)]))
  return (
    <h1 className="tpl-mx__title hv2-words" id={id}>
      {/* BOARD FIRST (writing handover, 2026-12-22, 1C; anooj chose it over the
          product-first line): what a reader can do on this page today. "Work
          and which fail", not "work" (Parvathi, #834 review): reports say a
          job worked, failed or neither, so "work" alone promised one outcome. */}
      {words('See which')}{' '}
      <span className="hv2-w"><span style={{ '--_i': i++ }}><span className="mib-underline mib-underline--ink">AI models</span></span></span>{' '}
      {words('and coding tools work and which fail,')}<br />
      {words('counted from what')}{' '}
      {/* kept together, so a phone never leaves "report" on a line alone */}
      <span style={{ whiteSpace: 'nowrap' }}>{words('engineers report')}</span>
    </h1>
  )
}

function Go({ s }) {
  const inPage = isInPage(s.href)
  const inner = <><span className="mib-link__text">{s.cta}</span><span className="mib-link__arrow" aria-hidden="true">{inPage ? '↓' : s.href ? '↗' : '→'}</span></>
  if (inPage) return <a className="mib-link" href={s.href}>{inner}</a>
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
        in the afternoon shows up in one place. <a href={KP_SECTION}>More on Kite Pulse below</a>
      </figcaption>
    </figure>
  )
}

function SideOffice() {
  return (
    <figure className="mb-side mb-side--art">
      <div className="mb-side__art mb-pic" data-look="">
        <img src={teamPic} alt="A clay model of a team lead looking at a wall screen of coloured bars while two people work at laptops"
             width="1100" height="619" loading="lazy" decoding="async" />
      </div>
      <figcaption>
        Kite Pulse shows each developer’s AI agent: what it is doing, where it is stuck and how much of the plan
        is used. The picture is an AI-generated illustration, not the product’s screen or customer data.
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

/**
 * THE LEAD (writing handover, 2026-12-22, 1D): the next fact after the headline,
 * then what the reader can do. Was four products in one sentence. The count is
 * the catalogue's own `voiced` (judge/catalog.py), read where it is shown; until
 * it arrives the sentence goes without a number, never with a stale one.
 */
function Lead() {
  const cat = useRead('catalog').data
  const v = typeof cat?.voiced === 'number' ? cat.voiced : null
  return (
    <p className="tpl-mx__lead">
      {v === null
        ? 'Models with reports from the engineers who used them. '
        : `${n(v)} ${v === 1 ? 'model has reports' : 'models have reports'} from the engineers who used them. `}
      Compare them by job, price and benchmark, then{' '}
      <span className="mib-highlight">see an estimate of what your own team spends on AI coding tools</span>.
    </p>
  )
}

export default function Hook() {
  return (
    <section className="tpl-mx tpl-mx--home" aria-labelledby="h1-home">
      <div className="tpl-mx__inner" data-kite-zone="">
        <div className="tpl-mx__main">
          <Title id="h1-home" />
          <Lead />
          <Figures />
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <PhotoPlate src={deskPic} width={1152} height={864} tone="t3" className="hv2-bench" num="Plate 1" look eager
                      alt="A clay model of a work desk: a laptop, a string of pinned cards, a lamp, a plant and a calculator"
                      caption="The desk. A model, a tool and a platform for each job. AI-generated illustration; the kite follows your pointer.">
            {/* tied to the right-hand post of the card string in the picture */}
            <FlyKite tie={[0.566, 0.425]} home={[0.74, 0.14]} roam={{ x: [0.08, 0.94], y: [0.02, 0.34] }} size={0.17} />
          </PhotoPlate>
        </aside>
      </div>
      <WorkBoard />
    </section>
  )
}
