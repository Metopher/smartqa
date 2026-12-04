// WORKFLOW (browser side)
//   HomePage   create a project (POST /api/projects), then "Start new run"
//              (POST /api/projects/{id}/runs) -> navigates to #/runs/{id}
//   ProjectPage  #/projects/{id}/{tab}: Overview, Spec, and the AI Lab section
//              (spec assistant, mutation testing, Ask SmartQA chat, LLM usage)
//   RunPage    follows the run live (GET /api/runs/{id}/events) and shows:
//                running -> LiveLog
//                paused  -> ReviewPanel: approve/edit/reject tests, then "Continue run"
//                           (POST /api/runs/{id}/resume) reopens the live stream
//                done    -> ResultsDashboard: matrix, failure details, downloads,
//                           and an AI Lab auto-fix panel under each real bug
//   All HTTP calls go through api.ts.

import HomePage from './pages/HomePage'
import ProjectPage from './pages/ProjectPage'
import RunPage from './pages/RunPage'
import { useRoute } from './router'

/** The page frame (header + content) that picks a page from the URL hash. */
export default function App() {
  const route = useRoute()

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-baseline gap-3 px-6 py-4">
          <a href="#/" className="text-lg font-semibold tracking-tight">
            SmartQA
          </a>
          <span className="text-sm text-slate-500">
            Spec + code in, tests and bug triage out
          </span>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">
        {route.page === 'run' && <RunPage key={route.runId} runId={route.runId} />}
        {route.page === 'project' && <ProjectPage key={route.projectId} projectId={route.projectId} tab={route.tab} />}
        {route.page === 'home' && <HomePage />}
      </main>
    </div>
  )
}
