"""Test Designer agent: requirement + retrieved code -> validated pytest tests.

For each requirement:
  1. RAG: fetch the code chunks most related to it.
  2. Ask the LLM for tests (happy path, edge cases, error cases).
  3. Validate each test with ast.parse and `pytest --collect-only`.
  4. Send invalid tests back to the LLM with the error, up to MAX_RETRIES times.

WORKFLOW: step 3 (design). Input: requirements from step 2. Output: rows
in test_cases with status 'pending', reviewed by a human in step 4.
"""

import ast

from pydantic import BaseModel, Field

from core import db, executor
from core.ingest import list_python_files, project_dir
from core.llm import ask_structured
from core.retrieve import format_chunks, retrieve

MAX_RETRIES = 2       # extra attempts for a test that fails validation
CHUNKS_PER_REQ = 6    # how many code chunks RAG adds to the prompt


class GeneratedTest(BaseModel):
    """One test as the LLM must return it."""
    name: str = Field(description="The pytest function name, starting with test_.")
    description: str = Field(description="One sentence: what this test checks.")
    code: str = Field(description="A complete Python test file: all imports, any helpers/fixtures, and exactly one test function with the given name.")


class TestSuite(BaseModel):
    """The LLM's answer for one requirement."""
    tests: list[GeneratedTest]


class FixedTest(BaseModel):
    """The LLM's answer when asked to repair a test."""
    code: str = Field(description="The corrected, complete Python test file.")


SYSTEM_PROMPT = """You are an expert Python test engineer. You write pytest tests that
check a requirement against an existing codebase.

How the tests are run:
- From the project root, with the project root on sys.path. Import modules by their
  dotted path from the root: the file 'bank/routes.py' is imported as 'bank.routes'.
- Flask apps: use app.test_client(). FastAPI apps: use fastapi.testclient.TestClient.
  If the project has an app factory (create_app), call it inside each test.
- Plain functions: call them directly.

Rules:
- Test what the REQUIREMENT says, not what the code happens to do. If the code
  disagrees with the requirement, the test must fail: that is how bugs are found.
- Write 2 to 4 tests: the happy path, edge cases and error cases.
  Each test checks ONE scenario, so a failure points at one behaviour.
- Boundary values: when a requirement has a limit (a maximum, a minimum, "larger
  than", "at least"), test the exact limit AND the smallest step past it
  (e.g. balance 10: withdraw 10 must work, withdraw 11 must be rejected).
  Values far from the limit hide off-by-one bugs, so do not rely on them alone.
- Only assert what the requirement states. If it gives a status code, assert the
  status code; do not assert exact error messages, response bodies or field
  values the requirement does not mention.
- Each test file is self-contained: its own imports and setup, no shared state,
  no network, no real files outside a tmp_path.
- Only import names that exist in the code shown to you.
- Use plain assert statements with clear values."""


def _project_context(project_id, requirement):
    """Build the prompt part that shows the LLM the project's files and relevant code."""
    files = "\n".join(f"- {p}" for p in list_python_files(project_dir(project_id)))
    chunks = retrieve(project_id, requirement["description"], CHUNKS_PER_REQ)
    return f"Project files:\n{files}\n\nMost relevant code:\n\n{format_chunks(chunks)}"


def validate_test(project_root, test):
    """Return None if the test is valid, or an error message saying what is wrong."""
    try:
        tree = ast.parse(test.code)
    except SyntaxError as e:
        return f"SyntaxError: {e}"

    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    if test.name not in names:
        return f"The file must define a function named {test.name}."

    ok, error = executor.collect_check(project_root, test.code)
    return None if ok else f"pytest --collect-only failed:\n{error}"


def repair_test(test, error, context, project_id=None):
    """Ask the LLM to fix a test, showing it the validation error."""
    answer = ask_structured(
        FixedTest, SYSTEM_PROMPT,
        f"{context}\n\nThis test file is invalid:\n```python\n{test.code}\n```\n\n"
        f"Error:\n{error}\n\nReturn the corrected file. Keep the function name {test.name}.",
        agent="designer", project_id=project_id,
    )
    return GeneratedTest(name=test.name, description=test.description, code=answer.code)


def design_tests_for(project_id, requirement, on_progress=print):
    """Generate, validate and save tests for one requirement. Returns how many were saved."""
    root = project_dir(project_id)
    context = _project_context(project_id, requirement)
    suite = ask_structured(
        TestSuite, SYSTEM_PROMPT,
        f"{context}\n\nRequirement {requirement['req_code']}: {requirement['description']}\n\n"
        "Write the tests.",
        agent="designer", project_id=project_id,
    )

    saved = 0
    for test in suite.tests:
        error = validate_test(root, test)
        attempt = 0
        while error and attempt < MAX_RETRIES:
            attempt += 1
            on_progress(f"{requirement['req_code']}: {test.name} invalid, retry {attempt}/{MAX_RETRIES}")
            test = repair_test(test, error, context, project_id)
            error = validate_test(root, test)

        if error:
            on_progress(f"{requirement['req_code']}: dropped {test.name} (still invalid)")
            continue
        db.add_test_case(requirement["id"], test.name, test.description, test.code)
        saved += 1
    return saved


def design_all_tests(project_id, on_progress=print):
    """Write tests for every non-ambiguous requirement that has none yet.

    Requirements left unchanged by a spec update keep their reviewed tests,
    so only new and changed requirements cost LLM calls (incremental runs).
    """
    total = 0
    for req in db.list_requirements(project_id):
        if req["is_ambiguous"]:
            on_progress(f"{req['req_code']}: skipped (ambiguous)")
            continue
        existing = db.count_tests_of_requirement(req["id"])
        if existing:
            on_progress(f"{req['req_code']}: unchanged, keeping its {existing} test(s)")
            continue
        count = design_tests_for(project_id, req, on_progress)
        on_progress(f"{req['req_code']}: {count} test(s) written")
        total += count
    return total
