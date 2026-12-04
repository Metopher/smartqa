# SmartQA

SmartQA reads a software spec and a Python codebase, writes pytest tests for every requirement, runs them, and tells you which failures are real bugs.

A team of LLM agents, orchestrated with LangGraph, runs this loop:

```
ingest → analyze → design → review (you) → execute → triage → coverage
                                              ↑          │
                                              └──────────┘  broken tests are rewritten and re-run (max 2 rounds)
```

| Step | File | What happens |
|---|---|---|
| Ingest | `backend/core/ingest.py` | Code is split into function-sized chunks, embedded locally (384-dim), stored in pgvector. The target gets its own venv. |
| Analyze | `backend/core/agents/analyst.py` | The spec becomes a JSON list of testable requirements; vague ones are flagged as ambiguous. |
| Design | `backend/core/agents/designer.py` | For each requirement, the closest code is retrieved (RAG) and pytest tests are written, then checked with `ast.parse` and `pytest --collect-only`. Invalid tests go back to the LLM with the error, up to 2 times. |
| Review | `backend/core/graph.py` | The graph pauses. You approve, edit or reject each test. The pause is saved in Postgres, so it survives a restart. |
| Execute | `backend/core/executor.py` | Approved tests run with `pytest --json-report` in the target's venv, with a timeout and without SmartQA's secrets in the environment. |
| Triage | `backend/core/agents/triage.py` | Each failure is a `real_bug` (with a drafted bug report), a `broken_test` (rewritten and re-run) or an `env_issue`. |
| Coverage | `backend/core/agents/coverage.py` | Traceability matrix: requirement → tests → status, plus the requirements with no passing test. |

## AI Lab

On-demand AI features around the pipeline, in their own **AI Lab** section of each project page (`#/projects/{id}`), plus incremental runs:

| Feature | What it does | How | Where |
|---|---|---|---|
| **Incremental runs (spec diff)** | After a spec edit, only new or changed requirements get new tests; unchanged ones keep their reviewed tests and skip review | Each requirement stores its spec sentence; the diff compares sentences, so "400" -> "409" is caught (embeddings would miss it) | Project -> Spec, `analyst.diff_requirements` |
| **Spec assistant** | Lists behaviour the code implements but the spec never mentions; rewrites vague requirements into testable ones | LLM reads indexed code + requirements; suggestions are one click to add | AI Lab -> Spec assistant, `agents/spec_assistant.py` |
| **Verified auto-fix** | Proposes a patch for a real bug and proves it: the failing test must pass and no previously passing test may break | Search/replace edits applied to a copy of the project; fresh baseline; every approved test re-run | Results page, under each real bug, `agents/fixer.py` |
| **Mutation testing** | Scores the AI-written tests: plants small bugs and checks the tests catch them; survivors show untested behaviour | AST mutations (`>`->`>=`, `+`->`-`, `and`->`or`, return->None...), no LLM | AI Lab -> Test quality, `core/mutation.py` |
| **Ask SmartQA** | Chat about the code and the results, with `file:line` citations | RAG over code chunks + the latest traceability matrix | AI Lab -> Ask SmartQA, `agents/assistant.py` |
| **LLM usage** | Calls, tokens, latency and failures per agent | Every call goes through `core/llm.py`, which records it in `llm_calls` | AI Lab -> LLM usage |

Verified with the real model on the bank demo: the auto-fix produced the one-line fix and verified it (15/15 tests pass); mutation testing scored the generated tests 64% (16/25) and its survivors pointed at an untested `amount <= 0` withdrawal; the spec assistant's suggestions included that same case; after editing one requirement, the incremental run regenerated only that one (2 tests to review instead of 18).

## Run it from VS Code (easiest)

1. Make sure Postgres is running and `backend/.env` has `GROQ_API_KEY` and `DATABASE_URL` (steps 1-2 below, once).
2. Open the `smartqa` folder in VS Code. The interpreter is preset to `backend/.venv` (`.vscode/settings.json`).
3. Open `backend/start.py` and press the Run button. SmartQA starts on the first free port from 8000 and opens in your browser.

Other one-click entries in **Run and Debug** (Cmd+Shift+D): run the pipeline on the bank or to-do demo, or run SmartQA's own tests. `run_pipeline.py` with no arguments runs the bank demo. The web app is served from `frontend/dist`; build it once with `npm run build` in `frontend/`.

## Run it

