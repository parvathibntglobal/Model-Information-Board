/**
 * THE KITE YOU CAN FLY (anooj, 2026-12-14: "make the animations interactive").
 *
 * A paper kite on a string, tied to a point in the picture it flies over. It
 * drifts by itself; while the pointer is over its zone it flies after the
 * pointer, with a spring's lag, and the string is redrawn each frame from the
 * tie point to the kite's spars. Pressing the kite sends it round a loop.
 *
 * All positions are fractions of the stage (this element's box, which fills
 * its positioned parent): `tie` where the string is held, `home` where the
 * kite rests, `roam` the box it may fly in. The zone that the pointer is read
 * over is the nearest `[data-kite-zone]` ancestor, else the stage's parent.
 *
 * DECORATION ONLY: `aria-hidden`, not focusable, and it carries no
 * information. Only the kite itself takes the pointer, so nothing under the
 * stage loses its clicks. The loop runs only while the stage is on screen and
 * the tab is visible. With prefers-reduced-motion the kite sits at `home` on
 * its string and nothing moves.
 */
import { useEffect, useRef } from 'react'
import kiteImg from '../design/art/home/kite.webp'

// Where the spars cross in kite.webp (420 x 684), as fractions of the image:
// the kite is placed by this point, and the string ends on it.
const CROSS = [0.41, 0.23]
const RATIO = 684 / 420
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))

export default function FlyKite({ tie, home, roam, size = 0.15, min = 40, max = 110, className = '' }) {
  const stage = useRef(null)
  const kite = useRef(null)
  const line = useRef(null)

  useEffect(() => {
    const el = stage.current
    const img = kite.current
    const path = line.current
    if (!el || !img || !path) return undefined
    const zone = el.closest('[data-kite-zone]') || el.parentElement
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

    let w = 0
    let h = 0
    let kw = 0
    const measure = () => {
      w = el.clientWidth
      h = el.clientHeight
      kw = clamp(w * size, min, max)
      img.style.width = `${kw}px`
    }

    // state, in stage fractions
    const pos = { x: tie[0], y: tie[1] }   // it launches from the tie point
    const vel = { x: 0, y: 0 }
    let want = null                        // the pointer's target, or null to drift
    let spin = 0                           // degrees left of a loop
    let t0 = 0
    let raf = 0

    const draw = (tilt) => {
      const x = pos.x * w
      const y = pos.y * h
      img.style.transform = `translate(${x - kw * CROSS[0]}px, ${y - kw * RATIO * CROSS[1]}px) rotate(${tilt}deg)`
      const ax = tie[0] * w
      const ay = tie[1] * h
      // the string sags below the straight line, more when it is long and slack
      const sag = Math.hypot(x - ax, y - ay) * 0.16
      path.setAttribute('d', `M${ax.toFixed(1)} ${ay.toFixed(1)} Q${((ax + x) / 2).toFixed(1)} ${((ay + y) / 2 + sag).toFixed(1)} ${x.toFixed(1)} ${y.toFixed(1)}`)
    }

    const frame = (ts) => {
      const dt = Math.min(0.05, t0 ? (ts - t0) / 1000 : 0.016)
      t0 = ts
      const s = ts / 1000
      // drifting: a slow figure around home
      const tx = want ? want.x : home[0] + Math.sin(s * 0.55) * 0.045
      const ty = want ? want.y : home[1] + Math.sin(s * 0.9 + 1.2) * 0.03
      vel.x = (vel.x + (tx - pos.x) * 26 * dt) * (1 - 4.2 * dt)
      vel.y = (vel.y + (ty - pos.y) * 26 * dt) * (1 - 4.2 * dt)
      pos.x += vel.x * dt
      pos.y += vel.y * dt
      if (spin > 0) spin = Math.max(0, spin - 420 * dt)
      // it leans into the way it is moving, and rocks a little in the wind
      const tilt = clamp(vel.x * 90, -24, 24) + Math.sin(s * 1.7) * 2.5 - (spin > 0 ? 360 - spin : 0)
      draw(tilt)
      raf = requestAnimationFrame(frame)
    }

    const start = () => { if (!raf && !still && !document.hidden) { t0 = 0; raf = requestAnimationFrame(frame) } }
    const stop = () => { cancelAnimationFrame(raf); raf = 0 }

    const onMove = (e) => {
      if (e.pointerType === 'touch') return
      const r = el.getBoundingClientRect()
      if (!r.width || !r.height) return
      want = {
        x: clamp((e.clientX - r.left) / r.width, roam.x[0], roam.x[1]),
        y: clamp((e.clientY - r.top) / r.height, roam.y[0], roam.y[1]),
      }
    }
    const onLeave = () => { want = null }
    const onPress = () => { if (spin === 0) { spin = 360; vel.y -= 0.5 } }

    measure()
    if (still) { pos.x = home[0]; pos.y = home[1] }
    draw(0)

    const ro = new ResizeObserver(() => { measure(); if (still || !raf) draw(0) })
    ro.observe(el)
    let seen = false
    const io = new IntersectionObserver((es) => {
      seen = es.some((x) => x.isIntersecting)
      if (seen) start(); else stop()
    }, { rootMargin: '120px' })
    io.observe(el)
    const onVis = () => { if (document.hidden) stop(); else if (seen) start() }
    document.addEventListener('visibilitychange', onVis)
    if (!still) {
      zone.addEventListener('pointermove', onMove)
      zone.addEventListener('pointerleave', onLeave)
      img.addEventListener('pointerdown', onPress)
    }
    return () => {
      stop()
      ro.disconnect()
      io.disconnect()
      document.removeEventListener('visibilitychange', onVis)
      zone.removeEventListener('pointermove', onMove)
      zone.removeEventListener('pointerleave', onLeave)
      img.removeEventListener('pointerdown', onPress)
    }
  // the numbers are constants at every call site; the effect is set up once
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div className={`mb-fly ${className}`.trim()} ref={stage} aria-hidden="true">
      <svg className="mb-fly__string" focusable="false"><path ref={line} /></svg>
      <img className="mb-fly__kite" ref={kite} src={kiteImg} alt="" draggable={false} />
    </div>
  )
}
