import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { aiBenchmarks } from '../api'

/**
 * ONE MODEL'S BENCHMARKS, ON ITS PAGE (2026-11-30): every public value the AI
 * benchmarks page holds for it (judge/benchmarks.py charts), grouped by
 * section. A percent score is a bar with the figure as its source prints it;
 * a position on a source's own leaderboard reads "#4 of 47", the source's
 * rank, never ours. Each value names its source with a link (the Benchmarks
 * exception, condition 4). Nothing is averaged or combined (rule 3).
 */

export function useModelBenchmarks(id) {
  const [state, setState] = useState({ model: undefined, error: null })
  useEffect(() => {
    let live = true
    setState({ model: undefined, error: null })
    aiBenchmarks(id).then((d) => { if (live) setState({ model: d.model, error: null }) })
      .catch((e) => { if (live) setState({ model: null, error: e }) })
    return () => { live = false }
  }, [id])
  return state
}

export default function ModelBenchmarks({ model, error, id }) {
  if (error) return <p className="nx-quiet">The benchmark values couldn&apos;t be loaded just now.</p>
  if (model === undefined) return <div className="nx-loading">Loading benchmark values…</div>
  if (!model) {
    return <p className="nx-quiet">No benchmark we read lists a public value for this model yet. That is an absence of values, not a low score.</p>
  }
  const values = (model.series?.[0]?.values || [])
  const bySection = []
  for (const v of values) {
    const last = bySection[bySection.length - 1]
    if (!last || last[0] !== v.section_label) bySection.push([v.section_label, [v]])
    else last[1].push(v)
  }
  return (
    <div className="mpx-bench">
      {model.series?.length > 1 && (
        <p className="nx-dim nx-small">
          Values for {model.series[0].short || 'the base model'}; {model.series.length - 1} more {model.series.length === 2 ? 'variant' : 'variants'} on the{' '}
          <Link to={`/ai-benchmarks/${String(id).split('/').map(encodeURIComponent).join('/')}`}>benchmarks page</Link>.
        </p>
      )}
      <div className="mpx-bench-grid">
        {bySection.map(([section, list]) => (
          <div key={section}>
            <h3 className="nx-day-h">{section}</h3>
            <ul>
              {list.map((v) => (
                <li key={v.key}>
                  <span className="mpx-bench-label">{v.label}</span>
                  {v.chart && v.percent != null ? (
                    <span className="mpx-bench-bar" aria-hidden="true"><i style={{ width: `${Math.max(0, Math.min(100, v.percent))}%` }} /></span>
                  ) : <span />}
                  <span className="mpx-bench-val">
                    {v.metric === 'rank' && v.rank_out_of ? `#${v.display} of ${v.rank_out_of}` : v.display}
                  </span>
                  <a className="mpx-bench-src" href={v.url} target="_blank" rel="noopener noreferrer">{v.source_label} ↗</a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  )
}
