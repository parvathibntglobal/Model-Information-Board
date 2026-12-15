import { Link, useLocation } from 'react-router-dom'
import { useHead } from '../seo/head'
import { PRIVATE } from '../seo/pages'
import { isDesignPage } from '../design/pages'
import { Art, SvgDefs } from '../design/kit/Art'
import drawerArt from '../design/art/drawer-empty.svg.html?raw'
import '../design/notfound.css'

/**
 * "Not found", said plainly, at the address that was asked for (SEO item 7).
 *
 * Every missing page used to be a SOFT 404: an unknown address redirected to
 * the landing, an unknown job, capability or metric slug rendered the board
 * hub, and an unknown blog post rendered the blog index - each at the address
 * that was asked for. To a reader that is a link that silently went somewhere
 * else; to a search engine it is a real page with somebody else's content, at
 * an address that should not exist. This renders a not-found page instead,
 * keeps the address in the bar so the reader can see what they asked for, and
 * is always `noindex`.
 *
 * A browser-side app cannot send an HTTP 404 status - the host serves the same
 * index.html for every path - so `noindex` is what stops it being listed. When
 * the board is server-rendered (an open decision), this is where a 404 status
 * belongs.
 *
 * `what` names the kind of thing that was missing ("job", "model"), and `back`
 * is where to look for the real ones; without them it is the generic page.
 *
 * ON THE TEAM'S LIBRARY (anooj, 2026-12-15). The handover has no not-found
 * template, so this is built from two of its parts already on the site: the
 * masthead (`tpl-mx`) and the empty drawer (`tpl-absence`, as on Discussions).
 *
 * IT BRINGS ITS OWN SCOPE WHERE THE PAGE AROUND IT HAS NONE. The library's
 * rules apply only inside `.mib-scope` (web/design-scope.js). A design page
 * (design/pages.js) is already inside one; the catch-all route and the
 * signed-in pages (the board, the old model pages) are not, so there this
 * wraps itself in a scope of its own - a block, so the library's page colour
 * fills it - and adds the SVG filters the drawer's pencil line reads. Decided by the address, as App.jsx decides.
 *
 * THE GENERIC WAY BACK IS THE HOME PAGE, not the board: the board is behind a
 * sign-in, so a visitor who mistyped an address was sent to a login page.
 * Pages that know where the real ones are still pass `back`.
 */

const ELSEWHERE = [
  { to: '/ai-models', label: 'AI models' },
  { to: '/blogs', label: 'Blogs' },
  { to: '/ai-news', label: 'News' },
]

export default function NotFound({ what, back }) {
  const { pathname } = useLocation()
  useHead(PRIVATE.notFound)
  const where = back || { to: '/', label: 'Go to the home page' }
  const others = ELSEWHERE.filter((e) => e.to !== where.to)
  const section = what === 'job' || what === 'capability' || what === 'metric'

  const page = (
    <div className="mb-nf">
      <section className="tpl-mx tpl-mx--nf" aria-labelledby="h1-nf">
        <div className="tpl-mx__inner">
          <div className="tpl-mx__main">
            <nav className="mib-breadcrumb" aria-label="Breadcrumb">
              <ol>
                <li><Link to="/">Home</Link></li>
                <li aria-current="page">Not found</li>
              </ol>
            </nav>
            <h1 className="tpl-mx__title" id="h1-nf">
              There is no {what || 'page'} at this <span className="mib-underline mib-underline--ink">address</span>
            </h1>
            <p className="tpl-mx__meta">Nothing on the board answers to <code className="mb-nf__path">{pathname}</code></p>
            <p className="tpl-mx__lead">
              It may have been renamed or merged with another, or the link may be mistyped.
              {section ? ' The board lists only what engineers have actually reported, so a section nobody has discussed is not here.' : ''}
            </p>
          </div>
        </div>
      </section>

      <div className="tpl-wrap">
        <div className="tpl-absence mb-nf__look" role="note">
          <Art className="mb-nf__sketch" svg={drawerArt} />
          <div>
            <p className="tpl-absence__k">Nothing filed here</p>
            <p className="tpl-absence__t">Where to look instead</p>
            <p className="tpl-absence__p">
              {back ? `The ${what || 'page'} you followed may be listed under ${back.label}.` : 'Start from the home page, or open one of the sections below.'}
            </p>
            <div className="tpl-absence__a">
              <Link to={where.to} className="mib-btn mib-btn--primary">{where.label}</Link>
              {where.to !== '/' && <Link to="/" className="mib-btn mib-btn--secondary">Home</Link>}
              {others.map((e) => <Link key={e.to} to={e.to} className="mib-link"><span className="mib-link__text">{e.label}</span></Link>)}
            </div>
          </div>
        </div>
      </div>
    </div>
  )

  if (isDesignPage(pathname)) return page
  return (
    <div className="mib-scope">
      <SvgDefs />
      {page}
    </div>
  )
}
