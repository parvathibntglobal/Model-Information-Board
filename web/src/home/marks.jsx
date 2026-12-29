/** A section's head: title, dek, and a margin note. The eyebrow ("§n LABEL ·
 *  count") above the title was removed 2026-12-23 (slop audit, phase 3); its
 *  props are still accepted so callers need no edit. */
export function SecHead({ id, title, dek, note }) {
  return (
    <div className="tpl-sec__head">
      <header className="tpl-chapter__head">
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
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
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
