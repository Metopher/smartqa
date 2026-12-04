"""SmartQA core: everything except the web layer.

THE WORKFLOW (read this first)
==============================

    user gives: codebase (GitHub URL or .zip) + spec (text)
                         |
    api/main.py          |  POST /api/projects  -> ingest.load_from_github / load_from_zip
                         v
    graph.py  runs the 7 steps below as a LangGraph state graph, one "run" at a time:

    1. ingest      ingest.py      split .py files into function-sized chunks, embed
                                  them locally, store in pgvector; executor.prepare_env
                                  builds the target's own venv
    2. analyze     agents/analyst.py   LLM: spec -> list of testable requirements
                                       (vague ones flagged "ambiguous")
    3. design      agents/designer.py  for each requirement: retrieve.py finds the
                                       closest code (RAG), LLM writes pytest tests,
                                       ast.parse + pytest --collect-only validate them,
                                       invalid ones go back to the LLM (max 2 retries)
    4. review      graph.py       the graph PAUSES (interrupt); a human approves /
                                  edits / rejects tests in the UI; the paused state is
                                  saved in Postgres by the checkpointer
    5. execute     executor.py    approved tests run in the target venv with
                                  pytest --json-report; outcomes saved per test
    6. triage      agents/triage.py    LLM: each failure is real_bug (bug report),
                                       broken_test (rewritten) or env_issue;
                                       rewritten tests loop back to step 5 (max 2 rounds)
    7. coverage    agents/coverage.py  traceability matrix: requirement -> tests ->
                                       status; markdown / CSV reports

    Supporting modules:
      db.py        every SQL query (psycopg 3, dict rows, %s parameters only)
      llm.py       the one place that creates the LLM client (Groq)
      progress.py  live progress messages, streamed to the browser by the API

    The browser follows a run live through GET /api/runs/{id}/events (Server-Sent
    Events) and shows: live log -> review screen (paused) -> results (done).

INCREMENTAL RUNS (spec diff)
============================
    Each requirement stores the spec sentence it came from (source_text). On the
    next run, analyst.diff_requirements compares sentences: unchanged requirements
    keep their reviewed tests, changed ones get new tests, removed ones are deleted.
    If nothing needs review, the graph skips the pause (graph.after_design).

THE AI LAB (on-demand features around the pipeline)
===================================================
    agents/spec_assistant.py  before a run: finds behaviour the spec forgot and
                              rewrites vague requirements into testable ones
    agents/fixer.py           after a run: proposes a patch for a real bug, applies
                              it to a COPY of the project, re-runs every test, and
                              marks it verified only if nothing regresses
    mutation.py               after a run: plants small bugs (mutants) and checks
                              the passing tests catch them -> mutation score
    agents/assistant.py       any time: chat about the code and results (RAG with
                              file:line citations)
    llm.py + llm_calls table  every LLM call's tokens, latency and success, shown
                              on the usage page
"""
