import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsReport, newsReportPictureUrl } from '../api'
import { modelPagePath } from '../catalog/format'
import { fullDate } from '../news/articleParts'
import { CitedPosts, Credit, Credits, Embed, isSitePath, reportPath } from '../news/reports'
import { shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsReportHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../design/news.css'
import { KitePulseNote } from '../components/KitePulseNote'

/**
 * ONE OF OUR REPORTS (/ai-news/reports/<slug>, 2026-11-30, PROPOSED), in the
 * design library's analysis report template (T15,
 * templates/batch-02/analysis-report/; feat/design-phase-01): the head with
 * the headline, standfirst and what it is; the picture with its credit; the
 * contents; the body in numbered sections, each paragraph followed by the
 * sources it drew on; how it was made; every source; who wrote, checked and
 * approved it.
 *
 * Written by our reporter from the board's data, checked by code, approved
 * by a person (judge/news_reports.py), and said so on the page. A generated
 * picture carries its label ON the picture; a photograph carries Unsplash's
 * credit, both linked, as its terms ask.
 *
 * Left out of the template, because a report carries no such data: a report
 * number, a summary of findings, side notes, charts and tables, a reading
 * time and a corrections line.
 */

/** The body split at its headings: [{ heading, blocks }], the first heading
 *  null when the report opens with paragraphs. */
function sections(body) {
  const out = [{ heading: null, blocks: [] }]
  for (const b of body) {
    if (b.kind === 'h') out.push({ heading: b.text, blocks: [] })
    else out[out.length - 1].blocks.push(b)
  }
  return out.filter((s) => s.heading || s.blocks.length)
}

function Block({ b }) {
  if (b.kind === 'p') {
    return (
      <>
        <p>{b.text}</p>
        {b.cites?.length > 0 && (
          <p className="tpl-srcchips" aria-label="Sources for this paragraph"><Credits list={b.cites} cls="tpl-srcchip" /></p>
        )}
      </>
    )
  }
  if (b.kind === 'quote') {
    return (
      <figure className="mib-pullquote">
        <blockquote className="mib-pullquote__text"><p>{b.text}</p></blockquote>
        <figcaption className="mib-pullquote__cite"><Credit c={b.credit} cls="tpl-a" /></figcaption>
      </figure>
    )
  }
  return <div className="mb-rep-embed"><Embed ptr={b.pointer} at={b.at} /></div>
}

/** The picture: a generated one carries `label` on the picture at every size;
 *  a photograph carries its photographer and Unsplash, both linked; a
 *  publisher's carries its credit. */
function Picture({ pic, label }) {
  const [broken, setBroken] = useState(false)
  if (!pic || broken) return null
  const generated = pic.kind === 'generated'
  const photo = pic.kind === 'photo'
  const url = generated ? newsReportPictureUrl(pic.id) : pic.url
  if (!url) return null
  return (
    <figure className="mib-figure tpl-rep__lead mb-rep-pic">
      <div className="mb-rep-pic__frame">
        <img src={url} alt={generated || photo ? pic.alt : ''} loading="eager" referrerPolicy="no-referrer" onError={() => setBroken(true)} />
        {generated && <span className="mb-rep-pic__label">{label}</span>}
      </div>
      <figcaption>
        <span className="mib-figure__num">Picture</span>
        {generated && <span>{label}: {pic.alt}</span>}
        {photo && (
          <span>
            Photo by <a className="tpl-a" href={pic.credit.photographer_url} target="_blank" rel="noopener noreferrer">{pic.credit.photographer}</a>
            {' '}on <a className="tpl-a" href={pic.credit.provider_url} target="_blank" rel="noopener noreferrer">Unsplash</a>
          </span>
        )}
        {!generated && !photo && <span>Picture: <Credit c={pic.credit} cls="tpl-a" /></span>}
      </figcaption>
    </figure>
  )
}

const KIND_WORD = { board: "this board's counts", page: 'our page', embed: 'community post', link: 'source' }

function Reference({ c, i }) {
  const name = c.kind === 'board' ? 'This board' : c.kind === 'embed' ? (c.platform === 'x' ? 'X' : 'Reddit') : (c.label || c.platform)
  const title = c.kind === 'embed' ? 'A post, shown as its platform embeds it'
    : c.kind === 'link' ? (c.title || `Read it on ${c.platform || c.label} ↗`)
      : c.kind === 'board' ? (c.title || 'The model file') : (c.title || '')
  return (
    <li id={`ref-${i + 1}`}>
      <span>
        <b>{name}</b>{title && ' · '}
        {/* A source with no title is named by its platform, never shown as a bare URL. */}
        {c.kind === 'link' && isSitePath(c.url) && <Link to={c.url}>{title || c.label}</Link>}
        {c.kind === 'link' && !isSitePath(c.url) && <a href={c.url} target="_blank" rel="noopener noreferrer">{title || `Read it on ${c.platform || c.label} ↗`}</a>}
        {c.kind === 'page' && <Link to={c.path}>{title || c.label}</Link>}
        {c.kind === 'board' && <Link to={modelPagePath(c.model)}>{title || 'The model file'}</Link>}
        {c.kind === 'embed' && <span>{title}</span>}
        {' '}<small className="tpl-src-kind">{KIND_WORD[c.kind] || 'source'}</small>
      </span>
    </li>
  )
}

export default function NewsReport() {
  const { slug } = useParams()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useHead(newsReportHead(data?.report, slug))

  useEffect(() => {
    let live = true
    setData(null)
    setError(null)
    newsReport(slug).then((d) => { if (live) setData(d) }).catch((e) => { if (live) setError(e) })
    return () => { live = false }
  }, [slug])

  const r = data?.report
  if (!r) {
    return (
      <div className="mb-art">
        <div className="tpl-wrap mb-art__wait">
          {error ? (
            <p className="mib-callout mib-callout--note" role="alert">
              {error.status === 404 ? 'There is no report at this address. ' : `The report couldn't be loaded: ${error.message}. `}
              <Link to="/ai-news">Today&apos;s news →</Link>
            </p>
          ) : <p className="tpl-nores__p" role="status">Loading the report…</p>}
        </div>
      </div>
    )
  }

  const secs = sections(r.body)
  let n = 0
  const numbered = secs.map((s) => ({ ...s, no: s.heading ? ++n : null }))
  const filed = r.approved_at || r.report_date
  const desk = r.follows ? 'Follow-up' : 'Analysis'

  return (
    <div className="mb-art">
      <article className="tpl-rep" aria-labelledby="rp-title">
        <header className="tpl-rep__head">
          <nav className="mib-breadcrumb" aria-label="Breadcrumb">
            <ol>
              <li><Link to="/ai-news">News</Link></li>
              <li><span aria-current="page">Analysis</span></li>
            </ol>
          </nav>
          <p className="tpl-rep__kind">
            <span>{desk}</span>
            <time dateTime={filed}>{fullDate(filed, false)}</time>
          </p>
          <h1 className="tpl-rep__title" id="rp-title">{r.headline}</h1>
          <p className="tpl-rep__dek">{r.standfirst}</p>
          {/* A KITE PULSE REPORT (2026-12-14, contract/kite_pulse_mix.yaml) says so
              before it is read: its closing section is about our company's product. */}
          <KitePulseNote piece={r} kind="report" />
          <dl className="tpl-rep__meta">
            <div><dt>Approved</dt><dd>{fullDate(filed, false)}</dd></div>
            <div><dt>By</dt><dd>Our AI reporter</dd></div>
            <div><dt>Length</dt><dd>{r.words.toLocaleString()} words</dd></div>
            <div><dt>Sources</dt><dd>{r.sources.length} cited</dd></div>
            <div><dt>Status</dt><dd>Approved by a person</dd></div>
          </dl>
        </header>

        <Picture pic={r.picture} label={data.picture_label} />

        {n > 1 && (
          <nav className="tpl-rep__contents" aria-label="Contents of this report">
            <p className="tpl-kicker">Contents</p>
            <ol>
              {numbered.filter((s) => s.heading).map((s) => <li key={s.no}><a href={`#rq-${s.no}`}>{s.heading}</a></li>)}
            </ol>
          </nav>
        )}

        {numbered.map((s, i) => (
          <section key={i} className="tpl-rep__sec" aria-labelledby={s.heading ? `rq-${s.no}` : undefined} aria-label={s.heading ? undefined : 'Introduction'}>
            {s.heading && <h2 className="tpl-rep__h2" id={`rq-${s.no}`}><span className="tpl-rep__no">{s.no}</span>{s.heading}</h2>}
            <div className="tpl-rep__row">
              <div className="tpl-rep__col">
                {s.blocks.map((b, j) => <Block key={j} b={b} />)}
              </div>
              {i === 0 && (
                <aside className="tpl-rep__note">
                  {r.follows && (
                    <p className="mib-note mib-note--left">
                      <span className="mib-note__label">Follow-up to</span>
                      <Link className="tpl-a" to={reportPath(r.follows.slug)}>{r.follows.headline}</Link>
                    </p>
                  )}
                  <p className="mib-note mib-note--left">
                    <span className="mib-note__label">Under each paragraph</span>
                    The sources it drew on. Code checked every number in it against those sources.
                  </p>
                </aside>
              )}
            </div>
          </section>
        ))}

        <section className="tpl-rep__sec tpl-rep__sec--caveats" aria-labelledby="rp-made">
          <h2 className="tpl-rep__h2" id="rp-made">How this report was made</h2>
          <ol className="tpl-caveats">
            <li><b>Written by our AI reporter</b> from what this board holds: publishers&apos; headlines and briefs, engineers&apos; reports read by our extractor and paraphrased, and the board&apos;s own counts.</li>
            <li><b>Checked by code.</b> Every number against the sources its paragraph cites, and every quote word for word.</li>
            <li><b>Approved by a person</b> before it was published{r.approved_at ? `, on ${shortDate(r.approved_at)}` : ''}.</li>
            <li><b>Counts are the board&apos;s.</b> They cover only the reports this board has collected, not everyone who uses a model.</li>
            <li><b>Engineers&apos; words appear only as our paraphrase or a link.</b> A Reddit or X post appears only as its platform&apos;s own embed.</li>
          </ol>
        </section>

        <section className="tpl-rep__refs" aria-labelledby="rp-refs">
          <h2 className="tpl-rep__h2" id="rp-refs">Sources</h2>
          <p className="tpl-sources__note">The {r.sources.length} sources this report cites, in the order it first cites them.</p>
          <ol className="mib-sources">
            {r.sources.map((c, i) => <Reference key={i} c={c} i={i} />)}
          </ol>
          <CitedPosts r={r} buttonClass="mib-btn mib-btn--secondary mib-btn--sm" />
          {r.models.length > 0 && (
            <div className="mib-article-foot__filed mb-rep-models">
              <span className="mib-active__label">Models in this report</span>
              {r.models.map((m) => (m.has_page === false
                ? <span key={m.id} className="mib-chip mib-chip--sm">{m.name}</span>
                : <Link key={m.id} className="mib-chip mib-chip--sm" to={modelPagePath(m.id)}>{m.name}</Link>))}
            </div>
          )}
          <dl className="mib-attribution__who tpl-rep__attr">
            <div><dt>Written by</dt><dd>Our AI reporter<small>From what this board holds</small></dd></div>
            <div><dt>Checked</dt><dd>By code<small>Every number against its paragraph&apos;s sources, every quote word for word</small></dd></div>
            <div><dt>Approved</dt><dd>{fullDate(filed, false)}<small>By a person, before publication</small></dd></div>
          </dl>
        </section>
      </article>
    </div>
  )
}
