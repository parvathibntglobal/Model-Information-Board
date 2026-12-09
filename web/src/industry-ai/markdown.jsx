/**
 * A SMALL MARKDOWN READER for one trusted file, industry_blogs/WRITING.md, shown on
 * the signed-in AI in industries Info view (2026-12-04). It builds React elements
 * and never sets HTML, so nothing in the file can run on the page. It reads only
 * what that file uses: ### headings, paragraphs, - and 1. lists (with indented
 * continuation lines), | tables |, ``` fenced blocks ```, **bold**, *italic* and
 * `code`. Anything else shows as plain text, never dropped.
 */

const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g

function inline(text, key) {
  return text.split(INLINE).filter(Boolean).map((part, i) => {
    const k = `${key}-${i}`
    if (part.startsWith('`') && part.endsWith('`')) return <code key={k}>{part.slice(1, -1)}</code>
    if (part.startsWith('**') && part.endsWith('**')) return <b key={k}>{part.slice(2, -2)}</b>
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) return <i key={k}>{part.slice(1, -1)}</i>
    return part
  })
}

const cells = (line) => line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
const isRule = (line) => /^\|?\s*:?-{3,}/.test(line.trim())
const LIST = /^(\s*)(-|\d+\.)\s+(.*)$/

export default function Markdown({ text }) {
  const lines = (text || '').split('\n')
  const out = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const key = `b${i}`
    if (!line.trim()) { i += 1; continue }
    if (line.startsWith('```')) {
      const body = []
      i += 1
      while (i < lines.length && !lines[i].startsWith('```')) { body.push(lines[i]); i += 1 }
      i += 1
      out.push(<pre key={key} className="iai-md-pre"><code>{body.join('\n')}</code></pre>)
      continue
    }
    if (line.startsWith('### ')) {
      out.push(<h4 key={key} className="iai-md-h">{inline(line.slice(4), key)}</h4>)
      i += 1
      continue
    }
    if (line.trim().startsWith('|')) {
      const rows = []
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(lines[i]); i += 1 }
      const [head, ...rest] = rows
      const body = rest.filter((r) => !isRule(r))
      out.push(
        <div key={key} className="iai-table-wrap">
          <table className="iai-table iai-md-table">
            <thead><tr>{cells(head).map((c, j) => <th key={j} scope="col">{inline(c, `${key}h${j}`)}</th>)}</tr></thead>
            <tbody>{body.map((r, ri) => (
              <tr key={ri}>{cells(r).map((c, j) => <td key={j}>{inline(c, `${key}r${ri}c${j}`)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>,
      )
      continue
    }
    const m = line.match(LIST)
    if (m) {
      const ordered = m[2] !== '-'
      const items = []
      while (i < lines.length) {
        const lm = lines[i].match(LIST)
        if (lm && (lm[2] === '-') === ordered) break   // the other kind of list starts
        if (lm) { items.push(lm[3]); i += 1; continue }
        if (lines[i].startsWith('  ') && lines[i].trim() && items.length) { items[items.length - 1] += ` ${lines[i].trim()}`; i += 1; continue }
        break
      }
      const Tag = ordered ? 'ol' : 'ul'
      out.push(<Tag key={key} className="iai-steps">{items.map((t, j) => <li key={j}>{inline(t, `${key}i${j}`)}</li>)}</Tag>)
      continue
    }
    const para = []
    while (i < lines.length && lines[i].trim() && !lines[i].startsWith('```') && !lines[i].startsWith('### ')
           && !lines[i].trim().startsWith('|') && !LIST.test(lines[i])) {
      para.push(lines[i].trim())
      i += 1
    }
    out.push(<p key={key} className="iai-def">{inline(para.join(' '), key)}</p>)
  }
  return <div className="stack stack-2 iai-md">{out}</div>
}
