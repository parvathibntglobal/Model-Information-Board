import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { evidenceFeed, feedModels } from '../api'
import { evidencePath } from '../catalog/format'
import { Report as FeedReport } from '../evidence/parts'
import '../styles/evidence.css'

/**
 * THE EVIDENCE FEED, AS A PREVIEW (2026-11-30, anooj): the reports behind the
 * counts - our checked paraphrase of each, the extractor's polarity, its tags
 * and its source (Reddit and X only as their own embeds: evidence/parts.jsx
 * SourceLine). The same feed as /evidence, newest first, cut to `limit`, on a
 * model's page (`fixed`). The hub's chooser went 2026-11-30 with the hub's own
 * feed section: one place per piece of data.
 *
 * A PREVIEW SHOWS WHAT IT CAN SHOW WHOLE: a report with our paraphrase and a
 * source this page may show. The rest are counted and listed in full on
 * /evidence, never dropped from it (rule 4).
 */

const short = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

export default function EvidencePreview({ fixed, limit }) {
  const [seated, setSeated] = useState(null)
  const [polarity, setPolarity] = useState('')
  const [feed, setFeed] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let live = true
    feedModels().then((d) => { if (live) setSeated(new Set(d.ids || [])) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [])
  const chosen = useMemo(() => (seated && seated.has(fixed.id) ? fixed : null), [seated, fixed])
  useEffect(() => {
    if (!chosen) return undefined
    let live = true
    setFeed(null)
    evidenceFeed(chosen.id, { polarity: polarity || undefined })
      .then((d) => { if (live) setFeed(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [chosen?.id, polarity])

  const whole = (feed?.items || []).filter((it) => it.paraphrase && it.source?.kind !== 'withheld')
  if (error) return <p className="nx-quiet">The evidence feed couldn&apos;t be loaded just now.</p>
  if (!seated) return <div className="nx-loading">Loading the evidence feed…</div>
  if (!chosen) {
    // NOT IN THE FEED IS NOT "NO REPORTS" (rule 4): the feed covers the models
    // the board lists (judge/feed/items.py seated_keys); a model outside it can
    // still have reports, counted on its reports page.
    if (fixed.voices > 0) {
      return (
        <p className="nx-quiet">
          The evidence feed covers the models the board lists, and {short(fixed)} is not one of them yet. Its{' '}
          {fixed.reports} {fixed.reports === 1 ? 'report is' : 'reports are'} counted above, and{' '}
          every job, capability and metric it was reported on is listed on this page.
        </p>
      )
    }
    return <p className="nx-quiet">No engineer has reported on this model yet. That is an absence of reports, not a verdict.</p>
  }
  const byPol = feed?.counts?.reports_by_polarity
  return (
    <div className="mh-feed">
      <div className="mh-feed-bar">
        {[['', 'All'], ['positive', 'Working'], ['negative', 'Problems']].map(([k, l]) => (
          <button key={k || 'all'} type="button" className={`chip${polarity === k ? ' chip-on' : ''}`} onClick={() => setPolarity(k)}>
            {l}{byPol && k && <span className="x"> {k === 'positive' ? byPol.positive : byPol.negative}</span>}
          </button>
        ))}
        {feed && (
          <span className="nx-dim mh-count">
            {/* A ZERO IS ONE PLAIN SENTENCE (writing handover, 2026-12-22):
                "0 reports on X; the newest 0 ... shown here" read as a template. */}
            {feed.matching === 0
              ? `No reports on ${short(chosen)} yet.`
              : `${feed.matching} ${feed.matching === 1 ? 'report' : 'reports'} on ${short(chosen)}; the newest ${Math.min(limit, whole.length)} with our paraphrase and a source shown here`}
            {feed.paraphrased < feed.matching && ` · ${feed.matching - feed.paraphrased} not paraphrased yet, listed in the full feed`}
          </span>
        )}
      </div>
      {!feed ? <div className="nx-loading">Loading reports…</div> : (
        <div className="mh-feed-grid">
          {whole.slice(0, limit).map((it) => <FeedReport key={it.id} item={it} />)}
        </div>
      )}
      <Link className="mh-more" to={evidencePath(chosen.id, { polarity: polarity || undefined })}>Every report on {short(chosen)} →</Link>
    </div>
  )
}
