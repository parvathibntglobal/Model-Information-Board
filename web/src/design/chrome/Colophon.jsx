import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { faqPage, modelCatalog } from '../../api'
import { fmtDate, modelPagePath } from '../../catalog/format'
import { PhotoPlate } from '../kit/Art'
import hillsPic from '../art/home/footer-hills.webp'
import { KP_HOME } from '../../components/KitePulseRoute'

/**
 * THE SITE FOOTER: THE DESIGN LIBRARY'S COLOPHON (2026-12-11; component 4).
 * A torn paper band, the board's method in print, the plate of the proving
 * ground, the index of sections, and the colophon line.
 *
 * WHAT IT SAYS IS THE BOARD'S (reworked for the public pages 2026-10-15):
 * every link opens a page a visitor can see, and nothing here claims more
 * than the pages do - they publish counts, not quotes.
 *
 * POPULAR MODELS ARE READ, NOT TYPED: the six models with the most engineer
 * voices in `/model-catalog`, each opening its /ai-models page; the column is
 * left out if the catalogue cannot be read. THE PLATFORMS ARE READ TOO: from
 * `/faq`, the list the FAQ's "Where do the reports come from?" answer counts,
 * so the two cannot disagree.
 */

const COLUMNS = [
  { num: '§1', title: 'Blogs', links: [
    { t: 'Blog posts', to: '/blogs' },
    { t: 'Guides', to: '/blogs/guides' },
    { t: 'AI in industries', to: '/blogs/ai-in-industries' },
    { t: 'Watched and discussed', to: '/blogs/videos' },
    { t: 'AI glossary', to: '/glossary' },
  ] },
  { num: '§3', title: 'Models', links: [
    { t: 'Models hub', to: '/ai-models' },
    { t: 'Latest AI model releases', to: '/ai-models/latest' },
    { t: 'AI model pricing & specs', to: '/ai-model-pricing' },
    { t: 'AI model comparison', to: '/compare' },
    { t: 'AI assistants', to: '/ai-assistants' },
    { t: 'Evidence feed', to: '/evidence' },
  ] },
  { num: '§5', title: 'Tools & insights', links: [
    { t: 'Best AI model picker', to: '/best-ai-model' },
    { t: 'LLM cost calculator', to: '/token-counter' },
    { t: 'Can I run it? VRAM calculator', to: '/local-llm-vram-calculator' },
    { t: 'AI benchmarks', to: '/ai-benchmarks' },
    { t: 'AI model updates', to: '/ai-news-headlines' },
  ] },
  { num: '§2', title: 'News & community', links: [
    { t: 'AI news', to: '/ai-news' },
    { t: 'Discussions', to: '/discussions' },
    { t: 'Trending in AI communities', to: '/ai-community' },
    { t: 'FAQ', href: '/#faq' },
  ] },
]

function Col({ num, title, links }) {
  return (
    <div className="mib-footer__col">
      <h2><b>{num}</b>{title}</h2>
      <ul>
        {links.map((l) => (
          <li key={l.t}>{l.href ? <a href={l.href}>{l.t}</a> : <Link to={l.to}>{l.t}</Link>}</li>
        ))}
      </ul>
    </div>
  )
}

export default function Footer() {
  const [platforms, setPlatforms] = useState(null)
  const [popular, setPopular] = useState(null)

  useEffect(() => {
    let alive = true
    faqPage().then((f) => alive && setPlatforms(f?.platforms || [])).catch(() => {})
    modelCatalog().then((c) => {
      if (!alive || c?.reason) return
      const top = (c.models || []).filter((m) => m.voices > 0)
        .sort((a, b) => b.voices - a.voices || a.name.localeCompare(b.name)).slice(0, 6)
      setPopular({ top, polled: c.polled_at ? c.polled_at.slice(0, 10) : null })
    }).catch(() => {})
    return () => { alive = false }
  }, [])

  const cols = popular?.top?.length
    ? [...COLUMNS.slice(0, 3), { num: '§6', title: 'Most discussed',
        links: popular.top.map((m) => ({ t: m.name, to: modelPagePath(m.id) })) }, COLUMNS[3]]
    : COLUMNS

  return (
    <footer className="mib-footer mib-tearband">
      <div className="mib-footer__inner">
        <div className="mib-footer__colophon">
          <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>Colophon</p>
          <p className="mib-nameplate" style={{ '--_size': '34px' }}>Model Information Board</p>
          <p className="mib-footer__about">
            Find the best AI model for the job, counted from what engineers reported in real work:
            working, failing or neither, filed by job, capability and metric.
          </p>
          <ul className="mib-footer__method">
            <li><b>Counted by person</b>One engineer is one voice, however often they post.</li>
            <li><b>No paid placement</b>Free to use; no provider buys a position.</li>
            <li><b>Sources one click away</b>Each report shown in the evidence feed links to where it was said. A few platforms are counted but never shown.</li>
          </ul>
          {platforms && platforms.length > 0 && (
            <p className="mib-footer__about"><b>Reports from</b> {platforms.join(' · ')}</p>
          )}
        </div>
        <div className="mib-footer__plate">
          <PhotoPlate src={hillsPic} width={1493} height={640} tone="t2" small num="Plate"
                      alt="A paper-craft landscape of green hills with a small village and two kites in the sky"
                      caption="The proving ground. Models are flown by engineers before they are counted here. AI-generated illustration." />
        </div>
        <nav className="mib-footer__index mb-footer-index" aria-label="Footer">
          {cols.map((c) => <Col key={c.title} {...c} />)}
        </nav>
        <div className="mib-footer__base">
          <span>
            © {new Date().getFullYear()} Model Information Board · counts from public reports · specs and
            prices as providers advertise them{popular?.polled && <> · model list read {fmtDate(popular.polled)}</>}
          </span>
          <nav aria-label="Method">
            <Link to="/methodology">How we count reports</Link>
            <a href="/#faq">FAQ</a>
            {/* Last (writing handover, 2026-12-22, 6I): a section of the home
                page; there is no public Kite Pulse site. */}
            <a href={KP_HOME}>Kite Pulse</a>
          </nav>
        </div>
      </div>
    </footer>
  )
}
