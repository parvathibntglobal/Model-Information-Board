// THE DESIGN LIBRARY IS SCOPED TO THE PAGES THAT WEAR IT (2026-12-11).
//
// The design team's Phase 01 library (src/design/) is applied to selected
// pages only: those `isDesignPage` in src/design/pages.js says yes to, which
// is the one list. Loading its CSS only with those pages is not enough on its
// own: a stylesheet a lazy chunk added
// stays in the document after the reader moves on, so its `:root` tokens and
// element rules would then restyle every other page.
//
// So every rule in a file under src/design/ is rewritten at build time to
// apply only inside `.mib-scope`, the wrapper design/Shell.jsx renders around
// those pages:
//
//   .mib-btn { }                 ->  :where(.mib-scope) .mib-btn { }
//   :root { --bg-page: ... }     ->  :root :where(.mib-scope) { }
//   [data-theme="dark"] { }      ->  [data-theme="dark"] :where(.mib-scope) { }
//   body { background: ... }     ->  :where(.mib-scope) { }
//   html.mib-motion .x { }       ->  html.mib-motion :where(.mib-scope) .x { }
//   html.mib-scroll-lock { }     ->  unchanged (a class on <html> the phone
//                                    sheet sets; it must lock the page itself)
//
// `:where()` adds no specificity, so the library's rules keep exactly the
// weight they were written with, against each other and against the board's.
// The files on disk are the library's, unchanged; only the built CSS differs.

const SCOPE = ':where(.mib-scope)'

/** Split a selector list on its top-level commas (not those inside `:not(a, b)`). */
export function splitSelectors(list) {
  const out = []
  let depth = 0
  let quote = null
  let cur = ''
  for (const ch of list) {
    if (quote) {
      if (ch === quote) quote = null
    } else if (ch === '"' || ch === "'") {
      quote = ch
    } else if (ch === '(' || ch === '[') {
      depth += 1
    } else if (ch === ')' || ch === ']') {
      depth -= 1
    } else if (ch === ',' && depth === 0) {
      out.push(cur.trim())
      cur = ''
      continue
    }
    cur += ch
  }
  if (cur.trim()) out.push(cur.trim())
  return out
}

/** The selector's first compound (up to the first top-level combinator). */
function firstCompound(sel) {
  let depth = 0
  for (let i = 0; i < sel.length; i += 1) {
    const ch = sel[i]
    if (ch === '(' || ch === '[') depth += 1
    else if (ch === ')' || ch === ']') depth -= 1
    else if (depth === 0 && /[\s>+~]/.test(ch)) return [sel.slice(0, i), sel.slice(i)]
  }
  return [sel, '']
}

export function scopeSelector(sel) {
  const [head, rest] = firstCompound(sel)
  if (/^html[.:]/.test(head) && (rest === '' || /^\s*body\b/.test(rest) || head.startsWith('html:has('))) {
    return sel // gated by a class or state on <html> itself: page-level on purpose
  }
  if (/^(:root|html)(?![-\w])/.test(head) || head.startsWith('[data-theme')) {
    return `${head} ${SCOPE}${rest}`
  }
  if (/^body(?![-\w])/.test(head)) {
    return `${SCOPE}${head.slice(4)}${rest}`
  }
  return `${SCOPE} ${sel}`
}

/** PostCSS plugin: scope every rule of a stylesheet under src/design/. */
export function designScope({ dir }) {
  const norm = (p) => p.replace(/\\/g, '/')
  const root = norm(dir)
  return {
    postcssPlugin: 'mib-design-scope',
    Once(css) {
      const file = norm(css.source?.input?.file || '')
      if (!file.startsWith(root)) return
      css.walkRules((rule) => {
        const parent = rule.parent
        if (parent?.type === 'atrule' && /keyframes$/i.test(parent.name)) return
        rule.selector = splitSelectors(rule.selector).map(scopeSelector).join(',\n')
      })
    },
  }
}
designScope.postcss = true
