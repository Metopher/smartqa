"""FastAPI app: the HTTP routes the React frontend talks to.

Start it from the backend/ folder:
    uvicorn api.main:app --reload --port 8000
Interactive docs: http://localhost:8000/docs

Long work (an agent run) happens in a background thread; the browser follows
it live through the Server-Sent Events stream at /api/runs/{id}/events.

WORKFLOW: the entry point for the browser. Creating a project loads the
code; starting a run calls graph.execute_run in a thread; resume calls
graph.resume_run after the human review (step 4). The AI Lab routes (spec
review, fixes, mutation testing, chat, usage) sit at the end of this file.
"""

import ast
import asyncio
import json
import shutil
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core import db, graph, ingest, mutation, progress
from core.agents import assistant, coverage, fixer, spec_assistant

@asynccontextmanager
async def lifespan(_app):
    """On startup: runs that were 'running' when the server stopped can never finish."""
    stale = db.fail_interrupted_runs()
    if stale:
        print(f"Marked {stale} interrupted run(s) as failed")
    db.fail_interrupted_mutation_runs()
    yield


app = FastAPI(title="SmartQA", description="Spec + codebase in, tests and bug triage out.",
              lifespan=lifespan)

FINAL_STATUSES = ("paused", "done", "failed")   # a run in these states is not working


# ---------- helpers ----------

def _project_or_404(project_id):
    """Return the project, or stop the request with 404."""
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return project


def _run_or_404(run_id):
    """Return the run, or stop the request with 404."""
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


def _in_background(func, *args):
    """Start func(*args) in a daemon thread so the HTTP request can return at once."""
    threading.Thread(target=func, args=args, daemon=True).start()


# ---------- projects ----------

@app.get("/api/projects")
def list_projects():
    """List all projects, newest first, each with its latest run (if any)."""
    projects = db.list_projects()
    for p in projects:
        runs = db.list_runs(p["id"])
        p["latest_run"] = runs[0] if runs else None
    return projects


@app.post("/api/projects", status_code=201)
def create_project(
    name: str = Form(...),
    spec: str = Form(""),
    github_url: str = Form(""),
    spec_file: UploadFile | None = File(None),
    code_zip: UploadFile | None = File(None),
):
    """Create a project from a GitHub URL or an uploaded .zip, plus a spec (text or file)."""
    if spec_file is not None:
        spec = spec_file.file.read().decode("utf-8", errors="replace")
    if not spec.strip():
        raise HTTPException(400, "A spec is required (paste it or upload a file)")
    if not github_url and code_zip is None:
        raise HTTPException(400, "Give a GitHub URL or upload a .zip of the code")

    source = github_url or code_zip.filename
    project_id = db.create_project(name, source, spec)
    try:
        if github_url:
            ingest.load_from_github(project_id, github_url)
        else:
            with tempfile.NamedTemporaryFile(suffix=".zip") as tmp:
                shutil.copyfileobj(code_zip.file, tmp)
                tmp.flush()
                ingest.load_from_zip(project_id, tmp.name)
    except Exception as e:  # noqa: BLE001 - bad URL, bad zip, git missing...
        db.delete_project(project_id)
        raise HTTPException(400, f"Could not load the code: {e}") from e

    files = ingest.list_python_files(ingest.project_dir(project_id))
    return {**db.get_project(project_id), "python_files": [str(f) for f in files]}


@app.get("/api/projects/{project_id}")
def get_project(project_id: int):
    """Return one project with its runs and extracted requirements."""
    project = _project_or_404(project_id)
    return {
        **project,
        "runs": db.list_runs(project_id),
        "requirements": db.list_requirements(project_id),
    }


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: int):
    """Delete a project, everything under it, and its files in workspace/."""
    _project_or_404(project_id)
    db.delete_project(project_id)
    shutil.rmtree(ingest.project_dir(project_id), ignore_errors=True)


# ---------- runs ----------

@app.post("/api/projects/{project_id}/runs", status_code=201)
def start_run(project_id: int, fresh: bool = False):
    """Start a new pipeline run in the background; returns its id right away.

    The new run replaces the project's previous runs (see graph.start_run).
    By default it is incremental: requirements whose spec text did not change
    keep their reviewed tests. ?fresh=true regenerates everything.
    """
    _project_or_404(project_id)
    if any(r["status"] in ("running", "paused") for r in db.list_runs(project_id)):
        raise HTTPException(409, "This project already has a run in progress")
    run_id = graph.start_run(project_id)
    _in_background(graph.execute_run, project_id, run_id, fresh)
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}")
def get_run(run_id: int):
    """Return a run's status and timestamps."""
    return _run_or_404(run_id)


