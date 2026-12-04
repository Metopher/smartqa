// AI Lab - Verified auto-fix, shown under a failed test on the results page.

import { useState } from 'react'
import { api, type Fix } from '../api'
import StatusBadge from './StatusBadge'

/** Button to request a fix, then the patch as a coloured diff with its verification result. */
export default function FixPanel({ resultId, initial }: { resultId: number; initial: Fix | null }) {
  const [fix, setFix] = useState<Fix | null>(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)

  /** Ask the Fixer agent for a patch; the backend verifies it before answering. */
  async function requestFix() {
    setBusy(true)
    setError('')
    try {
      setFix(await api.fixResult(resultId))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  /** Copy the diff so it can be applied with `git apply`. */
  async function copyDiff() {
    if (!fix) return
    await navigator.clipboard.writeText(fix.diff)
    setCopied(true)
  }

  return (
    <div className="rounded-lg border border-violet-200 bg-violet-50/50 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs font-semibold tracking-wide text-violet-700 uppercase">✦ AI Lab · Auto-fix</p>
        {fix && <StatusBadge value={fix.verified ? 'verified' : 'unverified'} />}
        <button
          onClick={requestFix}
          disabled={busy}
          className="ml-auto rounded bg-violet-700 px-3 py-1 text-xs font-medium text-white hover:bg-violet-600 disabled:opacity-50"
        >
          {busy ? 'Writing and testing a patch…' : fix ? 'Try another fix' : 'Suggest a verified fix'}
        </button>
      </div>
      {!fix && !busy && (
        <p className="mt-1 text-xs text-slate-600">
          An LLM proposes a minimal patch; SmartQA applies it to a copy of the code and re-runs every approved test.
          Your code is never changed.
        </p>
      )}
      {error && <p className="mt-2 rounded bg-red-50 p-2 text-xs text-red-700">{error}</p>}

      {fix && (
        <div className="mt-2 space-y-2 text-sm">
          <p>{fix.explanation}</p>
          <p className="text-xs text-slate-600">
            Failing test now {fix.target_passed ? 'passes' : 'still fails'} · {fix.tests_passed} passed,{' '}
            {fix.tests_failed} failed after the patch
            {fix.regressions && <span className="text-red-700"> · broke: {fix.regressions}</span>}
          </p>
          <pre className="overflow-x-auto rounded bg-slate-900 p-3 text-xs leading-5">
            {fix.diff.split('\n').map((line, i) => (
              <span
                key={i}
                className={`block ${
                  line.startsWith('+') && !line.startsWith('+++')
                    ? 'text-emerald-300'
                    : line.startsWith('-') && !line.startsWith('---')
                      ? 'text-red-300'
                      : line.startsWith('@@')
                        ? 'text-sky-300'
                        : 'text-slate-300'
                }`}
              >
                {line || ' '}
              </span>
            ))}
          </pre>
          <button onClick={copyDiff} className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs hover:bg-slate-50">
            {copied ? 'Copied ✓' : 'Copy diff (apply with git apply)'}
          </button>
        </div>
      )}
    </div>
  )
}
