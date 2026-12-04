"""The SmartQA pipeline as a LangGraph state graph.

    ingest -> analyze -> design --+--> request_review -> review (PAUSE) --+--> execute -> triage --+--> coverage
                                  |                                       |       ^              |
                                  +---- no new tests to review -----------+       +--------------+
                                                                   rewritten tests re-run, at most
                                                                   MAX_TRIAGE_ROUNDS times

The state holds only ids and counters; the real data (requirements, tests,
results) lives in Postgres. The review node pauses the graph with interrupt();
the paused state is saved by the Postgres checkpointer, so a run can be resumed
even after the server restarts.

WORKFLOW: the conductor. It calls every other module in order; see
core/__init__.py for the full map.
"""

import atexit
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from core import db, executor, progress
from core.agents import analyst, coverage, designer, triage
from core.ingest import ingest_project, project_dir

MAX_TRIAGE_ROUNDS = 2   # how many times a broken test may be rewritten and re-run


class PipelineState(TypedDict, total=False):
    """What the graph carries from node to node."""
    project_id: int
    run_id: int
    triage_round: int          # how many rewrite-and-rerun rounds have happened
    rerun_ids: list[int]       # tests to run next (None/empty = all approved tests)
    fresh: bool                # True = regenerate every requirement and test


# ---------- helpers ----------

def _log(state, step):
    """Return a function that reports progress messages for this run and step."""
    return lambda message: progress.report(state["run_id"], message, step)


def set_status(run_id, status):
    """Save a run's status and tell anyone watching the live stream."""
    db.set_run_status(run_id, status)
    progress.report(run_id, status, "run", kind="status")


# ---------- nodes (each one is a step of the pipeline) ----------

def ingest_node(state):
    """Chunk + embed the code (first time only) and prepare the target's venv."""
    log = _log(state, "ingest")
    pid = state["project_id"]
    if db.count_chunks(pid) == 0:
        log("Splitting code into chunks and embedding them...")
        log(f"Stored {ingest_project(pid)} code chunks")
    else:
        log(f"Code already indexed ({db.count_chunks(pid)} chunks)")

    log("Creating a virtual environment and installing the project's requirements...")
    ok, output = executor.prepare_env(project_dir(pid))
    log("Environment ready" if ok else f"Environment setup had problems:\n{output[-1500:]}")
    return {}


def analyze_node(state):
    """Requirement Analyst: spec -> requirements in the database."""
    log = _log(state, "analyze")
    log("Reading the spec..." + (" (regenerating everything)" if state.get("fresh") else ""))
    diff = analyst.analyze_project(state["project_id"], fresh=state.get("fresh", False))
    reqs = db.list_requirements(state["project_id"])
    ambiguous = sum(r["is_ambiguous"] for r in reqs)
    log(f"Found {len(reqs)} requirements ({ambiguous} ambiguous)")
    for action in ("new", "changed", "unchanged", "removed"):
        if diff[action]:
            log(f"Spec diff - {action}: {', '.join(diff[action])}")
    return {}


def design_node(state):
    """Test Designer: write and validate tests for every requirement."""
    log = _log(state, "design")
    total = designer.design_all_tests(state["project_id"], on_progress=log)
    log(f"Wrote {total} valid tests")
    return {}


def after_design(state):
    """Pause for review only if there are new tests; otherwise go straight to execute.

    In an incremental run where the spec did not change, every test is already
    reviewed, so there is nothing for a human to approve.
    """
    if db.list_test_cases(state["project_id"], status="pending"):
        return "request_review"
    progress.report(state["run_id"], "No new tests to review: running the existing suite", "review")
    return "execute"


def request_review_node(state):
    """Mark the run as paused and say how many tests are waiting for review."""
    pending = len(db.list_test_cases(state["project_id"], status="pending"))
    progress.report(state["run_id"], f"Waiting for review of {pending} test(s)", "review")
    set_status(state["run_id"], "paused")
    return {}


def review_node(state):
    """Pause for a human to approve, edit or reject tests in the UI.

    interrupt() stops the graph here. When the run is resumed, this node starts
    again from the top and interrupt() returns the resume value instead of pausing
    (that is why the "paused" bookkeeping lives in the node before this one).
    """
    interrupt({"run_id": state["run_id"]})

    set_status(state["run_id"], "running")
    approved = len(db.list_test_cases(state["project_id"], status="approved"))
    progress.report(state["run_id"], f"Review done: {approved} test(s) approved", "review")
    return {"triage_round": 0, "rerun_ids": []}


