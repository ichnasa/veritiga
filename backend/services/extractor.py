"""Document extractor for PO / GRN / Invoice (AI-1: D-03).

Two paths:

- Structured JSON fast path — documents already stored as dictionaries
  (seeded benchmark data, or uploads that decoded as JSON) are normalized
  and validated with ``ExtractedDocument`` without any LLM call.
- Raw upload path — PDFs and images are sent to the OpenCode API
  (OpenAI-compatible chat completions) as in-memory base64 payloads with a
  strict JSON schema instruction; the response is parsed and validated with
  Pydantic. One retry is made with the validation error appended. Uploaded
  bytes are never written to disk.

Every successful call returns an ``ExtractedDocument.model_dump()`` dict, so
``deterministic.run_deterministic_check`` and ``main.py`` consume one shape.
"""

import base64
import json
import logging
import os
import re
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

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
Extract the attached {doc_type} document and return ONLY one valid JSON object
(no markdown fences, no commentary) with this exact shape:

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

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _looks_like_image(raw: bytes) -> bool:
    return any(raw.startswith(magic) for magic in _IMAGE_MAGIC)


def _content_part(raw: bytes, filename: str | None, content_type: str | None) -> dict:
    """Build the multimodal content part for the raw payload."""
    if (content_type or "").startswith("image/") or _looks_like_image(raw):
        mime = content_type or "image/png"
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"},
        }
    mime = content_type or ("application/pdf" if raw.startswith(_PDF_MAGIC) else "application/octet-stream")
    name = filename or ("document.pdf" if mime == "application/pdf" else "document.bin")
    return {
        "type": "file",
        "file": {
            "filename": name,
            "file_data": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
        },
    }


def _parse_model_json(text: str) -> dict:
    """Extract the JSON object from a model reply (tolerates fences/prose)."""
    fenced = _JSON_FENCE_RE.search(text)
    candidate = fenced.group(1).strip() if fenced else text.strip()
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise ExtractionError("Model reply contained no JSON object.")
    return json.loads(candidate[start : end + 1])


def _chat_url() -> str:
    base = os.environ.get("OPENCODE_BASE_URL", "").rstrip("/")
    if not base:
        raise ExtractionError(
            "OPENCODE_BASE_URL is not configured — raw document extraction "
            "requires the OpenCode API."
        )
    return f"{base}/chat/completions"


def _extract_with_opencode(
    doc_type: str, raw: bytes, filename: str | None, content_type: str | None
) -> dict:
    api_key = os.environ.get("OPENCODE_API_KEY", "")
    model = os.environ.get("OPENCODE_MODEL", "")
    if not api_key or not model:
        raise ExtractionError(
            "OPENCODE_API_KEY / OPENCODE_MODEL are not configured — raw "
            "document extraction requires the OpenCode API."
        )

    user_content = [
        {
            "type": "text",
            "text": f"Extract this {doc_type} document and return only the JSON object.",
        },
        _content_part(raw, filename, content_type),
    ]
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT.format(doc_type=doc_type)},
        {"role": "user", "content": user_content},
    ]
    request_body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0,
    }

    last_error: Exception | None = None
    with httpx.Client(timeout=120) as client:
        for attempt in (1, 2):
            if last_error is not None:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous reply failed validation: {last_error}. "
                            "Return ONLY the corrected JSON object."
                        ),
                    }
                )
            try:
                response = client.post(
                    _chat_url(),
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=request_body,
                )
                response.raise_for_status()
                reply = response.json()["choices"][0]["message"]["content"]
            except (httpx.HTTPError, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise ExtractionError(f"OpenCode API request failed: {exc}") from exc

            try:
                candidate = _parse_model_json(reply)
                candidate["doc_type"] = doc_type
                candidate = _normalize_payload(doc_type, candidate)
                return _validate(doc_type, candidate)
            except (ExtractionError, ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                logger.warning(
                    "OpenCode extraction attempt %d for %s failed: %s",
                    attempt, doc_type, exc,
                )

    raise ExtractionError(
        f"OpenCode extraction for {doc_type} failed validation twice: {last_error}"
    )


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def extract_document(
    doc_type: str,
    content: bytes | dict,
    filename: str | None = None,
    content_type: str | None = None,
) -> dict:
    """Extract one document into the strict ExtractedDocument shape.

    - ``dict`` content (seeded benchmark docs, parsed JSON uploads, or raw
      upload wrappers) takes the no-LLM fast path whenever possible.
    - ``bytes`` content that is not parseable JSON is sent to the OpenCode
      API. Bytes never touch the disk.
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
        return _extract_with_opencode(doc_type, raw, filename, content_type)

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
) -> dict:
    """Extract the three bundle documents: ``{"PO": ..., "GRN": ..., "INVOICE": ...}``."""
    return {
        "PO": extract_document("PO", po_input),
        "GRN": extract_document("GRN", grn_input),
        "INVOICE": extract_document("INVOICE", invoice_input),
    }
