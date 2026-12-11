/** The library's section eyebrow: "§n LABEL · count" above a section's h2. */
export function Eyebrow({ num, label, count }) {
  return (
    <p className="mib-eyebrow mib-eyebrow--section">
      <span className="mib-eyebrow__num">§{num}</span>{label}
      {count != null && <><span className="mib-eyebrow__sep" aria-hidden="true">·</span><span className="mib-eyebrow__count">{count}</span></>}
    </p>
  )
}
