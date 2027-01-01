"""Document extractor for PO / GRN / Invoice (AI-1: D-03).

Two paths:

- Structured JSON fast path — documents already stored as dictionaries
  (seeded benchmark data, or uploads that decoded as JSON) are normalized
  and validated with ``ExtractedDocument`` without any LLM call.
- Raw upload path — PDFs and images are sent to the OpenCode API via
  LangChain (``ChatOpenAI.with_structured_output(ExtractedDocument)``,
  function-calling method) as in-memory base64 payloads; LangChain parses
  and Pydantic validates the reply. Uploaded bytes are never written to
  disk. When a Langfuse handler is supplied, the generation is recorded to
  Langfuse via the handler in ``config["callbacks"]``.

Every successful call returns an ``ExtractedDocument.model_dump()`` dict, so
``deterministic.run_deterministic_check`` and ``main.py`` consume one shape.
"""

import base64
import json
import logging
import os
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, ValidationError

from .llm_client import get_llm

logger = logging.getLogger(__name__)

DOC_TYPES = ("PO", "GRN", "INVOICE")

# Aliases used by benchmark/seeded documents ("item"/"unit_price") mapped to
# the canonical ExtractedItem fields.
_ITEM_ALIASES = {
    "item": "item_name",
    "name": "item_name",
    "description": "item_name",
    "unit_price": "unit_price_idr",
    "price": "unit_price_idr",
}

_SYSTEM_PROMPT = """You are a document data extraction engine for accounts payable.
Extract the attached {doc_type} document into the ExtractedDocument schema
by calling the provided tool with the extracted values:

{{
  "doc_type": "{doc_type}",
  "doc_number": "<document number as printed, empty string if absent>",
  "vendor_name": "<vendor/supplier name, empty string if absent>",
  "po_reference": "<referenced PO number if visible on a GRN or invoice, else null>",
  "items": [
    {{
      "line_no": <1-based integer line number>,
      "item_name": "<item description exactly as printed>",
      "qty": <numeric quantity>,
      "uom": "<unit of measure as printed>",
      "unit_price_idr": <integer unit price in IDR; 0 for GRN lines>,
      "line_total_idr": <integer line total in IDR; 0 for GRN lines>
    }}
  ],
  "total_idr": <integer grand total in IDR as printed>,
  "notes": "<any payment terms or notes, else null>",
  "confidence_score": <your extraction confidence between 0 and 1>
}}

Rules:
- Amounts are integers (no decimals, no thousand separators).
- Keep names and units verbatim, including casing; do not translate.
- GRN documents carry no prices: use 0 for unit_price_idr and line_total_idr.
- If a field is not present in the document, use the empty string, 0, or null
  as defined above — never invent values."""


class ExtractedItem(BaseModel):
    """One document line. GRN lines carry no pricing (defaults to 0)."""

    model_config = ConfigDict(extra="ignore")

    line_no: int
    item_name: str = ""
    qty: float = 0.0
    uom: str = ""
    unit_price_idr: int = 0
    line_total_idr: int = 0


class ExtractedDocument(BaseModel):
    model_config = ConfigDict(extra="ignore")

    doc_type: str
    doc_number: str = ""
    vendor_name: str = ""
    po_reference: str | None = None
    items: list[ExtractedItem] = []
    total_idr: int = 0
    notes: str | None = None
    confidence_score: float = 1.0


class ExtractionError(RuntimeError):
    """Raised when a document cannot be extracted or validated."""


# --------------------------------------------------------------------------- #
# Normalization (pure, no I/O)
# --------------------------------------------------------------------------- #

def _normalize_items(raw_items: Any) -> list[dict]:
    items: list[dict] = []
    for position, source in enumerate(raw_items or [], start=1):
        if not isinstance(source, dict):
            continue
        item = dict(source)
        for alias, canonical in _ITEM_ALIASES.items():
            if alias in item and canonical not in item:
                item[canonical] = item.pop(alias)
        item.setdefault("line_no", position)
        items.append(item)
    return items


def _normalize_payload(doc_type: str, payload: dict) -> dict:
    """Map a raw JSON dict onto the ExtractedDocument field names."""
    doc = dict(payload)
    doc["doc_type"] = doc_type
    doc["items"] = _normalize_items(doc.get("items"))
    for item in doc["items"]:
        if "line_total_idr" not in item:
            item["line_total_idr"] = round(item.get("qty", 0) * item.get("unit_price_idr", 0))
    if not doc.get("total_idr"):
        doc["total_idr"] = sum(item.get("line_total_idr", 0) for item in doc["items"])
    doc.setdefault("doc_number", "")
    doc.setdefault("vendor_name", "")
    return doc


def _validate(doc_type: str, candidate: dict) -> dict:
    """Validate against ExtractedDocument and return model_dump()."""
    try:
        model = ExtractedDocument.model_validate(candidate)
    except ValidationError as exc:
        raise ExtractionError(
            f"{doc_type} document failed schema validation: {exc}"
        ) from exc
    if model.doc_type != doc_type:
        model = model.model_copy(update={"doc_type": doc_type})
    return model.model_dump()


# --------------------------------------------------------------------------- #
# OpenCode (OpenAI-compatible) extraction path
# --------------------------------------------------------------------------- #

