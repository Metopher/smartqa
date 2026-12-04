// AI Lab - LLM usage: tokens, latency and failures per agent (observability for the LLM calls).

import { useEffect, useState } from 'react'
import { api, type Usage } from '../../api'
import LabIntro from './LabIntro'

/** Format a number with thousands separators. */
const fmt = (n: number | null | undefined) => (n ?? 0).toLocaleString()

/** Totals, a per-agent breakdown with token bars, and the latest calls. */
export default function UsagePanel({ projectId }: { projectId: number }) {
  const [usage, setUsage] = useState<Usage | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.getUsage(projectId).then(setUsage).catch((e) => setError(e.message))
  }, [projectId])

  if (error) return <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>
  if (!usage) return <p className="text-sm text-slate-500">Loading…</p>

  const { totals, by_agent: agents, recent } = usage
  const maxTokens = Math.max(1, ...agents.map((a) => Number(a.input_tokens) + Number(a.output_tokens)))
  const cards = [
    { label: 'LLM calls', value: fmt(totals.calls) },
    { label: 'Input tokens', value: fmt(totals.input_tokens) },
    { label: 'Output tokens', value: fmt(totals.output_tokens) },
    { label: 'Failed / retried', value: fmt(totals.failures) },
  ]

  return (
    <div className="space-y-5">
      <LabIntro
        title="LLM usage"
        how="every LLM call goes through one function (core/llm.py) that records the agent, token counts from the API response, latency, and whether the answer was usable."
      >
        Where the tokens go, which agent is slowest, and how often an answer had to be retried.
      </LabIntro>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {cards.map((c) => (
          <div key={c.label} className="rounded-lg border border-slate-200 bg-white p-4">
            <p className="text-2xl font-semibold">{c.value}</p>
            <p className="text-sm text-slate-500">{c.label}</p>
          </div>
        ))}
      </div>

      {agents.length === 0 ? (
        <p className="text-sm text-slate-500">No LLM calls recorded for this project yet.</p>
      ) : (
        <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-slate-600">
              <tr>
                <th className="px-4 py-2 font-medium">Agent</th>
                <th className="px-4 py-2 font-medium">Calls</th>
                <th className="px-4 py-2 font-medium">Tokens (in + out)</th>
                <th className="px-4 py-2 font-medium">Avg latency</th>
                <th className="px-4 py-2 font-medium">Failed</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => {
                const tokens = Number(a.input_tokens) + Number(a.output_tokens)
                return (
                  <tr key={a.agent} className="border-t border-slate-100">
                    <td className="px-4 py-2 font-medium">{a.agent}</td>
                    <td className="px-4 py-2">{a.calls}</td>
                    <td className="px-4 py-2">
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-32 rounded bg-slate-100">
                          <div className="h-2 rounded bg-violet-600" style={{ width: `${(100 * tokens) / maxTokens}%` }} />
                        </div>
                        <span className="tabular-nums">{fmt(tokens)}</span>
                      </div>
                    </td>
                    <td className="px-4 py-2 tabular-nums">{(Number(a.avg_latency_ms) / 1000).toFixed(1)} s</td>
                    <td className="px-4 py-2">{a.failures}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {recent.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm font-semibold">Latest {recent.length} calls</summary>
          <table className="mt-2 w-full text-xs">
            <tbody>
              {recent.map((c) => (
                <tr key={c.id} className="border-t border-slate-100">
                  <td className="py-1 pr-3 text-slate-500">{new Date(c.created_at).toLocaleTimeString()}</td>
                  <td className="py-1 pr-3">{c.agent}</td>
                  <td className="py-1 pr-3 tabular-nums">
                    {fmt(c.input_tokens)} in / {fmt(c.output_tokens)} out
                  </td>
                  <td className="py-1 pr-3 tabular-nums">{(c.latency_ms / 1000).toFixed(1)} s</td>
                  <td className="py-1">{c.ok ? 'ok' : 'failed'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  )
}
