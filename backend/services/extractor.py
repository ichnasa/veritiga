"""Document extraction stub (AI-1 milestone).

The production extractor sends uploaded PDFs/images to the OpenCode API and
returns normalized documents with per-document confidence scores. This stub
assumes the benchmark JSON format (already-structured documents) and only
normalizes line numbering and field defaults.
"""

DEFAULT_CONFIDENCE_SCORE = 1.000  # benchmark JSON is deterministic; AI-1 replaces this


def extract_document(doc_type: str, raw_json: dict) -> dict:
    """Normalize one raw document into {doc_type, doc_number, vendor_name, items}.

    Items get a 1-based ``line_no`` taken from the source or from position,
    and only the canonical fields are kept: item, qty, uom, unit_price.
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
