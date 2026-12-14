import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { newsReport } from '../api'
import { modelPagePath } from '../catalog/format'
import { CitedPosts, Credits, ReportBody, ReportPicture, reportPath } from '../news/reports'
import { shortDate } from '../news/stories'
import { useHead } from '../seo/head'
import { newsReportHead } from '../seo/pages'
import '../styles/news-stories.css'
import '../styles/news-paper.css'

/**
 * ONE OF OUR REPORTS (/ai-news/reports/<slug>, 2026-11-30, PROPOSED). The
 * headline, the standfirst, the picture with its credit, the body with each
 * paragraph's sources, then every source the report drew on and the models it
 * covers. How it was made is said under it: written by our reporter from the
 * board's data, checked by code, approved by a person (judge/news_reports.py).
 */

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

  return (
    <div className="nx nxp">
      <header className="nx-mast">
        <div className="shell nx-mast-row">
          <Link to="/ai-news" className="nx-name is-link">AI News</Link>
          {r && <span className="nx-date">Analysis · {shortDate(r.approved_at || r.report_date)}</span>}
        </div>
      </header>

      <div className="shell">
        {error && (
          <p className="nx-quiet" role="alert">
            {error.status === 404 ? 'There is no report at this address. ' : `The report couldn't be loaded: ${error.message}. `}
            <Link to="/ai-news">Today&apos;s news →</Link>
          </p>
        )}
        {!data && !error && <div className="nx-loading" role="status">Loading the report…</div>}
      </div>

      {r && (
        <article className="shell rp-article">
          {r.follows && (
            <p className="rp-follows">
              Follow-up to <Link to={reportPath(r.follows.slug)}>{r.follows.headline}</Link>
            </p>
          )}
          <h1 className="nx-story-title">{r.headline}</h1>
          <p className="nx-story-excerpt">{r.standfirst}</p>
          {/* A KITE PULSE REPORT (2026-12-14, contract/kite_pulse_mix.yaml) says so
              before it is read: its closing section is about our company's product. */}
          {r.kite_pulse && (
            <p className="nx-dim nx-small">
              This report ends with a section on Kite Pulse, the product of the company that runs
              this board. Its product facts come from Kite Pulse&apos;s own overview.
            </p>
          )}
          <ReportPicture pic={r.picture} label={data.picture_label} lead />
          <ReportBody r={r} />

          <section className="rp-about">
            <h2 className="nx-rule"><span>Sources</span><em>{r.sources.length} used in this report</em></h2>
            <p className="rp-sources"><Credits list={r.sources} /></p>
            <CitedPosts r={r} />
            {r.models.length > 0 && (
              <p className="nx-small">
                Models in this report:{' '}
                {r.models.map((m, i) => (
                  <span key={m.id}>{i > 0 && ', '}{m.has_page === false ? m.name : <Link to={modelPagePath(m.id)}>{m.name}</Link>}</span>
                ))}
              </p>
            )}
            <p className="nx-dim nx-small">
              Written by our AI reporter from what this board holds: publishers&apos; headlines and
              briefs, engineers&apos; reports read by our extractor and paraphrased, and the board&apos;s own
              counts. Code checked every number against the sources its paragraph cites and every
              quote word for word, and a person approved the report before it was published.
              Counts cover only the reports this board has collected, not everyone who uses a model.
            </p>
          </section>
        </article>
      )}
    </div>
  )
}
