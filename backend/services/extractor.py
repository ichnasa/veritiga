"""Document extraction helpers (AI-1 milestone owns the LLM path).

Two shapes of raw documents flow through the pipeline:

1. Structured benchmark JSON — documents already carry an ``items`` list.
   :func:`normalize_structured` fills missing line numbers and keeps the
   canonical fields (item, qty, uom, unit_price). No LLM involved.
2. Raw uploads — PDFs/images stored as ``{filename, content_type, encoding,
   content}`` wrappers (see ``main.create_bundle``). :func:`extract_document`
   is the AI-1 entry point: the production version calls the OpenCode
   Vision/LLM API with structured output and per-document confidence
   scores. This stub only decodes text/base64-encoded JSON payloads;
   anything it cannot parse yet (e.g. PDF bytes) extracts to an empty item
   list.
"""

import base64
import binascii
import json


def is_structured(raw_json: object) -> bool:
    """True when a document dict already carries a structured items list."""
    return isinstance(raw_json, dict) and isinstance(raw_json.get("items"), list)


def normalize_structured(doc_type: str, raw_json: dict) -> dict:
    """Normalize an already-structured document (no LLM, no I/O).

    Returns ``{doc_type, doc_number, vendor_name, items}`` where each item
    has a 1-based ``line_no`` taken from the source or from position.
    """
    items = []
    for position, src in enumerate(raw_json.get("items", []), start=1):
        items.append(
            {
                "line_no": src.get("line_no") or position,
                "item": src.get("item"),
                "qty": src.get("qty"),
                "uom": src.get("uom"),
                "unit_price": src.get("unit_price"),
            }
        )
    return {
        "doc_type": doc_type,
        "doc_number": raw_json.get("doc_number"),
        "vendor_name": raw_json.get("vendor_name"),
        "items": items,
    }


def extract_document(doc_type: str, raw_json: dict) -> dict:
    """AI-1 entry point: turn a raw document into the structured shape.

    Stub behavior: structured dicts pass through normalization; wrapper
    payloads whose content decodes to a JSON object are normalized;
    everything else returns an empty item list until the LLM extractor
    lands (D-03).
    """
    if is_structured(raw_json):
        return normalize_structured(doc_type, raw_json)

    parsed = None
    if isinstance(raw_json, dict) and raw_json.get("content"):
        try:
            text = raw_json["content"]
            if raw_json.get("encoding") == "base64":
                text = base64.b64decode(raw_json["content"]).decode("utf-8")
            candidate = json.loads(text)
            if isinstance(candidate, dict):
                parsed = candidate
        except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError):
            parsed = None

    if parsed is not None:
        return normalize_structured(doc_type, parsed)
    return {"doc_type": doc_type, "doc_number": None, "vendor_name": None, "items": []}
