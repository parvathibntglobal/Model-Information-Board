/**
 * THE LIBRARY'S PAPER-CUT ART, INLINED (2026-12-11).
 *
 * The plates and scenes are SVG that reads the edition's CSS variables
 * (`class="c-wall"`, `style="fill:var(--sentiment-working-fill)"`), so they
 * must sit in the page's DOM: an <img> would lose the Day / Night palette
 * (DEVELOPER-INTEGRATION-GUIDE.md section 5).
 *
 * ONLY FILES FROM src/design/art/ ARE EVER PASSED HERE: markup cut from the
 * design library and committed, imported with `?raw`. Never data, never
 * anything a reader or a feed wrote - this sets innerHTML.
 */
import svgDefs from '../art/svg-defs.html?raw'

export function Art({ svg, className }) {
  return <div className={className} dangerouslySetInnerHTML={{ __html: svg }} />
}

/** A paper plate: the library's `.mib-plate` frame around one piece of art.
 *  `tone` picked the torn edge (t1-t3), straight since 2026-12-23; `small` the compact size. The "Plate N"
 *  label was removed that day (slop audit, phase 3); callers may still pass `num`, which is ignored. */
export function Plate({ svg, tone = 't3', small = false, caption, className = '' }) {
  return (
    <figure className={`mib-plate mib-plate--torn mib-plate--${tone}${small ? ' mib-plate--small' : ''} ${className}`.trim()}>
      <div className="mib-plate__frame">
        <Art className="mib-plate__art" svg={svg} />
      </div>
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  )
}

/** The same paper plate around a PICTURE FILE (a committed image, never a
 *  remote one). `look` lets the home's pointer handler shift the picture a
 *  little inside its frame (home/motion.js); `children` sit over the frame,
 *  outside the torn clip, for a mark that may fly past the plate's edge. */
export function PhotoPlate({ src, alt = '', width, height, tone = 't3', small = false, caption, className = '', look = false, eager = false, children }) {
  return (
    <figure className={`mib-plate mib-plate--torn mib-plate--${tone}${small ? ' mib-plate--small' : ''} mb-photoplate ${className}`.trim()}>
      <div className="mib-plate__frame">
        <div className="mib-plate__art" data-look={look ? '' : undefined} style={{ '--_ratio': `${width} / ${height}` }}>
          <img src={src} alt={alt} width={width} height={height} loading={eager ? 'eager' : 'lazy'} decoding="async" />
        </div>
        {children}
      </div>
      {caption && <figcaption>{caption}</figcaption>}
    </figure>
  )
}

/** The SVG filters and patterns the art and the data marks use (#mib-paper,
 *  #mib-pencil, #mib2-hatch-mixed ...): once per page, first in the body. */
export function SvgDefs() {
  return <div aria-hidden="true" style={{ position: 'absolute', width: 0, height: 0, overflow: 'hidden' }}
              dangerouslySetInnerHTML={{ __html: svgDefs }} />
}
