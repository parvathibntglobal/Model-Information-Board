/**
 * THE HOME'S FIRST SCREEN (2026-12-14): the team's T01 masthead
 * (`tpl-mx--home`, home-v2's paper stage and kite), opening on the reader's
 * work rather than on the board: "what are you working on?" picks one of five
 * kinds of work, and each answers with three places to start.
 *
 * The three figures under it are counted from the model catalogue and the
 * news feed as served, each with what it was counted over (rule 7); while a
 * read is out, its figure says so rather than showing a zero (rule 6).
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Plate } from '../design/kit/Art'
import deskArt from '../design/art/home-desk.svg.html?raw'
import { useRead } from './data'
import { Kite } from './marks'

// The kinds of work, each with three places to start. Kite Pulse is the
// team's product for managing AI coding platforms; it needs a sign-in.
const WORK = [
  {
    key: 'code', label: 'I write code with AI',
    title: 'Code with a model that holds up on your work',
    steps: [
      { t: 'Pick a model for coding agents', d: 'Which models engineers reported working on agentic coding, and which failing.', to: '/best-ai-model/coding-agent', cta: 'Open the picker' },
      { t: 'Compare two side by side', d: 'Prices, context and what engineers reported, one model against another.', to: '/compare', cta: 'Compare models' },
      { t: 'Price your prompts first', d: 'Paste a prompt and see what it costs on each model.', to: '/token-counter', cta: 'Open the cost calculator' },
    ],
  },
  {
    key: 'team', label: 'I run an engineering team',
    title: 'See how your team really uses AI coding assistants',
    kite: true,
    steps: [
      { t: 'Track every tool and developer', d: 'Kite Pulse, our product, shows which AI coding tools and models your team uses, by developer and project.', to: '/kite-pulse', cta: 'Open Kite Pulse', signin: true },
      { t: 'Set a budget per team', d: 'In Kite Pulse, set an AI budget per team or project, with alerts.', to: '/kite-pulse', cta: 'See AI budgets', signin: true },
      { t: 'Choose the assistants', d: 'Assistants that work for you, with you, or code with you.', to: '/ai-assistants', cta: 'See AI assistants' },
    ],
  },
  {
    key: 'industry', label: 'I use AI in my industry',
    title: 'See how AI is used in your field',
    steps: [
      { t: 'Read AI in industries', d: 'Essays on AI across industries and roles.', to: '/blogs/ai-in-industries', cta: 'Read the essays' },
      { t: 'Know what the labs changed', d: 'Launches, price changes and retirements, each approved by a person before it is shown.', to: '/ai-news-headlines', cta: 'See model updates' },
      { t: 'Find a model for the job', d: 'Start from the task, and see which models engineers reported doing it.', to: '/best-ai-model', cta: 'Open the picker' },
    ],
  },
  {
    key: 'budget', label: 'I need a cheaper model that works',
    title: 'Pay less for the same job',
    steps: [
      { t: 'Filter every model by price', d: 'Tick what you need: context, tools, vision. The list narrows as you go.', to: '/ai-model-pricing', cta: 'Open pricing & specs' },
      { t: 'Cost a prompt on each model', d: 'One prompt, priced on every model with a listed price.', to: '/token-counter', cta: 'Open the cost calculator' },
      { t: 'Or run one yourself', d: 'How much GPU memory a local model needs, by size and quantisation.', to: '/local-llm-vram-calculator', cta: 'Open the VRAM calculator' },
    ],
  },
  {
    key: 'news', label: 'I keep up with AI',
    title: 'Know what changed, and what people found',
    steps: [
      { t: 'Read the day’s news', d: 'Headlines from labs, news sites and newsletters, with our analysis each morning.', to: '/ai-news', cta: 'Open the news' },
      { t: 'Check model updates', d: 'Launches, price changes and retirements, each approved by a person.', to: '/ai-news-headlines', cta: 'See model updates' },
      { t: 'See what engineers report', d: 'Each new report on a model, as it is filed.', to: '/evidence', cta: 'Open the evidence feed' },
    ],
  },
]

// The first ways in, under the masthead: the team's "popular searches" index,
// named for what it is. The board does not count searches, so it does not
// call these popular.
export const STARTS = [
  { k: 'picker', t: 'Models for coding agents', to: '/best-ai-model/coding-agent' },
  { k: 'compare', t: 'Compare two models', to: '/compare' },
  { k: 'tool', t: 'What a prompt costs', to: '/token-counter' },
  { k: 'news', t: 'Today’s AI news', to: '/ai-news' },
  { k: 'blogs', t: 'AI in industries', to: '/blogs/ai-in-industries' },
  { k: 'kite pulse', t: 'Your team’s AI coding use', to: '/kite-pulse' },
]

const n = (v) => Number(v).toLocaleString('en-GB')
const TODAY = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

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

function WorkPicker() {
  const [at, setAt] = useState(WORK[0].key)
  const pick = WORK.find((x) => x.key === at)
  return (
    <div className="mb-work">
      <p className="mb-work__q" id="work-q">What are you working on?</p>
      <div className="mib-chip-group" role="group" aria-labelledby="work-q">
        {WORK.map((x) => (
          <button key={x.key} type="button" className="mib-chip" aria-pressed={x.key === at} aria-controls="work-path"
                  onClick={() => setAt(x.key)}>
            {x.label}
          </button>
        ))}
      </div>
      <div className="mb-work__path" id="work-path" aria-live="polite" key={pick.key}>
        <p className="mb-work__title">{pick.title}</p>
        <div className="mib-steps mb-work__steps"><ol className="mib-steps__list">
          {pick.steps.map((s) => (
            <li className="mib-step" key={s.t}>
              <span className="mib-step__num" aria-hidden="true" />
              <h3 className="mib-step__title">{s.t}</h3>
              <div className="mib-step__body">
                <p>{s.d}</p>
                <p>
                  <Link className="mib-link" to={s.to}>
                    <span className="mib-link__text">{s.cta}</span><span className="mib-link__arrow" aria-hidden="true">→</span>
                  </Link>
                  {s.signin && <span className="mb-work__signin">sign-in needed</span>}
                </p>
              </div>
            </li>
          ))}
        </ol></div>
        {pick.kite && (
          <p className="mib-note mib-note--left mb-work__kite">
            <span className="mib-note__label">Kite Pulse · our product</span>
            AI coding analytics for teams: how your developers use AI coding assistants, across tools,
            models and projects, with budgets and alerts.
          </p>
        )}
      </div>
    </div>
  )
}

function Figures() {
  const cat = useRead('catalog')
  const news = useRead('news')
  const models = cat.data?.models
  const voiced = models ? models.filter((m) => m.voices > 0).length : null
  const pop = news.data?.population
  const wait = (r) => (r.error ? 'could not be read' : 'counting…')
  return (
    <dl className="mib-databox mib-databox--compact tpl-home__figs">
      <div className="mib-databox__item">
        <dt>Models listed</dt>
        <dd className="mib-databox__value">{models ? n(models.length) : '–'}</dd>
        <dd className="mib-databox__sub">{models ? 'in the catalogue, with price and specs' : wait(cat)}</dd>
      </div>
      <div className="mib-databox__item">
        <dt>With engineer reports</dt>
        <dd className="mib-databox__value">{voiced != null ? n(voiced) : '–'}</dd>
        <dd className="mib-databox__sub">{voiced != null ? `of the ${n(models.length)}, counted by person` : wait(cat)}</dd>
      </div>
      <div className="mib-databox__item">
        <dt>Headlines this week</dt>
        <dd className="mib-databox__value">{pop ? n(pop.items_in_window) : '–'}</dd>
        <dd className="mib-databox__sub">{pop ? `from the ${n(pop.sources_listed)} sources we read, last 7 days` : wait(news)}</dd>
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
          <p className="tpl-mx__meta">Edition of {TODAY}</p>
          <p className="tpl-mx__lead">
            The models, tools and coding platforms that save time, chosen from{' '}
            <span className="mib-highlight">what engineers report in real work</span>, not from a ranking.
            Say what you do, and start there.
          </p>
          <WorkPicker />
          <Figures />
        </div>
        <aside className="tpl-mx__margin" aria-label="Notes">
          <Kite />
          <Plate svg={deskArt} tone="t3" className="hv2-bench" num="Plate 1"
                 caption="The desk. A model, a tool and a platform for each job, and the people who reported using them." />
          <p className="mib-note mib-note--left">
            <span className="mib-note__label">How to read this page</span>
            Every figure says what it counted. Where nobody has reported on something yet, the page says
            so, and never fills the gap.
          </p>
        </aside>
      </div>
    </section>
  )
}