You need Python 3.12+, Node 20+, git, PostgreSQL with pgvector, and a free [Groq API key](https://console.groq.com/keys).

**1. Database.** Either use Postgres.app (create a `smartqa` database and load the schema):

```bash
psql postgresql://localhost/smartqa -f backend/schema.sql
```

or Docker, which loads the schema for you:

```bash
docker compose up -d
```

**2. Backend.**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then put your GROQ_API_KEY and DATABASE_URL in .env
uvicorn api.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

**3. Frontend** (second terminal):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. (Or run `npm run build` once and the backend serves the app itself at http://localhost:8000.)

## Try the demos

| Demo | What it is | Planted bug | Expected result |
|---|---|---|---|
| `examples/bank_app.zip` + `bank_app/spec.md` | Flask bank API | withdrawing balance + 1 is allowed | REQ-6 real bug, REQ-7 ambiguous |
| `examples/todo_api.zip` + `todo_api/spec.md` | FastAPI to-do API | `?done=false` ignores the filter | REQ-3 real bug, REQ-7 ambiguous |

In the UI, create a project with **Upload .zip** and upload the matching `spec.md`. Both were verified with real Groq runs, as was the public library https://github.com/keleshev/schema (18/18 tests passed, no false bugs).

Without the UI, one command runs the whole pipeline and writes `smartqa_report.md`:

```bash
cd backend
python run_pipeline.py --zip ../examples/bank_app.zip --spec ../examples/bank_app/spec.md
```

Add `--review` to approve or reject each test in the terminal, or use `--github <url>` instead of `--zip`.

## SmartQA's own tests

```bash
cd backend
pytest -q
```

26 tests: safe loading (zip-slip, git option injection), chunking edge cases, vector search, executor isolation (timeouts, crashes, hidden secrets, hostile pytest config), the full LangGraph pipeline with a scripted fake LLM (pause, restart, resume, rewrite loop, verdicts, incremental re-run), and the AI Lab (spec diff, usage tracking and retries, auto-fix verification and regressions, stale-venv repair, mutation scoring, chat context). They need the database but no Groq key.

## Project layout

```
smartqa/
├── backend/
│   ├── schema.sql            the six tables (+ vector index)
│   ├── run_pipeline.py       command-line runner
│   ├── core/
│   │   ├── db.py             every SQL query
│   │   ├── ingest.py         clone/unzip, chunk, embed
│   │   ├── retrieve.py       vector search for RAG
│   │   ├── llm.py            the Groq model (one place to switch provider)
│   │   ├── executor.py       target venv + pytest runner
│   │   ├── progress.py       live progress messages
│   │   ├── mutation.py       AI Lab: mutation testing
│   │   ├── graph.py          LangGraph wiring
│   │   └── agents/           analyst, designer, triage, coverage (pipeline)
│   │                         spec_assistant, fixer, assistant (AI Lab)
│   ├── api/main.py           FastAPI routes + Server-Sent Events
│   ├── tests/                SmartQA's own pytest suite
│   └── workspace/            cloned/uploaded projects (gitignored)
├── frontend/                 React + Vite + TS + Tailwind
├── examples/                 demo targets + specs (bank_app, todo_api)
└── docker-compose.yml        Postgres + pgvector
```

## API

| Method | Route | Purpose |
|---|---|---|
| GET / POST | `/api/projects` | List / create (form: `name`, `spec` or `spec_file`, `github_url` or `code_zip`) |
| GET / DELETE | `/api/projects/{id}` | Project with runs and requirements / delete everything |
| POST | `/api/projects/{id}/runs` | Start a run in the background |
| GET | `/api/runs/{id}` | Run status |
| GET | `/api/runs/{id}/events` | Live progress (Server-Sent Events) |
| GET | `/api/runs/{id}/tests` | Tests to review |
| PATCH | `/api/tests/{id}` | `{"status": "approved"}` / `{"code": "..."}` |
| POST | `/api/runs/{id}/resume` | Continue after review |
| GET | `/api/runs/{id}/results` | Matrix + summary |
| GET | `/api/runs/{id}/report.md`, `.csv` | Downloads |
| POST | `/api/projects/{id}/runs?fresh=true` | Regenerate every test instead of an incremental run |
| PUT | `/api/projects/{id}/spec` | Replace the spec |
| POST | `/api/projects/{id}/spec/review` | Spec assistant suggestions |
| POST | `/api/results/{id}/fix` | Propose and verify a fix |
| POST / GET | `/api/projects/{id}/mutation` | Start / read mutation testing |
| GET / POST / DELETE | `/api/projects/{id}/chat` | Ask SmartQA history / ask / clear |
| GET | `/api/projects/{id}/usage` | LLM usage per agent |

## Notes and limits

- A new run replaces the project's previous run's results (runs are incremental, but there is no run history to compare).
- Auto-fix patches are verified only against SmartQA's approved tests; a fix can pass them and still be wrong elsewhere. Review the diff.
- Mutation testing samples at most 25 mutants and cannot tell "equivalent" mutants (changes that don't alter behaviour) from real survivors.
- The "real bugs" count counts failing tests, so two tests hitting the same bug count twice.
- Each test may run for 30 s and a whole pytest run for 5 min; a target is installed with the Python that runs SmartQA, so very old projects may not install.
- Groq's free tier is rate-limited; the client waits and retries, so a big spec can take a few minutes. Set `GROQ_MODEL` in `.env` to use another model.
- Generated tests run target code on your machine. They run in a separate venv, with a timeout and without your `.env` secrets, but this is not a sandbox: only test code you trust. (Docker isolation is a planned upgrade.)
- MVP scope: Python projects tested with pytest (Flask/FastAPI test clients and plain functions). No browser UI testing.
- Planned: AI-written tests that kill surviving mutants, GitHub issue/PR export for bug reports and fixes, Docker sandboxing.
