import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import ThemeToggle from './EditionSwitch'
import { Plate } from '../kit/Art'
import blogsArt from '../art/menu-blogs.svg.html?raw'
import modelsArt from '../art/menu-models.svg.html?raw'
import { KP_HOME } from '../../components/KitePulseRoute'

/**
 * THE SITE HEADER: THE DESIGN LIBRARY'S EDITION MASTHEAD (2026-12-11).
 *
 * Batch 01 components 1-3 and 5 (site header, mega-menu "contents sheet",
 * mobile nav sheet, edition switch), with the library's markup and classes
 * and the behaviour of its batch-01.js written in React: a menu opens on
 * click, on ArrowDown, and with hover intent on a fine pointer; it closes on
 * Escape, on a click outside, on focus leaving it, and on the next page.
 *
 * THE ENTRIES ARE THE BOARD'S, not the template's sample: the sections and
 * their order are Parvathi's (2026-10-30), the Models menu anooj's compact one
 * (2026-12-01), and the descriptions the menu's own hover titles. The
 * template's "186 terms" and "Signed-in area: not audited" are sample copy
 * and are not carried over (rule 11: a count in prose is a measurement).
 *
 * THE SIGN-IN SURFACES STAY (2026-10-15 / 2026-12-02): signed out, "Sign in"
 * opens the team's pages, each nofollow and behind /login; signed in, the
 * account's initial opens the same pages and Sign out.
 */

const SECTIONS = [
  { to: '/', label: 'Home', end: true },
  { to: '/blogs', label: 'Blogs', num: '§1', art: blogsArt,
    desc: 'Essays, guides and the glossary, written from engineers’ reports.',
    lead: { to: '/blogs', label: 'All blog posts' },
    items: [
      { to: '/blogs', label: 'Blog posts', note: 'Long-form engineering essays' },
      { to: '/blogs/guides', label: 'Guides', note: 'Migration, developer guides and tutorials' },
      // 2026-12-01 (PROPOSED): stories about AI in one industry each.
      { to: '/blogs/ai-in-industries', label: 'AI in industries', note: 'Stories of AI in one industry each' },
      // 2026-12-16: the approved write-ups of long-form YouTube videos.
      // 2026-12-23 (PROPOSED): renamed "Watched and discussed", as the home section.
      { to: '/blogs/videos', label: 'Watched and discussed', note: 'Podcasts and talks written up to read, and posts a person picked' },
      { to: '/glossary', label: 'AI glossary', note: 'The basics, a paragraph each' },
    ] },
  // NEWS (2026-11-29): headlines grouped by event, with who covered each one.
  { to: '/ai-news', label: 'News' },
  { to: '/ai-models', label: 'Models', num: '§3', art: modelsArt,
    desc: 'Every listed model with its price, benchmarks and engineer reports.',
    lead: { to: '/ai-models', label: 'Models hub' },
    items: [
      { to: '/ai-models/latest', label: 'Latest releases', note: 'The newest listings' },
      { to: '/ai-model-pricing', label: 'Pricing & specs', note: 'Every listed model, filterable' },
      { to: '/compare', label: 'Compare models', note: 'Up to three, side by side' },
      { to: '/ai-benchmarks', label: 'Benchmarks', note: 'Scores as their sources publish them' },
      // 2026-11-12 (PROPOSED): the registry's assistants, grouped by contract/assistant_groups.yaml.
      { to: '/ai-assistants', label: 'AI assistants', note: 'Assistants that work for you, with you, or code with you' },
      // THE EVIDENCE FEED (2026-10-21, PROPOSED): the reports behind a count.
      { to: '/evidence', label: 'Evidence feed', note: 'The reports behind every count' },
      { to: '/ai-news-headlines', label: 'Model updates', note: 'Launches, price moves and retirements' },
    ],
    tools: [
      { to: '/best-ai-model', label: 'Model picker' },
      { to: '/token-counter', label: 'Cost calculator' },
      { to: '/local-llm-vram-calculator', label: 'VRAM calculator' },
    ] },
  { to: '/discussions', label: 'Community', num: '§4', narrow: true,
    desc: 'Where engineers talk about models in real work.',
    items: [
      { to: '/discussions', label: 'Discussions', note: 'Model talk from real work' },
      // COMMUNITY TRENDS (2026-12-01, PROPOSED): what the AI communities we watch are naming, by day.
      { to: '/ai-community', label: 'Trending in AI communities', note: 'Posts per term, by day' },
      // WHAT'S BEING DISCUSSED (launched 2026-12-22, PROPOSED): picks from the platforms' feeds.
      { to: '/ai-discussions', label: 'What’s being discussed', note: 'Posts a person picked' },
      // A SECTION of the landing page, so a plain anchor: the FAQPage data lives in its DOM.
      { to: '/#faq', label: 'FAQ', note: 'Common questions, answered', anchor: true },
      { to: '/methodology', label: 'How we count reports', note: 'The method behind every count' },
    ] },
  // KITE PULSE, LAST (writing handover, 2026-12-22, section 6I): the company
  // behind this board makes it. A section of the home page, so a plain anchor;
  // there is no public Kite Pulse site to link to.
  { to: KP_HOME, label: 'Kite Pulse', anchor: true },
]

