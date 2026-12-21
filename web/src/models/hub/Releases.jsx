import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { modelPagePath } from '../../catalog/format'

/**
 * THE RELEASE STRIP (site review phase 5, part C; decided on #798): every
 * registry model with a release date, by month, newest first, and every one
 * without, counted and named (GET /models-hub/releases, judge/models_hub.py
 * `releases_view`).
 *
 * THE DATE IS OPENROUTER'S: the day it listed the model, as our registry poll
 * read it. A maker can announce a model earlier, and the page says so.
 *
 * RULE 6. A model with no date is never placed at a guessed one: it is named
 * under the strip with why it has none (hand-entered, because OpenRouter does
 * not list it). A model no longer in OpenRouter's list keeps its date and is
 * named without a link, since it has no page to open.
 */

const OPEN_MONTHS = 3
const monthLabel = (ym) => new Date(`${ym}-01T00:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const day = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', timeZone: 'UTC' })
const n = (k, one, many) => `${k} ${k === 1 ? one : many}`

function Name({ m, listed }) {
  return listed.has(m.id)
    ? <Link to={modelPagePath(m.id)}>{m.name}</Link>
    : <span title="No longer in OpenRouter's list, so it has no page">{m.name}</span>
}

export default function Releases({ releases, catalog, error }) {
  const [all, setAll] = useState(false)
  const listed = useMemo(() => new Set((catalog?.models || []).map((m) => m.id)), [catalog])
  const months = useMemo(() => {
    const by = new Map()
    for (const m of releases?.dated || []) {
      const ym = m.release_date.slice(0, 7)
      if (!by.has(ym)) by.set(ym, [])
      by.get(ym).push(m)
    }
    return [...by.entries()]  // the API sends newest first, so months come newest first
  }, [releases])

  if (error) return <p className="mb-hub__wait">The release dates couldn&apos;t be loaded.</p>
  if (!releases) return <p className="mb-hub__wait" role="status">Loading release dates…</p>
  const { dated, undated, pointers, registry_models: total } = releases
  const shown = all ? months : months.slice(0, OPEN_MONTHS)
  const unlisted = dated.filter((m) => !listed.has(m.id)).length
  return (
    <div className="mb-rel">
      <h3 className="mb-hub__h3" id="sr-h">Release dates, newest first</h3>
      <p className="mb-rel__dek">
        {n(dated.length, 'model', 'models')} of the {total} in our registry have a release date: the day OpenRouter
        listed it, as our registry poll read it. A maker can announce a model before then.
      </p>
      <ol className="mb-rel__months">
        {shown.map(([ym, ms]) => (
          <li key={ym}>
            <h4 className="mb-hub__h4">{monthLabel(ym)} <span className="mb-rel__count">{n(ms.length, 'model', 'models')}</span></h4>
            <ul className="mb-rel__list">
              {ms.map((m) => (
                <li key={m.id}><time dateTime={m.release_date} className="mb-rel__day">{day(m.release_date)}</time> <Name m={m} listed={listed} /></li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {months.length > OPEN_MONTHS && (
        <button type="button" className="mib-link mib-link--mono mb-rel__more" aria-expanded={all} onClick={() => setAll(!all)}>
          <span className="mib-link__text">{all ? 'Show the latest months only' : `Show all ${months.length} months, back to ${monthLabel(months[months.length - 1][0])}`}</span>
        </button>
      )}
      {unlisted > 0 && (
        <p className="mb-rel__note">{n(unlisted, 'model', 'models')} with a date {unlisted === 1 ? 'is' : 'are'} no longer in OpenRouter&apos;s list. The board keeps a page only for a model OpenRouter lists, so {unlisted === 1 ? 'that name is' : 'those names are'} shown without a link: {unlisted === 1 ? 'it' : 'each'} keeps the day it was listed.</p>
      )}
      {undated.length > 0 && (
        <details className="mb-rel__undated">
          <summary>
            {n(undated.length, 'model has', 'models have')} no release date, and none is guessed:
            {undated.every((m) => m.hand_entered) ? ' each was entered by hand, because OpenRouter does not list it.' : ' see the list.'}
          </summary>
          <ul className="mb-rel__names">
            {undated.map((m) => <li key={m.id}>{m.name}{m.hand_entered ? '' : ' (no date given)'}</li>)}
          </ul>
        </details>
      )}
      {pointers.length > 0 && (
        <details className="mb-rel__undated">
          <summary>{n(pointers.length, 'routing entry is', 'routing entries are')} left out: {pointers.length === 1 ? 'its' : 'their'} date is when the pointer last moved, not a release.</summary>
          <ul className="mb-rel__names">{pointers.map((m) => <li key={m.id}>{m.name}</li>)}</ul>
        </details>
      )}
    </div>
  )
}
