"""RAG lookup: find the code chunks most related to a piece of text.

WORKFLOW: the "R" in RAG. Used in step 3 (designer) and step 6 (triage)
to show the LLM only the code that matters for one requirement.
"""

from core import db
from core.ingest import embed_query


def retrieve(project_id, query, limit=5):
    """Return the `limit` code chunks of a project closest in meaning to `query`.

    Each result is a dict with file_path, start_line, end_line, content
    and distance (0 = identical, 2 = opposite).
    """
    return db.search_chunks(project_id, embed_query(query), limit)


MAX_CHUNK_CHARS = 4000   # a huge function is cut, so one chunk can't flood the prompt


def format_chunks(chunks):
    """Render retrieved chunks as one text block to paste into an LLM prompt."""
    parts = []
    for c in chunks:
        content = c["content"]
        if len(content) > MAX_CHUNK_CHARS:
            content = content[:MAX_CHUNK_CHARS] + "\n# ... (rest of this code cut for length)"
        parts.append(
            f"### {c['file_path']} (lines {c['start_line']}-{c['end_line']})\n"
            f"```python\n{content}\n```"
        )
    return "\n\n".join(parts)
