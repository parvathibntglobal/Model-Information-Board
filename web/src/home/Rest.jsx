/**
 * §4 WATCHED AND DISCUSSED (until 2026-12-22 "Podcasts and talks": the videos,
 * and below them the latest discussions once that page is launched), §5
 * QUESTIONS and the closing band.
 *
 * §4 was "Papers worth your time", and on this board it showed the same essays
 * §1 had just shown (anooj, 2026-12-14). It now shows the long-form videos the
 * YouTube lane saved: podcasts, interviews, conference talks and tutorials.
 * Each card is one video, under the write-up our AI drafted from its captions
 * and a person approved; the video itself plays on YouTube. Only approved
 * write-ups come back from the lane's reader route.
 *
 * It sits on a night band, dark in both editions, with torn paper edges: the
 * thumbnails are the brightest things in it, as in a screening room.
 *
 * WHERE THE VIDEOS COME FROM (2026-12-16). The lane's API is reached only
 * through a dev server's /yt-lane proxy (YT_LANE_URL). Everywhere else, the
 * deployed site included, §4 reads the board's own copy of the same approved
 * write-ups, the list Blogs → Videos shows (home/data.js). Until then §4 was
 * left off the deployed home altogether.
 *
 * The questions keep the old home's FAQ (contract/faq.yaml via `/faq`), its
 * FAQPage structured data from the answers served, and the jump for `/#faq`.
 */
import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useNear, useRead } from './data'
import DiscussionsRail from './DiscussionsRail'
import FlyKite from './FlyKite'
import { SecHead, shortDay } from './marks'
import { Shelf } from './Today'
import { KP_SECTION } from './kitepulse'

const watchUrl = (id) => `https://www.youtube.com/watch?v=${encodeURIComponent(id)}`
// The lane keeps a thumbnail for some videos only; YouTube's standard one
// stands in for the rest, as the lane's own Videos tab does.
const thumb = (v) => v.thumbnail_url || `https://i.ytimg.com/vi/${encodeURIComponent(v.yt_video_id)}/hqdefault.jpg`

/**
 * One video. From the board (`v.page` set, home/data.js) the title and the
 * picture open our write-up, and "Watch on YouTube" is the link out (#778
 * review). From the lane (a dev server) there is no page on the board to
 * open, so both go to YouTube as before.
 */
function VideoCard({ v }) {
  const out = { href: watchUrl(v.yt_video_id), target: '_blank', rel: 'noopener noreferrer' }
  const day = shortDay(v.published_at) && `Uploaded ${shortDay(v.published_at)}`
  // The format, or "scored highly", that put this card in the first or second
  // group (home/data.js), so the order can be checked against it; nothing on
  // the others.
  const lifted = v.lifted && v.lifted[0].toUpperCase() + v.lifted.slice(1)
  const art = 'tpl-essay__art mb-essay__art mb-video__art'
  const img = (
    <>
      <img src={thumb(v)} alt="" loading="lazy" decoding="async"
           onError={(e) => { e.currentTarget.closest('.mb-video__art')?.classList.add('is-missing') }} />
      <span className="mb-video__play" />
    </>
  )
  return (
    <li className="tpl-essay mb-video">
      <article>
        {v.page
          ? <Link className={art} to={v.page} tabIndex={-1} aria-hidden="true">{img}</Link>
          : <a className={art} {...out} tabIndex={-1} aria-hidden="true">{img}</a>}
        {v.channel_name && <p className="tpl-essay__kicker">{v.channel_name}</p>}
        <h3 className="tpl-essay__title">
          {v.page
            ? <Link to={v.page}><span className="mib-highlight--swipe">{v.title}</span></Link>
            : <a {...out}><span className="mib-highlight--swipe">{v.title}</span></a>}
        </h3>
        {v.summary && <p className="tpl-essay__dek">{v.summary}</p>}
        <p className="tpl-essay__meta">
          {lifted}{lifted && ' · '}
          {day}{day && ' · '}
          {v.page ? <a {...out}>Watch on YouTube ↗</a> : 'Watch on YouTube ↗'}
        </p>
      </article>
    </li>
  )
}

/**
 * WATCHED AND DISCUSSED (renamed from "Podcasts and talks" and given the
 * latest discussions, 2026-12-22, anooj: "merge it into the videos section,
 * change the name"). The long-form videos first, then, once the discussions
 * page is launched and has picks, the newest picks (home/DiscussionsRail.jsx).
 * Until then the section is the videos alone, and its title says only that.
 * The anchor stays `#videos`, so links made before the rename still land here.
 */
// `picks` comes from Home, which reads them once (useDiscussionPicks) so the
// side menu and this section name the same thing (#824 review): "Watched"
// while the discussions are held or empty, "Watched and discussed" with picks.
export function videosLabel(picks) {
  return picks ? 'Watched and discussed' : 'Watched'
}

