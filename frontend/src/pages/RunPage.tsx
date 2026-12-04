// Run page: live agent progress, then the review screen (paused), then results (done).

import { useCallback, useEffect, useState } from 'react'
import { api, type ProgressEvent, type Run } from '../api'
import LiveLog from '../components/LiveLog'
import ResultsDashboard from '../components/ResultsDashboard'
import ReviewPanel from '../components/ReviewPanel'
import StatusBadge from '../components/StatusBadge'

const FINAL = ['paused', 'done', 'failed']

/** Shows one run; what is displayed depends on the run's status. */
export default function RunPage({ runId }: { runId: number }) {
  const [run, setRun] = useState<Run | null>(null)
  const [events, setEvents] = useState<ProgressEvent[]>([])
  const [streamKey, setStreamKey] = useState(0) // bump to reconnect the live stream
  const [error, setError] = useState('')

  /** Fetch the run's current status from the server. */
  const loadRun = useCallback(
    () => api.getRun(runId).then(setRun).catch((e) => setError(e.message)),
    [runId],
  )

  // Follow the live progress stream. Each connection replays the whole log, so
  // the list is cleared when the connection opens. The server ends the stream with one status event
  // when the run pauses, finishes or fails; we then close it (otherwise the
  // browser would reconnect on its own).
  useEffect(() => {
    const source = new EventSource(api.eventsUrl(runId))
    source.onopen = () => setEvents([]) // the server is about to replay the full log
    source.onmessage = (msg) => {
      const event: ProgressEvent = JSON.parse(msg.data)
      if (event.kind === 'status') {
        setRun((r) => (r ? { ...r, status: event.message as Run['status'] } : r))
        if (FINAL.includes(event.message)) {
          source.close()
          loadRun()
        }
        return
      }
      setEvents((list) => [...list, event])
    }
    source.onerror = () => source.close()
    return () => source.close()
  }, [runId, streamKey, loadRun])

  useEffect(() => {
    loadRun()
  }, [loadRun])

  /** Called after the review: resume the run and reopen the live stream. */
  async function continueRun() {
    try {
      await api.resumeRun(runId)
      setRun((r) => (r ? { ...r, status: 'running' } : r))
      setStreamKey((k) => k + 1)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (!run) return <p className="text-sm text-slate-500">{error || 'Loading…'}</p>

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <a href={`#/projects/${run.project_id}`} className="text-sm text-slate-500 hover:underline">
          ← Project
        </a>
        <h1 className="text-xl font-semibold">Run {run.id}</h1>
        <StatusBadge value={run.status} />
      </div>

      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}

      <LiveLog events={events} running={run.status === 'running'} />

      {run.status === 'paused' && <ReviewPanel runId={run.id} onContinue={continueRun} />}
      {run.status === 'done' && <ResultsDashboard runId={run.id} />}
      {run.status === 'failed' && (
        <p className="rounded bg-red-50 p-3 text-sm text-red-700">
          The run failed. The last lines of the log above say why.
        </p>
      )}
    </div>
  )
}
