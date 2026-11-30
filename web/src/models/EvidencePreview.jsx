import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { evidenceFeed, feedModels } from '../api'
import { evidencePath, reportsPath } from '../catalog/format'
import { Report as FeedReport } from '../evidence/parts'
import '../styles/evidence.css'

/**
 * THE EVIDENCE FEED, AS A PREVIEW (2026-11-30, anooj): the reports behind the
 * counts - our checked paraphrase of each, the extractor's polarity, its tags
 * and its source (Reddit and X only as their own embeds: evidence/parts.jsx
 * SourceLine). The same feed as /evidence, newest first, cut to `limit`.
 *
 *   on the Models hub   chips for the most reported models the feed shows
 *   on a model page     that model only (`fixed`)
 *
 * A PREVIEW SHOWS WHAT IT CAN SHOW WHOLE: a report with our paraphrase and a
 * source this page may show. The rest are counted and listed in full on
 * /evidence, never dropped from it (rule 4).
 */

const short = (m) => String(m.name || m.label || m.id).split(': ').slice(-1)[0]

export default function EvidencePreview({ models = [], fixed = null, limit, chipsMax }) {
  const [seated, setSeated] = useState(null)
  const [model, setModel] = useState(null)
  const [polarity, setPolarity] = useState('')
  const [feed, setFeed] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let live = true
    feedModels().then((d) => { if (live) setSeated(new Set(d.ids || [])) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [])
  const offered = useMemo(() => {
    if (!seated) return []
    if (fixed) return seated.has(fixed.id) ? [fixed] : []
    return models.filter((m) => seated.has(m.id) && m.voices > 0).sort((a, b) => b.voices - a.voices).slice(0, chipsMax)
  }, [models, fixed, seated, chipsMax])
  const chosen = offered.find((m) => m.id === model) || offered[0]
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
    if (fixed && fixed.voices > 0) {
      return (
        <p className="nx-quiet">
          The evidence feed covers the models the board lists, and {short(fixed)} is not one of them yet. Its{' '}
          {fixed.reports} {fixed.reports === 1 ? 'report is' : 'reports are'} counted above;{' '}
          <Link to={reportsPath(fixed.id)}>every job, capability and metric →</Link>
        </p>
      )
    }
    return (
      <p className="nx-quiet">
        {fixed ? 'No engineer has reported on this model yet. That is an absence of reports, not a verdict.'
          : 'No model in this view has reports in the feed yet.'}
      </p>
    )
  }
  const byPol = feed?.counts?.reports_by_polarity
  return (
    <div className="mh-feed">
      {!fixed && (
        <div className="mh-jobtabs" role="tablist" aria-label="Model">
          {offered.map((m) => (
            <button key={m.id} type="button" role="tab" aria-selected={m.id === chosen.id} onClick={() => setModel(m.id)}>
              {short(m)} <span className="nx-dim">{m.voices}</span>
            </button>
          ))}
        </div>
      )}
      <div className="mh-feed-bar">
        {[['', 'All'], ['positive', 'Working'], ['negative', 'Problems']].map(([k, l]) => (
          <button key={k || 'all'} type="button" className={`chip${polarity === k ? ' chip-on' : ''}`} onClick={() => setPolarity(k)}>
            {l}{byPol && k && <span className="x"> {k === 'positive' ? byPol.positive : byPol.negative}</span>}
          </button>
        ))}
        {feed && (
          <span className="nx-dim mh-count">
            {feed.matching} reports on {short(chosen)}; the newest {Math.min(limit, whole.length)} with our paraphrase and a source shown here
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
