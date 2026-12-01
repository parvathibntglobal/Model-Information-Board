import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { communityTrendsModel } from '../api'
import { Spark, fmtDay } from './charts'
import '../styles/community-trends.css'

/**
 * A MODEL PAGE'S LINE FROM COMMUNITY TRENDS (2026-12-01, feat/community-trends):
 * how many posts in the AI communities we watch named this model in the last
 * complete days (judge/community_trends.py `model_view`), linking to its row on
 * /ai-community. The number lives on the trends page; this line reads the same row.
 *
 * THREE ANSWERS, NEVER ONE (rule 4): a count; "no post named it" (the matcher
 * looked); and "we cannot match its name in text" (the matcher could not look -
 * not a zero). Nothing while loading, or when the read fails or nothing has been
 * collected: the engineer reports above stand on their own.
 */
export default function ModelMentions({ id, name }) {
  const [d, setD] = useState(null)
  useEffect(() => {
    let live = true
    setD(null)
    communityTrendsModel(id).then((v) => live && setD(v)).catch(() => live && setD(null))
    return () => { live = false }
  }, [id])
  if (!d || !d.window) return null
  const w = d.window
  const span = `${fmtDay(w.from)}–${fmtDay(w.to)}`
  if (d.state === 'no_name_to_match') {
    return <p className="ct-model">In the AI communities we watch: we can&apos;t count posts about {name} yet, because its name isn&apos;t one we can match in a post&apos;s text.</p>
  }
  if (d.state === 'not_named') {
    return <p className="ct-model">In the AI communities we watch: no post named {name} in the {w.days} complete days {span}. <Link to="/ai-community">What they did name ↗</Link></p>
  }
  const r = d.row
  return (
    <div className="ct-model">
      <span>In the AI communities we watch: <strong>{r.recent.toLocaleString('en-GB')} {r.recent === 1 ? 'post' : 'posts'}</strong> named {name}, {span}</span>
      <Spark series={r.series} recentFrom={w.from} />
      <Link to={`/ai-community/${encodeURIComponent(r.key)}`}>By day, and the posts ↗</Link>
    </div>
  )
}
