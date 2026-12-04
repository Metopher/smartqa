// Project page: a sidebar with the project's own pages and the AI Lab section.
//
//   Project  Overview (runs + requirements)  |  Spec (edit + incremental re-run)
//   AI Lab   Spec assistant | Test quality (mutation testing) | Ask SmartQA | LLM usage
//
// The verified auto-fix lives on the run results page, next to each real bug.

import { useEffect, useState } from 'react'
import { api, type ProjectDetail } from '../api'
import AskPanel from '../components/lab/AskPanel'
import MutationPanel from '../components/lab/MutationPanel'
import SpecAssistantPanel from '../components/lab/SpecAssistantPanel'
import UsagePanel from '../components/lab/UsagePanel'
import ProjectOverview from '../components/project/ProjectOverview'
import SpecEditor from '../components/project/SpecEditor'
import { navigate, type ProjectTab } from '../router'

const SECTIONS: { title: string; items: { tab: ProjectTab; label: string; hint: string }[] }[] = [
  {
    title: 'Project',
    items: [
      { tab: 'overview', label: 'Overview', hint: 'Runs and requirements' },
      { tab: 'spec', label: 'Spec', hint: 'Edit and re-run only what changed' },
    ],
  },
  {
    title: 'AI Lab',
    items: [
      { tab: 'assistant', label: 'Spec assistant', hint: 'Missing and vague requirements' },
      { tab: 'quality', label: 'Test quality', hint: 'Mutation testing score' },
      { tab: 'ask', label: 'Ask SmartQA', hint: 'Chat about code and results' },
      { tab: 'usage', label: 'LLM usage', hint: 'Tokens and latency per agent' },
    ],
  },
]

/** Loads the project and shows the selected tab next to the section sidebar. */
export default function ProjectPage({ projectId, tab }: { projectId: number; tab: ProjectTab }) {
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [error, setError] = useState('')

  /** Reload the project (after a spec change or a new run). */
  const refresh = () => api.getProject(projectId).then(setProject).catch((e) => setError(e.message))

  useEffect(() => {
    api.getProject(projectId).then(setProject).catch((e) => setError(e.message))
  }, [projectId])

  if (!project) return <p className="text-sm text-slate-500">{error || 'Loading…'}</p>

  return (
    <div className="space-y-6">
      <div className="flex items-baseline gap-3">
        <a href="#/" className="text-sm text-slate-500 hover:underline">
          ← Projects
        </a>
        <h1 className="text-xl font-semibold">{project.name}</h1>
        <span className="truncate text-sm text-slate-500">{project.source}</span>
      </div>

      <div className="grid gap-6 md:grid-cols-[210px_1fr]">
        <nav className="space-y-5">
          {SECTIONS.map((section) => (
            <div key={section.title}>
              <p className="mb-1.5 px-3 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                {section.title === 'AI Lab' ? '✦ AI Lab' : section.title}
              </p>
              <ul className="space-y-0.5">
                {section.items.map((item) => (
                  <li key={item.tab}>
                    <button
                      onClick={() => navigate(`/projects/${projectId}/${item.tab}`)}
                      className={`w-full rounded-md px-3 py-2 text-left ${
                        tab === item.tab ? 'bg-slate-900 text-white' : 'hover:bg-slate-200/60'
                      }`}
                    >
                      <span className="block text-sm font-medium">{item.label}</span>
                      <span className={`block text-xs ${tab === item.tab ? 'text-slate-300' : 'text-slate-500'}`}>
                        {item.hint}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>

        <section className="min-w-0">
          {tab === 'overview' && <ProjectOverview project={project} />}
          {tab === 'spec' && <SpecEditor project={project} onSaved={refresh} />}
          {tab === 'assistant' && <SpecAssistantPanel project={project} onSpecChanged={refresh} />}
          {tab === 'quality' && <MutationPanel projectId={projectId} />}
          {tab === 'ask' && <AskPanel projectId={projectId} />}
          {tab === 'usage' && <UsagePanel projectId={projectId} />}
        </section>
      </div>
    </div>
  )
}
