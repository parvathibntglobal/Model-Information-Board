import { useEffect, useState } from 'react'
import { Navigate, useLocation, useParams } from 'react-router-dom'
import { assistantsPage, modelCatalog } from '../api'
import { modelHomeResolver, reviewsTarget } from '../catalog/modelHome'

/**
 * /reviews/... AND /reports/... (its older name), REMOVED 2026-12-01: every
 * old address forwards to the page that now shows its data
 * (catalog/modelHome.js `reviewsTarget`), never a not-found page. Only a
 * model's address waits for the catalogue and the assistants list, to know
 * which page that model has; if neither can be read, it goes to the picker on
 * that model, which every reported model has.
 */
export default function ReviewsMoved() {
  const rest = useParams()['*'] || ''
  const { search } = useLocation()
  const needsLookup = /^models\/./.test(rest)
  const [home, setHome] = useState(null)

  useEffect(() => {
    if (!needsLookup) return undefined
    let alive = true
    Promise.all([modelCatalog().catch(() => null), assistantsPage().catch(() => null)])
      .then(([c, a]) => { if (alive) setHome(() => modelHomeResolver(c, a)) })
    return () => { alive = false }
  }, [needsLookup])

  if (needsLookup && !home) return <div className="container" style={{ minHeight: '40vh' }} />
  return <Navigate to={reviewsTarget(rest, search, home || modelHomeResolver(null, null))} replace />
}