export function Videos({ num, picks }) {
  const [ref, near] = useNear()
  const r = useRead('videos', near)
  const items = r.data?.items
  // The board's copy sends the rule it was ordered by; the lane's reader (a dev
  // server only) does not, and its list is newest first.
  const rule = r.data?.rule
  const order = rule
    ? `${rule.formats.map((f) => `${f}s`).join(' and ').replace(/^./, (c) => c.toUpperCase())} uploaded in the last ${rule.within_days} days come first, then other videos from those days that our selection scored highly, mostly for how closely they are about AI and how many people are watching them, then the newest videos.`
    : 'Newest first.'
  return (
    <section className="tpl-sec hv2-blog mb-band mb-band--night mib-tearband mib-tearband--both" data-theme="dark"
             aria-labelledby="h-home-3" id="videos" ref={ref}>
      <SecHead num={num} label={videosLabel(picks)} count={r.data?.total != null ? `${r.data.total} videos` : undefined} id="h-home-3"
               title={picks ? 'What people building with AI are watching and discussing' : 'What people building with AI are watching'}
               dek={`Long-form videos on building with AI: podcasts, interviews, conference talks and tutorials. ${order}${picks ? ' Below them, posts from the feeds we read that a person picked.' : ''}`}
               note={{ label: 'Whose words', text: 'Each title and summary is a write-up our AI drafted from the video\'s captions, and a person approved it before it appeared here. The video itself is on YouTube, in the speakers\' own words.' }} />
      {r.error && <p className="mb-quiet">The videos could not be read: {r.error}</p>}
      {!r.error && !items && <div className="mb-skel" style={{ height: 320 }} />}
      {items?.length === 0 && <p className="mb-quiet">No video write-up has been approved yet.</p>}
      {items?.length > 0 && <Shelf items={items} label="podcasts and talks" card={(v) => <VideoCard key={v.article_id} v={v} />} />}
      <p className="tpl-essays__all">
        <Link className="mib-link mib-link--mono" to="/blogs/videos"><span className="mib-link__text">All videos, written up to read</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
      <DiscussionsRail items={picks} />
    </section>
  )
}

// contract/faq.yaml marks emphasis the markdown way, *like this*.
const EMPHASIS = /\*([^*]+)\*/g
const plain = (t) => String(t || '').replace(EMPHASIS, '$1')
const withEmphasis = (t) => String(t || '').split(EMPHASIS).map((part, i) => (i % 2 ? <em key={i}>{part}</em> : part))

export function Questions({ num }) {
  const r = useRead('faq')
  const qs = r.data?.questions

  // FAQPage structured data, from the answers served only.
  useEffect(() => {
    if (!qs?.length) return undefined
    const el = document.createElement('script')
    el.type = 'application/ld+json'
    el.dataset.faq = 'modelboard'
    el.textContent = JSON.stringify({
      '@context': 'https://schema.org',
      '@type': r.data.schema_type || 'FAQPage',
      mainEntity: qs.map((q) => ({ '@type': 'Question', name: q.question, acceptedAnswer: { '@type': 'Answer', text: plain(q.answer) } })),
    })
    document.head.appendChild(el)
    return () => el.remove()
  }, [qs, r.data])

  // `/#faq` jumps before the answers are in the page; once they are, honour it.
  useEffect(() => {
    if (qs && window.location.hash === '#faq') document.getElementById('faq')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [qs])

  const unestablished = qs ? qs.filter((q) => !q.established).length : 0
  return (
    <section className="tpl-sec hv2-faq" aria-labelledby="h-home-4" id="faq">
      <SecHead num={num} label="Questions" count={qs?.length} id="h-home-4" title="Frequently asked" />
      <div className="mib-annotated">
        <div className="mib-annotated__row">
          <div>
            {r.error && <p className="mb-quiet">The questions could not be read: {r.error}</p>}
            {!r.error && !qs && <div className="mb-skel" style={{ height: 240 }} />}
            {qs && (
              <div className="tpl-faq">
                {qs.map((q, i) => (
                  <details className="mib-details" key={q.id} open={q.open}>
                    <summary>
                      <span className="mib-details__num">Q{i + 1}</span>
                      <span>{q.question}{!q.established && <> <span className="mb-notyet">not yet established</span></>}</span>
                    </summary>
                    <div className="mib-details__body"><p>{withEmphasis(q.answer)}</p></div>
                  </details>
                ))}
              </div>
            )}
          </div>
          <div className="mib-annotated__margin">
            {unestablished > 0 && (
              <p className="mib-note mib-note--left">
                <span className="mib-note__label">Not yet established</span>
                {unestablished} of these {unestablished === 1 ? 'asks' : 'ask'} about models rather than about the board. Those are
                answered from evidence or not at all, and the answer changes on its own once the reports exist.
              </p>
            )}
            <p className="mib-note mib-note--left">
              <Link to="/methodology">How we count reports</Link> sets out every rule the board counts by.
            </p>
          </div>
        </div>
      </div>
    </section>
  )
}

export function Close() {
  return (
    <section className="hv2-close mib-tearband" aria-labelledby="h-home-close">
      {/* the string runs off the band's lower right, toward the footer's hills */}
      <FlyKite className="mb-fly--close" tie={[0.985, 1]} home={[0.86, -0.06]} roam={{ x: [0.5, 0.96], y: [-0.16, 0.12] }} size={0.075} min={56} max={104} />
      <div className="tpl-colophon__inner">
        <div>
          <p className="tpl-colophon__k">Where to start</p>
          <h2 className="tpl-colophon__title" id="h-home-close" data-hv2-rise="">
            Start from <span className="mib-underline mib-underline--ink">your work</span>, not from a ranking.
          </h2>
          <p className="tpl-colophon__p">
            Tell the board the job, the budget or the model you use now. It answers with counts and prices, and says
            where the evidence is thin.
          </p>
        </div>
        <div className="tpl-colophon__acts">
          <Link className="mib-btn mib-btn--primary" to="/best-ai-model">Find a model for a job <span aria-hidden="true">→</span></Link>
          <Link className="mib-btn mib-btn--secondary" to="/compare">Compare two models</Link>
          <Link className="mib-btn mib-btn--secondary" to="/ai-news">Read the news</Link>
          <a className="mib-btn mib-btn--secondary" href={KP_SECTION}>Kite Pulse for teams</a>
        </div>
      </div>
    </section>
  )
}
