/**
 * THE HOME ROUTE. Since 2026-12-14 the home is the design library's (design/
 * pages.js names `/`, so App.jsx renders it inside design/Shell.jsx), and its
 * page is home/Home.jsx, loaded here lazily so that the home's own styles
 * (home-v2.css, design/home.css) and parts reach a reader only on the home.
 *
 * This module stays the one eager route (tests/test_routes_are_code_split.py):
 * it is what the first request for `/` runs.
 */
import { lazy, Suspense } from 'react'

const Home = lazy(() => import('../home/Home'))

export default function Landing() {
  return (
    <Suspense fallback={<div style={{ minHeight: '100vh' }} aria-busy="true" />}>
      <Home />
    </Suspense>
  )
}
