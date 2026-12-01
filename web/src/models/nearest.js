/**
 * HOVER BY NEAREST POINT (2026-12-01, the dataviz check of the Models pages).
 * A scatter's dots are 8-11px across; asking a reader to land on one dead
 * centre is the "pinpoint hover target" the dataviz skill names as a defect.
 * A transparent layer under the dots reports the plotted point nearest the
 * pointer, if it is within `reach` screen pixels, so a near miss still finds it.
 *
 * `sx`/`sy` map a point's data values to viewBox units, as the chart draws it.
 */
export function nearestPoint(evt, svg, viewW, viewH, pts, sx, sy, reach = 14) {
  if (!svg || !pts.length) return null
  const box = svg.getBoundingClientRect()
  if (!box.width || !box.height) return null
  const kx = viewW / box.width
  const ky = viewH / box.height
  const mx = (evt.clientX - box.left) * kx
  const my = (evt.clientY - box.top) * ky
  let best = null
  let bestD = Infinity
  for (const p of pts) {
    const dx = (sx(p.x) - mx) / kx
    const dy = (sy(p.y) - my) / ky
    const d = dx * dx + dy * dy
    if (d < bestD) {
      bestD = d
      best = p
    }
  }
  return bestD <= reach * reach ? best : null
}

/** A column with a 4px rounded top and a square base (dataviz mark spec). */
export function roundedTop(x, y, w, h, r = 4) {
  const k = Math.max(0, Math.min(r, h, w / 2))
  return `M${x},${y + h}V${y + k}Q${x},${y} ${x + k},${y}H${x + w - k}Q${x + w},${y} ${x + w},${y + k}V${y + h}Z`
}
