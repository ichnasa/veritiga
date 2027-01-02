"""Shared LLM and Langfuse callback helpers for the AI modules.

Centralizes the LangChain `ChatOpenAI` client for the OpenCode API and the
Langfuse callback handler so `extractor.py` and `agent.py` share one
configuration source. `deterministic.py` stays pure Python and never
touches anything in this module.
"""

import json
import os

import httpx
from langchain_openai import ChatOpenAI
from langfuse.langchain import CallbackHandler


class _ToolExtraContentTransport(httpx.HTTPTransport):
    """Round-trip provider tool_call ``extra_content`` across ChatOpenAI turns.

    Gemini 3.x models on Google's OpenAI-compatible endpoint require
    ``extra_content.google.thought_signature`` to be sent back on every
    assistant ``tool_calls`` entry in multi-turn tool loops, which
    ``langchain_openai.ChatOpenAI`` otherwise strips.
    """

    def __init__(self, max_entries: int = 256) -> None:
        super().__init__()
        self._cache: dict[str, dict] = {}
        self._max_entries = max_entries

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (
            request.method == "POST"
            and request.url.path.endswith("/chat/completions")
            and self._cache
            and request.content
        ):
            try:
                payload = json.loads(request.content)
                modified = False
                for msg in payload.get("messages", []):
                    if msg.get("role") == "assistant":
                        for tc in msg.get("tool_calls") or []:
                            extra = self._cache.get(tc.get("id", ""))
                            if extra and "extra_content" not in tc:
                                tc["extra_content"] = extra
                                modified = True
                if modified:
                    body = json.dumps(payload).encode("utf-8")
                    headers = dict(request.headers)
                    headers["content-length"] = str(len(body))
                    request = httpx.Request(
                        method=request.method,
                        url=request.url,
                        headers=headers,
                        content=body,
                    )
            except Exception:
                pass

        response = super().handle_request(request)
        if response.status_code == 200 and request.url.path.endswith("/chat/completions"):
            raw = response.read()
            try:
                data = json.loads(raw)
                for choice in data.get("choices", []):
                    for tc in (choice.get("message") or {}).get("tool_calls") or []:
                        tc_id = tc.get("id")
                        extra = tc.get("extra_content")
                        if tc_id and extra:
                            if len(self._cache) >= self._max_entries:
                                self._cache.pop(next(iter(self._cache)))
                            self._cache[tc_id] = extra
            except Exception:
                pass
            headers = [
                (k, v)
                for k, v in response.headers.multi_items()
                if k.lower() not in ("content-encoding", "content-length")
            ]
            return httpx.Response(
                status_code=response.status_code,
                headers=headers,
                content=raw,
                request=request,
            )
        return response


def get_llm_config() -> tuple[str | None, str | None, str | None]:
    """Return ``(api_key, base_url, model)`` from ``LLM_*`` (or legacy ``OPENCODE_*``)."""
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENCODE_API_KEY")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENCODE_BASE_URL")
    model = os.getenv("LLM_MODEL") or os.getenv("OPENCODE_MODEL")
    return api_key, base_url, model


def get_llm(timeout: float = 25.0, max_retries: int = 1) -> ChatOpenAI:
    """ChatOpenAI pointed at the configured OpenAI-compatible API (temperature 0)."""
    api_key, base_url, model = get_llm_config()
    base_url = base_url or ""
    reasoning_effort = os.getenv("LLM_REASONING_EFFORT") or None
    default_headers = (
        {"x-opencode-session": "veritiga-session"}
        if "opencode.ai" in base_url
        else None
    )
    return ChatOpenAI(
        api_key=api_key,
        base_url=base_url,
        model=model,
        temperature=0,
        timeout=timeout,
        max_retries=max_retries,
        reasoning_effort=reasoning_effort,
        default_headers=default_headers,
        http_client=httpx.Client(
            transport=_ToolExtraContentTransport(),
            timeout=timeout,
        ),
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
