import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { feedDiscussionsRail } from '../api'
import '../styles/feed-discussions.css'

/**
 * THE LATEST DISCUSSIONS RAIL (2026-12-21, PROPOSED, feat/public-discussions):
 * the newest picks (`home_rail_count`, contract/feed_discussions.yaml) under the
 * video section, each a card that opens /ai-discussions.
 *
 * NO EMBED HERE, so the home page loads no platform's script: an X or Reddit
 * pick is "A post on X" and its shown date (`time`, `time_is`); a Substack post or GitHub repository is
 * its official title. Fetched live, never saved into the home page by the build
 * (web/prerender.js LIVE_ONLY_READS), so a struck pick leaves on the next load.
 * With no picks, or the read unavailable, the rail is not drawn: the page
 * itself says why.
 */

const PLATFORM = { x: 'X', reddit: 'Reddit', substack: 'Substack', github: 'GitHub', dailydev: 'daily.dev' }
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }) : '')

export default function DiscussionsRail() {
  const [data, setData] = useState(null)
  useEffect(() => {
    let live = true
    feedDiscussionsRail().then((d) => { if (live) setData(d) }).catch(() => { if (live) setData(null) })
    return () => { live = false }
  }, [])
  // Not launched (`held_until`, contract/publication.yaml): the home page does
  // not link the page until it is.
  const items = data && !data.live_only && !data.reason && !data.held_until ? data.items || [] : []
  if (!items.length) return null
  return (
    <section className="tpl-sec" aria-labelledby="h-home-disc">
      <div className="tpl-sec__head">
        <h2 className="tpl-h2" id="h-home-disc">Latest AI discussions, picked by a person</h2>
      </div>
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
    </section>
  )
}
