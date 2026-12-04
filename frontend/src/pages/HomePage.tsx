// Home page: create a project (code + spec) and see/start runs for existing ones.

import { useEffect, useState } from 'react'
import { api, type Project } from '../api'
import StatusBadge from '../components/StatusBadge'
import { navigate } from '../router'

/** Lists projects and holds the "new project" form. */
export default function HomePage() {
  const [projects, setProjects] = useState<Project[]>([])
  const [error, setError] = useState('')

  /** Reload the project list from the server. */
  const refresh = () => api.listProjects().then(setProjects).catch((e) => setError(e.message))

  useEffect(() => {
    refresh()
  }, [])

  /** Start a new run for a project and open its live view. */
  async function startRun(projectId: number) {
    const hasRun = projects.find((p) => p.id === projectId)?.latest_run
    if (hasRun && !confirm('Start a new run? Unchanged requirements keep their reviewed tests; only new or changed ones get new tests. It replaces the previous run\'s results.')) return
    try {
      const { run_id } = await api.startRun(projectId)
      navigate(`/runs/${run_id}`)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  /** Delete a project after the user confirms. */
  async function remove(project: Project) {
    if (!confirm(`Delete "${project.name}" and all its tests and results?`)) return
    await api.deleteProject(project.id)
    refresh()
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[380px_1fr]">
      <NewProjectForm onCreated={refresh} />

      <section>
        <h2 className="mb-3 text-base font-semibold">Projects</h2>
        {error && <p className="mb-3 rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        {projects.length === 0 && (
          <p className="text-sm text-slate-500">No projects yet. Create one on the left.</p>
        )}
        <ul className="space-y-3">
          {projects.map((p) => (
            <li key={p.id} className="rounded-lg border border-slate-200 bg-white p-4">
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <p className="font-medium">{p.name}</p>
                  <p className="truncate text-sm text-slate-500">{p.source}</p>
                </div>
                {p.latest_run && <StatusBadge value={p.latest_run.status} />}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50"
                  onClick={() => navigate(`/projects/${p.id}`)}
                >
                  Open project · AI Lab
                </button>
                {p.latest_run && (
                  <button
                    className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50"
                    onClick={() => navigate(`/runs/${p.latest_run!.id}`)}
                  >
                    Open run {p.latest_run.id}
                  </button>
                )}
                <button
                  className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white hover:bg-slate-700"
                  onClick={() => startRun(p.id)}
                >
                  Start new run
                </button>
                <button
                  className="ml-auto rounded px-3 py-1.5 text-sm text-red-600 hover:bg-red-50"
                  onClick={() => remove(p)}
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}

/** Form to create a project from a GitHub URL or a .zip, plus a spec typed or uploaded. */
function NewProjectForm({ onCreated }: { onCreated: () => void }) {
  const [sourceType, setSourceType] = useState<'github' | 'zip'>('github')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  /** Send the form to the API; the server clones/unzips the code before answering. */
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const formElement = e.currentTarget // keep it: React clears currentTarget after an await
    const form = new FormData(formElement)
    // Drop empty file inputs so the server doesn't receive empty uploads.
    for (const key of ['code_zip', 'spec_file']) {
      const file = form.get(key)
      if (file instanceof File && file.size === 0) form.delete(key)
    }
    setBusy(true)
    setError('')
    try {
      await api.createProject(form)
      formElement.reset()
      onCreated()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const input = 'w-full rounded border border-slate-300 px-3 py-2 text-sm'

  return (
    <form onSubmit={submit} className="space-y-4 rounded-lg border border-slate-200 bg-white p-5">
      <h2 className="text-base font-semibold">New project</h2>

      <label className="block space-y-1">
        <span className="text-sm font-medium">Name</span>
        <input name="name" required className={input} placeholder="bank-api" />
      </label>

      <div className="space-y-2">
        <span className="text-sm font-medium">Code</span>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-1.5">
            <input type="radio" checked={sourceType === 'github'} onChange={() => setSourceType('github')} />
            GitHub URL
          </label>
          <label className="flex items-center gap-1.5">
            <input type="radio" checked={sourceType === 'zip'} onChange={() => setSourceType('zip')} />
            Upload .zip
          </label>
        </div>
        {sourceType === 'github' ? (
          <input name="github_url" required className={input} placeholder="https://github.com/user/repo" />
        ) : (
          <input name="code_zip" type="file" accept=".zip" required className="text-sm" />
        )}
      </div>

      <label className="block space-y-1">
        <span className="text-sm font-medium">Spec</span>
        <textarea
          name="spec"
          rows={8}
          className={`${input} font-mono`}
          placeholder={'REQ-1: POST /accounts creates an account and returns 201.\nREQ-2: ...'}
        />
        <span className="block text-xs text-slate-500">…or upload a .md/.txt file:</span>
        <input name="spec_file" type="file" accept=".md,.txt" className="text-sm" />
      </label>

      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <button
        disabled={busy}
        className="w-full rounded bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {busy ? 'Loading code…' : 'Create project'}
      </button>
    </form>
  )
}
