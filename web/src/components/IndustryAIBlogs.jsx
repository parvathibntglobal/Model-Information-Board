import { Link, useSearchParams } from 'react-router-dom'
import { ADMIN } from './PageLinks'
import { fmtDayUtc } from '../dates'
import { n } from '../industry-ai/parts'

/**
 * THE OVERVIEW of Admin -> AI in industries blogs (2026-12-04, Parvathi; the old
 * signed-in "AI in industries" page's Blogs tab until 2026-12-15):
 * per industry, how many stories are written and in which state, the formats they
 * use, and the posts they were written from (judge/industry_blogs.py `stats`,
 * GET /industry-ai/blogs). The public story cards no longer say "From N posts"
 * (2026-12-04): this is where that count lives, for the people writing them.
 *
 * COUNTS ONLY (rule 3), each with what it counts. "Posts used" is per industry and
 * comes from the stories that are not rejected; a post used in two industries'
 * stories is counted in both, so the industries' figures are not added into one
 * total. It sits beside the posts the industry kept, not as a share of them: a
 * story may use a post kept under another industry (rule 7).
 *
 * POSTS BY STORY (2026-12-04, Parvathi): the second view of this tab, `?blogs=posts`
 * and `&industry=<key>` so it can be linked. Each story of one industry with the posts
 * it used - its platform, a link to the original, embedded or cited, and the other
 * stories using the same post. The post is named by the story's own caption for an
 * embed and the source's title for a citation, never by its text; this page is signed
 * in, and links to X and Reddit posts are allowed here, not on a public page.
 */

const day = (iso) => fmtDayUtc(iso) || '–'

function formatsLine(formats) {
  return Object.entries(formats)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([k, v]) => (v > 1 ? `${k} ×${v}` : k))
    .join(' · ')
}

function platformsLine(platforms) {
  return Object.entries(platforms).map(([k, v]) => `${k} ${n(v)}`).join(' · ')
}

const enc = encodeURIComponent
const STATE_LABEL = { approved: 'Published', pending: 'Waiting for approval', rejected: 'Rejected' }

