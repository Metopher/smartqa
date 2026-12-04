// Human-in-the-loop review: approve, edit or reject each generated test.

import { useEffect, useState } from 'react'
import { api, type TestCase } from '../api'
import StatusBadge from './StatusBadge'

/** Lists the run's tests grouped by requirement; "Continue" resumes the run. */
export default function ReviewPanel({ runId, onContinue }: { runId: number; onContinue: () => void }) {
  const [tests, setTests] = useState<TestCase[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api.listTests(runId).then(setTests).catch((e) => setError(e.message))
  }, [runId])

  /** Save a change to one test and put the server's copy back into the list. */
  async function update(id: number, changes: { code?: string; status?: TestCase['status'] }) {
    try {
      const saved = await api.updateTest(id, changes)
      setTests((list) => list.map((t) => (t.id === id ? { ...t, ...saved } : t)))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  /** Approve every test that is still pending. */
  async function approveAll() {
    for (const t of tests.filter((t) => t.status === 'pending')) {
      await update(t.id, { status: 'approved' })
    }
  }

  const pending = tests.filter((t) => t.status === 'pending').length
  const approved = tests.filter((t) => t.status === 'approved').length

  // Group tests under their requirement, keeping the server's order.
  const groups = new Map<string, TestCase[]>()
  for (const t of tests) groups.set(t.req_code, [...(groups.get(t.req_code) ?? []), t])

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4">
        <p className="text-sm">
          <strong>Review the generated tests.</strong> {approved} approved, {pending} still pending.
          Only approved tests will run.
        </p>
        <div className="ml-auto flex gap-2">
          <button
            onClick={approveAll}
            disabled={pending === 0}
            className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"
          >
            Approve all pending
          </button>
          <button
            onClick={onContinue}
            disabled={pending > 0}
            title={pending > 0 ? 'Approve or reject every test first' : ''}
            className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Continue run →
          </button>
        </div>
      </div>

      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {tests.length === 0 && <p className="text-sm text-slate-500">No tests were generated.</p>}

      {[...groups.entries()].map(([reqCode, group]) => (
        <div key={reqCode} className="space-y-2">
          <h3 className="text-sm font-semibold">
            {reqCode} <span className="font-normal text-slate-500">{group[0].requirement}</span>
          </h3>
          {group.map((t) => (
            <TestCard key={t.id} test={t} onUpdate={(changes) => update(t.id, changes)} />
          ))}
        </div>
      ))}
    </section>
  )
}

/** One test: its code (editable), status, and approve/reject buttons. */
function TestCard({
  test,
  onUpdate,
}: {
  test: TestCase
  onUpdate: (changes: { code?: string; status?: TestCase['status'] }) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(test.code)

  /** Save the edited code; the test stays in its current status. */
  function saveEdit() {
    onUpdate({ code: draft })
    setEditing(false)
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-2">
        <code className="text-sm font-medium">{test.name}</code>
        <StatusBadge value={test.status} />
        <span className="text-sm text-slate-500">{test.description}</span>
        <div className="ml-auto flex gap-1">
          <button className="rounded px-2 py-1 text-sm hover:bg-slate-100" onClick={() => setEditing(!editing)}>
            {editing ? 'Cancel' : 'Edit'}
          </button>
          <button
            className="rounded px-2 py-1 text-sm text-red-700 hover:bg-red-50"
            onClick={() => onUpdate({ status: 'rejected' })}
          >
            Reject
          </button>
          <button
            className="rounded bg-emerald-600 px-2 py-1 text-sm text-white hover:bg-emerald-700"
            onClick={() => onUpdate({ status: 'approved' })}
          >
            Approve
          </button>
        </div>
      </div>
      {editing ? (
        <div className="space-y-2 p-3">
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={Math.min(30, draft.split('\n').length + 2)}
            spellCheck={false}
            className="w-full rounded border border-slate-300 p-2 font-mono text-xs"
          />
          <button onClick={saveEdit} className="rounded bg-slate-900 px-3 py-1 text-sm text-white">
            Save code
          </button>
        </div>
      ) : (
        <pre className="overflow-x-auto p-3 text-xs">{test.code}</pre>
      )}
    </div>
  )
}
