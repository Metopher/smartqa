"""Requirement Analyst agent: spec text -> clean list of testable requirements.

WORKFLOW: step 2 (analyze). Input: the project's spec. Output: rows in
the requirements table, used by step 3.
"""

from pydantic import BaseModel, Field

from core import db
from core.llm import ask_structured


class Requirement(BaseModel):
    """One requirement as the LLM must return it."""
    req_code: str = Field(description="The id used in the spec, e.g. 'REQ-5'. Invent REQ-<n> if the spec has none.")
    description: str = Field(description="The requirement restated as one precise, testable sentence.")
    is_ambiguous: bool = Field(description="True if it cannot be checked by an automated test as written (e.g. 'should be fast').")
    notes: str = Field(default="", description="If ambiguous: why, and what would make it testable. Otherwise empty.")
    source_text: str = Field(description="The exact sentence(s) of the spec this requirement comes from, copied word for word.")


class RequirementList(BaseModel):
    """The full answer: every requirement found in the spec."""
    requirements: list[Requirement]


SYSTEM_PROMPT = """You are a senior QA analyst. You read software specifications and
extract every requirement as a separate, testable statement.

Rules:
- Keep the spec's own ids (REQ-1, REQ-2...). Do not merge or skip requirements.
- Restate each one precisely: inputs, expected output, status codes, error cases.
- Do not invent behaviour the spec does not describe.
- In source_text, copy the spec's own words for the requirement exactly
  (without the id prefix), so changes to the spec can be detected later.
- Flag a requirement as ambiguous when no automated test could check it as
  written (subjective words like fast, easy, nice, user-friendly; no threshold)."""


def extract_requirements(spec, project_id=None):
    """Ask the LLM to turn a spec document into a list of Requirement objects."""
    answer = ask_structured(RequirementList, SYSTEM_PROMPT, f"Specification:\n\n{spec}",
                            agent="analyst", project_id=project_id)
    return answer.requirements


def normalize(text):
    """Lower-case and collapse whitespace, so formatting changes don't count as edits."""
    return " ".join((text or "").lower().split())


def diff_requirements(old_rows, new_reqs):
    """Match freshly extracted requirements against the ones already stored.

    Matching uses the spec's own words (source_text), not the LLM's restated
    description: the restatement can vary between runs, and embeddings would
    miss small but important edits such as "400" becoming "409".

      unchanged  same source text as a stored requirement -> keep it and its tests
      changed    same req_code but different source text  -> update it, drop its tests
      new        no match                                 -> insert it
      removed    stored requirement with no match         -> delete it

    Returns a list of (action, new_req, old_row) tuples.
    """
    by_source = {normalize(r["source_text"]): r for r in old_rows if r["source_text"]}
    by_code = {r["req_code"]: r for r in old_rows}
    used = set()
    plan = []

    for req in new_reqs:
        match = by_source.get(normalize(req.source_text))
        if match and match["id"] not in used:
            plan.append(("unchanged", req, match))
            used.add(match["id"])
            continue
        match = by_code.get(req.req_code)
        if match and match["id"] not in used:
            plan.append(("changed", req, match))
            used.add(match["id"])
        else:
            plan.append(("new", req, None))

    for row in old_rows:
        if row["id"] not in used:
            plan.append(("removed", None, row))
    return plan


def analyze_project(project_id, fresh=False):
    """Extract requirements from the project's spec and sync them with the database.

    fresh=True throws away all requirements and tests first (full regeneration).
    Otherwise the spec diff keeps unchanged requirements and their reviewed tests.
    Returns {"new": [...], "changed": [...], "unchanged": [...], "removed": [...]}
    with requirement codes, for the progress log and the UI.
    """
    project = db.get_project(project_id)
    new_reqs = extract_requirements(project["spec"] or "", project_id)
    if fresh:
        db.delete_requirements(project_id)

    summary = {"new": [], "changed": [], "unchanged": [], "removed": []}
    for action, req, old in diff_requirements(db.list_requirements(project_id), new_reqs):
        if action == "removed":
            db.delete_requirement(old["id"])
            summary["removed"].append(old["req_code"])
            continue
        fields = (req.req_code, req.description, req.is_ambiguous, req.notes or None, req.source_text)
        if action == "new":
            db.add_requirement(project_id, *fields, change_status="new")
        elif action == "changed":
            db.update_requirement(old["id"], *fields, change_status="changed")
            db.delete_tests_of_requirement(old["id"])
        else:  # unchanged: keep the stored description so its tests still match it
            db.update_requirement(old["id"], req.req_code, old["description"], old["is_ambiguous"],
                                  old["notes"], old["source_text"], "unchanged")
        summary[action].append(req.req_code)
    return summary
