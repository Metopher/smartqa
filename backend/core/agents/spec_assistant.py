"""Spec Assistant agent (AI Lab): improves the spec before tests are written.

Two jobs, both read-only suggestions that the user accepts or ignores in the UI:

    find_missing_requirements  reads the code and lists behaviour the spec never
                               mentions (e.g. "deposit to an unknown account
                               returns 404"), so it can be added and tested
    rewrite_ambiguous          turns vague requirements ("should be fast") into
                               testable ones ("responds in under 200 ms")

WORKFLOW: AI Lab, used before a run. Input: the project's code chunks and its
requirements from the last run. Output: suggestions shown on the Spec page.
"""

from pydantic import BaseModel, Field

from core import db
from core.llm import ask_structured

CODE_BUDGET_CHARS = 14_000   # how much code fits in one prompt (free-tier token limits)


class MissingRequirement(BaseModel):
    """Behaviour the code implements that no requirement covers."""
    description: str = Field(description="A precise, testable requirement sentence, in the spec's style.")
    reason: str = Field(description="One sentence: why this matters / what could break untested.")
    evidence: str = Field(description="Where in the code this behaviour lives, as file:line.")


class MissingRequirements(BaseModel):
    """The LLM's answer for the gap finder."""
    suggestions: list[MissingRequirement]


class Rewrite(BaseModel):
    """A testable replacement for one ambiguous requirement."""
    req_code: str
    testable_version: str = Field(description="The requirement rewritten with measurable, checkable criteria.")
    assumptions: str = Field(description="The numbers or choices you assumed, for the user to confirm.")


class Rewrites(BaseModel):
    """The LLM's answer for the ambiguity rewriter."""
    rewrites: list[Rewrite]


GAP_PROMPT = """You are a senior QA analyst reviewing a specification against the code.
List behaviour that the CODE clearly implements but that NO existing requirement covers:
error cases, status codes, validation rules, edge cases, side effects.

Rules:
- Only suggest behaviour you can point to in the code shown (give file:line evidence).
- Do not repeat or rephrase existing requirements.
- Never describe behaviour that CONTRADICTS an existing requirement: that is a bug
  for the tests to catch, not a missing requirement. Skip it.
- Write each suggestion as one precise, testable sentence.
- Suggest at most 6, most important first. Return an empty list if nothing is missing."""

REWRITE_PROMPT = """You are a senior QA analyst. Rewrite vague requirements into testable ones.
Replace subjective words (fast, easy, many users, pleasant) with measurable criteria a
pytest test or a simple script could check. Keep the original intent. State any numbers
you had to assume so a human can confirm them."""


def _code_sample(project_id):
    """Pick the project's code chunks (non-test files first) up to the prompt budget."""
    with db.get_conn() as conn:
        chunks = conn.execute(
            """SELECT file_path, start_line, end_line, content FROM code_chunks
               WHERE project_id = %s
               ORDER BY (file_path ILIKE '%%test%%'), file_path, start_line""",
            (project_id,),
        ).fetchall()
    parts, used = [], 0
    for c in chunks:
        if "test" in c["file_path"].lower():
            continue                       # the gap finder looks at product code only
        block = f"### {c['file_path']}:{c['start_line']}-{c['end_line']}\n{c['content']}\n"
        if used + len(block) > CODE_BUDGET_CHARS:
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)


def find_missing_requirements(project_id):
    """Ask the LLM which behaviour in the code is not covered by any requirement."""
    project = db.get_project(project_id)
    reqs = db.list_requirements(project_id)
    known = "\n".join(f"{r['req_code']}: {r['description']}" for r in reqs) or project["spec"] or "(none)"
    answer = ask_structured(
        MissingRequirements, GAP_PROMPT,
        f"Existing requirements:\n{known}\n\nCode:\n{_code_sample(project_id)}",
        agent="spec_assistant", project_id=project_id,
    )
    return [s.model_dump() for s in answer.suggestions]


def rewrite_ambiguous(project_id):
    """Ask the LLM for testable versions of the requirements flagged as ambiguous."""
    vague = [r for r in db.list_requirements(project_id) if r["is_ambiguous"]]
    if not vague:
        return []
    listing = "\n".join(f"{r['req_code']}: {r['source_text'] or r['description']} "
                        f"(analyst note: {r['notes'] or '-'})" for r in vague)
    answer = ask_structured(Rewrites, REWRITE_PROMPT, f"Ambiguous requirements:\n{listing}",
                            agent="spec_assistant", project_id=project_id)
    sources = {r["req_code"]: r["source_text"] for r in vague}
    return [{**rw.model_dump(), "source_text": sources.get(rw.req_code)} for rw in answer.rewrites]


def review_spec(project_id):
    """Run both checks and return {"missing": [...], "rewrites": [...]} for the UI."""
    return {"missing": find_missing_requirements(project_id),
            "rewrites": rewrite_ambiguous(project_id)}
