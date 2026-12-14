/**
 * START HERE (2026-12-14, on anooj's review: "more interactive with graphics").
 * Six ways in, each a tile with its own small paper drawing that moves when
 * the tile is hovered or focused, and one live line read from the board: the
 * most-reported pair, a list price, the newest headline, the newest essay.
 * While a read is out the tile shows its plain description; a read that fails
 * leaves the description, never an invented line (rule 6).
 *
 * The team's T01 calls this strip "Popular searches". The board does not
 * count searches, so it is not called popular.
 */
import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { popularPairs } from '../compare/facts'
import { comparePath } from '../compare/path'
import { newest, useNear, useRead } from './data'
import { KP_SITE, KP_TOOLS } from './kitepulse'
import { headlines } from './Today'

/* ---- the drawings: 96x64, paper-art colours ---- */

const ArtTeam = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    {[8, 36, 64].map((x, i) => (
      <g key={x} className="mb-tile__desk" style={{ '--_i': i }}>
        <rect x={x} y="30" width="24" height="17" rx="2" className="c-ink" />
        <rect x={x + 2} y="32" width="20" height="12" rx="1" className="c-screen" />
        <circle cx={x + 12} cy="20" r="5" className={['s-work', 's-prob', 'c-mustard'][i]} />
      </g>
    ))}
    <rect y="50" width="96" height="14" className="c-wood2" />
  </svg>
)

const ArtCompare = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    <g className="mb-tile__beam">
      <rect x="14" y="22" width="68" height="3" rx="1.5" className="c-ink" />
      <rect x="10" y="26" width="22" height="12" rx="2" className="c-teal" />
      <rect x="64" y="26" width="22" height="12" rx="2" className="c-coral" />
    </g>
    <path d="M48 24 L40 54 L56 54 Z" className="c-wood" />
    <rect y="54" width="96" height="10" className="c-wood2" />
  </svg>
)

const ArtCost = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    <rect x="30" y="8" width="36" height="48" rx="3" className="c-cream" />
    <rect x="34" y="12" width="28" height="9" rx="1.5" className="c-screen" />
    {[0, 1, 2].map((r) => [0, 1, 2].map((c) => (
      <rect key={`${r}${c}`} x={34 + c * 10} y={25 + r * 10} width="8" height="7" rx="1"
            className={r === 2 && c === 2 ? 'c-rust mb-tile__key' : 'c-wood2'} />
    )))}
  </svg>
)

const ArtNews = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    <g className="mb-tile__paper">
      <rect x="18" y="10" width="60" height="44" rx="2" className="c-cream" />
      <rect x="23" y="15" width="36" height="5" rx="1" className="c-ink" />
      <rect x="23" y="25" width="22" height="20" rx="1" className="c-sky" />
      <rect x="49" y="25" width="24" height="2.5" rx="1" className="c-wood2" />
      <rect x="49" y="31" width="20" height="2.5" rx="1" className="c-wood2" />
      <rect x="49" y="37" width="24" height="2.5" rx="1" className="c-wood2" />
      <rect x="49" y="43" width="14" height="2.5" rx="1" className="c-wood2" />
    </g>
  </svg>
)

const ArtEssays = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    <g className="mb-tile__book">
      <path d="M48 16 C 38 11, 24 11, 16 14 L16 52 C 24 49, 38 49, 48 54 Z" className="c-cream" />
      <path d="M48 16 C 58 11, 72 11, 80 14 L80 52 C 72 49, 58 49, 48 54 Z" className="c-cream" />
      <path d="M48 16 L48 54" style={{ stroke: 'var(--ill-ink)' }} strokeWidth="1" />
      <rect x="22" y="22" width="20" height="2.4" rx="1" className="c-wood2" />
      <rect x="22" y="28" width="16" height="2.4" rx="1" className="c-wood2" />
      <rect x="54" y="22" width="20" height="2.4" rx="1" className="c-wood2" />
      <rect x="54" y="28" width="18" height="2.4" rx="1" className="c-mustard" />
    </g>
  </svg>
)

