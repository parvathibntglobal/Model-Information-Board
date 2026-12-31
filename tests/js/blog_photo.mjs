// One post through the real `vPost`, for tests/test_blog_pictures.py: a cover
// that is a credited Unsplash photo, then the same cover broken in ways that
// must draw nothing. No DOM, no network.
import { DB } from '../../web/src/board/db.js'
import { vPost } from '../../web/src/board/views.js'
import { coverSrc } from '../../web/src/blogs/cover.js'

const credit = {
  photographer: 'A "Quoted" Name', photographer_url: 'https://unsplash.com/@someone?utm_source=x&utm_medium=referral',
  provider_url: 'https://unsplash.com/?utm_source=x&utm_medium=referral',
}
const good = { kind: 'photo', src: 'https://images.unsplash.com/photo-1?w=1080&q=80', alt: 'Alt text', caption: 'Why it is here.', credit }
const page = (cover) => {
  DB.posts = [{ slug: 'p', title: 'T', kicker: 'Field report', tags: [], decisions: [], lead: 'L.', meta: [],
                provenance: {}, sources: [], cite: {}, cover, body: [['p', 'Text.']] }]
  return vPost('p')
}
process.stdout.write(JSON.stringify({
  good: page(good),
  card: coverSrc({ cover: good }),
  otherHost: page({ ...good, src: 'https://evil.example/a.jpg' }),
  noCredit: page({ ...good, credit: undefined }),
  badLink: page({ ...good, credit: { ...credit, photographer_url: 'javascript:alert(1)' } }),
  unmarked: page({ ...good, kind: 'illustration' }),
}))
