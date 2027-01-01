"""Deterministic 3-way matching rules (stub for AI-1).

Matches lines across the three extracted documents by line number, applies
tolerances, and computes bundle totals. AI-1 extends this with LLM-extracted
documents and richer normalization; these pure functions stay.

Rules
-----
- Quantity: a line fails when ``|qty - qty_po| / qty_po * 100`` exceeds
  ``qty_tolerance_pct`` for the GRN quantity or the invoice quantity.
- Price: a line fails when ``|unit_price_inv - unit_price_po| /
  unit_price_po * 100`` exceeds ``price_tolerance_pct``.
- ``variance_idr`` per line = ``(unit_price_inv - unit_price_po) * qty_inv``.
- ``payable_amount_idr`` = sum over lines of ``min(qty_inv, qty_grn) *
  unit_price_po`` (pay for what was received and invoiced, at the agreed
  PO price).
- ``financial_variance_idr`` = ``invoice_total_idr - po_total_idr``.
- Flag priority: ``MISSING_*`` > ``ITEM_MISMATCH`` > ``QTY_MISMATCH`` >
  ``UOM_MISMATCH`` > ``PRICE_MISMATCH`` > ``MATCH``.
- ``requires_agentic_reasoning`` is True when any line is flagged — the
  signal for main.py to invoke the AI-2 agent (D-05/D-06).
"""

FLAG_MATCH = "MATCH"
FLAG_PRICE_MISMATCH = "PRICE_MISMATCH"
FLAG_QTY_MISMATCH = "QTY_MISMATCH"
FLAG_UOM_MISMATCH = "UOM_MISMATCH"
FLAG_ITEM_MISMATCH = "ITEM_MISMATCH"
FLAG_MISSING_IN_PO = "MISSING_IN_PO"
FLAG_MISSING_IN_GRN = "MISSING_IN_GRN"
FLAG_MISSING_IN_INVOICE = "MISSING_IN_INVOICE"

_PRIORITY = (
    FLAG_MISSING_IN_PO,
    FLAG_MISSING_IN_GRN,
    FLAG_MISSING_IN_INVOICE,
    FLAG_ITEM_MISMATCH,
    FLAG_QTY_MISMATCH,
    FLAG_UOM_MISMATCH,
    FLAG_PRICE_MISMATCH,
)


def _within_tolerance(reference, value, tolerance_pct: float) -> bool:
    if reference is None or value is None or reference == 0:
        return True
    return abs(value - reference) / abs(reference) * 100.0 <= tolerance_pct


def compare_bundle(po: dict, grn: dict, inv: dict, *, price_tolerance_pct: float = 1.0,
                   qty_tolerance_pct: float = 0.0) -> dict:
    """Compare the three extracted documents line by line.

    Returns ``{"lines", "totals", "flagged_lines", "tolerances",
    "requires_agentic_reasoning"}``.
    """
    po_lines = {line["line_no"]: line for line in po["items"]}
    grn_lines = {line["line_no"]: line for line in grn["items"]}
    inv_lines = {line["line_no"]: line for line in inv["items"]}

    lines = []
    totals = {"po_total_idr": 0, "invoice_total_idr": 0, "financial_variance_idr": 0,
              "payable_amount_idr": 0}

    for line_no in sorted(set(po_lines) | set(grn_lines) | set(inv_lines)):
        p = po_lines.get(line_no)
        g = grn_lines.get(line_no)
        i = inv_lines.get(line_no)

        qty_po = p["qty"] if p else None
        qty_grn = g["qty"] if g else None
        qty_inv = i["qty"] if i else None
        price_po = p["unit_price"] if p else None
        price_inv = i["unit_price"] if i else None

        variance_idr = 0
        if None not in (price_po, price_inv, qty_inv):
            variance_idr = int(round((price_inv - price_po) * qty_inv))

        if p is not None and None not in (qty_po, price_po):
            totals["po_total_idr"] += int(round(qty_po * price_po))
        if i is not None and None not in (qty_inv, price_inv):
            totals["invoice_total_idr"] += int(round(qty_inv * price_inv))
        if None not in (qty_grn, qty_inv, price_po):
            totals["payable_amount_idr"] += int(round(min(qty_inv, qty_grn) * price_po))

        flags = []
        if p is None:
            flags.append(FLAG_MISSING_IN_PO)
        if g is None:
            flags.append(FLAG_MISSING_IN_GRN)
        if i is None:
            flags.append(FLAG_MISSING_IN_INVOICE)

        names = {d["item"].strip().casefold() for d in (p, g, i) if d and d["item"]}
        if len(names) > 1:
            flags.append(FLAG_ITEM_MISMATCH)

        if not _within_tolerance(qty_po, qty_grn, qty_tolerance_pct) or not _within_tolerance(
            qty_po, qty_inv, qty_tolerance_pct
        ):
            flags.append(FLAG_QTY_MISMATCH)

        uoms = {d["uom"].strip().casefold() for d in (p, g, i) if d and d["uom"]}
        if len(uoms) > 1:
            flags.append(FLAG_UOM_MISMATCH)

        if not _within_tolerance(price_po, price_inv, price_tolerance_pct):
            flags.append(FLAG_PRICE_MISMATCH)

        lines.append(
            {
                "line_no": line_no,
                "item_po": p["item"] if p else None,
                "item_grn": g["item"] if g else None,
                "item_inv": i["item"] if i else None,
                "qty_po": qty_po,
                "qty_grn": qty_grn,
                "qty_inv": qty_inv,
                "uom_po": p["uom"] if p else None,
                "uom_grn": g["uom"] if g else None,
                "uom_inv": i["uom"] if i else None,
                "unit_price_po": price_po,
                "unit_price_inv": price_inv,
                "variance_idr": variance_idr,
                "flag_type": next((f for f in _PRIORITY if f in flags), FLAG_MATCH),
            }
        )

    totals["financial_variance_idr"] = totals["invoice_total_idr"] - totals["po_total_idr"]
    flagged_lines = [line["line_no"] for line in lines if line["flag_type"] != FLAG_MATCH]
    return {
        "lines": lines,
        "totals": totals,
        "flagged_lines": flagged_lines,
        "tolerances": {
            "price_tolerance_pct": price_tolerance_pct,
            "qty_tolerance_pct": qty_tolerance_pct,
        },
        "requires_agentic_reasoning": bool(flagged_lines),
    }
