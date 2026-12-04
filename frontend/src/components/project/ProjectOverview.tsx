// Project overview: start runs, open past runs, and see requirements with their spec-diff status.

import { useState } from 'react'
import { api, type ProjectDetail } from '../../api'
import { navigate } from '../../router'
import StatusBadge from '../StatusBadge'

/** Runs list, run buttons and the requirements table of one project. */
export default function ProjectOverview({ project }: { project: ProjectDetail }) {
  const [error, setError] = useState('')
  const busy = project.runs.some((r) => r.status === 'running' || r.status === 'paused')

  /** Start a run (incremental, or fresh to regenerate every test) and open it. */
  async function start(fresh: boolean) {
    if (fresh && !confirm('Regenerate every requirement and test from scratch? Reviewed tests will be replaced.')) return
    try {
      const { run_id } = await api.startRun(project.id, fresh)
      navigate(`/runs/${run_id}`)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-base font-semibold">Run the pipeline</h2>
        <p className="mt-1 text-sm text-slate-600">
          A normal run is <strong>incremental</strong>: requirements whose spec text did not change keep their
          reviewed tests, so only new or changed requirements cost LLM calls and need review.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            disabled={busy}
            onClick={() => start(false)}
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Start run
          </button>
          <button
            disabled={busy}
            onClick={() => start(true)}
            className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
          >
            Regenerate all tests
          </button>
          {busy && <span className="self-center text-sm text-amber-700">A run is in progress.</span>}
        </div>
        {error && <p className="mt-3 rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      </div>

      {project.runs.length > 0 && (
        <div>
          <h2 className="mb-2 text-base font-semibold">Runs</h2>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
            {project.runs.map((r) => (
              <li key={r.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                <span className="font-medium">Run {r.id}</span>
                <StatusBadge value={r.status} />
                <span className="text-slate-500">{new Date(r.started_at).toLocaleString()}</span>
                <a href={`#/runs/${r.id}`} className="ml-auto text-slate-700 hover:underline">
                  Open →
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <h2 className="mb-2 text-base font-semibold">Requirements</h2>
        {project.requirements.length === 0 ? (
          <p className="text-sm text-slate-500">None yet: they are extracted from the spec during a run.</p>
        ) : (
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-slate-600">
                <tr>
                  <th className="px-4 py-2 font-medium">Requirement</th>
                  <th className="px-4 py-2 font-medium">Last spec change</th>
                </tr>
              </thead>
              <tbody>
                {project.requirements.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100 align-top">
                    <td className="px-4 py-2.5">
                      <strong>{r.req_code}</strong> {r.description}
                      {r.is_ambiguous && <span className="ml-2"><StatusBadge value="ambiguous" /></span>}
                      {r.source_text && (
                        <p className="mt-1 text-xs text-slate-500">Spec: “{r.source_text}”</p>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge value={r.change_status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
