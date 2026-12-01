import { useEffect, useState } from 'react'
import { Navigate, useLocation, useParams } from 'react-router-dom'
import { assistantsPage, modelCatalog } from '../api'
import { modelHomeResolver, reviewsTarget } from '../catalog/modelHome'
import NotFound from '../components/NotFound'

/**
 * /reviews/... AND /reports/... (its older name), REMOVED 2026-12-01: every
 * old address forwards to the page that now shows its data
 * (catalog/modelHome.js `reviewsTarget`); a metric's page, which has no
 * successor, says it is gone. Only a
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

  if (needsLookup && !home) return <div className="shell" style={{ minHeight: '40vh' }} />
  const to = reviewsTarget(rest, search, home || modelHomeResolver(null, null))
  // A METRIC'S PAGE IS GONE, not moved (2026-12-01): the server answers 410, and
  // the app says so at the address asked for, noindex, rather than sending 251
  // addresses to one page that would read as a soft 404.
  if (to == null) {
    return <NotFound back={{ to: '/ai-models', label: 'Models: each model’s page lists the figures engineers measured' }} />
  }
  return <Navigate to={to} replace />
}
