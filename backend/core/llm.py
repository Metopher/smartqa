"""The one place that knows which LLM SmartQA uses.

Switching provider later (OpenAI, Anthropic, Ollama...) only means changing get_llm().
"""

import os

from dotenv import load_dotenv

load_dotenv()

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


def ask_structured(schema, system, user):
    """Ask the LLM and get back an instance of the Pydantic class `schema`.

    LangChain turns the class into a tool definition, so the model must
    reply with JSON matching its fields; we receive a validated object.
    """
    llm = get_llm().with_structured_output(schema)
    return llm.invoke([("system", system), ("user", user)])
