/**
 * §2 FOR TEAMS: KITE PULSE (2026-12-14, on anooj's review: "more content
 * connecting us to the product"). The company's product for running AI
 * coding across a team, introduced in its own words (home/kitepulse.js, from
 * its product overview): who it is for, a week with it, the ten tools it
 * reads, and what it is not.
 *
 * The week's names are the overview's illustrations, and the band says so;
 * the office picture is an AI-generated clay model of a team, not the
 * product's screen. Nothing here is a customer figure.
 *
 * The section is a full-width sand band with torn paper edges (`mb-band`),
 * so it reads as its own place on the page (anooj, 2026-12-14).
 */
import { useState } from 'react'
import officePic from '../design/art/home/kp-office.webp'
import FlyKite from './FlyKite'
import { KP_AUDIENCES, KP_NOT, KP_SITE, KP_TOOLS, KP_WEEK } from './kitepulse'
import { SecHead } from './marks'

function Audiences() {
  const [at, setAt] = useState(KP_AUDIENCES[1].key)
  const a = KP_AUDIENCES.find((x) => x.key === at)
  return (
    <div>
      <div className="mib-tabs">
        <div className="mib-tabs__list" role="tablist" aria-label="Who it is for">
          {KP_AUDIENCES.map((x, i) => (
            <button key={x.key} type="button" role="tab" className="mib-tab" id={`kpt-${x.key}`} aria-controls="kpp-who"
                    aria-selected={x.key === at} tabIndex={x.key === at ? 0 : -1} onClick={() => setAt(x.key)}>
              <span className="mib-tab__num">0{i + 1}</span><span className="mib-tab__label">{x.label}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="mb-kp__answer" role="tabpanel" id="kpp-who" aria-labelledby={`kpt-${a.key}`} key={a.key}>
        <p className="mb-kp__q">“{a.q}”</p>
        <p className="mb-kp__a">{a.a}</p>
        <ul className="mb-kp__see" aria-label="Pages they use">
          {a.see.map((s) => <li key={s}>{s}</li>)}
        </ul>
      </div>
    </div>
  )
}

function Week() {
  const [at, setAt] = useState(0)
  const d = KP_WEEK[at]
  return (
    <figure>
      <p className="tpl-figlabel"><b>A week with Kite Pulse</b> one scene a day</p>
      <ol className="mb-kp__days" role="tablist" aria-label="Day">
        {KP_WEEK.map((x, i) => (
          <li key={x.day} role="presentation">
            <button type="button" role="tab" aria-selected={i === at} className="mb-kp__day" onClick={() => setAt(i)}>{x.day}</button>
          </li>
        ))}
      </ol>
      <div className="mb-kp__scene" key={d.day}>
        <p className="mb-kp__who-is">{d.who}</p>
        <p><b>Sees</b> {d.sees}</p>
        <p><b>Does</b> {d.does}</p>
      </div>
      <figcaption className="tpl-caption">From Kite Pulse’s own product overview. The names are illustrations, not customer results.</figcaption>
    </figure>
  )
}

export default function KiteBand() {
  return (
    <section className="tpl-sec mb-kp mb-band mib-tearband mib-tearband--both" aria-labelledby="h-home-kp" id="kite-pulse">
      <SecHead num={2} label="For teams · Kite Pulse" id="h-home-kp" title="See how your team really works with AI"
               dek="Kite Pulse, our product, reads the session history AI coding tools already keep, masks secrets, and shows on your own server who is working on what, what AI costs and where work gets stuck."
               note={{ label: 'No extra work', text: 'Nothing for developers to log or fill in, no timesheets and no surveys. Capture runs in the background, after consent.' }} />
      <div className="mb-kp__grid">
        <Audiences />
        <figure className="mb-kp__office">
          <div className="mb-kp__art mb-pic" data-look="">
            <img src={officePic} alt="A clay model of a small office with the front wall removed: five people at desks and one at a board of notes"
                 width="1344" height="756" loading="lazy" decoding="async" />
          </div>
          {/* tied to the roof's right-hand corner */}
          <FlyKite tie={[0.74, 0.2]} home={[0.89, 0.17]} roam={{ x: [0.62, 0.95], y: [0.07, 0.3] }} size={0.1} min={36} max={64} />
          <figcaption className="tpl-caption">A team at work. AI-generated illustration, not Kite Pulse’s screen or customer data.</figcaption>
        </figure>
      </div>
      <div className="mb-kp__grid mb-kp__grid--b">
        <Week />
        <div className="mb-kp__facts">
          <p className="tpl-figlabel"><b>Reads</b> ten AI coding tools, out of the box</p>
          <ul className="mb-toolchips">
            {KP_TOOLS.map((t, i) => <li key={t} style={{ '--_i': i }}>{t}</li>)}
          </ul>
          <p className="mib-note mib-note--left mb-kp__not"><span className="mib-note__label">What it is not</span>{KP_NOT}</p>
          <p className="mb-kp__acts">
            <a className="mib-btn mib-btn--primary" href={KP_SITE} target="_blank" rel="noopener">Visit Kite Pulse <span aria-hidden="true">↗</span></a>
          </p>
        </div>
      </div>
    </section>
  )
}