// BEHIND SIGN-IN (2026-10-15): the team's pages. Nofollow: each ends at a
// sign-in wall that robots.txt disallows and the page marks noindex.
const TEAM = [
  { to: '/admin', label: 'Admin', note: 'The team’s console' },
  { to: '/seo-keywords', label: 'SEO keywords' },
  // Account discovery's review page (PROPOSED, feat/iai-account-discovery, 2026-12-16).
  { to: '/discovered-accounts', label: 'Discovered accounts' },
]
const TEAM_GROUPS = [
  { head: 'Data', items: [
    { to: '/models', label: 'Models' },
    { to: '/board', label: 'Board' },
    { to: '/benchmarks', label: 'Benchmarks' },
    { to: '/price-changes', label: 'Price changelog' },
  ] },
  { head: 'Feeds', items: [
    { to: '/news', label: 'News', note: 'Each source’s last read and errors' },
    { to: '/updates', label: 'Updates', note: 'Our registry, prices and benchmarks' },
    { to: '/ai-watch', label: 'AI Watch', note: 'What the people we watch say' },
  ] },
]
const TEAM_ALL = [...TEAM, ...TEAM_GROUPS.flatMap((g) => g.items)]

/** Whether `to` is the page being shown (a sub-page counts for its section). */
function isHere(to, { pathname }, exact = false) {
  if (to.includes('#')) return false
  return pathname === to || (!exact && to !== '/' && pathname.startsWith(`${to}/`))
}


const Chevron = () => (
  <svg className="mib-nav__chev" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="1.5"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m2 3.5 3 3 3-3" /></svg>
)

const FINE_POINTER = typeof window !== 'undefined' && window.matchMedia?.('(hover: hover) and (pointer: fine)')

/** One numbered entry of a contents sheet. */
function Entry({ item, loc, nofollow }) {
  const here = isHere(item.to, loc, true)
  const body = (
    <>
      <b><span className="mib-highlight--swipe">{item.label}</span></b>
      {item.note && <span>{item.note}</span>}
    </>
  )
  return (
    <li>
      {item.anchor
        ? <a className="mib-megamenu__link" href={item.to}>{body}</a>
        : <Link className="mib-megamenu__link" to={item.to} rel={nofollow ? 'nofollow' : undefined}
                aria-current={here ? 'page' : undefined}>{body}</Link>}
    </li>
  )
}

/**
 * A NAV ITEM WITH A CONTENTS SHEET. `open` / `setOpen` live in the header so
 * only one sheet is open at a time.
 */
function MenuItem({ id, label, current, open, setOpen, panelClass = '', children }) {
  const ref = useRef(null)
  const timer = useRef(0)
  const panelId = `mm-${id}`
  const hover = (want) => {
    if (!FINE_POINTER?.matches) return
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setOpen(want ? id : (o) => (o === id ? null : o)), want ? 90 : 180)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  return (
    <li className="mib-nav__item" ref={ref}
        onMouseEnter={() => hover(true)} onMouseLeave={() => hover(false)}
        onKeyDown={(e) => {
          if (e.key === 'Escape' && open) { setOpen(null); ref.current?.querySelector('button')?.focus() }
        }}
        onBlur={(e) => { if (e.relatedTarget && !ref.current?.contains(e.relatedTarget)) setOpen((o) => (o === id ? null : o)) }}>
      <button type="button" className={`mib-nav__link${current ? ' is-current' : ''}`} aria-expanded={open}
              aria-controls={panelId} onClick={() => setOpen(open ? null : id)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown') {
                  e.preventDefault(); setOpen(id)
                  requestAnimationFrame(() => document.getElementById(panelId)?.querySelector('a,button')?.focus())
                }
              }}>
        {label}<Chevron />
      </button>
      <div id={panelId} className={`mib-megamenu mib-layered ${panelClass}${open ? ' is-open' : ''}`} hidden={!open}>
        {children}
      </div>
    </li>
  )
}

