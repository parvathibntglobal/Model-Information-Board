/**
 * §3 RESEARCH, §4 QUESTIONS and the closing band.
 *
 * Research is what the board already holds: the essays that read papers (the
 * Research radar and Paper walkthrough formats). arXiv's own listings are not
 * shown here, and podcasts are not collected; the section says both rather
 * than leaving a reader to infer that nothing happened (rule 4).
 *
 * The questions keep the old home's FAQ (contract/faq.yaml via `/faq`), its
 * FAQPage structured data from the answers served, and the jump for `/#faq`.
 */
import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { RESEARCH_KICKERS, newest, useNear, useRead } from './data'
import { Kite, KiteString, SecHead } from './marks'
import { Shelf } from './Today'
import { KP_SITE } from './kitepulse'

export function Research() {
  const [ref, near] = useNear()
  const r = useRead('blogs', near)
  const posts = r.data?.posts?.filter((p) => RESEARCH_KICKERS.has(p.kicker)).sort(newest).slice(0, 6)
  const total = r.data?.posts?.filter((p) => RESEARCH_KICKERS.has(p.kicker)).length
  return (
    <section className="tpl-sec hv2-blog mb-research" aria-labelledby="h-home-3" id="research" ref={ref}>
      <SecHead num={4} label="Research" count={total ?? undefined} id="h-home-3" title="Papers worth your time"
               dek="Recent research, read for what it changes in practice: what was tested, on what, and what it means for the work."
               note={{ label: 'What is here', text: 'Our essays on papers. arXiv listings themselves are not shown on this page, and podcasts are not collected yet.' }} />
      {r.error && <p className="mb-quiet">The essays could not be read: {r.error}</p>}
      {!r.error && !posts && <div className="mb-skel" style={{ height: 320 }} />}
      {posts?.length === 0 && <p className="mb-quiet">No essay on a paper is published yet.</p>}
      {posts?.length > 0 && <Shelf items={posts} label="research essays" />}
      <p className="tpl-essays__all">
        <Link className="mib-link mib-link--mono" to="/blogs"><span className="mib-link__text">All essays</span><span className="mib-link__arrow" aria-hidden="true">→</span></Link>
      </p>
    </section>
  )
}

// contract/faq.yaml marks emphasis the markdown way, *like this*.
const EMPHASIS = /\*([^*]+)\*/g
const plain = (t) => String(t || '').replace(EMPHASIS, '$1')
const withEmphasis = (t) => String(t || '').split(EMPHASIS).map((part, i) => (i % 2 ? <em key={i}>{part}</em> : part))

export function Questions() {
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
      <SecHead num={5} label="Questions" count={qs?.length} id="h-home-4" title="Frequently asked" />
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
    <section className="tpl-colophon hv2-close mib-tearband" aria-labelledby="h-home-close">
      <KiteString />
      <Kite close />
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
          <a className="mib-btn mib-btn--secondary" href={KP_SITE} target="_blank" rel="noopener">Kite Pulse for teams <span aria-hidden="true">↗</span></a>
        </div>
      </div>
    </section>
  )
}
