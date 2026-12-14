import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsEdition, newsStoryGroup } from '../api'
import { modelPagePath } from '../catalog/format'
import useModelHome from '../catalog/useModelHome'
import useChapterSpy from '../design/kit/useChapterSpy'
import { CoverageFig, ModelName, Out, PictureFig, SideReport, Tricount, fullDate } from '../news/articleParts'
import { editStory } from '../news/edition'
import { kindOf } from '../news/paper'
import { EmbedToggle, firstReported, shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsStoryGroupHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../design/news.css'

/**
 * ONE STORY (/ai-news/<key>), in the design library's news article template
 * (T14, templates/batch-01/news-article/; feat/design-phase-01): the
 * masthead with the headline and when it was filed; the publisher's picture
 * and who carried it; then what the sources say, what engineers on the board
 * report and what the communities posted, with a rail beside them; then every
 * headline in a table, how the page was made, and where to read on.
 *
 * NOTHING ON IT IS WRITTEN BY A MODEL unless a person approved an edition
 * (judge/news_edition.py): then the editor's paragraph stands under the
 * headline, marked as such, and its attached or removed posts apply. The rest
 * is each source's own brief, credited, grouped by code
 * (judge/news_stories.py). A Reddit or X post appears only as the platform's
 * own embed, loaded when the reader asks; any other by its title with credit
 * and a link. Engineers' reports appear as our checked paraphrase, beside the
 * side the extractor read.
 *
 * Left out of the template, because the board has no such data: a category
 * stamp, an author, a reading time, a corrections line, related stories and
 * the ticket illustration.
 */

const CHAPTERS = [
  ['nw-1', 'What the sources say'],
  ['nw-2', 'What engineers report'],
  ['nw-3', 'In the communities'],
  ['nw-4', 'Full coverage'],
]

function Sources({ story }) {
  const parts = story.brief?.length ? story.brief : (story.excerpt ? [{ source: story.lead_source, url: story.lead_url, text: story.excerpt }] : [])
  if (!parts.length) return <p>The sources&apos; feeds give no brief for this story; the headlines are in the table below.</p>
  return parts.map((p, i) => (
    <p key={i} className={i === 0 && !story.paragraph ? 'mib-prose__lead' : undefined}>
      {p.text} <Out href={p.url} className="mb-cite">{p.source}</Out>
    </p>
  ))
}

function Engineers({ story, home }) {
  const e = story.engineers || {}
  if (e.state === 'no_tracked_model' || !story.models?.length) return null
  return story.models.map((m) => {
    const r = m.reports || {}
    const any = (r.positive || 0) + (r.negative || 0) + (r.neutral || 0) > 0
    return (
      <section key={m.id} className="tpl-engineers" aria-label={`Engineers on this board: ${m.name}`}>
        <p className="tpl-engineers__kicker">Engineers on this board</p>
        <h3 className="tpl-engineers__title"><ModelName m={m} /></h3>
        {any ? (
          <p className="tpl-engineers__count">
            Posts since {shortDate(e.since)}, by what they reported <Tricount {...r} />
          </p>
        ) : <p className="tpl-engineers__count">No posts on this board about it since {shortDate(e.since)}.</p>}
        <p>
          <Link className="mib-link mib-link--mono" to={home(m.id)}>
            <span className="mib-link__text">What it was reported on</span><span className="mib-link__arrow" aria-hidden="true">→</span>
          </Link>
        </p>
      </section>
    )
  })
}

function Community({ story }) {
  const c = story.community || {}
  const shown = c.shown || []
  return (
    <>
      {shown.length > 0 ? (
        <ul className="mb-posts">
          {shown.map((p, i) => (
            <li key={`${p.post_id || p.status_id || p.url}-${i}`}>
              <time dateTime={p.at}>{shortDate(p.at)}</time>
              <div>
                {p.kind === 'embed'
                  ? <EmbedToggle ptr={p} label={`${p.platform === 'x' ? 'X' : 'Reddit'} post`} className="mib-chip mib-chip--sm" />
                  : <Out href={p.url}>{p.title} <small>{p.platform} ↗</small></Out>}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mb-quiet">
          {story.headlines.length < 2
            ? 'Community posts are matched only for stories two or more headlines carried.'
            : 'No community post matched in the days around it.'}
        </p>
      )}
      {(c.not_shown > 0 || c.loose > 0) && (
        <p className="mb-small">
          {c.not_shown > 0 && `${c.not_shown} more counted, not shown (a source we don't show publicly, people's own lives, or past the first few). `}
          {c.loose > 0 && `${c.loose} more posts share some of its words.`}
        </p>
      )}
    </>
  )
}

function CoverageTable({ story, kinds }) {
  const rows = [...story.headlines].sort((a, b) => (a.undated - b.undated) || (a.at || '').localeCompare(b.at || ''))
  return (
    <figure className="mib-ledger tpl-coverage">
      <div className="mib-ledger__head">
        <div className="mib-ledger__titles">
          <span className="mib-ledger__num">Table 1</span>
          <p className="mib-ledger__title" id="cv-t">Full coverage</p>
          <p className="mib-ledger__dek">
            Every headline grouped into this story, first to last: {story.headlines.length} from {story.sources}{' '}
            {story.sources === 1 ? 'source' : 'sources'}. Each opens on its publisher&apos;s site.
          </p>
        </div>
      </div>
      <div className="mib-table-scroll" role="region" aria-labelledby="cv-t" tabIndex={0}>
        <table className="mib-table" aria-labelledby="cv-t">
          <thead>
            <tr><th scope="col">Source</th><th scope="col">Headline</th><th scope="col">Filed</th></tr>
          </thead>
          <tbody>
            {rows.map((h) => (
              <tr key={h.id}>
                <th scope="row">{h.source_label}<small>{kinds?.[kindOf(h)] || 'Other'}</small></th>
                <td>
                  <Out href={h.url}>{h.title}</Out>
                  {h.sponsored?.length > 0 && <> <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat">Sponsored</span></>}
                </td>
                <td className="is-date"><time dateTime={h.at}>{h.undated ? 'undated' : fullDate(h.at)}</time></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

export default function NewsStoryGroup() {
  const { key } = useParams()
  // A model's reports open on its own page since /reviews left (2026-12-01).
  const home = useModelHome()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [edition, setEdition] = useState(null)
  useHead(newsStoryGroupHead(data?.story, key))
  useChapterSpy('.mb-art .tpl-story__file .mib-rail', data ? CHAPTERS.map((c) => c[0]) : [])

  useEffect(() => {
    let live = true
    newsEdition().then((d) => { if (live) setEdition(d?.edition || null) }).catch(() => {})
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    newsStoryGroup(key).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [key])

  const story = useMemo(() => editStory(data?.story, edition), [data, edition])

  if (!story) {
    return (
      <div className="mb-art">
        <div className="tpl-wrap mb-art__wait">
          {error ? (
            <p className="mib-callout mib-callout--note" role="alert">
              {error.status === 404 ? 'This story has left the 30 days we group. ' : `The story couldn't be loaded: ${error.message}. `}
              <Link to="/ai-news">Today&apos;s news →</Link>
            </p>
          ) : <p className="tpl-nores__p" role="status">Loading the story…</p>}
        </div>
      </div>
    )
  }

  const first = firstReported(story)
  const hasPic = Boolean(story.image?.url)
  const e = story.engineers || {}
  const latest = story.headlines.filter((h) => !h.undated && h.at).map((h) => h.at).sort().pop()
  const models = story.models || []
  const tracked = e.state !== 'no_tracked_model' && models.length > 0

  return (
    <div className="mb-art">
      <article className="tpl-story" aria-labelledby="st-title">
        <section className="mib-masthead mib-masthead--news is-article tpl-story__head" aria-labelledby="st-title">
          <div className="mib-masthead__inner">
            <div className="tpl-story__headgrid">
              <div className="tpl-story__headmain">
                <nav className="mib-breadcrumb" aria-label="Breadcrumb">
                  <ol>
                    <li><Link to="/ai-news">News</Link></li>
                    <li><span aria-current="page">Story</span></li>
                  </ol>
                </nav>
                <p className="tpl-story__kind">
                  <span>Story · {story.sources} {story.sources === 1 ? 'source' : 'sources'}</span>
                  {story.paragraph && <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat">Editor&apos;s paragraph</span>}
                </p>
                <h1 className="mib-masthead__title tpl-story__title" id="st-title">{story.title}</h1>
                {story.paragraph && (
                  <p className="tpl-story__standfirst" title="Written by our AI editor, checked by code against this story's sources, approved by a person">
                    {story.paragraph}
                  </p>
                )}
              </div>
              <div className="tpl-story__headmeta">
                <dl className="tpl-filed">
                  <div>
                    <dt>First reported</dt>
                    <dd><time dateTime={story.first_at}>{story.lead_undated ? `first seen ${fullDate(story.first_at, false)}` : fullDate(story.first_at)}</time></dd>
                  </div>
                  {latest && latest !== story.first_at && (
                    <div><dt>Latest headline</dt><dd><time dateTime={latest}>{fullDate(latest)}</time></dd></div>
                  )}
                  <div><dt>Sources</dt><dd>{story.sources} carried it</dd></div>
                  <div><dt>Grouped by</dt><dd>Code, on shared words</dd></div>
                </dl>
              </div>
            </div>
          </div>
        </section>

        {/* Who carried it says something only when more than one source did. */}
        {(hasPic || story.sources > 1) && (
          <div className={`tpl-story__lead${hasPic && story.sources > 1 ? '' : ' is-single'}`}>
            <PictureFig url={story.image?.url} num="Fig. 1" source={story.image?.source || story.lead_source} />
            {story.sources > 1 && <CoverageFig story={story} kinds={data.kinds} num={hasPic ? 'Fig. 2' : 'Fig. 1'} />}
          </div>
        )}

        <div className="tpl-story__body">
          <aside className="tpl-story__file" aria-label="About this story">
            <nav className="mib-rail mib-rail--sticky mib-rail--auto" aria-label="In this story">
              <p className="mib-rail__title">In this story</p>
              <ol>
                {CHAPTERS.map(([id, label], i) => (
                  <li key={id}><a href={`#${id}`}><span className="mib-rail__num">{String(i + 1).padStart(2, '0')}</span>{label}</a></li>
                ))}
              </ol>
            </nav>
          </aside>

          <div className="tpl-story__text">
            <div className="mib-annotated">
              <div className="mib-annotated__row">
                <div>
                  <div className="mib-prose">
                    <h2 id="nw-1">What the sources say</h2>
                    {story.paragraph && <p className="mb-small">The paragraph under the headline is our editor&apos;s. From the sources themselves:</p>}
                    <Sources story={story} />
                  </div>
                </div>
                <div className="mib-annotated__margin">
                  <aside className="mib-callout mib-callout--disclosure" role="note" aria-label="How this story was made">
                    <p className="mib-callout__label">How this story was made</p>
                    <p className="mib-callout__body">
                      {story.headlines.length > 1
                        ? <>Code grouped {story.headlines.length} headlines into this story{story.grouped_on?.length ? <> on the words {story.grouped_on.join(', ')}</> : null}. </>
                        : 'Code groups headlines that share words; no other headline joined this one. '}
                      Each paragraph in this section is one source&apos;s own brief, credited and linked.{' '}
                      {story.paragraph && 'The paragraph under the headline was written by our AI editor, checked by code against these sources and approved by a person. '}
                      {story.two_sides && 'The two engineer reports below are the evidence feed’s paraphrases: written by AI, checked by code against each report, beside the side the extractor read. '}
                      {!story.paragraph && !story.two_sides && 'Nothing on this page is written by AI.'}
                      {story.joined?.length > 0 && ` Our editor joined ${story.joined.length} more ${story.joined.length === 1 ? 'group' : 'groups'} of headlines into it, approved by a person.`}
                      {story.regrouped && ' Headlines about another event were taken out by our editor, approved by a person.'}
                    </p>
                  </aside>
                  {first && (
                    <p className="mib-note mib-note--left">
                      <span className="mib-note__label">First among our sources</span>
                      <b>{first.a.source_label}</b>, {first.hours < 1 ? `with ${first.gap}` : first.gap}, by the times their headlines carry.
                    </p>
                  )}
                </div>
              </div>
            </div>

            <div className="mib-annotated">
              <div className="mib-annotated__row">
                <div>
                  <div className="mib-prose">
                    <h2 id="nw-2">What engineers report</h2>
                    {tracked ? (
                      <p>
                        Posts on this board about{' '}
                        {models.map((m, i) => <span key={m.id}>{i > 0 && (i === models.length - 1 ? ' and ' : ', ')}<ModelName m={m} /></span>)}{' '}
                        since {shortDate(e.since)}, the day before the story broke, are counted under &ldquo;Engineers on this board&rdquo;.
                        {story.two_sides ? ' One report from each side, as the evidence feed paraphrases it:' : ''}
                      </p>
                    ) : (
                      <p>This story names no model this board tracks, so there are no engineer reports to set beside it.</p>
                    )}
                  </div>
                  {story.two_sides && (
                    <ul className="mb-sides">
                      <SideReport r={story.two_sides.working} side="working" />
                      <SideReport r={story.two_sides.problems} side="problems" />
                    </ul>
                  )}
                </div>
                <div className="mib-annotated__margin">
                  <Engineers story={story} home={home} />
                  {tracked && (
                    <p className="mib-note mib-note--left">
                      <span className="mib-note__label">How these count</span>
                      Posts this board collected, by what the extractor read in them. A post that reported both working and
                      problems counts on each side, so the three are not added up.
                    </p>
                  )}
                </div>
              </div>
            </div>

            <div className="mib-annotated">
              <div className="mib-annotated__row">
                <div>
                  <div className="mib-prose">
                    <h2 id="nw-3">In the communities</h2>
                  </div>
                  <Community story={story} />
                </div>
                <div className="mib-annotated__margin">
                  {story.community?.from && story.headlines.length > 1 && (
                    <p className="mib-note mib-note--left">
                      <span className="mib-note__label">Matched</span>
                      Posts from {shortDate(story.community.from)} to {shortDate(story.community.to)} that share the story&apos;s words
                      {story.edited_posts ? '; posts chosen by our editor, approved by a person' : ''}. A Reddit or X post opens as the
                      platform&apos;s own embed, only when asked.
                    </p>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="tpl-story__after">
          <section className="tpl-chapter" id="nw-4" aria-label="Full coverage">
            <CoverageTable story={story} kinds={data.kinds} />
          </section>

          <div className="mib-divider mib-divider--dinkus" role="separator" />

          <section className="tpl-attrib" aria-labelledby="st-attrib">
            <h2 className="mib-sr-only" id="st-attrib">How this page was made</h2>
            <dl className="mib-attribution__who">
              <div>
                <dt>Grouped by</dt>
                <dd>Code<small>Headlines that share words, from the sources this board reads</small></dd>
              </div>
              <div>
                <dt>Written by</dt>
                <dd>
                  {story.paragraph ? 'Our AI editor, one paragraph' : 'The sources'}
                  <small>
                    {story.paragraph ? 'Checked by code, approved by a person. The rest is the sources’ own briefs' : 'Their own briefs, credited'}
                    {story.two_sides ? '; the two engineer reports are AI paraphrases checked by code' : ''}
                  </small>
                </dd>
              </div>
              {hasPic && (
                <div>
                  <dt>Picture</dt>
                  <dd>{story.image?.source || story.lead_source}<small>Loaded from the publisher</small></dd>
                </div>
              )}
            </dl>
            <div className="tpl-sources">
              <h3 className="tpl-sources__title">About these counts</h3>
              <p className="tpl-sources__note">
                Sources are counted among the ones this board reads, each once, however many headlines it carried.
                {tracked && ` Engineer counts are posts this board collected since ${shortDate(e.since)}, not everyone who uses a model.`}
                {' '}Community posts are matched by code on shared words; a post we do not show publicly is counted, never shown.
              </p>
            </div>
          </section>

          <footer className="mib-article-foot tpl-storyfoot">
            <p className="mib-article-foot__end">End of story</p>
            {models.length > 0 && (
              <div className="mib-article-foot__filed">
                <span className="mib-active__label">Models named</span>
                {models.map((m) => (m.has_page === false
                  ? <span key={m.id} className="mib-chip mib-chip--sm">{m.name}</span>
                  : <Link key={m.id} className="mib-chip mib-chip--sm" to={modelPagePath(m.id)}>{m.name}</Link>))}
              </div>
            )}
            <nav className="mib-related" aria-labelledby="st-more">
              <h2 className="mib-related__title" id="st-more">Further reading</h2>
              <ol className="mib-related__list">
                <li>
                  <Link className="mib-related__item" to="/ai-news">
                    <b>Today&apos;s news</b>
                    <span className="mib-leader"><span className="mib-leader__label">News</span><span className="mib-leader__value">Every story</span></span>
                  </Link>
                </li>
                {models.filter((m) => m.has_page !== false).slice(0, 2).map((m) => (
                  <li key={m.id}>
                    <Link className="mib-related__item" to={modelPagePath(m.id)}>
                      <b>{m.name}, the model file</b>
                      <span className="mib-leader"><span className="mib-leader__label">Model</span><span className="mib-leader__value">Reports, price, specs</span></span>
                    </Link>
                  </li>
                ))}
                <li>
                  <Link className="mib-related__item" to="/methodology">
                    <b>How the board counts</b>
                    <span className="mib-leader"><span className="mib-leader__label">Method</span><span className="mib-leader__value">Methodology</span></span>
                  </Link>
                </li>
              </ol>
            </nav>
          </footer>
        </div>
      </article>
    </div>
  )
}
