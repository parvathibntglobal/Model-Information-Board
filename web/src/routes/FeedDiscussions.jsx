import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { feedDiscussions } from '../api'
import { Eyebrow } from '../design/kit/Eyebrow'
import { EmbedToggle } from '../news/stories'
import { useHead } from '../seo/head'
import { feedDiscussionsHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/feed-discussions.css'

/**
 * THE LATEST DISCUSSIONS (/ai-discussions; PROPOSED 2026-12-21, anooj,
 * feat/public-discussions; contract/feed_discussions.yaml and
 * contract/publication.yaml `discussions_page`).
 *
 * Posts the platforms' own feeds showed to the trial accounts the browser feeds
 * read with, that the feeds' selection marked worth reading and a PERSON PICKED.
 * The browser read chooses which posts; it never supplies what is shown:
 *   - an X or Reddit post is its platform's official embed, loaded only when
 *     the reader asks (their scripts set cookies). Before that, only the
 *     platform and one date (`ShownTime`: X's own, Reddit's pick date);
 *   - a Substack post or a GitHub repository is the title, author, source and
 *     link its official source gave (RSS, GitHub's API). No body text.
 *   - a daily.dev post (PROPOSED 2026-12-21, feat/discussions-dailydev) is the
 *     title, source, date and daily.dev link daily.dev's own API gave, and its
 *     author only when the API named one: no stand-in name.
 *
 * NO SCORE, NO RANKING (rule 3): newest first by the date each row shows, said
 * in words. NOT LAUNCHED while `held_until` is set (publication.yaml): the page
 * says so and no menu links it. Launched (null, PROPOSED 2026-12-22): the
 * Community menus link it as "What's being discussed"; its head stays noindex. ONE LINE OF COUNTS, totals only. "THE FEEDS LAST READ" from the first
 * day (#811, condition 2), and a stall reads as a stall, never as a quiet day
 * (rule 4).
 *
 * NO POST IN THE SAVED PAGE (#811, condition 5): the build answers this read
 * `live_only` (web/prerender.js), so the saved HTML holds the words and no
 * post, and a struck post is gone on the next load.
 */

const PLATFORM = { x: 'X', reddit: 'Reddit', substack: 'Substack', github: 'GitHub', dailydev: 'daily.dev' }
const num =(n) => Number(n || 0).toLocaleString('en-GB')
const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`
const fmtDay = (iso) => (iso ? new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '')
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC', timeZoneName: 'short' }) : '')

/** "The feeds last read: ..." - and when that is too long ago, that they have not run. */
export function FeedsLine({ feeds }) {
  if (!feeds) return null
  if (!feeds.last_read_at) {
    return <p className="fd-feeds is-stale" role="status">The feeds have not read any platform yet, so nothing new can be picked.</p>
  }
  if (feeds.stale) {
    return (
      <p className="fd-feeds is-stale" role="status">
        The feeds have not run for more than {plural(feeds.stale_after_hours, 'hour', 'hours')}: they last read on{' '}
        <time dateTime={feeds.last_read_at}>{fmtTime(feeds.last_read_at)}</time>. A gap here is the feeds not running, not a quiet day.
      </p>
    )
  }
  return <p className="fd-feeds">The feeds last read: <time dateTime={feeds.last_read_at}>{fmtTime(feeds.last_read_at)}</time>.</p>
}

/**
 * The row's one date, said as what it is (contract/feed_discussions.yaml
 * `shown_time`): "posted" is the post's own time from an official source,
 * "picked" the day a person picked it - Reddit's own time is known only from
 * the browser read, which never supplies what is shown (#817 review).
 */
export function ShownTime({ item }) {
  if (!item.time) return null
  const t = <time dateTime={item.time}>{fmtDay(item.time)}</time>
  return item.time_is === 'picked' ? <>picked {t}</> : <>posted {t}</>
}

/** One picked post, in the only form its platform may take here. */
export function PickedPost({ item }) {
  const name = PLATFORM[item.platform] || item.platform
  if (item.form === 'embed') {
    return (
      <li className="fd-post">
        <p className="fd-post__meta"><span className="fd-post__src">A post on {name}</span> · <ShownTime item={item} /></p>
        <div className="fd-post__embed"><EmbedToggle ptr={item.embed} label={`Show the post on ${name}`} /></div>
      </li>
    )
  }
  return (
    <li className="fd-post">
      <p className="fd-post__meta">
        <span className="fd-post__src">{item.platform === 'github' ? 'A repository on GitHub' : `A post on ${name}`}</span>
        {' · '}<ShownTime item={item} />
        {item.last_pushed_at && <> · last pushed <time dateTime={item.last_pushed_at}>{fmtDay(item.last_pushed_at)}</time></>}
      </p>
      <h3 className="fd-post__title"><a href={item.url} target="_blank" rel="noopener noreferrer">{item.title} ↗</a></h3>
      <p className="fd-post__by">
        {item.platform === 'github'
          ? <>by {item.author}</>
          : item.author ? <>{item.author}, in {item.source_name}</> : <>in {item.source_name}</>}
        {item.source_url && (
          // daily.dev's terms: shown with attribution to daily.dev and a link to
          // the original source (#823 review).
          <> · via daily.dev · <a href={item.source_url} target="_blank" rel="noopener noreferrer">read the original ↗</a></>
        )}
      </p>
    </li>
  )
}

export default function FeedDiscussions() {
  useHead(feedDiscussionsHead())
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let live = true
    feedDiscussions().then((d) => { if (live) setData(d) }).catch((e) => { if (live) setErr(e.message || String(e)) })
    return () => { live = false }
  }, [])

  const items = data?.items || []
  const c = data?.counts

  return (
    <div>
      <section className="tpl-mx" aria-labelledby="h1-fd">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li>Community</li>
                <li><span aria-current="page">What&apos;s being discussed</span></li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-fd">What&apos;s being discussed in AI, picked by a person</h1>
            <p className="tpl-mx__lead">
              Posts that X, Reddit, Substack, GitHub and daily.dev put in front of the accounts we read their feeds with, that a
              model marked worth reading, and that a person then picked. Newest first, by the date each row shows:
              when it was posted, or for Reddit and GitHub, when it was picked.
            </p>
            {data?.held_until && (
              <p className="fd-feeds is-stale" role="status">
                This page is not launched yet, and search engines are asked not to list it. It waits for {data.held_until}.
              </p>
            )}
            <p className="fd-not">
              It is not a sample of what people say, and not a ranking: the platforms&apos; own feeds chose what we saw,
              and a person chose what is here. Nothing on this page is counted on the board.
            </p>
            {c && (
              <p className="tpl-mx__meta">
                {plural(c.picked, 'post', 'posts')} picked from {num(c.selected)} the feeds marked worth reading, from{' '}
                {num(c.read)} they read, in the last {plural(c.days, 'day', 'days')}
              </p>
            )}
            <FeedsLine feeds={data?.feeds} />
          </div>
        </div>
      </section>

      <div className="tpl-wrap">
        <section className="tpl-sec" aria-labelledby="h-fd-1">
          <div className="tpl-sec__head">
            <header className="tpl-chapter__head">
              <Eyebrow num={1} label="Picked" count={data && !data.live_only ? items.length : undefined} />
              <h2 className="tpl-h2" id="h-fd-1">The last {data?.window_days ? plural(data.window_days, 'day', 'days') : 'two weeks'} of picks</h2>
            </header>
            <p className="tpl-dek">
              An X or Reddit post opens as that platform&apos;s own embed when you ask for it, and loads nothing from
              that platform before you do. A Substack post, a GitHub repository or a daily.dev post shows only what its
              publisher&apos;s own feed, GitHub&apos;s API or daily.dev&apos;s API says: its title, author (when it names one) and link.
            </p>
          </div>
          {err && <p className="fd-wait" role="alert">The picked posts could not be read: {err}</p>}
          {!data && !err && <p className="fd-wait" role="status">Reading the latest picks…</p>}
          {data?.live_only && <p className="fd-wait" role="status">The latest picks load when the page opens.</p>}
          {data?.reason && <p className="fd-wait" role="status">{data.reason}</p>}
          {data && !data.live_only && !data.reason && (items.length
            ? <ol className="fd-list">{items.map((it) => <PickedPost key={`${it.platform}|${it.embed?.status_id || it.embed?.post_id || it.url}`} item={it} />)}</ol>
            : <p className="fd-wait">No post has been picked in the last {plural(data.window_days, 'day', 'days')}.</p>)}
          {data?.not_shown > 0 && (
            <p className="fd-wait">{plural(data.not_shown, 'picked post is', 'picked posts are')} not shown, because it can no longer be shown in its platform&apos;s permitted form.</p>
          )}
          <p className="fd-more">
            Counts of what AI communities are naming, day by day, are on <Link to="/ai-community">Trending in AI communities</Link>.
          </p>
        </section>
      </div>
    </div>
  )
}
