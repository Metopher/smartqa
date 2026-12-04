# SmartQA frontend

React + Vite + TypeScript + Tailwind CSS v4. See the main [README](../README.md) for how to run everything.

| File | What it does |
|---|---|
| `src/api.ts` | Typed functions for every backend route; components never call `fetch` directly |
| `src/router.ts` | Tiny hash router: `#/` is the home page, `#/runs/3` is run 3 |
| `src/App.tsx` | Page frame and page switch |
| `src/pages/HomePage.tsx` | New project form and project list |
| `src/pages/RunPage.tsx` | One run: live log, then review (paused) or results (done) |
| `src/components/LiveLog.tsx` | Streamed agent progress |
| `src/components/ReviewPanel.tsx` | Approve / edit / reject generated tests |
| `src/components/ResultsDashboard.tsx` | Summary, traceability matrix, failure details, downloads |
| `src/components/StatusBadge.tsx` | Coloured status pills |

In development, `npm run dev` serves on http://localhost:5173 and forwards `/api` to the backend on port 8000 (set `API_URL` to use another address).