@app.post("/api/runs/{run_id}/resume")
def resume_run(run_id: int):
    """Continue a run paused for review (approved tests will now be executed)."""
    run = _run_or_404(run_id)
    if run["status"] != "paused":
        raise HTTPException(409, f"Run is {run['status']}, not paused")
    if db.list_test_cases(run["project_id"], status="pending"):
        raise HTTPException(409, "Approve or reject every test before continuing")
    db.set_run_status(run_id, "running")   # so the live stream stays open
    _in_background(graph.resume_run, run_id)
    return {"run_id": run_id, "status": "running"}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: int):
    """Stream the run's progress messages live (Server-Sent Events).

    Every connection replays the run's log from the start, then follows it.
    The stream ends when the run pauses for review, finishes or fails;
    the browser opens a new one after resuming.
    """
    _run_or_404(run_id)

    async def stream():
        """Yield log events as they arrive, then one final status event."""
        index = 0
        while True:
            run = await asyncio.to_thread(db.get_run, run_id)
            if run["status"] in FINAL_STATUSES:
                await asyncio.sleep(0.3)   # let the last messages of the step arrive
            events = progress.events_since(run_id, index)
            index += len(events)
            for event in events:
                if event["kind"] == "log":   # old status events would confuse the browser
                    yield f"data: {json.dumps(event)}\n\n"
            if run["status"] in FINAL_STATUSES:
                final = {"kind": "status", "step": "run", "message": run["status"]}
                yield f"data: {json.dumps(final)}\n\n"
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


# ---------- human review of tests ----------

@app.get("/api/runs/{run_id}/tests")
def list_run_tests(run_id: int):
    """Return every generated test of the run's project, for the review screen."""
    run = _run_or_404(run_id)
    return db.list_test_cases(run["project_id"])


class TestUpdate(BaseModel):
    """Body of PATCH /api/tests/{id}: change the code, the status, or both."""
    code: str | None = None
    status: str | None = None


@app.patch("/api/tests/{test_id}")
def update_test(test_id: int, body: TestUpdate):
    """Approve, reject or edit one test. Edited code must still be valid Python."""
    if not db.get_test_case(test_id):
        raise HTTPException(404, "Test not found")
    if body.status and body.status not in ("pending", "approved", "rejected"):
        raise HTTPException(400, "status must be pending, approved or rejected")
    if body.code is not None:
        try:
            ast.parse(body.code)
        except SyntaxError as e:
            raise HTTPException(400, f"Syntax error on line {e.lineno}: {e.msg}") from e
    db.update_test_case(test_id, code=body.code, status=body.status)
    return db.get_test_case(test_id)


# ---------- results and reports ----------

@app.get("/api/runs/{run_id}/results")
def get_results(run_id: int):
    """Return the traceability matrix and its summary for a run."""
    run = _run_or_404(run_id)
    matrix = coverage.build_matrix(run["project_id"], run_id)
    return {"run": run, "summary": coverage.summarize(matrix), "matrix": matrix}


@app.get("/api/runs/{run_id}/report.md", response_class=PlainTextResponse)
def report_markdown(run_id: int):
    """Download the full report as markdown."""
    run = _run_or_404(run_id)
    project = db.get_project(run["project_id"])
    text = coverage.to_markdown(project, run, coverage.build_matrix(run["project_id"], run_id))
    return PlainTextResponse(text, headers={
        "Content-Disposition": f'attachment; filename="smartqa_run_{run_id}.md"'})


