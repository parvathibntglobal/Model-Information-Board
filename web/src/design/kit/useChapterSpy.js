import { useEffect } from 'react'

/**
 * THE RAIL'S CURRENT CHAPTER (the library's `mib-rail`): marks with
 * aria-current="location" the rail link whose target is the last one to have
 * passed the top third of the window, as the reader scrolls. `rail` is a
 * selector for the rail on this page; `ids` re-runs it when the chapters
 * change (a chapter that appears only with its data).
 */
export default function useChapterSpy(rail, ids) {
  const key = ids.join(' ')
  useEffect(() => {
    let frame = 0
    const update = () => {
      frame = 0
      const links = [...document.querySelectorAll(`${rail} a[href^="#"]`)]
      let current = links[0] || null
      for (const a of links) {
        const t = document.getElementById(a.getAttribute('href').slice(1))
        if (t && t.getBoundingClientRect().top < window.innerHeight * 0.3) current = a
      }
      for (const a of links) {
        if (a === current) a.setAttribute('aria-current', 'location')
        else a.removeAttribute('aria-current')
      }
    }
    const on = () => { if (!frame) frame = requestAnimationFrame(update) }
    update()
    window.addEventListener('scroll', on, { passive: true })
    window.addEventListener('resize', on)
    return () => {
      window.removeEventListener('scroll', on)
      window.removeEventListener('resize', on)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [rail, key])
}
