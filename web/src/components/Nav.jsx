import { useEffect, useState } from 'react'
import { NavLink, Link, useLocation } from 'react-router-dom'
import ThemeToggle from './ThemeToggle'

// THE PUBLIC SECTIONS, in the demo's order (model-information-board-home-demo.html,
// 2026-10-14): what a reader browses. Every route still sits behind the sign-in
// wall for now; which of these open to the public is decided later.
//
// THE ORDER (2026-10-30, Parvathi): Home, then the writing (Blogs), the tools,
// what is moving (Insights), the catalogue (Models) and the community.
// Discussions and the FAQ sit under one "Community" menu instead of two bare
// links at the end.
const LINKS = [
  { to: '/', label: 'Home', end: true },
  // BLOGS, A HOVER MENU (2026-10-20): the posts and the glossary - the
  // short definitions a reader looks up for the basics.
  { to: '/blogs', label: 'Blogs', items: [
    { to: '/blogs', label: 'Blog posts' },
    { to: '/blogs/guides', label: 'Guides' },
    // 2026-12-01 (PROPOSED): stories about AI in one industry each.
    { to: '/blogs/ai-in-industries', label: 'AI in industries' },
    // 2026-12-14 (PROPOSED): long-form YouTube talks, written up (ytlane/VideosHub.jsx).
    // 2026-12-23 (PROPOSED): renamed "Watched and discussed", as the home section.
    { to: '/blogs/videos', label: 'Watched and discussed' },
    { to: '/glossary', label: 'AI glossary' },
  ] },
  // NEWS, A HOVER MENU (2026-11-29, anooj, feat/data-representation): the
  // public News page - headlines grouped by event with who covered each one
  // (routes/NewsHub.jsx). Its own menu beside Blogs and Insights.
  { to: '/ai-news', label: 'News' },
  // MODELS, ONE COMPACT MENU (2026-12-01, anooj): "very congested, showing so
  // many duplicate data". The hub on top, the pages as one-line links, the
  // three tools as a strip at the foot. Gone: the "By type" tiles (the hub
  // lists every type) and AI model reviews (/reviews, removed - its jobs and
  // capabilities are the picker's, each model's reports its model page and the
  // evidence feed's). Before: 2026-10-14 mega menu, Tools and Insights folded
  // in on 2026-11-30. Every page listed here keeps its address.
  { to: '/ai-models', label: 'Models', mega: {
    lead: { to: '/ai-models', label: 'Models hub', note: 'Price, benchmarks and engineer reports in one place' },
    // One line each; what a page holds is its hover title.
    pages: [
      { to: '/ai-models/latest', label: 'Latest releases', title: 'The newest listings' },
      { to: '/ai-model-pricing', label: 'Pricing & specs', title: 'Every listed model, filterable' },
      { to: '/compare', label: 'Compare models', title: 'Up to three, side by side' },
      { to: '/ai-benchmarks', label: 'Benchmarks', title: 'Scores as their sources publish them' },
      // 2026-11-12 (PROPOSED): the registry's assistants and coding builders,
      // grouped by contract/assistant_groups.yaml; counts only.
      { to: '/ai-assistants', label: 'AI assistants', title: 'Assistants that work for you, with you, or code with you' },
      // THE EVIDENCE FEED (2026-10-21, PROPOSED): the reports behind a count, each
      // in our own words with its source. Every count on these pages links in too.
      { to: '/evidence', label: 'Evidence feed', title: 'The reports behind every count' },
      { to: '/ai-news-headlines', label: 'Model updates', title: 'Launches, price moves and retirements' },
    ],
    tools: [
      { to: '/best-ai-model', label: 'Model picker', icon: 'picker', title: 'The best AI model for a task, from engineer reports' },
      { to: '/token-counter', label: 'Cost calculator', icon: 'cost', title: 'Tokens in and out, at listed prices' },
      { to: '/local-llm-vram-calculator', label: 'VRAM calculator', icon: 'vram', title: 'Can I run it? Memory for an open-weights model' },
    ],
  } },
  // COMMUNITY, A HOVER MENU (2026-10-30, Parvathi): the discussions and the FAQ.
  // The FAQ is a SECTION of the landing page, not a route — same as the demo,
  // where the nav links to #faq. Kept as an anchor so the answers are in the
  // landing page's own DOM: that is where the FAQPage structured data belongs,
  // and it is what an answer engine reads.
  { to: '/discussions', label: 'Community', items: [
    { to: '/discussions', label: 'Discussions' },
    // COMMUNITY TRENDS (2026-12-01, PROPOSED): what the AI communities we
    // watch are naming, by day (routes/CommunityTrends.jsx).
    { to: '/ai-community', label: 'Trending in AI communities' },
    // WHAT'S BEING DISCUSSED (2026-12-21; launched 2026-12-22, PROPOSED): posts a
    // person picked from what the platforms' feeds surfaced (routes/FeedDiscussions.jsx).
    { to: '/ai-discussions', label: 'What\'s being discussed' },
    { to: '/#faq', label: 'FAQ', anchor: true },
    // In the menu as well as the footer, so it is one hover away on every page.
    { to: '/methodology', label: 'How we count reports' },
  ] },
]

