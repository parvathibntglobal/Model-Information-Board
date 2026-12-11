/**
 * THE ARTICLE BODY, as React elements. Never sets HTML: the body is text a
 * model or a person wrote, and every character of it reaches the page as text.
 *
 * Only what the approved bodies use is read, counted over all 23 on
 * 2026-12-11 (yt_lane_dev, status 'completed'): `## ` headings (154), `> `
 * quotes (145), `- ` bullets (123), `1. ` numbered lists (2 bodies),
 * **bold** (350), *italic* (11), `code` (11), and no links. Anything else
 * (a table, a `###`, a link) is shown as the plain text it is, never guessed at.
 */

// **bold**, *italic*, `code`. Bold first, so `**a**` is never read as two italics.
const INLINE = /(\*\*[^*\n]+?\*\*|`[^`\n]+`|(?<![*\w])\*[^*\s][^*\n]*?\*(?![*\w]))/g

function inline(text, keyBase) {
  const out = []
  let last = 0
  let i = 0
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const tok = m[0]
    const key = `${keyBase}-${i++}`
    if (tok.startsWith('**')) out.push(<strong key={key}>{tok.slice(2, -2)}</strong>)
    else if (tok.startsWith('`')) out.push(<code key={key}>{tok.slice(1, -1)}</code>)
    else out.push(<em key={key}>{tok.slice(1, -1)}</em>)
    last = m.index + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

export function ArticleBody({ text }) {
  const lines = (text || '').replace(/\r\n?/g, '\n').split('\n')
  const blocks = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const k = `b${i}`
    if (!line.trim()) { i += 1; continue }
    if (line.startsWith('## ')) {
      blocks.push(<h3 key={k}>{inline(line.slice(3), k)}</h3>)
      i += 1
    } else if (line.startsWith('> ')) {
      const quote = []
      while (i < lines.length && lines[i].startsWith('> ')) quote.push(lines[i++].slice(2))
      blocks.push(<blockquote key={k}>{quote.map((q, j) => <p key={j}>{inline(q, `${k}-${j}`)}</p>)}</blockquote>)
    } else if (/^[-*] /.test(line)) {
      const items = []
      while (i < lines.length && /^[-*] /.test(lines[i])) items.push(lines[i++].slice(2))
      blocks.push(<ul key={k}>{items.map((t, j) => <li key={j}>{inline(t, `${k}-${j}`)}</li>)}</ul>)
    } else if (/^\d+\. /.test(line)) {
      const items = []
      while (i < lines.length && /^\d+\. /.test(lines[i])) items.push(lines[i++].replace(/^\d+\. /, ''))
      blocks.push(<ol key={k}>{items.map((t, j) => <li key={j}>{inline(t, `${k}-${j}`)}</li>)}</ol>)
    } else {
      // A paragraph runs until a blank line or the start of another block.
      const para = []
      while (i < lines.length && lines[i].trim() && !/^(## |> |[-*] |\d+\. )/.test(lines[i])) para.push(lines[i++])
      blocks.push(<p key={k}>{inline(para.join(' '), k)}</p>)
    }
  }
  return <div className="ytr-body">{blocks}</div>
}
