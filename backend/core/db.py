"""Every SQL query SmartQA runs lives in this file.

Rules followed everywhere below:
  * Rows come back as dicts (dict_row), e.g. row["id"].
  * Values are always passed as %s parameters, never formatted into the SQL.
  * Each function opens its own short connection; `with` commits on success.

WORKFLOW: used by every step. Nothing else in SmartQA writes SQL.
"""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

# Always read backend/.env, whichever folder SmartQA is started from.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
DATABASE_URL = os.environ["DATABASE_URL"]


def get_conn():
    """Open a connection that returns rows as dicts and understands vectors."""
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    register_vector(conn)
    return conn


# ---------- projects ----------

def create_project(name, source=None, spec=None):
    """Insert a project and return its new id."""
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO projects (name, source, spec) VALUES (%s, %s, %s) RETURNING id",
            (name, source, spec),
        ).fetchone()
        return row["id"]


def get_project(project_id):
    """Return one project as a dict, or None if it doesn't exist."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM projects WHERE id = %s",
            (project_id,),
        ).fetchone()


def list_projects():
    """Return all projects, newest first."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM projects ORDER BY created_at DESC"
        ).fetchall()


def update_project_spec(project_id, spec):
    """Replace a project's spec text."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET spec = %s WHERE id = %s",
            (spec, project_id),
        )


def delete_project(project_id):
    """Delete a project (cascades to its chunks, requirements, tests, runs, results)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM projects WHERE id = %s", (project_id,))


# ---------- code_chunks ----------

def count_chunks(project_id):
    """Return how many code chunks are stored for a project."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT count(*) AS n FROM code_chunks WHERE project_id = %s",
            (project_id,),
        ).fetchone()
        return row["n"]


def delete_chunks(project_id):
    """Remove all code chunks of a project (used before re-ingesting)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM code_chunks WHERE project_id = %s", (project_id,))


def add_chunks(project_id, chunks):
    """Save many chunks at once.

    `chunks` is a list of dicts with file_path, start_line, end_line,
    content and embedding (a list of 384 floats or a numpy array).
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO code_chunks
                       (project_id, file_path, start_line, end_line, content, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    (project_id, c["file_path"], c["start_line"], c["end_line"],
                     c["content"], c["embedding"])
                    for c in chunks
                ],
            )


def search_chunks(project_id, query_embedding, limit=5):
    """Return the `limit` chunks closest to the query embedding (cosine distance)."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT id, file_path, start_line, end_line, content,
                      embedding <=> %s AS distance
               FROM code_chunks
               WHERE project_id = %s
               ORDER BY distance
               LIMIT %s""",
            (query_embedding, project_id, limit),
        ).fetchall()


# ---------- requirements ----------

def delete_requirements(project_id):
    """Remove a project's requirements (cascades to their test cases and results)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM requirements WHERE project_id = %s", (project_id,))


def add_requirement(project_id, req_code, description, is_ambiguous=False, notes=None,
                    source_text=None, change_status="new"):
    """Insert one requirement and return its new id."""
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO requirements
                   (project_id, req_code, description, is_ambiguous, notes, source_text, change_status)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (project_id, req_code, description, is_ambiguous, notes, source_text, change_status),
        ).fetchone()
        return row["id"]


def update_requirement(requirement_id, req_code, description, is_ambiguous, notes,
                       source_text, change_status):
    """Overwrite one requirement's fields (used by the spec diff)."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE requirements
               SET req_code = %s, description = %s, is_ambiguous = %s, notes = %s,
                   source_text = %s, change_status = %s
               WHERE id = %s""",
            (req_code, description, is_ambiguous, notes, source_text, change_status, requirement_id),
        )


def delete_requirement(requirement_id):
    """Delete one requirement (cascades to its tests and their results)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM requirements WHERE id = %s", (requirement_id,))


def delete_tests_of_requirement(requirement_id):
    """Delete a requirement's tests, so the designer writes new ones for it."""
    with get_conn() as conn:
        conn.execute("DELETE FROM test_cases WHERE requirement_id = %s", (requirement_id,))


def count_tests_of_requirement(requirement_id):
    """Return how many tests (any status) a requirement has."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT count(*) AS n FROM test_cases WHERE requirement_id = %s",
            (requirement_id,),
        ).fetchone()
        return row["n"]


def list_requirements(project_id):
    """Return a project's requirements in the order they were extracted."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM requirements WHERE project_id = %s ORDER BY id",
            (project_id,),
        ).fetchall()


# ---------- test_cases ----------

