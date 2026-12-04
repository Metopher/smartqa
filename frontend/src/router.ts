// A tiny hash router: "#/" is the home page, "#/runs/3" is run 3.
// Using the URL hash means no router library and no server configuration.

import { useEffect, useState } from 'react'

export type Route = { page: 'home' } | { page: 'run'; runId: number }

/** Turn the current location hash into a Route. */
function parseHash(hash: string): Route {
  const match = hash.match(/^#\/runs\/(\d+)/)
  return match ? { page: 'run', runId: Number(match[1]) } : { page: 'home' }
}

/** React hook: returns the current route and re-renders when the hash changes. */
export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(window.location.hash))
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}

/** Navigate to another page. */
export function navigate(to: string) {
  window.location.hash = to
}
