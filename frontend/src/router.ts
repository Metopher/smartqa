// A tiny hash router: "#/" is the home page, "#/runs/3" is run 3,
// "#/projects/2" is project 2 and "#/projects/2/ask" opens one of its tabs.
// Using the URL hash means no router library and no server configuration.

import { useEffect, useState } from 'react'

export const PROJECT_TABS = ['overview', 'spec', 'assistant', 'quality', 'ask', 'usage'] as const
export type ProjectTab = (typeof PROJECT_TABS)[number]

export type Route =
  | { page: 'home' }
  | { page: 'run'; runId: number }
  | { page: 'project'; projectId: number; tab: ProjectTab }

/** Turn the current location hash into a Route. */
function parseHash(hash: string): Route {
  const run = hash.match(/^#\/runs\/(\d+)/)
  if (run) return { page: 'run', runId: Number(run[1]) }
  const project = hash.match(/^#\/projects\/(\d+)(?:\/(\w+))?/)
  if (project) {
    const tab = PROJECT_TABS.find((t) => t === project[2]) ?? 'overview'
    return { page: 'project', projectId: Number(project[1]), tab }
  }
  return { page: 'home' }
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
