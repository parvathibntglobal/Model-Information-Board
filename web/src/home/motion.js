/**
 * THE HOME'S MOTION, ported from the design team's `home-v2.js` (batch-04).
 *
 * home-v2.css hides its motion targets only under `html.hv2-motion`, and each
 * one shows again when it gets `.is-in`. A target that never got `.is-in`
 * would stay hidden, and this page renders most of its targets after a read
 * returns, so the observer here also watches the page for targets added
 * later (MutationObserver), which the team's script, written for a static
 * page, did not need.
 *
 * With prefers-reduced-motion, or without IntersectionObserver,
 * `html.hv2-motion` is never added and everything shows in its final state.
 */
import { useEffect } from 'react'

// home-v2.js's list, plus this page's own sections.
const TARGETS = [
  '.tpl-mx--home .tpl-mx__title',
  '[data-hv2-rise]', '[data-hv2-wipe]',
  '.tpl-home__figs', '.hv2-cat .tpl-vs', '.hv2-blog .tpl-essay', '.hv2-close', '.hv2-bench',
].join(', ')

function countUp(box) {
  box.querySelectorAll('.mib-databox__value').forEach((dd, k) => {
    const t = dd.firstChild
    if (!t || t.nodeType !== 3) return
    const end = parseInt(t.nodeValue.replace(/,/g, ''), 10)
    if (!Number.isFinite(end)) return
    const text = t.nodeValue
    const dur = 1300 + k * 150
    let t0 = null
    t.nodeValue = '0'
    const step = (ts) => {
      if (t0 === null) t0 = ts
      const p = Math.min(1, (ts - t0) / dur)
      t.nodeValue = p < 1 ? String(Math.round(end * (1 - (1 - p) ** 3))) : text
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  })
}

export function useHomeMotion(root) {
  useEffect(() => {
    if (!root) return undefined
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduce || !('IntersectionObserver' in window)) return undefined
    const html = document.documentElement
    html.classList.add('hv2-motion')

    const seen = new WeakSet()
    const io = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue
        for (const el of en.target.__hv2 || [en.target]) {
          el.classList.add('is-in')
          if (el.classList.contains('tpl-home__figs')) countUp(el)
        }
        en.target.__hv2 = null
        io.unobserve(en.target)
      }
    }, { rootMargin: '0px 0px -12% 0px', threshold: 0.12 })

    const scan = () => {
      root.querySelectorAll(TARGETS).forEach((t) => {
        if (seen.has(t)) return
        seen.add(t)
        // a clipped element reports no intersection of its own: watch its parent
        const watch = t.hasAttribute('data-hv2-rise') || t.hasAttribute('data-hv2-wipe') ? t.parentElement : t
        ;(watch.__hv2 = watch.__hv2 || []).push(t)
        io.observe(watch)
      })
    }
    scan()
    const mo = new MutationObserver(scan)
    mo.observe(root, { childList: true, subtree: true })

    // PICTURES THAT LOOK BACK (2026-12-14): the [data-look] element under the
    // pointer gets --lx and --ly, the pointer's place in it from -1 to 1, and
    // home.css shifts its picture by them. One listener for the whole home,
    // written at most once a frame; touch has no hover, so it is left alone.
    let lookEl = null
    let lookRaf = 0
    let lx = 0
    let ly = 0
    const letGo = () => {
      if (!lookEl) return
      lookEl.style.removeProperty('--lx')
      lookEl.style.removeProperty('--ly')
      lookEl = null
    }
    const onLook = (e) => {
      if (e.pointerType === 'touch') return
      const el = e.target instanceof Element ? e.target.closest('[data-look]') : null
      if (el !== lookEl) { letGo(); lookEl = el }
      if (!el) return
      const r = el.getBoundingClientRect()
      if (!r.width || !r.height) return
      lx = ((e.clientX - r.left) / r.width) * 2 - 1
      ly = ((e.clientY - r.top) / r.height) * 2 - 1
      if (!lookRaf) {
        lookRaf = requestAnimationFrame(() => {
          lookRaf = 0
          if (!lookEl) return
          lookEl.style.setProperty('--lx', lx.toFixed(3))
          lookEl.style.setProperty('--ly', ly.toFixed(3))
        })
      }
    }
    root.addEventListener('pointermove', onLook)
    root.addEventListener('pointerleave', letGo)
    return () => {
      root.removeEventListener('pointermove', onLook)
      root.removeEventListener('pointerleave', letGo)
      cancelAnimationFrame(lookRaf)
      letGo()
      mo.disconnect()
      io.disconnect()
      html.classList.remove('hv2-motion')
    }
  }, [root])
}
