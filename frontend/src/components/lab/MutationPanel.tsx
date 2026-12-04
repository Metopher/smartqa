// AI Lab - Test quality: mutation testing score of the generated tests.

import { useCallback, useEffect, useState } from 'react'
import { api, type MutationRun } from '../../api'
import StatusBadge from '../StatusBadge'
import LabIntro from './LabIntro'

/** Colour for a mutation score: green when strong, amber when middling, red when weak. */
function scoreColour(score: number) {
  if (score >= 80) return 'text-emerald-700'
  if (score >= 50) return 'text-amber-700'
  return 'text-red-700'
}

/** Starts mutation testing, polls while it runs, and shows the score and the survivors. */
export default function MutationPanel({ projectId }: { projectId: number }) {
  const [run, setRun] = useState<MutationRun | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')

  /** Fetch the latest mutation session. */
  const load = useCallback(
    () =>
      api
        .getMutation(projectId)
        .then((r) => {
          setRun(r)
          setLoaded(true)
        })
        .catch((e) => setError(e.message)),
    [projectId],
  )

  useEffect(() => {
    load()
  }, [load])

  // While a session is running, poll every 2 seconds for progress.
  useEffect(() => {
    if (run?.status !== 'running') return
    const timer = setInterval(load, 2000)
    return () => clearInterval(timer)
  }, [run?.status, load])

  /** Start a new session. */
  async function start() {
    setError('')
    try {
      await api.startMutation(projectId)
      load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const survivors = run?.mutants.filter((m) => !m.killed) ?? []
  const killed = run?.mutants.filter((m) => m.killed) ?? []

  return (
    <div className="space-y-5">
      <LabIntro
        title="Test quality (mutation testing)"
        how="plant one small bug at a time (> becomes >=, + becomes -, a return value becomes None) in a copy of the code and re-run the passing tests. No LLM: an objective check of the AI-written tests."
      >
        Passing tests prove little on their own: a test with weak asserts always passes. A <strong>killed</strong>{' '}
        mutant means some test noticed the planted bug; a <strong>survivor</strong> is behaviour no test checks.
      </LabIntro>

      <button
        onClick={start}
        disabled={run?.status === 'running'}
        className="rounded bg-violet-700 px-4 py-2 text-sm font-medium text-white hover:bg-violet-600 disabled:opacity-50"
      >
        {run?.status === 'running' ? 'Testing mutants…' : run ? 'Run mutation testing again' : 'Run mutation testing'}
      </button>
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {loaded && !run && <p className="text-sm text-slate-500">Not run yet. It needs a finished run with passing tests.</p>}

      {run && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <p className={`text-2xl font-semibold ${run.score != null ? scoreColour(run.score) : ''}`}>
                {run.score != null && run.status === 'done' ? `${run.score}%` : '—'}
              </p>
              <p className="text-sm text-slate-500">Mutation score</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <p className="text-2xl font-semibold">{run.killed}</p>
              <p className="text-sm text-slate-500">Killed</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <p className="text-2xl font-semibold">{survivors.length}</p>
              <p className="text-sm text-slate-500">Survived</p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <p className="text-2xl font-semibold">{run.total}</p>
              <p className="text-sm text-slate-500">Mutants</p>
            </div>
          </div>
          <p className="text-sm text-slate-600">
            <StatusBadge value={run.status} /> <span className="ml-1">{run.message}</span>
          </p>

          {survivors.length > 0 && (
            <div>
              <h3 className="mb-2 text-sm font-semibold">Survivors: behaviour no test checks</h3>
              <MutantTable mutants={survivors} />
            </div>
          )}
          {killed.length > 0 && (
            <details>
              <summary className="cursor-pointer text-sm font-semibold">Killed mutants ({killed.length})</summary>
              <div className="mt-2">
                <MutantTable mutants={killed} />
              </div>
            </details>
          )}
        </>
      )}
    </div>
  )
}

/** Table of mutants: where, what changed, the original line, and which tests caught it. */
function MutantTable({ mutants }: { mutants: MutationRun['mutants'] }) {
  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <table className="w-full text-sm">
        <tbody>
          {mutants.map((m) => (
            <tr key={m.id} className="border-t border-slate-100 align-top first:border-t-0">
              <td className="px-3 py-2 font-mono text-xs whitespace-nowrap text-slate-500">
                {m.file_path}:{m.line}
              </td>
              <td className="px-3 py-2">
                <p>{m.description.replaceAll('`', '')}</p>
                {m.source_line && <code className="text-xs text-slate-500">{m.source_line}</code>}
              </td>
              <td className="px-3 py-2 text-right">
                <StatusBadge value={m.killed ? 'killed' : 'survived'} />
                {m.killed_by && <p className="mt-1 text-xs text-slate-500">{m.killed_by}</p>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
