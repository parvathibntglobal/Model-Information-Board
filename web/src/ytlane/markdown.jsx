/**
 * THE ARTICLE BODY, as React elements. Never sets HTML: the body is text a
 * model or a person wrote, and every character of it reaches the page as text.
 *
 * Only what the approved bodies use is read, counted over all 23 on
 * 2026-12-11 (yt_lane_dev, status 'completed'): `## ` headings (154), `> `
 * quotes (145), `- ` bullets (123), `1. ` numbered lists (2 bodies),
 * **bold** (350), *italic* (11), `code` (11), and no links. Anything else
 * (a table, a `###`, a link) is shown as the plain text it is, never guessed at.
 *
 * Drawn in the public blog posts' classes (board.css, `.essay`): a heading is
 * an h3 here because the article's title is this page's h2, and a quote is the
 * posts' `es-highlight` box.
 */

// **bold**, *italic*, `code`. Bold first, so `**a**` is never read as two italics.
const INLINE = /(\*\*[^*\n]+?\*\*|`[^`\n]+`|(?<![*\w])\*[^*\s][^*\n]*?\*(?![*\w]))/g
const BLOCK_START = /^(## |> |[-*] |\d+\. )/

function inline(text, keyBase) {
  const out = []
  let last = 0
  let i = 0
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const tok = m[0]
    const key = `${keyBase}-${i++}`
    if (tok.startsWith('**')) out.push(<b key={key}>{tok.slice(2, -2)}</b>)
    else if (tok.startsWith('`')) out.push(<code key={key}>{tok.slice(1, -1)}</code>)
    else out.push(<em key={key}>{tok.slice(1, -1)}</em>)
    last = m.index + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

const plain = (s) => s.replace(/\*\*|`/g, '').replace(/(?<![*\w])\*([^*]+)\*/g, '$1')

/** The `## ` headings, with the ids ArticleBody gives them, for "On this page". */
export function headingsOf(text) {
  const seen = new Map()
  return (text || '').replace(/\r\n?/g, '\n').split('\n')
    .filter((l) => l.startsWith('## '))
    .map((l) => {
      const label = plain(l.slice(3)).trim()
      const base = `ytr-${label.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'section'}`
      const n = (seen.get(base) || 0) + 1
      seen.set(base, n)
      return { id: n === 1 ? base : `${base}-${n}`, label }
    })
}

export function ArticleBody({ text }) {
  const lines = (text || '').replace(/\r\n?/g, '\n').split('\n')
  const ids = headingsOf(text).map((h) => h.id)
  let h = 0
  const blocks = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const k = `b${i}`
    if (!line.trim()) { i += 1; continue }
    if (line.startsWith('## ')) {
      blocks.push(<h3 key={k} id={ids[h++]}>{inline(line.slice(3), k)}</h3>)
      i += 1
    } else if (line.startsWith('> ')) {
      const quote = []
      while (i < lines.length && lines[i].startsWith('> ')) quote.push(lines[i++].slice(2))
      blocks.push(
        <figure key={k} className="es-highlight">
          <blockquote>{quote.map((q, j) => <p key={j}>{inline(q, `${k}-${j}`)}</p>)}</blockquote>
        </figure>,
      )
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
      while (i < lines.length && lines[i].trim() && !BLOCK_START.test(lines[i])) para.push(lines[i++])
      blocks.push(<p key={k} className="es-para">{inline(para.join(' '), k)}</p>)
    }
  }
  return <div className="ytr-body">{blocks}</div>
}
