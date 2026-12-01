import { useEffect, useState } from 'react'
import { assistantsPage, modelCatalog } from '../api'
import { modelHomeResolver } from './modelHome'

/**
 * `(id) => address` of a model's page (catalog/modelHome.js), from the cached
 * catalogue and assistants payloads. Until both are read - or if neither can
 * be - it answers with the picker on that model, which every reported model has.
 */
export default function useModelHome() {
  const [home, setHome] = useState(() => modelHomeResolver(null, null))
  useEffect(() => {
    let alive = true
    Promise.all([modelCatalog().catch(() => null), assistantsPage().catch(() => null)])
      .then(([c, a]) => { if (alive) setHome(() => modelHomeResolver(c, a)) })
    return () => { alive = false }
  }, [])
  return home
}
