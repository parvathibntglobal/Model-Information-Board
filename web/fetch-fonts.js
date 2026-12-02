// THE PAPER FONTS ARE DOWNLOADED AT BUILD, NEVER COMMITTED (2026-12-02).
//
// Cabinet Grotesk and Switzer are Indian Type Foundry fonts from Fontshare,
// under the ITF Free Font License (v2.0, 17 Aug 2026, read on
// fontshare.com/licenses that day). Section 01 lets us self-host them for our
// own website through CSS @font-face. Section 02 forbids making the font files
// available "through another font website, font library, marketplace,
// repository, download service ... publicly accessible servers". This repo is
// public, so the .woff2 files may not sit in it (#709 review, point 5; first
// raised on #705). anooj, 2026-12-02: keep self-hosting, take them out of git.
//
// So each build fetches our own copy, unmodified (section 02 also forbids
// subsetting and format conversion), from Fontshare's API into the folder the
// stylesheets already point at, `src/assets/fonts/paper/`, which is
// git-ignored. Vite then bundles them like any other asset, and the site
// serves them from its own domain: a reader's browser never contacts Fontshare.
//
// IT FAILS LOUDLY (rule 12). A build without the fonts would quietly ship the
// pages in a fallback face that looks almost right. If Fontshare cannot be
// reached the build stops and says why; re-run it. A file already present is
// kept, so a local `npm run dev` fetches once.
//
// Runs as `prebuild` and `predev` (package.json).
import { mkdir, stat, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const OUT = path.join(HERE, 'src', 'assets', 'fonts', 'paper')

// Family -> Fontshare slug and the weights the stylesheets use
// (src/styles/industry-blogs.css, src/styles/news-paper.css).
const FACES = [
  { family: 'Cabinet Grotesk', slug: 'cabinet-grotesk', weights: [700, 800] },
  { family: 'Switzer', slug: 'switzer', weights: [400, 500, 600] },
]
// ONE REQUEST PER FAMILY: asked for two families at once, the API answered
// with the first family's faces only (measured 2026-12-02).
const apiFor = (f) => `https://api.fontshare.com/v2/css?f[]=${f.slug}@${f.weights.join(',')}&display=swap`
const UA = process.env.USER_AGENT ||
  'ModelInformationBoard-web-build (fonts; +https://github.com/parvathibntglobal/Model-Information-Board)'

const fileFor = (slug, weight) => path.join(OUT, `${slug}-${weight}.woff2`)

async function exists(p) {
  try { return (await stat(p)).size > 0 } catch { return false }
}

async function get(url) {
  const res = await fetch(url, { headers: { 'User-Agent': UA } })
  if (!res.ok) throw new Error(`${url} answered ${res.status} ${res.statusText}`)
  return res
}

/** The woff2 link for each family and weight in the API's CSS. A face the
 *  CSS does not carry is an error, never skipped. */
export function woff2Links(css) {
  const links = new Map()
  for (const block of css.match(/@font-face\s*{[^}]*}/g) || []) {
    const family = /font-family:\s*'([^']+)'/.exec(block)?.[1]
    const weight = Number(/font-weight:\s*(\d+)/.exec(block)?.[1])
    const url = /url\('([^']+\.woff2)'\)\s*format\('woff2'\)/.exec(block)?.[1]
    if (family && weight && url) links.set(`${family}|${weight}`, url.startsWith('//') ? `https:${url}` : url)
  }
  return links
}

async function main() {
  const wanted = FACES.flatMap((f) => f.weights.map((w) => ({ ...f, weight: w, file: fileFor(f.slug, w) })))
  const missing = []
  for (const face of wanted) if (!(await exists(face.file))) missing.push(face)
  if (!missing.length) {
    console.log(`fonts: all ${wanted.length} paper fonts present in ${path.relative(HERE, OUT)}`)
    return
  }
  const links = new Map()
  for (const f of FACES.filter((f) => missing.some((m) => m.slug === f.slug))) {
    for (const [k, v] of woff2Links(await (await get(apiFor(f))).text())) links.set(k, v)
  }
  await mkdir(OUT, { recursive: true })
  for (const face of missing) {
    const url = links.get(`${face.family}|${face.weight}`)
    if (!url) throw new Error(`Fontshare's CSS has no woff2 for ${face.family} ${face.weight}`)
    const bytes = Buffer.from(await (await get(url)).arrayBuffer())
    if (!bytes.length) throw new Error(`${url} returned an empty file`)
    await writeFile(face.file, bytes)
    console.log(`fonts: ${face.family} ${face.weight} -> ${path.relative(HERE, face.file)} (${bytes.length} bytes)`)
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => {
    console.error(`fonts: REFUSED - the paper fonts could not be fetched from Fontshare: ${e.message}`)
    console.error('fonts: they are not in git by licence (see web/fetch-fonts.js); re-run the build when Fontshare is reachable.')
    process.exit(1)
  })
}