_PDF_MAGIC = b"%PDF"
_IMAGE_MAGIC = (b"\x89PNG", b"\xff\xd8\xff")


def _looks_like_image(raw: bytes) -> bool:
    return any(raw.startswith(magic) for magic in _IMAGE_MAGIC)


def _content_block(raw: bytes, filename: str | None, content_type: str | None) -> dict:
    """Build the LangChain multimodal content block for the raw payload."""
    encoded = base64.b64encode(raw).decode("ascii")
    if (content_type or "").startswith("image/") or _looks_like_image(raw):
        return {
            "type": "image",
            "source_type": "base64",
            "data": encoded,
            "mime_type": content_type or "image/png",
        }
    mime = content_type or ("application/pdf" if raw.startswith(_PDF_MAGIC) else "application/octet-stream")
    return {
        "type": "file",
        "source_type": "base64",
        "data": encoded,
        "mime_type": mime,
    }


def _extract_with_opencode(
    doc_type: str,
    raw: bytes,
    filename: str | None,
    content_type: str | None,
    handler: Any | None,
) -> dict:
    api_key = os.environ.get("OPENCODE_API_KEY", "")
    base_url = os.environ.get("OPENCODE_BASE_URL", "")
    model = os.environ.get("OPENCODE_MODEL", "")
    if not api_key or not base_url or not model:
        raise ExtractionError(
            "OPENCODE_API_KEY / OPENCODE_BASE_URL / OPENCODE_MODEL are not "
            "configured — raw document extraction requires the OpenCode API."
        )

    messages = [
        SystemMessage(content=_SYSTEM_PROMPT.format(doc_type=doc_type)),
        HumanMessage(content=[
            {
                "type": "text",
                "text": f"Extract this {doc_type} document.",
            },
            _content_block(raw, filename, content_type),
        ]),
    ]
    # Function calling keeps the request OpenAI-compatible across providers
    # (the json_schema method needs newer response-format support).
    structured_llm = get_llm().with_structured_output(
        ExtractedDocument, method="function_calling"
    )
    config: dict[str, Any] = {"callbacks": [handler]} if handler is not None else {}
    try:
        result = structured_llm.invoke(messages, config=config)
    except Exception as exc:
        raise ExtractionError(f"OpenCode extraction for {doc_type} failed: {exc}") from exc

    if not isinstance(result, ExtractedDocument):
        raise ExtractionError(
            f"OpenCode extraction for {doc_type} returned an unexpected result."
        )
    if result.doc_type != doc_type:
        result = result.model_copy(update={"doc_type": doc_type})
    return result.model_dump()


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def extract_document(
    doc_type: str,
    content: bytes | dict,
    filename: str | None = None,
    content_type: str | None = None,
    handler: Any | None = None,
) -> dict:
    """Extract one document into the strict ExtractedDocument shape.

    - ``dict`` content (seeded benchmark docs, parsed JSON uploads, or raw
      upload wrappers) takes the no-LLM fast path whenever possible.
    - ``bytes`` content that is not parseable JSON is sent to the OpenCode
      API. Bytes never touch the disk. ``handler`` (a Langfuse
      ``CallbackHandler`` or ``None``) is passed to the LLM call as
      ``config={"callbacks": [handler]}``.
    """
    if doc_type not in DOC_TYPES:
        raise ExtractionError(f"Unknown doc_type '{doc_type}' (expected one of {DOC_TYPES}).")

    if isinstance(content, dict):
        if "content" in content and "encoding" in content:
            # Raw upload wrapper stored by main.py: {filename, content_type,
            # encoding, content}. Decode back to bytes and re-dispatch.
            return extract_document(
                doc_type,
                _unwrap_content(content),
                content.get("filename") or filename,
                content.get("content_type") or content_type,
                handler,
            )
        return _validate(doc_type, _normalize_payload(doc_type, content))

    if isinstance(content, (bytes, bytearray)):
        raw = bytes(content)
        decoded = None
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = None
        if decoded is not None:
            try:
                parsed = json.loads(decoded)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                return extract_document(doc_type, parsed, filename)
        return _extract_with_opencode(doc_type, raw, filename, content_type, handler)

    raise ExtractionError(f"Unsupported content type for extraction: {type(content)!r}.")


def _unwrap_content(wrapper: dict) -> bytes:
    encoding = wrapper.get("encoding")
    content = wrapper.get("content")
    if not isinstance(content, str):
        raise ExtractionError("Raw upload wrapper has no content to extract.")
    if encoding == "base64":
        try:
            return base64.b64decode(content)
        except (ValueError, TypeError) as exc:
            raise ExtractionError(f"Invalid base64 upload content: {exc}") from exc
    return content.encode("utf-8")


def extract_bundle_documents(
    po_input: bytes | dict,
    grn_input: bytes | dict,
    invoice_input: bytes | dict,
    handler: Any | None = None,
) -> dict:
    """Extract the three bundle documents: ``{"PO": ..., "GRN": ..., "INVOICE": ...}``."""
    return {
        "PO": extract_document("PO", po_input, handler=handler),
        "GRN": extract_document("GRN", grn_input, handler=handler),
        "INVOICE": extract_document("INVOICE", invoice_input, handler=handler),
    }
