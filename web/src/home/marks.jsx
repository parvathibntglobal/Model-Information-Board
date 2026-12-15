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
