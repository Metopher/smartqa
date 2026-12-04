"""Fixer agent (AI Lab): proposes a patch for a real bug and PROVES it works.

    1. Ask the LLM for a minimal fix as exact search/replace edits.
    2. Apply the edits to a throwaway copy of the project (never the original).
    3. Re-run every approved test in that copy with the project's venv.
    4. The fix is "verified" only if the failing test now passes AND no test
       that passed before now fails. Otherwise the LLM gets the outcome as
       feedback and tries once more.

The result is a unified diff the user can review and apply to their own repo.

WORKFLOW: AI Lab, after a run. Input: a result triaged as real_bug (step 6).
Output: a row in the fixes table, shown under that test on the results page.
"""

import difflib
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field

from core import db, executor
from core.ingest import project_dir
from core.llm import ask_structured
from core.retrieve import retrieve

MAX_ATTEMPTS = 2            # LLM tries (the second one sees why the first failed)
FILES_BUDGET_CHARS = 16_000  # how much source code goes into the prompt


class CodeEdit(BaseModel):
    """One exact text replacement in one file."""
    file_path: str = Field(description="Path of the file to change, relative to the project root, as shown.")
    search: str = Field(description="Code copied EXACTLY from the file (same indentation), unique in that file. Keep it short: the lines to change plus a little context.")
    replace: str = Field(description="The new code that replaces `search`.")


class ProposedFix(BaseModel):
    """The LLM's answer: why the bug happens and the edits that fix it."""
    explanation: str = Field(description="Two or three sentences: the root cause and what the fix changes.")
    edits: list[CodeEdit]


class EditError(Exception):
    """A proposed edit cannot be applied (file missing, text not found or not unique)."""


SYSTEM_PROMPT = """You are a senior Python developer fixing a confirmed bug.
A test that faithfully checks a requirement fails because the APPLICATION CODE is wrong.

Rules:
- Change application code only. Never change, weaken or delete tests.
- Make the smallest change that makes the code meet the requirement.
- Each edit's `search` text must be copied character for character from the file
  shown, including indentation, and must appear exactly once in that file.
- Do not reformat or rename unrelated code."""


def _relevant_files(project_id, result):
    """Return {relative path: full text} of the files most related to the bug."""
    root = project_dir(project_id)
    query = f"{result['requirement']}\n{result['bug_report'] or result['explanation'] or ''}"
    files, used = {}, 0
    for chunk in retrieve(project_id, query, limit=8):
        path = chunk["file_path"]
        if path in files or "test" in Path(path).name.lower():
            continue
        text = (root / path).read_text(encoding="utf-8", errors="replace")
        if used + len(text) > FILES_BUDGET_CHARS and files:
            break
        files[path] = text
        used += len(text)
    return files


def propose_fix(project_id, result, files, feedback=None):
    """Ask the LLM for a ProposedFix, optionally telling it why its last try failed."""
    sources = "\n\n".join(f"### {path}\n```python\n{text}\n```" for path, text in files.items())
    prompt = (
        f"Requirement {result['req_code']}: {result['requirement']}\n\n"
        f"Bug report:\n{result['bug_report'] or result['explanation'] or '(none)'}\n\n"
        f"Failing test:\n```python\n{result['test_code']}\n```\n\n"
        f"Error:\n```\n{(result['error_message'] or '')[-2000:]}\n```\n\n"
        f"Application files:\n\n{sources}"
    )
    if feedback:
        prompt += f"\n\nYour previous attempt did not work:\n{feedback}\nPropose a corrected fix."
    return ask_structured(ProposedFix, SYSTEM_PROMPT, prompt, agent="fixer", project_id=project_id)


def apply_edits(root, edits):
    """Apply search/replace edits to files under `root`; return the unified diff.

    Raises EditError if a file is outside the project or missing, or if a
    search text is not found exactly once (an ambiguous edit is never guessed).
    """
    root = Path(root).resolve()
    originals, changed = {}, {}
    for edit in edits:
        path = (root / edit.file_path).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise EditError(f"{edit.file_path}: no such file in the project")
        text = changed.get(path) or path.read_text(encoding="utf-8")
        originals.setdefault(path, text)
        count = text.count(edit.search)
        if count != 1:
            raise EditError(f"{edit.file_path}: the search text was found {count} times (must be exactly once):\n{edit.search}")
        changed[path] = text.replace(edit.search, edit.replace)

    diff = []
    for path, new_text in changed.items():
        rel = path.relative_to(root)
        path.write_text(new_text, encoding="utf-8")
        diff.extend(difflib.unified_diff(
            originals[path].splitlines(keepends=True), new_text.splitlines(keepends=True),
            fromfile=f"a/{rel}", tofile=f"b/{rel}"))
    if not diff:
        raise EditError("The edits do not change anything")
    return "".join(diff)


def fix_and_verify(result_id, on_progress=print):
    """Propose a fix for one failed result, verify it in a copy, save and return it."""
    result = db.get_result(result_id)
    if result is None or result["outcome"] not in ("failed", "error"):
        raise ValueError("Only failed tests can be fixed")
    project_id = result["project_id"]
    root = project_dir(project_id)
    tests = db.list_test_cases(project_id, status="approved")
    names = {t["id"]: t["name"] for t in tests}

    # Baseline: today's outcomes on the UNPATCHED code, in today's environment.
    # Comparing against old stored results could blame the patch for an
    # environment problem; a baseline where nothing passes means the
    # environment, not the code, is broken.
    ok, log = executor.ensure_env(root)
    if not ok:
        raise ValueError(f"The project's test environment could not be prepared:\n{log[-800:]}")
    baseline = executor.run_tests(root, tests)
    if not any(outcome == "passed" for outcome, _ in baseline.values()):
        sample = next(iter(baseline.values()))[1] or ""
        raise ValueError(f"No test passes even without a patch, so a fix cannot be verified:\n{sample[-600:]}")
    before = {tid: outcome for tid, (outcome, _) in baseline.items()}
    files = _relevant_files(project_id, result)

    feedback, last_error, best = None, None, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        on_progress(f"Asking the fixer (attempt {attempt}/{MAX_ATTEMPTS})...")
        proposal = propose_fix(project_id, result, files, feedback)
        with tempfile.TemporaryDirectory() as tmp:
            copy = executor.copy_project(root, Path(tmp) / "project")
            try:
                diff = apply_edits(copy, proposal.edits)
            except EditError as e:
                feedback = last_error = f"The patch could not be applied: {e}"
                continue
            on_progress("Patch applied to a copy; re-running every approved test...")
            after = executor.run_tests(copy, tests, python=executor.venv_python(root))

        target_outcome, target_error = after.get(result["test_case_id"], ("error", "not run"))
        regressions = [names[tid] for tid, (outcome, _) in after.items()
                       if before.get(tid) == "passed" and outcome != "passed"]
        passed = sum(1 for outcome, _ in after.values() if outcome == "passed")
        best = (proposal.explanation, diff, target_outcome == "passed", passed,
                len(after) - passed, ", ".join(regressions) or None)
        if target_outcome == "passed" and not regressions:
            return db.add_fix(result_id, *best, True)            # verified
        feedback = (f"The target test is still {target_outcome}:\n{(target_error or '')[-1500:]}\n"
                    f"Tests that passed before and fail now: {', '.join(regressions) or 'none'}")

    if best:                                                     # applied, but not verified
        return db.add_fix(result_id, *best, False)
    raise ValueError(f"No applicable patch after {MAX_ATTEMPTS} attempts. {last_error}")