function SectionSheet({ s, loc }) {
  return (
    <>
      <div className="mib-megamenu__head">
        {s.art && <div aria-hidden="true"><Plate svg={s.art} tone="t3" small /></div>}
        <div className="mib-megamenu__intro">
          <p className="mib-eyebrow"><span className="mib-eyebrow__num">{s.num}</span>Contents</p>
          <p className="mib-megamenu__title">{s.label}</p>
          <p className="mib-megamenu__desc">{s.desc}</p>
          {s.lead && (
            <Link className="mib-link mib-link--marked mib-megamenu__featured" to={s.lead.to}>
              <span className="mib-link__text">{s.lead.label}</span>
              <span className="mib-link__arrow" aria-hidden="true">→</span>
            </Link>
          )}
        </div>
      </div>
      <ol className="mib-megamenu__grid">
        {s.items.map((i) => <Entry key={i.to} item={i} loc={loc} />)}
      </ol>
      {s.tools && (
        <div className="mib-megamenu__tools">
          <span className="mib-eyebrow">Tools</span>
          {s.tools.map((t) => <Link key={t.to} className="mib-chip mib-chip--sm" to={t.to}>{t.label}</Link>)}
        </div>
      )}
    </>
  )
}

/** The team's pages as one contents sheet: shared by Sign in and the account. */
function TeamSheet({ loc, email, onSignOut }) {
  return (
    <>
      <div className="mib-megamenu__head">
        <div className="mib-megamenu__intro">
          <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>{email ? 'Signed in' : 'The team'}</p>
          {email
            ? <p className="mib-megamenu__desc mb-account-mail" title={email}>{email}</p>
            : <Link to="/login" rel="nofollow" className="mib-btn mib-btn--primary mib-btn--sm mib-megamenu__featured">Sign in</Link>}
          {!email && <p className="mib-megamenu__desc">Then open the team’s pages:</p>}
        </div>
      </div>
      <ol className="mib-megamenu__grid">
        {TEAM.map((i) => <Entry key={i.to} item={i} loc={loc} nofollow />)}
      </ol>
      {TEAM_GROUPS.map((g) => (
        <div key={g.head} role="group" aria-label={g.head}>
          <p className="mib-eyebrow mb-team-head">{g.head}</p>
          <ol className="mib-megamenu__grid">
            {g.items.map((i) => <Entry key={i.to} item={i} loc={loc} nofollow />)}
          </ol>
        </div>
      ))}
      {email && (
        <div className="mib-megamenu__tools">
          <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={onSignOut}>Sign out</button>
        </div>
      )}
    </>
  )
}

/** THE CONTENTS SHEET ON A PHONE (component 3): a modal dialog under the
 *  masthead, focus kept inside it, closed by Escape, a choice or the next page. */
