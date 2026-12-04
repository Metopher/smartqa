// Spec editor: change the requirements document, then re-run only what changed.

import { useState } from 'react'
import { api, type ProjectDetail } from '../../api'
import { navigate } from '../../router'

/** Textarea for the spec with "Save" and "Save and run" (an incremental run). */
export default function SpecEditor({ project, onSaved }: { project: ProjectDetail; onSaved: () => void }) {
  const [spec, setSpec] = useState(project.spec ?? '')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const dirty = spec !== (project.spec ?? '')

  /** Save the spec; optionally start an incremental run straight after. */
  async function save(andRun: boolean) {
    setError('')
    try {
      await api.updateSpec(project.id, spec)
      onSaved()
      if (andRun) {
        const { run_id } = await api.startRun(project.id)
        navigate(`/runs/${run_id}`)
      } else {
        setMessage('Saved. The next run will regenerate tests only for new or changed requirements.')
      }
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-base font-semibold">Spec</h2>
        <p className="text-sm text-slate-600">
          SmartQA remembers which spec sentence each requirement came from. After an edit, the next run compares
          sentences: unchanged requirements keep their reviewed tests, edited ones (even "400" → "409") get new tests,
          and removed ones are dropped.
        </p>
      </div>
      <textarea
        value={spec}
        onChange={(e) => {
          setSpec(e.target.value)
          setMessage('')
        }}
        rows={16}
        spellCheck={false}
        className="w-full rounded-lg border border-slate-300 bg-white p-3 font-mono text-sm"
      />
      <div className="flex flex-wrap items-center gap-2">
        <button
          disabled={!dirty}
          onClick={() => save(false)}
          className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
        >
          Save
        </button>
        <button
          onClick={() => save(true)}
          className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white hover:bg-slate-700"
        >
          {dirty ? 'Save and run changed requirements' : 'Run again'}
        </button>
        {message && <span className="text-sm text-emerald-700">{message}</span>}
      </div>
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    </div>
  )
}
