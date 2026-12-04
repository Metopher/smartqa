// Results: summary numbers, the traceability matrix, and per-failure details.

import { useEffect, useState } from 'react'
import { api, type MatrixRow, type MatrixTest, type Results } from '../api'
import FixPanel from './FixPanel'
import StatusBadge from './StatusBadge'

/** Loads a finished run's results and shows them. */
export default function ResultsDashboard({ runId }: { runId: number }) {
  const [results, setResults] = useState<Results | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.getResults(runId).then(setResults).catch((e) => setError(e.message))
  }, [runId])

  if (error) return <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>
  if (!results) return <p className="text-sm text-slate-500">Loading results…</p>

  const { summary, matrix } = results
  const cards = [
    { label: 'Requirements passing', value: `${summary.counts.passing}/${summary.total}` },
    { label: 'Failing', value: summary.counts.failing },
    { label: 'Real bugs found', value: summary.real_bugs },
    { label: 'Untested / ambiguous', value: summary.counts.untested + summary.counts.ambiguous },
  ]

  return (
    <section className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {cards.map((c) => (
          <div key={c.label} className="rounded-lg border border-slate-200 bg-white p-4">
            <p className="text-2xl font-semibold">{c.value}</p>
            <p className="text-sm text-slate-500">{c.label}</p>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2">
        <h2 className="text-base font-semibold">Traceability matrix</h2>
        <a href={api.reportUrl(runId, 'md')} className="ml-auto rounded border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50">
          Download .md
        </a>
        <a href={api.reportUrl(runId, 'csv')} className="rounded border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-50">
          Download .csv
        </a>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-slate-600">
            <tr>
              <th className="px-4 py-2 font-medium">Requirement</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 font-medium">Tests</th>
              <th className="px-4 py-2 font-medium">Verdicts</th>
            </tr>
          </thead>
          <tbody>
            {matrix.map((row) => (
              <RequirementRow key={row.requirement_id} row={row} />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** One matrix row; click it to expand the requirement's tests and their details. */
function RequirementRow({ row }: { row: MatrixRow }) {
  const [open, setOpen] = useState(row.status === 'failing') // failures start expanded
  const passed = row.tests.filter((t) => t.outcome === 'passed').length
  const verdicts = [...new Set(row.tests.map((t) => t.verdict).filter(Boolean))] as string[]

  return (
    <>
      <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => setOpen(!open)}>
        <td className="px-4 py-3">
          <span className="mr-1 text-slate-400">{open ? '▾' : '▸'}</span>
          <strong>{row.req_code}</strong> {row.description}
          {row.change_status !== 'unchanged' && (
            <span className="ml-2">
              <StatusBadge value={row.change_status} />
            </span>
          )}
        </td>
        <td className="px-4 py-3">
          <StatusBadge value={row.status} />
        </td>
        <td className="px-4 py-3 whitespace-nowrap">
          {row.tests.length ? `${passed}/${row.tests.length} passed` : '—'}
        </td>
        <td className="space-x-1 px-4 py-3">
          {verdicts.length ? verdicts.map((v) => <StatusBadge key={v} value={v} />) : '—'}
        </td>
      </tr>
      {open && (
        <tr className="bg-slate-50">
          <td colSpan={4} className="space-y-3 px-4 py-3">
            {row.is_ambiguous && (
              <p className="text-sm text-amber-800">Not testable as written: {row.notes}</p>
            )}
            {!row.is_ambiguous && row.tests.length === 0 && (
              <p className="text-sm text-slate-500">No approved tests for this requirement.</p>
            )}
            {row.tests.map((t) => (
              <TestDetail key={t.test_case_id} test={t} />
            ))}
          </td>
        </tr>
      )}
    </>
  )
}

/** One test's outcome; failures show the error, the triage explanation and any bug report. */
function TestDetail({ test }: { test: MatrixTest }) {
  const failed = test.outcome === 'failed' || test.outcome === 'error'
  return (
    <details open={failed} className="rounded-lg border border-slate-200 bg-white">
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2">
        <code className="text-sm">{test.name}</code>
        <StatusBadge value={test.outcome} />
        {test.verdict && <StatusBadge value={test.verdict} />}
        <span className="text-sm text-slate-500">{test.description}</span>
      </summary>
      <div className="space-y-3 border-t border-slate-100 p-3 text-sm">
        {test.explanation && (
          <p>
            <strong>Triage:</strong> {test.explanation}
          </p>
        )}
        {failed && test.result_id && (test.verdict === 'real_bug' || test.fix) && (
          <FixPanel resultId={test.result_id} initial={test.fix} />
        )}
        {test.bug_report && (
          <div>
            <p className="mb-1 font-medium text-red-700">Drafted bug report</p>
            <pre className="whitespace-pre-wrap rounded bg-red-50 p-3 text-xs">{test.bug_report}</pre>
          </div>
        )}
        {test.error_message && (
          <div>
            <p className="mb-1 font-medium">Error</p>
            <pre className="max-h-64 overflow-auto rounded bg-slate-900 p-3 text-xs text-slate-100">
              {test.error_message}
            </pre>
          </div>
        )}
        <div>
          <p className="mb-1 font-medium">Test code</p>
          <pre className="overflow-x-auto rounded bg-slate-100 p-3 text-xs">{test.code}</pre>
        </div>
      </div>
    </details>
  )
}
