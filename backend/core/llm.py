"""The one place that knows which LLM SmartQA uses.

Switching provider later (OpenAI, Anthropic, Ollama...) only means changing get_llm().

WORKFLOW: used by every LLM agent: the pipeline's analyst, designer and triage
(steps 2, 3, 6) and the AI Lab's spec assistant, fixer and chat assistant.
Every call is recorded in llm_calls for the usage dashboard.
"""

import os
from pathlib import Path
import time

from dotenv import load_dotenv

# Always read backend/.env, whichever folder SmartQA is started from.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Groq's free tier. Override with GROQ_MODEL in .env if you want another model.
DEFAULT_MODEL = "openai/gpt-oss-120b"


def get_llm(temperature=0):
    """Return a chat model; temperature 0 keeps answers as repeatable as possible."""
    from langchain_groq import ChatGroq  # imported here so non-LLM code loads fast

    if not os.environ.get("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY is missing: add it to backend/.env")
    return ChatGroq(
        model=os.environ.get("GROQ_MODEL", DEFAULT_MODEL),
        temperature=temperature,
        max_retries=6,  # the free tier rate-limits; the client waits and retries
    )


STRUCTURED_ATTEMPTS = 3  # tries before giving up on a malformed answer


def model_name():
    """Return the model id in use (GROQ_MODEL from .env, or the default)."""
    return os.environ.get("GROQ_MODEL", DEFAULT_MODEL)


def _record(agent, project_id, message, started, ok):
    """Save one call's token counts and latency for the usage dashboard.

    Tracking must never break the real work, so any error here is ignored.
    """
    usage = getattr(message, "usage_metadata", None) or {}
    try:
        from core import db
        db.add_llm_call(project_id, agent, model_name(),
                        usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                        int((time.monotonic() - started) * 1000), ok)
    except Exception:  # noqa: BLE001
        pass


def _is_fatal(error):
    """Errors that retrying here cannot fix (the client already retried 429s)."""
    text = str(error).lower()
    return "rate_limit" in text or "api_key" in text or "model_not_found" in text


def ask_structured(schema, system, user, agent="unknown", project_id=None):
    """Ask the LLM and get back an instance of the Pydantic class `schema`.

    LangChain turns the class into a tool definition, so the model must
    reply with JSON matching its fields; we receive a validated object.
    Models sometimes return broken JSON or skip the tool call, so a bad
    answer is retried a few times before the error is raised.
    Every attempt is recorded (agent, tokens, latency) for the usage dashboard.
    """
    llm = get_llm().with_structured_output(schema, include_raw=True)
    last_error = None
    for _ in range(STRUCTURED_ATTEMPTS):
        started = time.monotonic()
        try:
            out = llm.invoke([("system", system), ("user", user)])
        except Exception as e:  # noqa: BLE001 - malformed output, tool-call errors
            _record(agent, project_id, None, started, ok=False)
            if _is_fatal(e):
                raise
            last_error = e
            continue
        parsed = out.get("parsed")
        _record(agent, project_id, out.get("raw"), started, ok=parsed is not None)
        if parsed is not None:
            return parsed
        last_error = out.get("parsing_error") or ValueError("The model returned no structured answer")
    raise RuntimeError(f"LLM failed {STRUCTURED_ATTEMPTS} times: {last_error}") from last_error


def ask_text(system, messages, agent="unknown", project_id=None):
    """Ask the LLM for a free-text answer (used by the chat assistant).

    `messages` is a list of (role, text) pairs, role being "user" or "assistant".
    """
    started = time.monotonic()
    try:
        reply = get_llm().invoke([("system", system), *messages])
    except Exception:
        _record(agent, project_id, None, started, ok=False)
        raise
    _record(agent, project_id, reply, started, ok=bool(reply.content))
    return reply.content
