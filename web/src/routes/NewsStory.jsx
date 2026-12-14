import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsStory } from '../api'
import useModelHome from '../catalog/useModelHome'
import { ModelName, Out, PictureFig, fullDate } from '../news/articleParts'
import { siteOf } from '../news/parts'
import { shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import '../design/news.css'

/**
 * ONE HEADLINE'S PAGE (/news/<id>; anooj, 2026-10-28), in the design
 * library's headline variant of the news article (T14,
 * templates/batch-04/news-article/headline.html, a release-candidate variant
 * the designer has not yet approved; feat/design-phase-01): the masthead with
 * the headline, the source's own brief and the publisher; a bar saying it is
 * one publisher's report, linked; the publisher's picture; beside it what
 * engineers on the board report about the models it names, and related
 * headlines.
 *
 * NOTHING HERE IS WRITTEN BY A MODEL. The headline, brief and picture are the
 * source's, credited to it. The models are matched by code on exact registry
 * names (judge/news.py `mentioned_models`); a family name like "GPT-6" is never
 * linked to one model. ONLY WHAT THE FEED AND THE PREVIEW TAG GIVE: the
 * article's text is never shown.
 *
 * Left out of the template, because the board has no such data: a category
 * stamp, a reading time, the plate illustration, written paragraphs and the
 * engineers' side split (this payload counts people and reports, not sides).
 */

const list = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`)

function Related({ id, title, items, sources }) {
  if (!items.length) return null
  return (
    <section className="tpl-hl__more" aria-labelledby={id}>
      <h2 className="tpl-h3" id={id}>{title}</h2>
      <ol className="tpl-hl__list">
        {items.map((it) => (
          <li key={it.id}>
            <time dateTime={it.published_at || it.first_seen_at}>{shortDate(it.published_at || it.first_seen_at)}</time>
            <span>
              <Link to={`/news/${encodeURIComponent(it.slug || it.id)}`}>{it.title}</Link>
              <small className="mb-hl-src">{sources[it.source_key]?.label || it.source_key}</small>
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

function Engineers({ models, home }) {
  if (!models.length) {
    return (
      <section className="tpl-engineers" aria-label="Engineers on this board">
        <p className="tpl-engineers__kicker">Engineers on this board</p>
        <p className="tpl-engineers__count">This headline names no model this board tracks.</p>
      </section>
    )
  }
  return (
    <>
      {models.map((m) => (
        <section key={m.id} className="tpl-engineers" aria-label={`Engineers on this board: ${m.name}`}>
          <p className="tpl-engineers__kicker">Engineers on this board</p>
          <h3 className="tpl-engineers__title"><ModelName m={m} /></h3>
          {m.voices > 0 ? (
            <p className="tpl-engineers__count">
              <b>{m.voices}</b> {m.voices === 1 ? 'person has' : 'people have'} reported on it, in {m.reports} {m.reports === 1 ? 'report' : 'reports'}
            </p>
          ) : <p className="tpl-engineers__count">No engineer reports on the board yet.</p>}
          {m.voices > 0 && (
            <p>
              <Link className="mib-link mib-link--mono" to={home(m.id)}>
                <span className="mib-link__text">What it was reported on</span><span className="mib-link__arrow" aria-hidden="true">→</span>
              </Link>
            </p>
          )}
        </section>
      ))}
      <p className="mib-note">
        <span className="mib-note__label">How it matched</span>
        By code, on exact model names; a family name such as &quot;GPT-6&quot; is never linked to one model.
      </p>
    </>
  )
}

export default function NewsStory() {
  const { id } = useParams()
  // A model's reports open on its own page since /reviews left (2026-12-01).
  const home = useModelHome()
  const [data, setData] = useState(null)
  const [err, setErr] = useState(null)
  useHead({ ...PRIVATE.news, title: data ? `${data.story.title} | AI news` : PRIVATE.news.title })

  useEffect(() => {
    let alive = true
    setData(null)
    setErr(null)
    newsStory(id).then((d) => alive && setData(d)).catch((e) => alive && setErr(e.message))
    return () => { alive = false }
  }, [id])

  if (!data) {
    return (
      <div className="mb-art">
        <div className="tpl-wrap mb-art__wait">
          {err
            ? <p className="mib-callout mib-callout--note" role="alert">This headline could not be read: {err}. <Link to="/ai-news">Today&apos;s news →</Link></p>
            : <p className="tpl-nores__p" role="status">Loading the headline…</p>}
        </div>
      </div>
    )
  }

  const { story, source, models, related, sources } = data
  const site = siteOf(story.url)
  const sponsored = story.sponsored || []
  const shares = [...new Set(related.same_model.flatMap((r) => r.shares))].slice(0, 3)

  return (
    <div className="mb-art">
      <section className="mib-masthead mib-masthead--news is-article tpl-story__head tpl-hl__head" aria-labelledby="hl-title">
        <div className="mib-masthead__inner">
          <div className="tpl-story__headgrid">
            <div className="tpl-story__headmain">
              <nav className="mib-breadcrumb" aria-label="Breadcrumb">
                <ol>
                  <li><Link to="/ai-news">News</Link></li>
                  <li><span aria-current="page">Headline</span></li>
                </ol>
              </nav>
              <p className="tpl-story__kind">
                <span>Headline · 1 source</span>
                {story.llm_keywords.length > 0 && (
                  <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat" title={`Matched: ${story.llm_keywords.join(', ')}`}>LLM</span>
                )}
                {sponsored.length > 0 && (
                  <span className="mib-stamp mib-stamp--neutral mib-stamp--sm mib-stamp--flat" title={`The publisher labels this: ${sponsored.join(', ')}`}>Sponsored</span>
                )}
              </p>
              <h1 className="mib-masthead__title tpl-story__title" id="hl-title">{story.title}</h1>
              {story.summary && (
                <p className="tpl-story__standfirst">
                  {story.summary}{' '}
                  <Out href={story.url} className="mb-cite">
                    {source.label}{story.summary_source === 'page_description' ? ', the article’s own description' : ''}
                  </Out>
                </p>
              )}
              <p className="tpl-byline">
                <span className="tpl-byline__src">{source.label}</span>
                {story.author && <span>by {story.author}</span>}
              </p>
            </div>
            <div className="tpl-story__headmeta">
              <dl className="tpl-filed">
                <div>
                  <dt>Published</dt>
                  <dd>{story.published_at ? <time dateTime={story.published_at}>{fullDate(story.published_at)}</time> : 'Undated by the source'}</dd>
                </div>
                <div>
                  <dt>Filed on the board</dt>
                  <dd><time dateTime={story.first_seen_at}>{fullDate(story.first_seen_at)}</time></dd>
                </div>
                <div><dt>Sources</dt><dd>1 publisher</dd></div>
              </dl>
            </div>
          </div>
        </div>
      </section>

      <div className="tpl-hl">
        <div className="tpl-hl__main">
          <div className="tpl-hl__srcbar" role="note">
            <p className="tpl-hl__srcn"><b>1</b>source</p>
            <p>
              This is one publisher&apos;s headline{story.summary ? ', its brief' : ''}{story.image_url ? ' and picture' : ''}, linked.
              This page shows nothing more of the article.{' '}
              <a className="mib-link mib-link--quiet mib-link--external" href={story.url} target="_blank" rel="noopener noreferrer">
                <span className="mib-link__text">Read the full story on {site}</span><span className="mib-link__arrow" aria-hidden="true">↗</span>
              </a>
            </p>
          </div>

          <PictureFig url={story.image_url} num="Fig. 1" source={source.label} className="tpl-hl__fig" />

          {!story.summary && <p className="mb-quiet">{source.label}&apos;s feed gives no summary for this story.</p>}

          {story.categories.length > 0 && (
            <div className="mib-article-foot__filed mb-hl-filed">
              <span className="mib-active__label">Filed by {source.label} under</span>
              {story.categories.slice(0, 8).map((c) => <span key={c} className="mib-chip mib-chip--sm">{c}</span>)}
            </div>
          )}

          <p className="mib-note mb-hl-foot">
            <span className="mib-note__label">Whose words</span>
            The headline{story.summary ? ', brief' : ''}{story.image_url ? ' and picture' : ''} {story.summary || story.image_url ? 'are' : 'is'}{' '}
            {source.label}&apos;s; this page links to the original. Nothing on this page is written by AI.
          </p>
        </div>

        <aside className="tpl-hl__side" aria-label="Around this headline">
          <Engineers models={models} home={home} />
          <Related id="hl-same-model" title={`More on ${list(shares)}`} items={related.same_model} sources={sources} />
          <Related id="hl-same-source" title={`More from ${source.label}`} items={related.same_source} sources={sources} />
        </aside>
      </div>
    </div>
  )
}