def execute_node(state):
    """Executor: run the approved tests (or only the rewritten ones) and save results."""
    log = _log(state, "execute")
    tests = db.list_test_cases(state["project_id"], status="approved")
    if state.get("rerun_ids"):
        tests = [t for t in tests if t["id"] in state["rerun_ids"]]
    if not tests:
        log("No approved tests to run")
        return {}

    log(f"Running {len(tests)} test(s)...")
    results = executor.run_tests(project_dir(state["project_id"]), tests)
    for test_id, (outcome, error) in results.items():
        db.save_result(state["run_id"], test_id, outcome, error)
    passed = sum(1 for outcome, _ in results.values() if outcome == "passed")
    log(f"{passed}/{len(results)} passed")
    return {}


def triage_node(state):
    """Triage: give each failure a verdict; collect broken tests that were rewritten."""
    log = _log(state, "triage")
    only = state.get("rerun_ids") or None   # later rounds: only the re-run tests
    rewritten = triage.triage_run(state["project_id"], state["run_id"], only, on_progress=log)
    round_no = state.get("triage_round", 0) + 1
    if rewritten and round_no <= MAX_TRIAGE_ROUNDS:
        log(f"Re-running {len(rewritten)} rewritten test(s) (round {round_no}/{MAX_TRIAGE_ROUNDS})")
    return {"triage_round": round_no, "rerun_ids": rewritten}


def coverage_node(state):
    """Coverage: build the traceability matrix and finish the run."""
    matrix = coverage.build_matrix(state["project_id"], state["run_id"])
    s = coverage.summarize(matrix)
    c = s["counts"]
    progress.report(
        state["run_id"],
        f"{c['passing']}/{s['total']} requirements passing, {s['real_bugs']} real bug(s), "
        f"gaps: {', '.join(s['gaps']) or 'none'}",
        "coverage",
    )
    set_status(state["run_id"], "done")
    return {}


# ---------- routing ----------

def after_triage(state):
    """Go back to execute if tests were rewritten and rounds remain, else finish."""
    if state.get("rerun_ids") and state["triage_round"] <= MAX_TRIAGE_ROUNDS:
        return "execute"
    return "coverage"


# ---------- building and running the graph ----------

def build_graph(checkpointer=None):
    """Wire the nodes together and compile the graph."""
    g = StateGraph(PipelineState)
    g.add_node("ingest", ingest_node)
    g.add_node("analyze", analyze_node)
    g.add_node("design", design_node)
    g.add_node("request_review", request_review_node)
    g.add_node("review", review_node)
    g.add_node("execute", execute_node)
    g.add_node("triage", triage_node)
    g.add_node("coverage", coverage_node)

    g.add_edge(START, "ingest")
    g.add_edge("ingest", "analyze")
    g.add_edge("analyze", "design")
    g.add_conditional_edges("design", after_design, ["request_review", "execute"])
    g.add_edge("request_review", "review")
    g.add_edge("review", "execute")
    g.add_edge("execute", "triage")
    g.add_conditional_edges("triage", after_triage, ["execute", "coverage"])
    g.add_edge("coverage", END)
    return g.compile(checkpointer=checkpointer)


_graph = None  # compiled once, shared by every run


def get_graph():
    """Return the compiled graph, saving checkpoints in Postgres."""
    global _graph
    if _graph is None:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            db.DATABASE_URL, max_size=5, open=True,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        atexit.register(pool.close)   # close connections cleanly on exit
        saver = PostgresSaver(pool)
        saver.setup()                 # creates LangGraph's checkpoint tables once
        _graph = build_graph(saver)
    return _graph


def _config(run_id):
    """Each run is its own LangGraph thread, so its checkpoints are kept apart."""
    return {"configurable": {"thread_id": f"run-{run_id}"}}


def _invoke(run_id, graph_input):
    """Run the graph until it pauses or ends; mark the run failed on any error."""
    try:
        get_graph().invoke(graph_input, _config(run_id))
    except Exception as e:  # noqa: BLE001 - any failure must be shown to the user
        progress.report(run_id, f"Error: {type(e).__name__}: {e}", "run")
        set_status(run_id, "failed")
        raise


def start_run(project_id):
    """Create a run record and return its id (call execute_run to actually run it).

    A new run re-extracts the requirements and regenerates the tests, which
    deletes the old tests and therefore the old results. Older runs of the
    project are removed first, so no run is left showing a half-empty matrix.
    """
    db.delete_runs(project_id)
    return db.create_run(project_id)


def execute_run(project_id, run_id, fresh=False):
    """Run the pipeline from the start until the human-review pause (or the end).

    fresh=False (default) is an incremental run: unchanged requirements keep
    their reviewed tests. fresh=True regenerates every requirement and test.
    """
    progress.report(run_id, "Run started", "run", kind="status")
    _invoke(run_id, {"project_id": project_id, "run_id": run_id, "fresh": fresh})


def resume_run(run_id):
    """Continue a paused run after the human review."""
    _invoke(run_id, Command(resume=True))
