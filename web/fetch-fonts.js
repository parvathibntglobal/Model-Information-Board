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
// reached the build stops and says why; re-run it.
//
// EVERY FILE IS PINNED BY ITS SHA-256 (#710 review). A file is used only when
// its hash is the pinned one: after a download, and for a file already present
// (a local `npm run dev` keeps a matching file and fetches nothing). If
// Fontshare re-cuts a weight, the build refuses by name, so a new cut is a
// deliberate change with a new pin, never a face that changed unnoticed. A
// download is written to `*.part` and renamed only once its hash matches, so
// a build killed mid-download leaves nothing a later build would take.
// The pins are the files #705 committed and #710 removed (2026-12-02).
//
// Runs as `prebuild`, `predev` and `prebuild:single` (package.json).
import { createHash } from 'node:crypto'
import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const OUT = path.join(HERE, 'src', 'assets', 'fonts', 'paper')

// Family -> Fontshare slug and the weights the stylesheets use
// (src/styles/industry-blogs.css, src/styles/news-paper.css, and since
// 2026-12-11 the design library's src/design/css/fonts.css, which also uses
// Cabinet Grotesk 500; that pin is the file Fontshare served on 2026-12-11).
export const FACES = [
  { family: 'Cabinet Grotesk', slug: 'cabinet-grotesk', weights: [500, 700, 800], sha256: {
    500: 'b641ecaaeda27cf0d560bf26058e9bc9997ac7bfdc58414f9df2d4d58a32c34b',
    700: '52208453fddad17efb2ec2d98729e18556d6c5b64ad22171f8e8b071802314d3',
    800: '694b9d04bb9fe15a79242a653a8f6de8296d7b32c5706a9f7275523889973884',
  } },
  { family: 'Switzer', slug: 'switzer', weights: [400, 500, 600], sha256: {
    400: 'ddd9595560c35725e00d01667ce9bee519d245620e610844f0dd149df10b5d5f',
    500: '7393d1abac009ede0da9f95d6c83479a08d798e28d3509575e02fb1d2346866f',
    600: 'd6497c264dbf70ae51add5103b6c7553dadff334b5853d09adf8c9f1c63ad36b',
  } },
]
// ONE REQUEST PER FAMILY: asked for two families at once, the API answered
// with the first family's faces only (measured 2026-12-02).
const apiFor = (f) => `https://api.fontshare.com/v2/css?f[]=${f.slug}@${f.weights.join(',')}&display=swap`
const UA = process.env.USER_AGENT ||
  'ModelInformationBoard-web-build (fonts; +https://github.com/parvathibntglobal/Model-Information-Board)'

const fileFor = (slug, weight) => path.join(OUT, `${slug}-${weight}.woff2`)

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex')

/** True when the file is there AND is the pinned font. A file that is there
 *  with another hash (a truncated download, a hand-copied other cut) is
 *  removed and fetched again. */
async function pinned(face) {
  let bytes
  try { bytes = await readFile(face.file) } catch { return false }
  if (sha256(bytes) === face.pin) return true
  console.warn(`fonts: ${path.relative(HERE, face.file)} is not the pinned file; fetching it again`)
  await rm(face.file, { force: true })
  return false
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
  const wanted = FACES.flatMap((f) => f.weights.map((w) => {
    if (!/^[0-9a-f]{64}$/.test(f.sha256?.[w] || '')) throw new Error(`no sha256 pinned for ${f.family} ${w}`)
    return { ...f, weight: w, pin: f.sha256[w], file: fileFor(f.slug, w) }
  }))
  const missing = []
  for (const face of wanted) if (!(await pinned(face))) missing.push(face)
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
    const got = sha256(bytes)
    if (got !== face.pin) {
      throw new Error(`${face.family} ${face.weight} from Fontshare has sha256 ${got} (${bytes.length} bytes), ` +
        `not the pinned ${face.pin}. If Fontshare re-cut this weight, check the new file and update the pin ` +
        'in web/fetch-fonts.js on purpose')
    }
    const part = `${face.file}.part`
    await writeFile(part, bytes)
    await rename(part, face.file)
    console.log(`fonts: ${face.family} ${face.weight} -> ${path.relative(HERE, face.file)} (${bytes.length} bytes, sha256 matches)`)
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => {
    console.error(`fonts: REFUSED - the paper fonts could not be fetched as pinned: ${e.message}`)
    console.error('fonts: they are not in git by licence (see web/fetch-fonts.js). A network failure: re-run the build. A hash mismatch: see the message above.')
    process.exit(1)
  })
}