function StoryPosts({ d }) {
  if (!d) return <p className="dim">No industry has stories yet.</p>
  const title = Object.fromEntries(d.stories.map((st) => [st.slug, st.title]))
  return (
    <div className="stack stack-3">
      <p className="dim iai-note">
        {n(d.stories.length)} {d.stories.length === 1 ? 'story' : 'stories'} in {d.name}, written from {n(d.posts_used)} posts.
        A post marked &quot;also in&quot; is used by another of this industry&apos;s stories that is not rejected.
      </p>
      {d.stories.map((st) => (
        <article key={st.slug} className="card iai-card stack stack-2">
          <div className="iai-card-title">
            {st.status === 'approved'
              ? <Link to={`/blogs/ai-in-industries/${enc(d.key)}/${enc(st.slug)}`}>{st.title}</Link>
              : <span>{st.title}</span>}
          </div>
          <p className="dim iai-note">
            {st.kind} · {STATE_LABEL[st.status] || st.status} · written {day(st.written_on)} · {n(st.posts.length)} {st.posts.length === 1 ? 'post' : 'posts'}
            {st.status === 'rejected' && ' (not counted in posts used)'}
          </p>
          {st.posts.length > 0 && (
            <div className="iai-table-wrap">
              <table className="iai-table">
                <thead>
                  <tr>
                    <th scope="col" className="tnum">#</th>
                    <th scope="col">Platform</th>
                    <th scope="col">The post</th>
                    <th scope="col">Used as</th>
                    <th scope="col">Also in</th>
                  </tr>
                </thead>
                <tbody>
                  {st.posts.map((p, i) => (
                    <tr key={`${p.url}-${i}`} className={st.status === 'rejected' ? 'dim' : undefined}>
                      <td className="tnum">{i + 1}</td>
                      <td>{p.platform}</td>
                      <td><a href={p.url} target="_blank" rel="noopener noreferrer">{p.label || p.url}</a></td>
                      <td>{p.use}</td>
                      <td className="dim">{p.also_in.length ? p.also_in.map((s) => title[s] || s).join(' · ') : '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </article>
      ))}
    </div>
  )
}

export default function IndustryAIBlogs({ stats, kept }) {
  if (stats.reason) return <p className="iai-error">{stats.reason}</p>
  const rows = stats.domains
  const written = rows.filter((d) => d.written > 0).sort((a, b) => b.written - a.written || a.name.localeCompare(b.name))
  // `kept` is null when AI Watch's counts could not be read (#763 review, point 1):
  // then every count reads "–" / "not read", never 0, and the list keeps its order.
  const known = kept != null
  const none = rows.filter((d) => d.written === 0)
    .sort((a, b) => (known ? (kept[b.key] || 0) - (kept[a.key] || 0) : 0) || a.name.localeCompare(b.name))
  const sum = (f) => rows.reduce((s, d) => s + f(d), 0)
  const total = sum((d) => d.written)
  const states = { approved: sum((d) => d.states.approved || 0), pending: sum((d) => d.states.pending || 0), rejected: sum((d) => d.states.rejected || 0) }
  const formatsUsed = new Set(written.flatMap((d) => Object.keys(d.formats)))

  const [params, setParams] = useSearchParams()
  const view = params.get('blogs') === 'posts' ? 'posts' : 'industries'
  const picked = written.find((d) => d.key === params.get('industry')) || written[0]
  const go = (changes) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    setParams(next, { replace: true })
  }

  return (
    <section className="stack stack-3" role="tabpanel">
      <div className="iai-totals">
        <div><b className="tnum">{n(total)}</b><span>stories written</span></div>
        <div><b className="tnum">{n(states.approved)}</b><span>published</span></div>
        <div><b className="tnum">{n(states.pending)}</b><span>waiting for approval</span></div>
        {states.rejected > 0 && <div><b className="tnum">{n(states.rejected)}</b><span>rejected</span></div>}
        <div><b className="tnum">{n(written.length)}</b><span>of {n(rows.length)} industries with stories</span></div>
        <div><b className="tnum">{n(formatsUsed.size)}</b><span>of {n(stats.formats.length)} formats used</span></div>
      </div>
      <p className="dim iai-note">
        Stories are approved one by one in <Link to={ADMIN.section('industry-blogs')}>Admin → AI in industries blogs</Link>;
        only published ones appear under <Link to="/blogs/ai-in-industries">Blogs → AI in industries</Link>.
        Posts used are the X and Reddit posts a story embeds and the posts it cites, counted once per industry and
        only from stories that are not rejected, over every story ever written. Posts filed now is what AI Watch
        holds for the industry today, so the two columns cover different periods. A story can also use a
        post kept under another industry, so posts used is shown beside posts filed now, not as a share of them.
        Posts filed now are AI Watch&apos;s kept posts filed under the industry by its keywords.{' '}
        <Link to={`${ADMIN.section('industry-blogs')}&ib=writing`}>How the stories are written →</Link>
      </p>

      <div className="iai-filterbar">
        <label className="iai-filter">Show
          <select value={view} onChange={(e) => go({ blogs: e.target.value === 'posts' ? 'posts' : '' })}>
            <option value="industries">By industry</option>
            <option value="posts">Posts by story</option>
          </select>
        </label>
        {view === 'posts' && written.length > 0 && (
          <label className="iai-filter">Industry
            <select value={picked.key} onChange={(e) => go({ industry: e.target.value })}>
              {written.map((d) => <option key={d.key} value={d.key}>{d.name} ({n(d.written)})</option>)}
            </select>
          </label>
        )}
      </div>

      {view === 'posts' && <StoryPosts d={picked} />}

      {view === 'industries' && written.length > 0 && (
        <div className="card iai-card iai-table-wrap">
          <table className="iai-table">
            <thead>
              <tr>
                <th scope="col">Industry</th>
                <th scope="col" className="tnum">Published</th>
                <th scope="col" className="tnum">Waiting</th>
                <th scope="col">Formats</th>
                <th scope="col" className="tnum">Posts used</th>
                <th scope="col">By platform</th>
                <th scope="col" className="tnum">Posts filed now</th>
                <th scope="col">Latest written</th>
                <th scope="col">Last approved</th>
              </tr>
            </thead>
            <tbody>
              {written.map((d) => (
                <tr key={d.key}>
                  <th scope="row">
                    {d.states.approved > 0
                      ? <Link to={`/blogs/ai-in-industries/${encodeURIComponent(d.key)}`}>{d.name}</Link>
                      : d.name}
                  </th>
                  <td className="tnum">{n(d.states.approved)}</td>
                  <td className="tnum">{n(d.states.pending)}</td>
                  <td className="dim">{formatsLine(d.formats) || '–'}</td>
                  <td className="tnum" title={d.repeat_uses > 0 ? `${n(d.repeat_uses)} more ${d.repeat_uses === 1 ? 'use' : 'uses'} of a post already counted` : undefined}>
                    <button type="button" className="linkish" onClick={() => go({ blogs: 'posts', industry: d.key })}
                            aria-label={`See the ${n(d.posts_used)} posts used for ${d.name}, story by story`}>
                      {n(d.posts_used)}
                    </button>
                  </td>
                  <td className="dim">{platformsLine(d.platforms) || '–'}</td>
                  <td className="tnum">{!known ? '–' : n(kept[d.key] || 0)}</td>
                  <td>{day(d.latest_written)}</td>
                  <td>{day(d.last_approved)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {view === 'industries' && none.length > 0 && (
        <div className="stack stack-2">
          <h2 className="iai-h2">No stories yet</h2>
          <p className="dim iai-note">Industries with no story yet, most AI Watch posts filed first. Open one to read its posts on AI Watch.</p>
          <div className="iai-tiles">
            {none.map((d) => (
              <Link key={d.key} className="card iai-tile iai-card-link" to={`/ai-watch?tab=mentions&domain=${encodeURIComponent(d.key)}`}
                    aria-label={`Open ${d.name}`}>
                <div className="iai-card-title"><span>{d.name}</span><span className="iai-go" aria-hidden="true">→</span></div>
                <p className="dim iai-note">{!known ? 'AI Watch not read'
                  : kept[d.key] ? `${n(kept[d.key])} AI Watch posts filed` : 'No AI Watch posts filed yet'}</p>
              </Link>
            ))}
          </div>
        </div>
      )}
    </section>
  )
}
