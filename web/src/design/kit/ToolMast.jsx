import { Link } from 'react-router-dom'
import { Plate } from './Art'

/**
 * THE TOOL PAGES' MASTHEAD (T02, handover batch 05): breadcrumb, the title
 * with its ink underline, a meta line, the lead, when it was read, and the
 * row of tools; in the margin a plate and up to two notes. Shared by the
 * pricing, benchmarks, latest releases, token counter, VRAM calculator and
 * assistants pages, so the tools row reads the same on each.
 *
 * Every figure handed in is the page's own, counted or measured where the
 * page computes it; this component writes none.
 */
export const TOOLS = [
  ['/ai-model-pricing', 'Pricing & specs'],
  ['/ai-benchmarks', 'Benchmarks'],
  ['/ai-models/latest', 'Latest releases'],
  ['/token-counter', 'Cost calculator'],   // the name the nav and the page use (slop audit, 2026-12-23)
  ['/local-llm-vram-calculator', 'VRAM calculator'],
  ['/compare', 'Compare'],
  ['/ai-assistants', 'AI assistants'],
]

/** `title` is [underlined part, rest], so the ink line sits where T02 puts it.
 * `crumb` names the page in the breadcrumb when the title is a sentence
 * (writing handover, 2026-12-22, 1C); without it the breadcrumb is the title. */
export function ToolMast({ id, current, title, crumb, meta, lead, updated, plate, notes = [] }) {
  return (
    <section className="tpl-mx tpl-mx--tool" aria-labelledby={id}>
      <div className="tpl-mx__inner">
        <div className="tpl-mx__main">
          <nav className="mib-breadcrumb" aria-label="Breadcrumb">
            <ol>
              <li><Link to="/ai-models">Models</Link></li>
              <li><span aria-current="page">{crumb || title.join('')}</span></li>
            </ol>
          </nav>
          <h1 className="tpl-mx__title" id={id}>
            <span className="mib-underline">{title[0]}</span>{title[1] || ''}
          </h1>
          {meta && <p className="tpl-mx__meta">{meta}</p>}
          {lead && <p className="tpl-mx__lead">{lead}</p>}
          {updated && <div className="tpl-updated">{updated}</div>}
          <nav className="tpl-toolnav" aria-label="Tools">
            <p className="tpl-toolnav__k">Tools</p>
            <ul>
              {TOOLS.map(([to, label]) => (
                <li key={to}>
                  <Link className="tpl-toolnav__a" to={to} aria-current={to === current ? 'page' : undefined}>{label}</Link>
                </li>
              ))}
            </ul>
          </nav>
        </div>
        {(plate || notes.length > 0) && (
          <aside className="tpl-mx__margin" aria-label="Notes">
            {plate && <Plate svg={plate.svg} tone="t2" small num="Plate 1" caption={plate.caption} />}
            {notes.map(([label, text], i) => (
              <p key={label} className={i === 0 ? 'mib-note mib-note--left' : 'mib-note'}>
                <span className="mib-note__label">{label}</span>{text}
              </p>
            ))}
          </aside>
        )}
      </div>
    </section>
  )
}
