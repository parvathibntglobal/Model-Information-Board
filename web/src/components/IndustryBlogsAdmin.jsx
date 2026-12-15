import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { aiWatch, industryAiBlogs } from '../api'
import IndustryAIBlogs from './IndustryAIBlogs'
import IndustryAIBlogsInfo from './IndustryAIBlogsInfo'
import IndustryBlogsPanel from './IndustryBlogsPanel'
import '../styles/industry-ai.css'

/**
 * ADMIN -> AI IN INDUSTRIES BLOGS (2026-12-15, Parvathi; anooj on #760): the stories'
 * whole workspace in one Admin section. It holds what the old signed-in "AI in
 * industries" page held for the blogs - the Blogs tab and the "Writing blogs" Info -
 * now that the page itself is gone with the keyword search's archive.
 *
 *   ?ib=stories   (default) preview, approve, reject or move back each story
 *   ?ib=overview  stories per industry and their state, formats, posts used, and the
 *                 industries with no story yet; `&blogs=posts` shows posts by story
 *   ?ib=writing   how the stories are written (no figures)
 *
 * "Posts filed now" beside each industry is AI Watch's count of kept posts filed under
 * it (GET /ai-watch `mentioned`), since the keyword search saves no posts: the old
 * figure counted the keyword archive.
 */

const VIEWS = [['stories', 'Stories'], ['overview', 'Overview'], ['writing', 'How they are written']]

function Overview() {
  const [stats, setStats] = useState(null)
  // null until AI Watch's counts are read: "not read" is never shown as 0 (rule 6;
  // #763 review, point 1).
  const [filed, setFiled] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let alive = true
    industryAiBlogs().then((d) => alive && setStats(d)).catch((e) => alive && setErr(e.message))
    // AI Watch's industry filing: kept posts per industry. A failure leaves the column
    // as "–" (not read), never 0 (rule 6).
    aiWatch().then((d) => alive && setFiled(Object.fromEntries((d?.mentioned || []).map((m) => [m.key, m.items]))))
      .catch(() => {})
    return () => { alive = false }
  }, [])
  if (err) return <p className="iai-error">Could not load the stories: {err}</p>
  if (!stats) return <p className="dim">Loading…</p>
  return <IndustryAIBlogs stats={stats} kept={filed} />
}

export default function IndustryBlogsAdmin() {
  const [params, setParams] = useSearchParams()
  const view = VIEWS.some(([k]) => k === params.get('ib')) ? params.get('ib') : 'stories'
  const pick = (k) => {
    const next = new URLSearchParams()
    if (params.get('s')) next.set('s', params.get('s'))
    if (k !== 'stories') next.set('ib', k)
    setParams(next, { replace: true })
  }
  return (
    <div className="stack stack-3">
      <div className="iai-tabbar" role="tablist" aria-label="AI in industries blogs">
        {VIEWS.map(([k, label]) => (
          <button type="button" role="tab" key={k} aria-selected={view === k}
                  className={`iai-tabbtn${view === k ? ' iai-tabbtn-on' : ''}`} onClick={() => pick(k)}>
            {label}
          </button>
        ))}
      </div>
      {view === 'stories' && <IndustryBlogsPanel />}
      {view === 'overview' && <Overview />}
      {view === 'writing' && <IndustryAIBlogsInfo />}
    </div>
  )
}