@app.get("/api/runs/{run_id}/report.csv", response_class=PlainTextResponse)
def report_csv(run_id: int):
    """Download the traceability matrix as CSV."""
    run = _run_or_404(run_id)
    text = coverage.to_csv(coverage.build_matrix(run["project_id"], run_id))
    return PlainTextResponse(text, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="smartqa_run_{run_id}.csv"'})


# ---------- AI Lab ----------

def _ai(func, *args):
    """Call an AI Lab function; turn LLM failures (rate limit, bad key) into a clear 502."""
    try:
        return func(*args)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI request failed: {type(e).__name__}: {str(e)[:300]}") from e


class SpecUpdate(BaseModel):
    """Body of PUT /api/projects/{id}/spec."""
    spec: str


@app.put("/api/projects/{project_id}/spec")
def update_spec(project_id: int, body: SpecUpdate):
    """Replace the project's spec. The next run diffs it against the old requirements."""
    _project_or_404(project_id)
    if not body.spec.strip():
        raise HTTPException(400, "The spec cannot be empty")
    db.update_project_spec(project_id, body.spec)
    return db.get_project(project_id)


@app.post("/api/projects/{project_id}/spec/review")
def review_spec(project_id: int):
    """Spec Assistant: missing requirements found in the code + testable rewrites."""
    _project_or_404(project_id)
    if db.count_chunks(project_id) == 0:
        raise HTTPException(409, "Run the pipeline once first, so the code is indexed")
    return _ai(spec_assistant.review_spec, project_id)


@app.post("/api/results/{result_id}/fix")
def fix_result(result_id: int):
    """Fixer: propose a patch for a failed test and verify it by re-running all tests."""
    if not db.get_result(result_id):
        raise HTTPException(404, "Result not found")
    return _ai(fixer.fix_and_verify, result_id)


@app.post("/api/projects/{project_id}/mutation", status_code=201)
def start_mutation(project_id: int):
    """Start mutation testing in the background (needs a finished run with passing tests)."""
    _project_or_404(project_id)
    latest = db.latest_mutation_run(project_id)
    if latest and latest["status"] == "running":
        raise HTTPException(409, "Mutation testing is already running")
    mutation_run_id = db.create_mutation_run(project_id)
    _in_background(_mutation_job, project_id, mutation_run_id)
    return {"mutation_run_id": mutation_run_id}


def _mutation_job(project_id, mutation_run_id):
    """Background job: run mutation testing and record a failure instead of crashing."""
    try:
        mutation.run_mutation_testing(project_id, mutation_run_id)
    except Exception as e:  # noqa: BLE001
        db.update_mutation_run(mutation_run_id, status="failed", message=f"{type(e).__name__}: {e}")


@app.get("/api/projects/{project_id}/mutation")
def get_mutation(project_id: int):
    """Return the latest mutation-testing session with its mutants and score."""
    _project_or_404(project_id)
    run = db.latest_mutation_run(project_id)
    if run:
        run["score"] = round(100 * run["killed"] / run["total"]) if run["total"] else None
    return run


class Question(BaseModel):
    """Body of POST /api/projects/{id}/chat."""
    question: str


@app.get("/api/projects/{project_id}/chat")
def chat_history(project_id: int):
    """Return the project's chat history with Ask SmartQA."""
    _project_or_404(project_id)
    return db.list_chat_messages(project_id)


@app.post("/api/projects/{project_id}/chat")
def chat(project_id: int, body: Question):
    """Ask SmartQA a question about the project's code and test results."""
    _project_or_404(project_id)
    if not body.question.strip():
        raise HTTPException(400, "Ask a question")
    if db.count_chunks(project_id) == 0:
        raise HTTPException(409, "Run the pipeline once first, so the code is indexed")
    return _ai(assistant.ask, project_id, body.question.strip())


@app.delete("/api/projects/{project_id}/chat", status_code=204)
def clear_chat(project_id: int):
    """Forget the project's chat history."""
    _project_or_404(project_id)
    db.clear_chat(project_id)


@app.get("/api/projects/{project_id}/usage")
def usage(project_id: int):
    """LLM usage for the project: per agent, totals, and the latest calls."""
    _project_or_404(project_id)
    by_agent = db.usage_by_agent(project_id)
    totals = {
        "calls": sum(a["calls"] for a in by_agent),
        "input_tokens": sum(a["input_tokens"] or 0 for a in by_agent),
        "output_tokens": sum(a["output_tokens"] or 0 for a in by_agent),
        "failures": sum(a["failures"] for a in by_agent),
    }
    return {"by_agent": by_agent, "totals": totals, "recent": db.recent_llm_calls(project_id)}


# ---------- frontend ----------

# After `npm run build`, the API also serves the React app at http://localhost:8000.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
