"""Ask SmartQA (AI Lab): a chat assistant that answers questions about a project.

Examples: "Why did REQ-6 fail?", "Where is the withdrawal logic?",
"Which requirements are not covered?", "What would break if I change deposit()?"

It is retrieval-augmented: every question pulls the most relevant code chunks
(pgvector) plus the latest run's traceability matrix, and the model must answer
only from that context and cite code as file:line, or say it doesn't know.

WORKFLOW: AI Lab, any time after the code is ingested. Input: a question.
Output: an answer stored with the question in chat_messages.
"""

from core import db
from core.agents import coverage
from core.llm import ask_text
from core.retrieve import retrieve

HISTORY_TURNS = 6          # earlier messages sent along, so follow-up questions work
RESULTS_BUDGET_CHARS = 5_000
CHUNK_CHARS = 2_500

SYSTEM_PROMPT = """You are SmartQA's assistant. You answer questions about one software
project: its code, its requirements, and the results of its generated tests.

Rules:
- Use ONLY the context given with the question. If it does not contain the answer,
  say so and suggest what to look at.
- Cite code as file:line (for example bank/accounts.py:31) whenever you refer to it.
- Refer to requirements by their code (REQ-6) and to tests by name.
- Be concise: a short paragraph or a few "-" bullets. Plain text only: no markdown
  tables, headings or bold, because the chat shows text as it is."""


def _results_context(project_id):
    """Summarise the latest run as text: one line per requirement and failing test."""
    run = db.latest_run(project_id)
    if not run:
        reqs = db.list_requirements(project_id)
        return "No run yet. Requirements:\n" + "\n".join(
            f"{r['req_code']}: {r['description']}" for r in reqs) if reqs else "No run yet."
    lines = [f"Latest run {run['id']} ({run['status']}):"]
    for row in coverage.build_matrix(project_id, run["id"]):
        passed = sum(t["outcome"] == "passed" for t in row["tests"])
        lines.append(f"{row['req_code']} [{row['status']}] {row['description']} "
                     f"({passed}/{len(row['tests'])} tests passed)")
        for t in row["tests"]:
            if t["outcome"] in ("failed", "error"):
                lines.append(f"  - {t['name']} {t['outcome']}, verdict {t['verdict'] or '-'}: "
                             f"{(t['explanation'] or '')[:300]}")
    return "\n".join(lines)[:RESULTS_BUDGET_CHARS]


def build_context(project_id, question):
    """Return (context text, list of cited sources) for one question."""
    chunks = retrieve(project_id, question, limit=6)
    code = "\n\n".join(
        f"### {c['file_path']}:{c['start_line']}-{c['end_line']}\n```python\n{c['content'][:CHUNK_CHARS]}\n```"
        for c in chunks)
    sources = [f"{c['file_path']}:{c['start_line']}-{c['end_line']}" for c in chunks]
    return f"Test results:\n{_results_context(project_id)}\n\nRelevant code:\n{code}", sources


def ask(project_id, question):
    """Answer a question about the project and save both sides of the exchange."""
    history = [(m["role"], m["content"]) for m in db.list_chat_messages(project_id, HISTORY_TURNS)]
    context, sources = build_context(project_id, question)
    answer = ask_text(SYSTEM_PROMPT, history + [("user", f"{context}\n\nQuestion: {question}")],
                      agent="assistant", project_id=project_id)
    db.add_chat_message(project_id, "user", question)
    db.add_chat_message(project_id, "assistant", answer)
    return {"answer": answer, "sources": sources}
