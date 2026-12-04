"""Every SQL query SmartQA runs lives in this file.

Rules followed everywhere below:
  * Rows come back as dicts (dict_row), e.g. row["id"].
  * Values are always passed as %s parameters, never formatted into the SQL.
  * Each function opens its own short connection; `with` commits on success.
"""

import os

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

load_dotenv()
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


def add_requirement(project_id, req_code, description, is_ambiguous=False, notes=None):
    """Insert one requirement and return its new id."""
    with get_conn() as conn:
        row = conn.execute(
            """INSERT INTO requirements (project_id, req_code, description, is_ambiguous, notes)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (project_id, req_code, description, is_ambiguous, notes),
        ).fetchone()
        return row["id"]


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
