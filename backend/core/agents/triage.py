"""Triage agent: decides why a test failed.

    real_bug     -> the code breaks the requirement; we draft a bug report
    broken_test  -> the test itself is wrong; we return a rewritten test
    env_issue    -> missing package, timeout, etc.; nothing to fix in code or test

WORKFLOW: step 6 (triage). Input: failed results from step 5. Output:
verdicts on those results; rewritten tests are sent back to step 5.
"""

from typing import Literal

from pydantic import BaseModel, Field

from core import db
from core.llm import ask_structured
from core.retrieve import format_chunks, retrieve


class TriageVerdict(BaseModel):
    """The LLM's verdict on one failed test."""
    verdict: Literal["real_bug", "broken_test", "env_issue"]
    explanation: str = Field(description="Two or three sentences explaining the verdict, citing the error.")
    bug_report: str = Field(default="", description="Only for real_bug: a markdown bug report with Title, Steps to reproduce, Expected, Actual, and Suspected location.")
    fixed_code: str = Field(default="", description="Only for broken_test: the complete corrected test file, same function name.")


SYSTEM_PROMPT = """You are a QA lead triaging failing automated tests.

Decide which one is true:
- real_bug: the test correctly checks the requirement and the application code
  does something different. The CODE is wrong.
- broken_test: the test is wrong: bad import, wrong URL, wrong setup, wrong
  assumption that the requirement does not state. The TEST is wrong.
- env_issue: the failure comes from the environment (missing package, timeout,
  database or network not available), not from the code or the test.

The requirement is the source of truth. If the requirement and the code disagree,
it is a real_bug, even if the test could be "fixed" by matching the code.
Look at the exact assertion that failed: if it checks something the requirement
does not state (an exact error message, a response body, an extra field), it is
a broken_test, and the fix is to remove or loosen that assertion.
Fill bug_report only for real_bug and fixed_code only for broken_test."""


def triage_failure(project_id, requirement, test_code, error):
    """Ask the LLM for a TriageVerdict on one failed test."""
    chunks = retrieve(project_id, requirement["description"], 5)
    prompt = (
        f"Requirement {requirement['req_code']}: {requirement['description']}\n\n"
        f"Test:\n```python\n{test_code}\n```\n\n"
        f"Error output:\n```\n{error or '(none)'}\n```\n\n"
        f"Relevant application code:\n\n{format_chunks(chunks)}"
    )
    return ask_structured(TriageVerdict, SYSTEM_PROMPT, prompt, agent="triage", project_id=project_id)


def triage_run(project_id, run_id, only_test_ids=None, on_progress=print):
    """Triage every failed/errored result of a run (or only the given tests).

    Saves each verdict, applies rewrites of broken tests to the database,
    and returns the ids of tests that were rewritten and should be re-run.
    """
    requirements = {r["id"]: r for r in db.list_requirements(project_id)}
    rewritten = []

    for res in db.list_results(run_id):
        if res["outcome"] not in ("failed", "error"):
            continue
        if only_test_ids is not None and res["test_case_id"] not in only_test_ids:
            continue

        req = requirements[res["requirement_id"]]
        verdict = triage_failure(project_id, req, res["test_code"], res["error_message"])
        db.set_verdict(res["id"], verdict.verdict, verdict.explanation,
                       verdict.bug_report or None)
        on_progress(f"{res['req_code']} {res['test_name']}: {verdict.verdict}")

        if verdict.verdict == "broken_test" and verdict.fixed_code.strip():
            db.update_test_case(res["test_case_id"], code=verdict.fixed_code)
            rewritten.append(res["test_case_id"])
    return rewritten
