"""Requirement Analyst agent: spec text -> clean list of testable requirements."""

from pydantic import BaseModel, Field

from core import db
from core.llm import ask_structured


class Requirement(BaseModel):
    """One requirement as the LLM must return it."""
    req_code: str = Field(description="The id used in the spec, e.g. 'REQ-5'. Invent REQ-<n> if the spec has none.")
    description: str = Field(description="The requirement restated as one precise, testable sentence.")
    is_ambiguous: bool = Field(description="True if it cannot be checked by an automated test as written (e.g. 'should be fast').")
    notes: str = Field(default="", description="If ambiguous: why, and what would make it testable. Otherwise empty.")


class RequirementList(BaseModel):
    """The full answer: every requirement found in the spec."""
    requirements: list[Requirement]


SYSTEM_PROMPT = """You are a senior QA analyst. You read software specifications and
extract every requirement as a separate, testable statement.

Rules:
- Keep the spec's own ids (REQ-1, REQ-2...). Do not merge or skip requirements.
- Restate each one precisely: inputs, expected output, status codes, error cases.
- Do not invent behaviour the spec does not describe.
- Flag a requirement as ambiguous when no automated test could check it as
  written (subjective words like fast, easy, nice, user-friendly; no threshold)."""


def extract_requirements(spec):
    """Ask the LLM to turn a spec document into a list of Requirement objects."""
    answer = ask_structured(RequirementList, SYSTEM_PROMPT, f"Specification:\n\n{spec}")
    return answer.requirements


def analyze_project(project_id):
    """Extract requirements from the project's spec and save them (replacing old ones).

    Returns the saved rows from the database.
    """
    project = db.get_project(project_id)
    requirements = extract_requirements(project["spec"] or "")

    db.delete_requirements(project_id)
    for req in requirements:
        db.add_requirement(project_id, req.req_code, req.description,
                           req.is_ambiguous, req.notes or None)
    return db.list_requirements(project_id)
