/** The home's small drawings, from the team's home-v2 template: the kite and its string. */

export function Kite({ close = false }) {
  return (
    <svg className={`hv2-kite${close ? ' hv2-kite--close' : ''}`} viewBox="0 0 120 220" aria-hidden="true" focusable="false">
      <g className="hv2-kite__float">
        <g className="hv2-kite__body">
          <path d="M60 6 L104 56 L60 118 L16 56 Z" className="hv2-kite__sail" />
          <path d="M60 6 L60 118 M16 56 L104 56" className="hv2-kite__spar" />
          <path d="M60 6 L104 56 L60 56 Z" className="hv2-kite__shade" />
        </g>
        <g className="hv2-kite__tailg">
          <path className="hv2-kite__tail" d="M60 118 C 46 140, 74 156, 58 176 S 70 206, 54 218" />
          <g className="hv2-kite__bows">
            <path d="M52 146 l8 -4 l-2 8 z" />
            <path d="M62 172 l8 -3 l-3 8 z" />
            <path d="M54 198 l8 -4 l-2 8 z" />
          </g>
        </g>
      </g>
    </svg>
  )
}

export function KiteString() {
  return (
    <svg className="hv2-string" viewBox="0 0 600 64" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <path d="M600 6 C 430 66, 170 62, 0 44" />
    </svg>
  )
}

/** A section's head, as the team's chapters open: eyebrow, title, dek, and a margin note. */
export function SecHead({ num, label, count, id, title, dek, note }) {
  return (
    <div className="tpl-sec__head">
      <header className="tpl-chapter__head">
        <p className="mib-eyebrow mib-eyebrow--section">
          <span className="mib-eyebrow__num">§{num}</span>{label}
          {count != null && <><span className="mib-eyebrow__sep" aria-hidden="true">·</span><span className="mib-eyebrow__count">{count}</span></>}
        </p>
        <h2 className="tpl-h2" id={id} data-hv2-rise="">{title}</h2>
        {dek && <p className="tpl-dek">{dek}</p>}
      </header>
      {note && (
        <p className="mib-note mib-note--left"><span className="mib-note__label">{note.label}</span>{note.text}</p>
      )}
    </div>
  )
}

/** "3 Dec 2026" from an ISO time; null when there is none. */
export function shortDay(iso) {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
}

/** "5 h ago" / "3 days ago" for a headline; null without a time. */
export function since(iso, now = Date.now()) {
  if (!iso) return null
  const ms = now - Date.parse(iso)
  if (!(ms >= 0)) return null
  const h = Math.floor(ms / 3600000)
  if (h < 1) return 'just now'
  if (h < 24) return `${h} h ago`
  const d = Math.floor(h / 24)
  return d === 1 ? 'yesterday' : `${d} days ago`
}
