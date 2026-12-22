/**
 * ONE BAR FOR "WORKING AGAINST PROBLEMS", on every page that shows that split.
 *
 * There were three copies (the model page, the picker, the evidence feed), and
 * they disagreed (2026-12-16): two drew a report that said both in the working
 * AND the problems segment, so their bars were longer than the reports they
 * stood for; one said "positive", two said "working". This is the one rule:
 *
 *   - THE BAR IS THE REPORTS. Each report is drawn once: working only | said
 *     both | problems only | neutral. Its length is the number of reports.
 *   - THE COUNTS ARE THE API'S (judge/reports.py `_split`): a report that said
 *     both is in "working" and in "problems", so the legend's three add up to
 *     more than the reports by `both`, and the legend says how many said both.
 *   - Words: working, problems, neutral. Never colour alone: each kind has its
 *     own fill pattern (design/components/batch-02/css/data.css), glyph and word.
 *   - NO REPORTS IS NOT A BAR OF ZERO (rule 4): the empty rule and its words.
 *   - `both` NOT GIVEN is not zero (rule 6): the bar cannot be drawn to length
 *     without it, so only the counts show.
 *
 * `split` is { positive, negative, neutral, both }. `unit` names what is
 * counted ("reports" unless the caller counts something else).
 */
export function splitParts(split) {
  const n = (v) => (Number.isFinite(v) ? v : 0)
  const working = n(split?.positive), problems = n(split?.negative), neutral = n(split?.neutral)
  const known = Number.isFinite(split?.both)
  const both = known ? split.both : null
  return { working, problems, neutral, both, total: working + problems + neutral - (both || 0), known }
}

export function splitLabel(split, unit = 'reports') {
  const p = splitParts(split)
  return `${p.working} working, ${p.problems} ${p.problems === 1 ? 'problem' : 'problems'}, ${p.neutral} neutral`
    + (p.known ? `, of ${p.total} ${unit}` : '')
    + (p.both ? `; ${p.both} said both and count on each side` : '')
}

export default function SplitBar({ split, size = 'sm', legend = true, showTotal = false, unit = 'reports',
                                   empty = 'No reports filed here' }) {
  const p = splitParts(split)
  const cls = `mib-tribar mib-tribar--${size}`
  if (p.total <= 0) {
    return (
      <div className={`${cls} mib-tribar--empty`}>
        <div className="mib-tribar__bar" aria-hidden="true" />
        <p className="mib-tribar__empty">{empty}</p>
      </div>
    )
  }
  return (
    <div className={cls} title={legend ? undefined : splitLabel(split, unit)}>
      {showTotal && <span className="mib-tribar__total">{p.total} {unit}</span>}
      {p.known && (
        <div className="mib-tribar__bar" role="img" aria-label={splitLabel(split, unit)}>
          <span className="mib-tribar__seg mib-tribar__seg--working" style={{ '--_v': p.working - p.both }} />
          <span className="mib-tribar__seg mib-tribar__seg--mixed" style={{ '--_v': p.both }} />
          <span className="mib-tribar__seg mib-tribar__seg--problems" style={{ '--_v': p.problems - p.both }} />
          <span className="mib-tribar__seg mib-tribar__seg--neutral" style={{ '--_v': p.neutral }} />
        </div>
      )}
      {(legend || !p.known) && (
        <ul className="mib-tribar__legend" aria-hidden={p.known ? 'true' : undefined}>
          <li className="mib-tribar__key mib-tribar__key--working"><span className="mib-tribar__glyph">▲</span><b>{p.working}</b> working</li>
          <li className="mib-tribar__key mib-tribar__key--problems"><span className="mib-tribar__glyph">▼</span><b>{p.problems}</b> problems</li>
          <li className="mib-tribar__key mib-tribar__key--neutral"><span className="mib-tribar__glyph">–</span><b>{p.neutral}</b> neutral</li>
          {p.both > 0 && <li className="mib-tribar__key mib-tribar__key--mixed"><span className="mib-tribar__glyph">◆</span><b>{p.both}</b> said both</li>}
        </ul>
      )}
    </div>
  )
}