def add_test_case(requirement_id, name, description, code):
    """Insert one generated test (status starts as 'pending') and return its id."""
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO test_cases (requirement_id, name, description, code)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (requirement_id, name, description, code),
        ).fetchone()
        return row["id"]


def get_test_case(test_case_id):
    """Return one test case as a dict, or None."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM test_cases WHERE id = %s",
            (test_case_id,),
        ).fetchone()


def list_test_cases(project_id, status=None):
    """Return a project's test cases with their requirement code.

    Pass status='approved' (or 'pending' / 'rejected') to filter.
    """
    with get_conn() as conn:
        return conn.execute(
            """SELECT t.*, r.req_code, r.description AS requirement
               FROM test_cases t
               JOIN requirements r ON r.id = t.requirement_id
               WHERE r.project_id = %s
                 AND (%s::text IS NULL OR t.status = %s)
               ORDER BY r.id, t.id""",
            (project_id, status, status),
        ).fetchall()


def update_test_case(test_case_id, code=None, status=None):
    """Change a test's code and/or status; arguments left as None are kept."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE test_cases
               SET code   = COALESCE(%s, code),
                   status = COALESCE(%s, status)
               WHERE id = %s""",
            (code, status, test_case_id),
        )


# ---------- runs ----------

def create_run(project_id):
    """Start a new run in 'running' state and return its id."""
    with get_conn() as conn:
        row = conn.execute(
            "INSERT INTO runs (project_id) VALUES (%s) RETURNING id",
            (project_id,),
        ).fetchone()
        return row["id"]


def get_run(run_id):
    """Return one run as a dict, or None."""
    with get_conn() as conn:
        return conn.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()


def list_runs(project_id):
    """Return a project's runs, newest first."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM runs WHERE project_id = %s ORDER BY id DESC",
            (project_id,),
        ).fetchall()


def delete_runs(project_id):
    """Remove all runs of a project (cascades to their results)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM runs WHERE project_id = %s", (project_id,))


def fail_interrupted_runs():
    """Mark runs left 'running' (the server stopped mid-run) as failed.

    Paused runs are untouched: their state is checkpointed and can resume.
    Returns how many runs were marked.
    """
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE runs SET status = 'failed', finished_at = now() WHERE status = 'running'"
        )
        return cur.rowcount


def set_run_status(run_id, status):
    """Set a run's status; 'done' and 'failed' also stamp finished_at."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE runs
               SET status = %s,
                   finished_at = CASE WHEN %s IN ('done', 'failed') THEN now() END
               WHERE id = %s""",
            (status, status, run_id),
        )


# ---------- results ----------

def save_result(run_id, test_case_id, outcome, error_message=None):
    """Store a test's outcome in a run, replacing any earlier result for it.

    Replacing (instead of adding) keeps one row per test per run, so a
    rewritten test that is re-run simply overwrites its old failure.
    """
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM results WHERE run_id = %s AND test_case_id = %s",
            (run_id, test_case_id),
        )
        row = conn.execute(
            """INSERT INTO results (run_id, test_case_id, outcome, error_message)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (run_id, test_case_id, outcome, error_message),
        ).fetchone()
        return row["id"]


def set_verdict(result_id, verdict, explanation, bug_report=None):
    """Record the Triage agent's verdict on one failed result."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE results SET verdict = %s, explanation = %s, bug_report = %s
               WHERE id = %s""",
            (verdict, explanation, bug_report, result_id),
        )


def get_result(result_id):
    """Return one result joined with its test and requirement, or None."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT res.*, t.name AS test_name, t.code AS test_code,
                      r.id AS requirement_id, r.req_code, r.description AS requirement,
                      ru.project_id
               FROM results res
               JOIN test_cases t   ON t.id = res.test_case_id
               JOIN requirements r ON r.id = t.requirement_id
               JOIN runs ru        ON ru.id = res.run_id
               WHERE res.id = %s""",
            (result_id,),
        ).fetchone()


def list_results(run_id):
    """Return every result of a run, joined with its test and requirement."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT res.*, t.name AS test_name, t.code AS test_code,
                      t.description AS test_description,
                      r.id AS requirement_id, r.req_code
               FROM results res
               JOIN test_cases t   ON t.id = res.test_case_id
               JOIN requirements r ON r.id = t.requirement_id
               WHERE res.run_id = %s
               ORDER BY r.id, t.id""",
            (run_id,),
        ).fetchall()


def latest_run(project_id):
    """Return the project's newest run, or None."""
    runs = list_runs(project_id)
    return runs[0] if runs else None


# ---------- llm_calls (usage tracking) ----------

