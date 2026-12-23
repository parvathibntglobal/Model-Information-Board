import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { feedDiscussionsRail } from '../api'
import '../styles/feed-discussions.css'

/**
 * THE LATEST DISCUSSIONS, INSIDE THE HOME PAGE'S "WATCHED AND DISCUSSED"
 * SECTION (2026-12-21, PROPOSED, feat/public-discussions; moved inside the
 * videos section 2026-12-22, anooj: "merge it into the videos section"):
 * the newest picks (`home_rail_count`, contract/feed_discussions.yaml) below the
 * videos, each a card that opens /ai-discussions. Rendered by `Videos`
 * (home/Rest.jsx), never as a section of its own.
 *
 * NO EMBED HERE, so the home page loads no platform's script: an X or Reddit
 * pick is "A post on X" and its shown date (`time`, `time_is`); a Substack post,
 * GitHub repository or daily.dev post is its official title. Fetched live, never
 * saved into the home page by the build (web/prerender.js LIVE_ONLY_READS), so a
 * struck pick leaves on the next load. With no picks, the read unavailable, or
 * the page not launched (`held_until`, contract/publication.yaml), nothing is
 * drawn and the section is the videos alone: the home page does not link the
 * page until it is launched.
 */

const PLATFORM = { x: 'X', reddit: 'Reddit', substack: 'Substack', github: 'GitHub', dailydev: 'daily.dev' }
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')

/** The picks to show, or null while there are none; `Videos` asks before it words its dek. */
export function useDiscussionPicks() {
  const [data, setData] = useState(null)
  useEffect(() => {
    let live = true
    feedDiscussionsRail().then((d) => { if (live) setData(d) }).catch(() => { if (live) setData(null) })
    return () => { live = false }
  }, [])
  const items = data && !data.live_only && !data.reason && !data.held_until ? data.items || [] : []
  return items.length ? items : null
}

export default function DiscussionsRail({ items }) {
  if (!items?.length) return null
  return (
    <div className="fd-home" role="group" aria-labelledby="h-home-disc">
      <h3 className="tpl-h3" id="h-home-disc">Discussed: posts a person picked from the feeds</h3>
      <DiscussionCards items={items} />
    </div>
  )
}

/**
 * The cards and the "All the latest picks" link alone, without a heading:
 * the home section above draws them under an h3, the Watched and discussed
 * page (ytlane/VideosHub.jsx, 2026-12-23) under its own numbered section.
 */
export function DiscussionCards({ items }) {
  if (!items?.length) return null
  return (
    <>
      <ul className="fd-rail">
        {items.map((it) => {
          const name = PLATFORM[it.platform] || it.platform
          const key = `${it.platform}|${it.embed?.status_id || it.embed?.post_id || it.url}`
          return (
            <li key={key}>
              <Link className="fd-card" to="/ai-discussions">
                <b>{it.form === 'official' ? it.title : `A post on ${name}`}</b>
                <span>{it.form === 'official' ? `${name} · ` : ''}{it.time_is === 'picked' ? 'picked ' : ''}{fmtDay(it.time)}</span>
              </Link>
            </li>
          )
        })}
      </ul>
      <p className="tpl-essays__all">
        <Link className="mib-link mib-link--mono" to="/ai-discussions"><span className="mib-link__text">All the latest picks</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </>
  )
}