const ArtIndustries = () => (
  <svg viewBox="0 0 96 64" aria-hidden="true" className="mib-paperart mb-tile__svg">
    <rect width="96" height="64" className="c-wall" />
    {[[10, 26, 'c-teal'], [28, 16, 'c-coral'], [48, 22, 'c-mustard'], [66, 12, 'c-sky']].map(([x, y, c], i) => (
      <rect key={x} x={x} y={y} width="16" height={54 - y} rx="1" className={`${c} mb-tile__bldg`} style={{ '--_i': i }} />
    ))}
    <rect y="54" width="96" height="10" className="c-wood2" />
  </svg>
)

/* ---- the strip ---- */

function Tile({ k, title, line, to, href, Art }) {
  const body = (
    <>
      <span className="mb-tile__art"><Art /></span>
      <span className="mb-tile__k">{k}</span>
      <span className="mb-tile__t">{title}</span>
      <span className="mb-tile__line">{line}</span>
      <span className="mb-tile__ar" aria-hidden="true">{href ? '↗' : '→'}</span>
    </>
  )
  return (
    <li className="mb-tile">
      {href
        ? <a className="mb-tile__a" href={href} target="_blank" rel="noopener">{body}</a>
        : <Link className="mb-tile__a" to={to}>{body}</Link>}
    </li>
  )
}

export default function Starts() {
  const [ref, near] = useNear()
  const cat = useRead('catalog')
  const news = useRead('news')
  const blogs = useRead('blogs', near)
  const models = cat.data?.models
  const pair = useMemo(() => (models ? popularPairs(models)[0] : null), [models])
  const priced = useMemo(() => (models || [])
    .filter((m) => m.price_state === 'priced' && Number.isFinite(m.price_in) && Number.isFinite(m.price_out) && m.voices > 0)
    .sort((a, b) => b.voices - a.voices)[0], [models])
  const head = headlines(news.data)?.[0]
  const essay = blogs.data?.posts ? [...blogs.data.posts].sort(newest)[0] : null

  return (
    <nav className="mb-starts" aria-labelledby="starts-home" ref={ref}>
      <p className="tpl-pop__title" id="starts-home">Start here</p>
      <ol className="mb-tiles">
        <Tile k="Kite Pulse · our product" title="Your team’s AI coding, in one view" href={KP_SITE} Art={ArtTeam}
              line={`${KP_TOOLS.slice(0, 3).join(', ')} and ${KP_TOOLS.length - 3} more tools, with spend and plan limits`} />
        <Tile k="Compare" title="Two models, side by side" Art={ArtCompare}
              to={pair ? comparePath(pair.ids) : '/compare'}
              line={pair ? `Most reported pair: ${pair.names[0]} vs ${pair.names[1]}` : 'Prices, context and what engineers reported'} />
        <Tile k="Tool" title="What a prompt costs" to="/token-counter" Art={ArtCost}
              line={priced ? `${priced.name}: $${priced.price_in} in, $${priced.price_out} out per 1M tokens` : 'Paste a prompt, see the cost on each model'} />
        <Tile k="News" title="Today’s AI news" to="/ai-news" Art={ArtNews}
              line={head ? `Latest: ${head.title}` : 'Labs, news sites and newsletters, with our analysis'} />
        <Tile k="Blogs" title="The newest essay" Art={ArtEssays}
              to={essay ? `/blogs/${encodeURIComponent(essay.slug)}` : '/blogs'}
              line={essay ? essay.title : 'Essays and guides on working with AI'} />
        <Tile k="Industries" title="AI in your field" to="/blogs/ai-in-industries" Art={ArtIndustries}
              line="Essays on AI across industries and roles" />
      </ol>
    </nav>
  )
}
