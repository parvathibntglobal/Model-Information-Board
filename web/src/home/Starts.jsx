/**
 * START HERE (2026-12-14, on anooj's review: "more interactive with graphics").
 * Six ways in, each a tile with its own picture (a clay model, AI-generated,
 * like the rest of the home's pictures since 2026-12-14) that leans toward
 * the pointer over it, and one live line read from the board: the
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
import { essaysOnly, newest, useNear, useRead } from './data'
import { KP_SECTION, KP_TOOLS, isInPage } from './kitepulse'
import { headlines } from './Today'
import { KitePulseTag } from '../components/KitePulseNote'
import picTeam from '../design/art/home/tile-team.webp'
import picCompare from '../design/art/home/tile-compare.webp'
import picCost from '../design/art/home/tile-cost.webp'
import picNews from '../design/art/home/tile-news.webp'
import picEssays from '../design/art/home/tile-essays.webp'
import picIndustries from '../design/art/home/tile-industries.webp'

/* ---- the pictures: clay models, AI-generated (design/art/home/) ---- */

// Decoration beside each tile's own words, so they carry no alt text: a
// team at a shared screen, a balance scale, a calculator, a newsstand, a
// stack of books, a street of small buildings.
const PICS = { team: picTeam, compare: picCompare, cost: picCost, news: picNews, essays: picEssays, industries: picIndustries }

/* ---- the strip ---- */

function Tile({ k, title, line, to, href, pic, piece }) {
  const body = (
    <>
      <span className="mb-tile__art"><img src={PICS[pic]} alt="" width="640" height="427" loading="lazy" decoding="async" /></span>
      <span className="mb-tile__k">{k}</span>
      <span className="mb-tile__t">{title}</span>
      <span className="mb-tile__line">{line}</span>
      {/* a tile naming one piece says so when that piece ends on Kite Pulse */}
      <KitePulseTag piece={piece} />
      <span className="mb-tile__ar" aria-hidden="true">{isInPage(href) ? '↓' : href ? '↗' : '→'}</span>
    </>
  )
  return (
    <li>
      {isInPage(href)
        ? <a className="mb-tile__a" data-look="" href={href}>{body}</a>
        : href
        ? <a className="mb-tile__a" data-look="" href={href} target="_blank" rel="noopener">{body}</a>
        : <Link className="mb-tile__a" data-look="" to={to}>{body}</Link>}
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
  const essay = blogs.data?.posts ? essaysOnly(blogs.data.posts).sort(newest)[0] : null

  return (
    <nav className="mb-starts" aria-labelledby="starts-home" ref={ref}>
      <p className="tpl-pop__title" id="starts-home">Start here</p>
      <ol className="mb-tiles">
        <Tile k="Kite Pulse · our product" title="Your team’s AI coding, in one view" href={KP_SECTION} pic="team"
              line={`${KP_TOOLS.slice(0, 3).join(', ')} and ${KP_TOOLS.length - 3} more tools, with spend and plan limits`} />
        <Tile k="Compare" title="Two models, side by side" pic="compare"
              to={pair ? comparePath(pair.ids) : '/compare'}
              line={pair ? `Most reported pair: ${pair.names[0]} vs ${pair.names[1]}` : 'Prices, context and what engineers reported'} />
        <Tile k="Tool" title="What a prompt costs" to="/token-counter" pic="cost"
              line={priced ? `${priced.name}: $${priced.price_in} in, $${priced.price_out} out per 1M tokens` : 'Paste a prompt, see the cost on each model'} />
        <Tile k="News" title="Today’s AI news" to="/ai-news" pic="news"
              line={head ? `Latest: ${head.title}` : 'Labs, news sites and newsletters, with our analysis'} />
        <Tile k="Blogs" title="The newest essay" pic="essays"
              to={essay ? `/blogs/${encodeURIComponent(essay.slug)}` : '/blogs'}
              line={essay ? essay.title : 'Essays on working with AI'} piece={essay} />
        <Tile k="Industries" title="AI in your field" to="/blogs/ai-in-industries" pic="industries"
              line="Essays on AI across industries and roles" />
      </ol>
    </nav>
  )
}
