/**
 * THE HOME, redesigned (anooj, 2026-12-14), on the design team's T01 template
 * and its home-v2 visual layer (batch-04: `templates-04.css`, `home-v2.css`).
 * Both are "pending design approval" in the team's handover: this is a local
 * draft for the designer, not a sign-off.
 *
 * The order is anooj's: what AI can do for the reader's work first (models,
 * tools, coding platforms, and Kite Pulse for teams), then what to read
 * today, then the line through the models, then podcasts and talks, then
 * questions.
 *
 *   masthead     Hook.jsx     what are you working on? three places to start, and a picture
 *   start here   Starts.jsx   six illustrated ways in, each with a live line
 *   §1           Today.jsx    the newest essays (and in industries), our analysis, headlines
 *   §2           KiteBand.jsx Kite Pulse, the company's product for teams
 *   §3           Models.jsx   newest + pairs, leaderboards, tools, feed, updates, essays, assistants
 *   §4, §5       Rest.jsx     podcasts and talks (YouTube lane, only where it is set up), the FAQ, the closing band
 *
 * Loaded lazily from routes/Landing.jsx, so the home's styles and parts reach
 * a reader only on the home.
 */
import { useState } from 'react'
import '../design/templates/batch-04/css/home-v2.css'
import '../design/home.css'
import Hook from './Hook'
import Starts from './Starts'
import Today from './Today'
import KiteBand from './KiteBand'
import Models from './Models'
import { Close, Questions, Videos } from './Rest'
import { useHomeMotion } from './motion'
import { laneConfigured } from '../ytlane/api'

// §4 exists only where the YouTube lane is reachable (Rest.jsx says why), and
// the sections after it are numbered from what is actually on the page.
const SECTIONS = [
  ['read', 'Read today'],
  ['kite-pulse', 'For teams'],
  ['models', 'Models'],
  ...(laneConfigured ? [['videos', 'Podcasts']] : []),
  ['faq', 'Questions'],
]
const RAIL = SECTIONS.map(([id, label], i) => [id, `§${i + 1}`, label])
const numOf = (id) => SECTIONS.findIndex(([s]) => s === id) + 1

export default function Home() {
  const [root, setRoot] = useState(null)
  useHomeMotion(root)
  return (
    <div className="hv2 mb-home" ref={setRoot}>
      <Hook />
      <div className="tpl-wrap tpl-home">
        <Starts />
        <nav className="mib-rail mib-rail--strip tpl-strip" aria-label="Home page sections">
          <p className="mib-rail__title">On the home page</p>
          <ol>
            {RAIL.map(([id, num, label]) => (
              <li key={id}><a href={`#${id}`}><span className="mib-rail__num">{num}</span>{label}</a></li>
            ))}
          </ol>
        </nav>
        <Today />
        <KiteBand />
        <Models />
        {laneConfigured && <Videos num={numOf('videos')} />}
        <Questions num={numOf('faq')} />
      </div>
      <Close />
    </div>
  )
}
