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

## Try the demo

`examples/bank_app/` is a small Flask bank API with a planted bug (a withdrawal one unit over the balance is allowed), and `examples/bank_app/spec.md` is its spec. In the UI, create a project with **Upload .zip** → `examples/bank_app.zip` and upload `spec.md` as the spec. SmartQA should flag REQ-6 as a real bug and REQ-7 ("should be fast") as ambiguous.

Without the UI, one command runs the whole pipeline and writes `smartqa_report.md`:

```bash
cd backend
python run_pipeline.py --zip ../examples/bank_app.zip --spec ../examples/bank_app/spec.md
```

Add `--review` to approve or reject each test in the terminal, or use `--github <url>` instead of `--zip`.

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
│   │   ├── graph.py          LangGraph wiring
│   │   └── agents/           analyst, designer, triage, coverage
│   ├── api/main.py           FastAPI routes + Server-Sent Events
│   └── workspace/            cloned/uploaded projects (gitignored)
├── frontend/                 React + Vite + TS + Tailwind
├── examples/bank_app/        demo target + spec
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

## Notes and limits

- Groq's free tier is rate-limited; the client waits and retries, so a big spec can take a few minutes. Set `GROQ_MODEL` in `.env` to use another model.
- Generated tests run target code on your machine. They run in a separate venv, with a timeout and without your `.env` secrets, but this is not a sandbox: only test code you trust. (Docker isolation is a planned upgrade.)
- MVP scope: Python projects tested with pytest (Flask/FastAPI test clients and plain functions). No browser UI testing.
- Planned: spec diff (upload a new spec version and regenerate only the changed requirements' tests).
