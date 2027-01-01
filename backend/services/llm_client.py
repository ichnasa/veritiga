"""Shared LLM and Langfuse callback helpers for the AI modules.

Centralizes the LangChain `ChatOpenAI` client for the OpenCode API and the
Langfuse callback handler so `extractor.py` and `agent.py` share one
configuration source. `deterministic.py` stays pure Python and never
touches anything in this module.
"""

import os

from langchain_openai import ChatOpenAI
from langfuse.langchain import CallbackHandler


def get_llm() -> ChatOpenAI:
    """ChatOpenAI pointed at the OpenCode API (temperature 0)."""
    return ChatOpenAI(
        api_key=os.getenv("OPENCODE_API_KEY"),
        base_url=os.getenv("OPENCODE_BASE_URL"),
        model=os.getenv("OPENCODE_MODEL"),
        temperature=0,
    )


def get_langfuse_handler(bundle_id: str, path_tag: str) -> CallbackHandler | None:
    """LangChain callback handler that records runs to Langfuse.

    Returns ``None`` when either Langfuse key is missing so the pipeline
    degrades gracefully without telemetry.

    Note: since Langfuse v5 (OTLP-only ingestion — Cloud shut down the v3
    REST API on 2026-11-16), the handler constructor no longer accepts
    ``session_id``/``tags``. Trace-level fields flow from the surrounding
    observed pipeline instead: ``main.py`` sets ``session.id`` and
    ``langfuse.trace.tags`` (``path:deterministic`` / ``path:agentic``) via
    ``propagate_attributes`` before any run this handler records. The
    arguments are kept for call-site compatibility with that contract.
    """
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    return CallbackHandler()