// BEHIND "LOG IN": the full board, the model pages and the admin console - the
// only pages that still need a sign-in (2026-10-15). Shown to everyone: a
// visitor who picks one is taken to /login and brought back once signed in.
// NOFOLLOW (2026-10-21): every public page carries these four links, and each
// ends at a sign-in wall that robots.txt disallows and the page marks noindex;
// telling crawlers not to follow them keeps their time on the public pages.
//
// GROUPED, IN TWO COLUMNS (2026-12-02, anooj: "the sign in dropdown is so long
// and stuffed, that makes difficult to select options like admin"). Measured
// before: one column of ten links, 776px tall - at 1280x720 Admin and Sign out
// sat below the window, and at 1440x800 Sign out did. Now the team's tools lead
// (Admin first), then two labelled columns, with Sign out at the foot.
const SIGNED_IN_TEAM = [
  { to: '/admin', label: 'Admin', nofollow: true },
  { to: '/seo-keywords', label: 'SEO keywords', nofollow: true },
  // Account discovery's approval list (PROPOSED, Parvathi 2026-12-11).
  { to: '/discovered-accounts', label: 'Discovered accounts', nofollow: true },
]
const SIGNED_IN_GROUPS = [
  { head: 'Data', items: [
    { to: '/models', label: 'Models', nofollow: true },
    { to: '/board', label: 'Board', nofollow: true },
    { to: '/benchmarks', label: 'Benchmarks', nofollow: true },
    { to: '/price-changes', label: 'Price changelog', nofollow: true },
  ] },
  // A line under each, so a reader knows which to open (#585 review).
  { head: 'Feeds', items: [
    { to: '/news', label: 'News', desc: 'Each source’s last read and errors', nofollow: true },
    { to: '/updates', label: 'Updates', desc: 'Our registry, prices and benchmarks', nofollow: true },
    { to: '/ai-watch', label: 'AI Watch', desc: 'What the people we watch say', nofollow: true },
  ] },
]
const SIGNED_IN = [...SIGNED_IN_TEAM, ...SIGNED_IN_GROUPS.flatMap((g) => g.items)]

/** Whether `to` (which may carry a query) is the page being shown. */
function isHere(to, { pathname, search }) {
  const [path, query] = to.split('?')
  if (query) return pathname === path && new URLSearchParams(search).toString() === new URLSearchParams(query).toString()
  return pathname === path || pathname.startsWith(`${path}/`)
}

// The tool strip's marks: line icons in the text ink, so the label carries the meaning.
const TOOL_ICON = {
  picker: <><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="3" /></>,
  cost: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 7h8M8 12h2M14 12h2M8 16h2M14 16h2" /></>,
  vram: <><rect x="4" y="7" width="16" height="10" rx="1.5" /><path d="M8 7V4M12 7V4M16 7V4M8 20v-3M12 20v-3M16 20v-3" /></>,
}

/** THE MODELS MENU: the same hover/focus behaviour as `Menu`. The hub as a
 *  lead row, the pages as one-line links in two columns, the tools as a strip.
 *  `on` marks the page being shown, but not the hub on a sub-page of it. */