def add_llm_call(project_id, agent, model, input_tokens, output_tokens, latency_ms, ok):
    """Record one LLM call for the usage dashboard."""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO llm_calls
                   (project_id, agent, model, input_tokens, output_tokens, latency_ms, ok)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (project_id, agent, model, input_tokens, output_tokens, latency_ms, ok),
        )


def usage_by_agent(project_id):
    """Sum calls, tokens, latency and failures per agent for one project."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT agent, count(*) AS calls,
                      sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
                      round(avg(latency_ms)) AS avg_latency_ms,
                      count(*) FILTER (WHERE NOT ok) AS failures
               FROM llm_calls WHERE project_id = %s
               GROUP BY agent ORDER BY sum(input_tokens + output_tokens) DESC""",
            (project_id,),
        ).fetchall()


def recent_llm_calls(project_id, limit=20):
    """Return the project's latest LLM calls, newest first."""
    with get_conn() as conn:
        return conn.execute(
            """SELECT * FROM llm_calls WHERE project_id = %s
               ORDER BY id DESC LIMIT %s""",
            (project_id, limit),
        ).fetchall()


# ---------- fixes (verified auto-fix) ----------

def add_fix(result_id, explanation, diff, target_passed, tests_passed, tests_failed,
            regressions, verified):
    """Store a proposed patch and its verification outcome; return the new row."""
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO fixes (result_id, explanation, diff, target_passed, tests_passed,
                                  tests_failed, regressions, verified)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (result_id, explanation, diff, target_passed, tests_passed, tests_failed,
             regressions, verified),
        ).fetchone()


def latest_fixes(run_id):
    """Return {result_id: newest fix} for every result of a run that has a fix."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT DISTINCT ON (f.result_id) f.*
               FROM fixes f JOIN results r ON r.id = f.result_id
               WHERE r.run_id = %s
               ORDER BY f.result_id, f.id DESC""",
            (run_id,),
        ).fetchall()
        return {row["result_id"]: row for row in rows}


# ---------- mutation testing ----------

def create_mutation_run(project_id):
    """Start a mutation-testing session and return its id."""
    with get_conn() as conn:
        return conn.execute(
            "INSERT INTO mutation_runs (project_id) VALUES (%s) RETURNING id",
            (project_id,),
        ).fetchone()["id"]


def update_mutation_run(mutation_run_id, status=None, total=None, killed=None, message=None):
    """Update a mutation session's counters/status; None keeps the old value."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE mutation_runs
               SET status  = COALESCE(%s, status),
                   total   = COALESCE(%s, total),
                   killed  = COALESCE(%s, killed),
                   message = COALESCE(%s, message),
                   finished_at = CASE WHEN %s IN ('done', 'failed') THEN now() ELSE finished_at END
               WHERE id = %s""",
            (status, total, killed, message, status, mutation_run_id),
        )


def add_mutant(mutation_run_id, file_path, line, description, source_line, killed, killed_by):
    """Store one mutant and whether the tests caught it."""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO mutants (mutation_run_id, file_path, line, description,
                                    source_line, killed, killed_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (mutation_run_id, file_path, line, description, source_line, killed, killed_by),
        )


def latest_mutation_run(project_id):
    """Return the newest mutation session of a project with its mutants, or None."""
    with get_conn() as conn:
        run = conn.execute(
            "SELECT * FROM mutation_runs WHERE project_id = %s ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        if run:
            run["mutants"] = conn.execute(
                "SELECT * FROM mutants WHERE mutation_run_id = %s ORDER BY killed, file_path, line",
                (run["id"],),
            ).fetchall()
        return run


def fail_interrupted_mutation_runs():
    """Mark mutation sessions left 'running' by a server stop as failed."""
    with get_conn() as conn:
        conn.execute(
            """UPDATE mutation_runs SET status = 'failed', finished_at = now(),
                      message = 'Interrupted by a server restart'
               WHERE status = 'running'"""
        )


# ---------- chat (Ask SmartQA) ----------

def add_chat_message(project_id, role, content):
    """Append one chat message (role 'user' or 'assistant')."""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO chat_messages (project_id, role, content) VALUES (%s, %s, %s)",
            (project_id, role, content),
        )


def list_chat_messages(project_id, limit=50):
    """Return the project's chat history, oldest first (last `limit` messages)."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM chat_messages WHERE project_id = %s
               ORDER BY id DESC LIMIT %s""",
            (project_id, limit),
        ).fetchall()
        return list(reversed(rows))


def clear_chat(project_id):
    """Delete a project's chat history."""
    with get_conn() as conn:
        conn.execute("DELETE FROM chat_messages WHERE project_id = %s", (project_id,))
