import { useEffect } from 'react'

/**
 * T09'S READING BAR AND "ON THIS PAGE" (2026-12-14). While a post is open:
 *   - the bar under the read time fills as the reading sheet scrolls past
 *     (`--_p` on `.tpl-readbar__track`, 0 to 1, as templates-02.css reads it);
 *   - the rail's link for the section being read carries aria-current.
 * Reads only the DOM vPost wrote; does nothing on a page without `.mb-post`.
 */
export function useReadProgress(html) {
  useEffect(() => {
    if (!html) return undefined
    let frame = 0
    const update = () => {
      frame = 0
      const sheet = document.querySelector('.mb-post .tpl-blog__sheet')
      if (!sheet) return
      const r = sheet.getBoundingClientRect()
      const span = Math.max(1, r.height - window.innerHeight)
      const p = Math.min(1, Math.max(0, -r.top / span))
      const track = sheet.querySelector('.tpl-readbar__track')
      if (track) track.style.setProperty('--_p', p.toFixed(3))
      const links = [...document.querySelectorAll('.mb-post .tpl-toc a[data-toc]')]
      let current = null
      for (const a of links) {
        const target = document.getElementById(a.getAttribute('data-toc'))
        if (target && target.getBoundingClientRect().top < window.innerHeight * 0.3) current = a
      }
      for (const a of links) {
        if (a === current) a.setAttribute('aria-current', 'location')
        else a.removeAttribute('aria-current')
      }
    }
    const onScroll = () => { if (!frame) frame = requestAnimationFrame(update) }
    update()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [html])
}
