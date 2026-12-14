/**
 * THE HOME, redesigned (anooj, 2026-12-14), on the design team's T01 template
 * and its home-v2 visual layer (batch-04: `templates-04.css`, `home-v2.css`).
 * Both are "pending design approval" in the team's handover: this is a local
 * draft for the designer, not a sign-off.
 *
 * The order is anooj's: what AI can do for the reader's work first (models,
 * tools, coding platforms, and Kite Pulse for teams), then what to read
 * today, then the line through the models, then research, then questions.
 *
 *   masthead     Hook.jsx     what are you working on? three places to start
 *   §1           Today.jsx    essays (and in industries), our analysis, headlines
 *   §2           Models.jsx   newest + pairs, leaderboards, tools, feed, updates, essays, assistants
 *   §3, §4       Rest.jsx     research essays, the FAQ, the closing band
 *
 * Loaded lazily from routes/Landing.jsx, so the home's styles and parts reach
 * a reader only on the home.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import '../design/templates/batch-04/css/home-v2.css'
import '../design/home.css'
import Hook, { STARTS } from './Hook'
import Today from './Today'
import Models from './Models'
import { Close, Questions, Research } from './Rest'
import { useHomeMotion } from './motion'

const RAIL = [
  ['read', '§1', 'Read today'],
  ['models', '§2', 'Models'],
  ['research', '§3', 'Research'],
  ['faq', '§4', 'Questions'],
]

export default function Home() {
  const [root, setRoot] = useState(null)
  useHomeMotion(root)
  return (
    <div className="hv2 mb-home" ref={setRoot}>
      <Hook />
      <div className="tpl-wrap tpl-home">
        <nav className="tpl-pop" aria-labelledby="pop-home">
          <p className="tpl-pop__title" id="pop-home">Start here</p>
          <ol className="tpl-pop__list">
            {STARTS.map((s) => (
              <li key={s.to + s.t}>
                <Link className="tpl-pop__a" to={s.to}>
                  <span className="tpl-pop__k">{s.k}</span>{s.t}<span className="tpl-pop__ar" aria-hidden="true">→</span>
                </Link>
              </li>
            ))}
          </ol>
        </nav>
        <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Home page sections">
          <p className="mib-rail__title">On the home page</p>
          <ol>
            {RAIL.map(([id, num, label]) => (
              <li key={id}><a href={`#${id}`}><span className="mib-rail__num">{num}</span>{label}</a></li>
            ))}
          </ol>
        </nav>
        <Today />
        <Models />
        <Research />
        <Questions />
      </div>
      <Close />
    </div>
  )
}