function MegaMenu({ head, mega, loc, lit }) {
  const here = (to) => (to === mega.lead.to ? loc.pathname === to : isHere(to, loc)) && !loc.search
  return (
    <div className={`nav-menu nav-mega${lit ? ' on' : ''}`}>
      {head}
      <div className="nav-menu-pop" role="menu">
        <div className="nav-mega-in">
          <Link to={mega.lead.to} role="menuitem" className={`nav-mega-lead${here(mega.lead.to) ? ' on' : ''}`}>
            <span>{mega.lead.label}<small>{mega.lead.note}</small></span>
            <span className="nav-mega-arrow" aria-hidden="true">→</span>
          </Link>
          <div className="nav-mega-pages">
            {mega.pages.map((i) => (
              <Link key={i.to} to={i.to} role="menuitem" title={i.title}
                    className={`nav-mega-link${here(i.to) ? ' on' : ''}`}>{i.label}</Link>
            ))}
          </div>
          <div className="nav-mega-tools">
            <span className="nav-mega-h">Tools</span>
            {mega.tools.map((i) => (
              <Link key={i.to} to={i.to} role="menuitem" title={i.title}
                    className={`nav-mega-tool${here(i.to) ? ' on' : ''}`}>
                <svg viewBox="0 0 24 24" aria-hidden="true">{TOOL_ICON[i.icon]}</svg>{i.label}
              </Link>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * A HOVER MENU. CSS opens it on :hover and :focus-within, so a keyboard reaches
 * the items by tabbing, the same as a mouse. `head` is the label: a link to the
 * section's own page, or (for Log in) a plain button.
 */
function Menu({ head, items, loc, lit, end }) {
  return (
    <div className={`nav-menu${lit ? ' on' : ''}${end ? ' end' : ''}`}>
      {head}
      <div className="nav-menu-pop" role="menu">
        {items.map((i) => (i.anchor ? (
          // A PLAIN ANCHOR (the FAQ): the browser needs a real href to jump to a
          // section, and `/#faq` must not light up as the page being shown.
          <a key={i.to} href={i.to} role="menuitem" className="nav-menu-item">{i.label}</a>
        ) : (
          <Link key={i.to} to={i.to} role="menuitem" rel={i.nofollow ? 'nofollow' : undefined}
                className={`nav-menu-item${isHere(i.to, loc) ? ' on' : ''}`}>
            {i.label}
            {i.desc && <span className="nav-menu-desc">{i.desc}</span>}
          </Link>
        )))}
      </div>
    </div>
  )
}

/** THE TEAM'S PAGES, as one compact panel: the team's tools as a row of
 *  buttons, then the two labelled columns. Shared by the account menu and the
 *  signed-out Sign in menu, so both stay the same height (2026-12-02). */
function TeamPages({ loc }) {
  return (
    <>
      <div className="nav-team">
        {SIGNED_IN_TEAM.map((i) => (
          <Link key={i.to} to={i.to} role="menuitem" rel="nofollow"
                className={`nav-team-link${isHere(i.to, loc) ? ' on' : ''}`}>{i.label}</Link>
        ))}
      </div>
      <div className="nav-team-cols">
        {SIGNED_IN_GROUPS.map((g) => (
          <div key={g.head} className="nav-team-col" role="group" aria-label={g.head}>
            <span className="nav-team-h">{g.head}</span>
            {g.items.map((i) => (
              <Link key={i.to} to={i.to} role="menuitem" rel="nofollow"
                    className={`nav-menu-item${isHere(i.to, loc) ? ' on' : ''}`}>
                {i.label}
                {i.desc && <span className="nav-menu-desc">{i.desc}</span>}
              </Link>
            ))}
          </div>
        ))}
      </div>
    </>
  )
}

/**
 * THE ACCOUNT MENU (2026-10-30, Parvathi): signed in, one round button with the
 * account's initial stands where "Log in", the email and "Sign out" stood. It
 * opens to who is signed in, the signed-in pages, and Sign out - so the top bar
 * keeps one row of section menus at any screen width.
 */
function AccountMenu({ email, loc, onSignOut, caret }) {
  const initial = (email || '?').trim().charAt(0).toUpperCase()
  return (
    <div className={`nav-menu end nav-account${SIGNED_IN.some((i) => isHere(i.to, loc)) ? ' on' : ''}`}>
      <button type="button" className="nav-account-btn" aria-haspopup="true" aria-label={`Account: ${email}`}>
        <span className="nav-avatar" aria-hidden="true">{initial}</span>{caret}
      </button>
      <div className="nav-menu-pop nav-team-pop" role="menu">
        <div className="nav-account-who">
          <span className="nav-account-label">Signed in as</span>
          <span className="nav-account-mail" title={email}>{email}</span>
        </div>
        <TeamPages loc={loc} />
        <button type="button" role="menuitem" className="nav-menu-item nav-signout" onClick={onSignOut}>
          Sign out
        </button>
      </div>
    </div>
  )
}

/**
 * SIGNED OUT, ONE CONTROL (2026-10-30, Parvathi): "Sign in ▾" replaces the
 * separate "Log in ▾" menu and "Sign in" button. Clicking it signs in; hovering
 * shows the Sign in action first, then the pages behind it - each still taken
 * to /login and brought back once signed in (nofollow, as before).
 */
function SignInMenu({ loc, caret }) {
  return (
    <div className="nav-menu end nav-signin">
      <Link to="/login" rel="nofollow" className="btn btn-primary nav-signin-btn" aria-haspopup="true">
        Sign in {caret}
      </Link>
      <div className="nav-menu-pop nav-team-pop" role="menu">
        <div className="nav-account-who">
          <Link to="/login" rel="nofollow" role="menuitem" className="btn btn-primary nav-signin-go">Sign in</Link>
          <span className="nav-account-label">Then open the team&apos;s pages:</span>
        </div>
        <TeamPages loc={loc} />
      </div>
    </div>
  )
}

/**
 * THE PHONE MENU (2026-12-02). Below 760px the section menus are hidden
 * (app.css), and until now nothing replaced them: on a phone the bar showed the
 * logo, the theme switch and Sign in, with no way to Blogs, News, Models or
 * Community. A tapped button opens every section and its pages; it closes on
 * a choice, on Escape and on the next page. Hover menus need a pointer, so
 * this one opens on a tap.
 *
 * SIGNED IN, IT ALSO LISTS THE TEAM'S PAGES (#711 review). The account menu
 * opens on :hover, and a phone reaches that only where the browser fakes hover
 * on a tap - not something to rely on for the way to Admin.
 */
function PhoneMenu({ loc, signedIn, onSignOut }) {
  const [open, setOpen] = useState(false)
  useEffect(() => { setOpen(false) }, [loc.pathname, loc.search, loc.hash])
  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])
  const item = (i) => (i.anchor
    ? <a key={i.to} href={i.to} className="nav-phone-item">{i.label}</a>
    : <Link key={i.to} to={i.to} className={`nav-phone-item${isHere(i.to, loc) ? ' on' : ''}`}>{i.label}</Link>)
  return (
    <div className="nav-phone">
      <button type="button" className="nav-phone-btn" aria-expanded={open} aria-controls="nav-phone-panel"
              onClick={() => setOpen((o) => !o)}>
        <svg viewBox="0 0 24 24" aria-hidden="true">{open
          ? <path d="M6 6l12 12M18 6L6 18" />
          : <path d="M4 7h16M4 12h16M4 17h16" />}</svg>
        Menu
      </button>
      {open && (
        <nav id="nav-phone-panel" className="nav-phone-panel" aria-label="Sections">
          {signedIn && (
            <div className="nav-phone-group">
              <span className="nav-phone-h">Team</span>
              {SIGNED_IN.map((i) => (
                <Link key={i.to} to={i.to} rel="nofollow"
                      className={`nav-phone-item${isHere(i.to, loc) ? ' on' : ''}`}>{i.label}</Link>
              ))}
              <button type="button" className="nav-phone-item nav-phone-signout" onClick={onSignOut}>Sign out</button>
            </div>
          )}
          {LINKS.map((l) => {
            const pages = l.mega ? [l.mega.lead, ...l.mega.pages, ...l.mega.tools] : l.items
            return pages ? (
              <div key={l.to} className="nav-phone-group">
                <span className="nav-phone-h">{l.label}</span>
                {pages.map(item)}
              </div>
            ) : <div key={l.to} className="nav-phone-group">{item(l)}</div>
          })}
        </nav>
      )}
    </div>
  )
}

export default function Nav({ session, onSignOut }) {
  const loc = useLocation()
  const caret = <span className="nav-caret" aria-hidden="true">▾</span>

  return (
    <header className="nav">
      <div className="nav-in">
        <Link to="/" className="brand" aria-label="Model Information Board home">
          <span className="brand-mark"><span /></span>
          <span className="brand-text">Model Information Board</span>
        </Link>

        <nav className="nav-links">
          {LINKS.map((l) => (
            l.anchor ? (
              // A PLAIN ANCHOR, not a NavLink. `to="/#faq"` matches the route
              // `/`, so NavLink would light up Home and FAQ at once — and the
              // browser needs a real href to jump to a section anyway.
              <a key={l.to} href={l.to} className="nav-link">{l.label}</a>
            ) : l.mega ? (
              <MegaMenu key={l.to} mega={l.mega} loc={loc}
                        lit={[l.mega.lead, ...l.mega.pages, ...l.mega.tools].some((i) => isHere(i.to, loc))}
                        head={<Link to={l.to} className="nav-link nav-menu-btn" aria-haspopup="true">{l.label} {caret}</Link>} />
            ) : l.items ? (
              <Menu key={l.to} items={l.items} loc={loc}
                    lit={isHere(l.to, loc) || l.items.some((i) => isHere(i.to, loc))}
                    head={<Link to={l.to} className="nav-link nav-menu-btn" aria-haspopup="true">{l.label} {caret}</Link>} />
            ) : (
            <NavLink
              key={l.to}
              to={l.to}
              end={l.end}
              className={({ isActive }) => `nav-link${isActive ? ' on' : ''}`}
            >
              {l.label}
            </NavLink>
            )
          ))}
        </nav>

        <div className="nav-right">
          <PhoneMenu loc={loc} signedIn={Boolean(session)} onSignOut={onSignOut} />
          <ThemeToggle />
          {session ? (
            <AccountMenu email={session.email} loc={loc} onSignOut={onSignOut} caret={caret} />
          ) : (
            <SignInMenu loc={loc} caret={caret} />
          )}
        </div>
      </div>
    </header>
  )
}
