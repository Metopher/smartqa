// AI Lab - Ask SmartQA: chat about the project's code and test results, with citations.

import { useEffect, useRef, useState } from 'react'
import { api, type ChatMessage } from '../../api'
import LabIntro from './LabIntro'

const EXAMPLES = [
  'Why did the failing tests fail?',
  'Which requirements are not covered yet?',
  'Where is the main business logic?',
  'What could break if I change the validation code?',
]

/** Chat history, example questions and the question box. */
export default function AskPanel({ projectId }: { projectId: number }) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api.chatHistory(projectId).then(setMessages).catch((e) => setError(e.message))
  }, [projectId])

  // Keep the newest message in view.
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' })
  }, [messages.length, busy])

  /** Send a question and append the answer (with its sources) to the conversation. */
  async function send(text: string) {
    const q = text.trim()
    if (!q || busy) return
    setMessages((m) => [...m, { role: 'user', content: q }])
    setQuestion('')
    setBusy(true)
    setError('')
    try {
      const { answer, sources } = await api.ask(projectId, q)
      setMessages((m) => [...m, { role: 'assistant', content: answer, sources }])
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  /** Forget the conversation. */
  async function clear() {
    await api.clearChat(projectId)
    setMessages([])
  }

  return (
    <div className="space-y-4">
      <LabIntro
        title="Ask SmartQA"
        how="each question retrieves the closest code chunks (pgvector) and the latest results; the LLM must answer only from them and cite file:line."
      >
        Ask about your code and your test results in plain English.
      </LabIntro>

      <div className="max-h-[28rem] space-y-3 overflow-y-auto rounded-lg border border-slate-200 bg-white p-4">
        {messages.length === 0 && (
          <div className="space-y-2">
            <p className="text-sm text-slate-500">Try one of these:</p>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((q) => (
                <button
                  key={q}
                  onClick={() => send(q)}
                  className="rounded-full border border-slate-300 px-3 py-1 text-xs hover:bg-slate-50"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'flex justify-end' : ''}>
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 text-sm whitespace-pre-wrap ${
                m.role === 'user' ? 'bg-slate-900 text-white' : 'bg-slate-100'
              }`}
            >
              {m.content}
              {m.sources && m.sources.length > 0 && (
                <p className="mt-2 border-t border-slate-200 pt-1.5 font-mono text-[11px] text-slate-500">
                  Sources: {m.sources.join(' · ')}
                </p>
              )}
            </div>
          </div>
        ))}
        {busy && <p className="animate-pulse text-sm text-slate-500">Reading the code and results…</p>}
        <div ref={bottom} />
      </div>

      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          send(question)
        }}
        className="flex gap-2"
      >
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about the code or the results…"
          className="flex-1 rounded border border-slate-300 bg-white px-3 py-2 text-sm"
        />
        <button
          disabled={busy || !question.trim()}
          className="rounded bg-violet-700 px-4 py-2 text-sm font-medium text-white hover:bg-violet-600 disabled:opacity-50"
        >
          Ask
        </button>
        {messages.length > 0 && (
          <button type="button" onClick={clear} className="rounded px-3 py-2 text-sm text-slate-600 hover:bg-slate-100">
            Clear
          </button>
        )}
      </form>
    </div>
  )
}
