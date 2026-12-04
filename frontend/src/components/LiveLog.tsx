// The live feed of what the agents are doing, newest line at the bottom.

import { useEffect, useRef } from 'react'
import type { ProgressEvent } from '../api'

/** Scrolling, terminal-style list of progress messages. */
export default function LiveLog({ events, running }: { events: ProgressEvent[]; running: boolean }) {
  const bottom = useRef<HTMLDivElement>(null)

  // Keep the newest message in view as lines arrive.
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [events.length])

  return (
    <section className="rounded-lg border border-slate-200 bg-slate-900 p-4 font-mono text-xs text-slate-100">
      <div className="max-h-72 space-y-1 overflow-y-auto">
        {events.length === 0 && (
          <p className="text-slate-400">
            {running ? 'Starting…' : 'No live messages (they are shown while a run is active).'}
          </p>
        )}
        {events.map((e, i) => (
          <p key={i} className="whitespace-pre-wrap">
            <span className="mr-2 inline-block w-16 text-sky-300">{e.step}</span>
            {e.message}
          </p>
        ))}
        {running && <p className="animate-pulse text-slate-400">working…</p>}
        <div ref={bottom} />
      </div>
    </section>
  )
}
