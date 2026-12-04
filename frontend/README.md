# SmartQA frontend

React + Vite + TypeScript + Tailwind CSS v4. See the main [README](../README.md) for how to run everything.

| File | What it does |
|---|---|
| `src/api.ts` | Typed functions for every backend route; components never call `fetch` directly |
| `src/router.ts` | Tiny hash router: `#/` home, `#/runs/3` a run, `#/projects/2/ask` a project tab |
| `src/App.tsx` | Page frame and page switch |
| `src/pages/HomePage.tsx` | New project form and project list |
| `src/pages/RunPage.tsx` | One run: live log, then review (paused) or results (done) |
| `src/components/LiveLog.tsx` | Streamed agent progress |
| `src/components/ReviewPanel.tsx` | Approve / edit / reject generated tests |
| `src/components/ResultsDashboard.tsx` | Summary, traceability matrix, failure details, downloads |
| `src/components/StatusBadge.tsx` | Coloured status pills |
| `src/components/FixPanel.tsx` | AI Lab auto-fix under a real bug: request, diff, verification |
| `src/pages/ProjectPage.tsx` | Project page with a sidebar: Overview, Spec, and the **AI Lab** section |
| `src/components/project/ProjectOverview.tsx` | Runs, run buttons (incremental / regenerate all), requirements with spec-diff status |
| `src/components/project/SpecEditor.tsx` | Edit the spec, then re-run only what changed |
| `src/components/lab/SpecAssistantPanel.tsx` | Missing requirements and testable rewrites, one click to apply |
| `src/components/lab/MutationPanel.tsx` | Mutation score, survivors and killed mutants (polls while running) |
| `src/components/lab/AskPanel.tsx` | Ask SmartQA chat with sources |
| `src/components/lab/UsagePanel.tsx` | LLM calls, tokens and latency per agent |
| `src/components/lab/LabIntro.tsx` | Shared header for AI Lab panels |

In development, `npm run dev` serves on http://localhost:5173 and forwards `/api` to the backend on port 8000 (set `API_URL` to use another address).
