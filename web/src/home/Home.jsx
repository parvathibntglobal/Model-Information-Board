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
 *   §4, §5       Rest.jsx     podcasts and talks (approved video write-ups), the FAQ, the closing band
 *
 * Loaded lazily from routes/Landing.jsx, so the home's styles and parts reach
 * a reader only on the home.
 */
import { useEffect, useState } from 'react'
import '../design/templates/batch-04/css/home-v2.css'
import '../design/home.css'
import Hook from './Hook'
import Starts from './Starts'
import Today from './Today'
import KiteBand from './KiteBand'
import Models from './Models'
import { Close, Questions, Videos, videosLabel } from './Rest'
import { useDiscussionPicks } from './DiscussionsRail'
import { useHomeMotion } from './motion'

// §4 is on every home since 2026-12-16: it reads the board's copy of the
// approved write-ups where the YouTube lane is not reachable (home/data.js).
const SECTIONS = [
  ['read', 'Read today'],
  ['kite-pulse', 'For teams'],
  ['models', 'Models'],
  // "Watched" while the discussions are held or empty; "Watched and
  // discussed" once picks show (#824 review): the menu never promises more
  // than the section has. Filled in below from the picks.
  ['videos', null],
  ['faq', 'Questions'],
]
const numOf = (id) => SECTIONS.findIndex(([s]) => s === id) + 1

// ARRIVING AT /#kite-pulse (2026-12-22): the menu, the footer and the board
// pages' Kite Pulse lines link here. The browser's own jump fires before the
// app has laid the page out, and the app then scrolls to the top on a new
// path, so the section is scrolled to after both; again as "Read today"
// fills in above it, until the reader scrolls for themselves.
function useHashSection(id) {
  useEffect(() => {
    if (window.location.hash !== `#${id}`) return undefined
    const go = () => document.getElementById(id)?.scrollIntoView({ block: 'start' })
    const timers = [0, 400, 1200].map((ms) => setTimeout(go, ms))
    const stop = () => timers.forEach(clearTimeout)
    const evs = ['wheel', 'touchstart', 'keydown']
    evs.forEach((e) => window.addEventListener(e, stop, { once: true, passive: true }))
    return () => { stop(); evs.forEach((e) => window.removeEventListener(e, stop)) }
  }, [id])
}

export default function Home() {
  const [root, setRoot] = useState(null)
  useHomeMotion(root)
  useHashSection('kite-pulse')
  const picks = useDiscussionPicks()
  const RAIL = SECTIONS.map(([id, label], i) => [id, `§${i + 1}`, label ?? videosLabel(picks)])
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
        <Videos num={numOf('videos')} picks={picks} />
        <Questions num={numOf('faq')} />
      </div>
      <Close />
    </div>
  )
}
