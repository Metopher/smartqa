// AI Lab - Spec assistant: behaviour the spec forgot, and testable versions of vague requirements.

import { useState } from 'react'
import { api, type ProjectDetail, type SpecReview } from '../../api'
import LabIntro from './LabIntro'

/** The next free "REQ-<n>" id in a spec (one more than the highest number used). */
function nextReqCode(spec: string) {
  const numbers = [...spec.matchAll(/REQ-(\d+)/g)].map((m) => Number(m[1]))
  return `REQ-${(numbers.length ? Math.max(...numbers) : 0) + 1}`
}

/** Runs the review and lets the user add or apply each suggestion to the spec. */
export default function SpecAssistantPanel({
  project,
  onSpecChanged,
}: {
  project: ProjectDetail
  onSpecChanged: () => void
}) {
  const [review, setReview] = useState<SpecReview | null>(null)
  const [applied, setApplied] = useState<Set<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  /** Ask the Spec Assistant agent for suggestions. */
  async function runReview() {
    setBusy(true)
    setError('')
    try {
      setReview(await api.reviewSpec(project.id))
      setApplied(new Set())
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  /** Change the saved spec with `edit`, remember the suggestion as applied, refresh the page. */
  async function changeSpec(key: string, edit: (spec: string) => string) {
    try {
      const current = (await api.getProject(project.id)).spec ?? ''
      await api.updateSpec(project.id, edit(current))
      setApplied((s) => new Set(s).add(key))
      onSpecChanged()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <div className="space-y-5">
      <LabIntro
        title="Spec assistant"
        how="an LLM agent reads the indexed code next to your requirements and suggests what is missing; you decide what goes into the spec."
      >
        Finds behaviour your code implements that the spec never mentions (so it never gets tested), and rewrites vague
        requirements like “should be fast” into ones a test can check.
      </LabIntro>

      <button
        onClick={runReview}
        disabled={busy}
        className="rounded bg-violet-700 px-4 py-2 text-sm font-medium text-white hover:bg-violet-600 disabled:opacity-50"
      >
        {busy ? 'Reading your code and spec…' : review ? 'Review again' : 'Review my spec'}
      </button>
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      {review && (
        <>
          <div>
            <h3 className="mb-2 text-sm font-semibold">Missing requirements ({review.missing.length})</h3>
            {review.missing.length === 0 && <p className="text-sm text-slate-500">Nothing missing found.</p>}
            <ul className="space-y-2">
              {review.missing.map((m, i) => {
                const key = `m${i}`
                return (
                  <li key={key} className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
                    <p className="font-medium">{m.description}</p>
                    <p className="mt-1 text-slate-600">{m.reason}</p>
                    <p className="mt-1 font-mono text-xs text-slate-500">{m.evidence}</p>
                    <button
                      disabled={applied.has(key)}
                      onClick={() => changeSpec(key, (spec) => `${spec.trimEnd()}\n${nextReqCode(spec)}: ${m.description}\n`)}
                      className="mt-2 rounded border border-slate-300 px-2.5 py-1 text-xs hover:bg-slate-50 disabled:opacity-60"
                    >
                      {applied.has(key) ? 'Added to spec ✓' : 'Add to spec'}
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>

          <div>
            <h3 className="mb-2 text-sm font-semibold">Testable rewrites of vague requirements ({review.rewrites.length})</h3>
            {review.rewrites.length === 0 && (
              <p className="text-sm text-slate-500">No ambiguous requirements in the last run.</p>
            )}
            <ul className="space-y-2">
              {review.rewrites.map((r) => {
                const key = `r${r.req_code}`
                return (
                  <li key={key} className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
                    <p className="text-slate-500 line-through">{r.source_text ?? r.req_code}</p>
                    <p className="mt-1 font-medium">
                      {r.req_code}: {r.testable_version}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">Assumes: {r.assumptions}</p>
                    <button
                      disabled={applied.has(key)}
                      onClick={() =>
                        changeSpec(key, (spec) =>
                          r.source_text && spec.includes(r.source_text)
                            ? spec.replace(r.source_text, r.testable_version)
                            : `${spec.trimEnd()}\n${r.req_code}: ${r.testable_version}\n`,
                        )
                      }
                      className="mt-2 rounded border border-slate-300 px-2.5 py-1 text-xs hover:bg-slate-50 disabled:opacity-60"
                    >
                      {applied.has(key) ? 'Applied ✓' : 'Use this wording'}
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>

          {applied.size > 0 && (
            <p className="rounded bg-emerald-50 p-3 text-sm text-emerald-800">
              Spec updated. Open <a className="underline" href={`#/projects/${project.id}/spec`}>Spec</a> to run the
              changed requirements.
            </p>
          )}
        </>
      )}
    </div>
  )
}