function PhoneSheet({ open, setOpen, loc, session, onSignOut, toggleRef }) {
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    document.documentElement.classList.add('mib-scroll-lock')
    requestAnimationFrame(() => ref.current?.querySelector('a,button')?.focus())
    const onKey = (e) => {
      if (e.key === 'Escape') { setOpen(false); toggleRef.current?.focus() }
      if (e.key === 'Tab' && ref.current) {
        const f = [toggleRef.current, ...ref.current.querySelectorAll('a[href],button')].filter(Boolean)
        const i = f.indexOf(document.activeElement)
        if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus() }
        else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus() }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.documentElement.classList.remove('mib-scroll-lock')
    }
  }, [open, setOpen, toggleRef])

  const link = (i, nofollow) => (
    <li key={i.to}>
      {i.anchor
        ? <a className="mib-sheet__link" href={i.to}>{i.label}{i.note && <small>{i.note}</small>}</a>
        : <Link className="mib-sheet__link" to={i.to} rel={nofollow ? 'nofollow' : undefined}
                aria-current={isHere(i.to, loc, true) ? 'page' : undefined}>
            {i.label}{i.note && <small>{i.note}</small>}
          </Link>}
    </li>
  )
  return (
    <div className={`mib-sheet${open ? ' is-open' : ''}`} id="mib-sheet" hidden={!open} role="dialog"
         aria-modal="true" aria-label="Contents" ref={ref}>
      <div className="mib-sheet__inner">
        <div className="mib-sheet__edition mib-edition-line">
          <span>Research edition · contents</span>
        </div>
        <div className="mib-sheet__group">
          <p className="mib-eyebrow"><span className="mib-eyebrow__num">§0</span>Front page</p>
          <ul className="mib-sheet__list">
            {link({ to: '/', label: 'Home', note: 'Where to start' })}
            {link({ to: '/ai-news', label: 'News', note: 'Headlines grouped by event' })}
            {link({ to: KP_HOME, label: 'Kite Pulse', note: 'For teams using AI coding tools', anchor: true })}
          </ul>
        </div>
        {SECTIONS.filter((s) => s.items).map((s) => (
          <div key={s.to} className="mib-sheet__group">
            <p className="mib-eyebrow"><span className="mib-eyebrow__num">{s.num}</span>{s.label}</p>
            <ul className="mib-sheet__list">
              {s.lead && s.lead.to !== s.items[0].to && link({ to: s.lead.to, label: s.lead.label })}
              {s.items.map((i) => link(i))}
              {s.tools?.map((i) => link(i))}
            </ul>
          </div>
        ))}
        <div className="mib-sheet__group">
          <p className="mib-eyebrow"><span className="mib-eyebrow__num">§</span>The team</p>
          <ul className="mib-sheet__list">
            {!session && link({ to: '/login', label: 'Sign in', note: 'For the team’s pages' }, true)}
            {session && TEAM_ALL.map((i) => link(i, true))}
          </ul>
          {session && (
            <div className="mib-sheet__foot">
              <span className="mib-edition-line"><span>Signed in as {session.email}</span></span>
              <button type="button" className="mib-btn mib-btn--secondary mib-btn--sm" onClick={onSignOut}>Sign out</button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default function Nav({ session, onSignOut }) {
  const loc = useLocation()
  const [openId, setOpenId] = useState(null)
  const [sheet, setSheet] = useState(false)
  const navRef = useRef(null)
  const toggleRef = useRef(null)

  // The next page closes whatever is open.
  useEffect(() => { setOpenId(null); setSheet(false) }, [loc.pathname, loc.search, loc.hash])
  // A click outside the open menu closes it.
  useEffect(() => {
    if (!openId) return undefined
    const onDown = (e) => { if (!navRef.current?.contains(e.target)) setOpenId(null) }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [openId])
  const setOpen = useCallback((v) => setOpenId(v), [])

  const signOut = () => { setOpenId(null); setSheet(false); onSignOut() }

  return (
    <header className="mib-header" ref={navRef}>
      <div className="mib-header__line">
        <div className="mib-edition-line">
          <span>Model Information Board · a research edition on AI models</span>
          <span>Counted by person · updated daily</span>
        </div>
      </div>
      <div className="mib-header__inner">
        <Link className="mib-brand" to="/" aria-label="Model Information Board, home">
          <span className="mib-brand__mark" aria-hidden="true" />
          <span className="mib-brand__name">Model Information Board</span>
          <span className="mib-brand__short" aria-hidden="true">MIB</span>
        </Link>
        <nav className="mib-nav" aria-label="Main">
          <ul className="mib-nav__list">
            {SECTIONS.map((s) => (s.items ? (
              <MenuItem key={s.to} id={s.label.toLowerCase()} label={s.label} open={openId === s.label.toLowerCase()}
                        setOpen={setOpen} panelClass={s.narrow ? 'mib-megamenu--narrow' : ''}
                        current={[s.lead, ...s.items, ...(s.tools || [])].some((i) => i && isHere(i.to, loc))}>
                <SectionSheet s={s} loc={loc} />
              </MenuItem>
            ) : (
              <li key={s.to}>
                {s.anchor
                  ? <a className="mib-nav__link" href={s.to}>{s.label}</a>
                  : <Link className="mib-nav__link" to={s.to} aria-current={isHere(s.to, loc, s.end) ? 'page' : undefined}>{s.label}</Link>}
              </li>
            )))}
          </ul>
        </nav>
        <div className="mib-header__actions">
          <ThemeToggle />
          <ul className="mib-nav__list mb-team-nav">
            <MenuItem id="team" open={openId === 'team'} setOpen={setOpen}
                      panelClass="mib-megamenu--narrow mb-megamenu--end"
                      current={TEAM_ALL.some((i) => isHere(i.to, loc))}
                      label={session
                        ? <span className="mb-avatar" aria-label={`Account: ${session.email}`}>{(session.email || '?').trim().charAt(0).toUpperCase()}</span>
                        : 'Sign in'}>
              <TeamSheet loc={loc} email={session?.email} onSignOut={signOut} />
            </MenuItem>
          </ul>
          <button type="button" ref={toggleRef} className="mib-btn mib-btn--secondary mib-btn--sm mib-menu-btn"
                  aria-controls="mib-sheet" aria-expanded={sheet} aria-label={sheet ? 'Close menu' : 'Open menu'}
                  onClick={() => setSheet((o) => !o)}>
            <svg viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"
                 strokeLinejoin="round" aria-hidden="true">
              {sheet ? <path d="M4 4l10 10M14 4 4 14" /> : <path d="M3 5h12M3 9h12M3 13h8" />}
            </svg>
            <span>{sheet ? 'Close' : 'Menu'}</span>
          </button>
        </div>
      </div>
      <div className="mib-header__rule"><hr className="mib-edition-rule" /></div>
      <PhoneSheet open={sheet} setOpen={setSheet} loc={loc} session={session} onSignOut={signOut}
                  toggleRef={toggleRef} />
    </header>
  )
}
