import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, HashRouter } from 'react-router-dom'
import './styles/fonts.css'
import './styles/type-scale.css'
import './styles/app.css'
import './styles/board.css'
import './styles/token-counter.css'
import './styles/vram.css'
import './styles/picker.css'
import App from './App'
import { setDefaults } from './seo/head'

/**
 * A PRE-RENDERED PAGE STARTS WITH ITS OWN HEAD (web/prerender.js). The
 * shell's head, from the JSON prerender.js left, becomes head.js's defaults -
 * what it restores on leaving a page - WITHOUT being written into the document:
 * the tab keeps the page's own title while its data loads (slop audit,
 * 2026-12-23; it read the site default until then). The saved JSON-LD is
 * removed: the page writes its own again. The saved body is replaced by
 * createRoot's first render.
 */
function restoreShellHead() {
  const el = document.getElementById('shell-head')
  if (!el) return
  let h
  try { h = JSON.parse(el.textContent) } catch { return }
  el.remove()
  document.head.querySelectorAll('script[data-prerendered]').forEach((s) => s.remove())
  setDefaults(h)
}
restoreShellHead()

// The single-file build has no server to rewrite paths, so it routes on the hash.
const Router = import.meta.env.VITE_HASH_ROUTER ? HashRouter : BrowserRouter

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Router>
      <App />
    </Router>
  </StrictMode>
)
