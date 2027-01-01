"""Deterministic 3-way matching engine (AI-1: D-04).

Pure Python — no LLM, no I/O. Every rule the spec defines executes here in
exact order:

1. Exact duplicate invoice vs paid history → ``BLOCKED_DUPLICATE``.
2. Potential near-duplicate (same PO number, different invoice) → agentic.
3. Invoice arithmetic validation (sum of lines vs printed total).
4. Line-by-line PO / GRN / INVOICE comparison with tolerances.

Output contract (``run_deterministic_check``) is consumed directly by
``main.py`` and ``services/agent.py``.
"""

import os

DEFAULT_PRICE_TOLERANCE_PCT = float(os.environ.get("DEFAULT_PRICE_TOLERANCE_PCT", "1.0"))
DEFAULT_QTY_TOLERANCE_PCT = float(os.environ.get("DEFAULT_QTY_TOLERANCE_PCT", "0.0"))

FLAG_CLEAN = "CLEAN"
FLAG_UOM_MISMATCH = "UOM_MISMATCH"
FLAG_ITEM_NAME_MISMATCH = "ITEM_NAME_MISMATCH"
FLAG_PRICE_VARIANCE = "PRICE_VARIANCE"
FLAG_QTY_VARIANCE = "QTY_VARIANCE"
FLAG_MISSING_LINE = "MISSING_LINE"

ANOMALY_DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
ANOMALY_NEAR_DUPLICATE = "POTENTIAL_NEAR_DUPLICATE"
ANOMALY_ARITHMETIC_ERROR = "ARITHMETIC_ERROR"
ANOMALY_MISSING_LINE = "MISSING_LINE"

STATUS_WAITING_HITL = "WAITING_HITL"
STATUS_BLOCKED_DUPLICATE = "BLOCKED_DUPLICATE"


def _norm(value: object) -> object:
    """Normalize a comparison string: trim + lowercase."""
    return value.strip().lower() if isinstance(value, str) else value


def _pct_delta(new: float, base: float) -> float:
    """Signed percentage delta of ``new`` over ``base``."""
    return ((new - base) / base) * 100 if base else 0.0


def _line(doc: dict, line_no: int) -> dict | None:
    for item in doc.get("items", []):
        if item.get("line_no") == line_no:
            return item
    return None


def _compare_line(
    line_no: int, po: dict, grn: dict, inv: dict, *, price_tol: float, qty_tol: float
) -> dict:
    """Compare one paired line. Returns the line_comparisons row."""
    comparison = {
        "line_no": line_no,
        "item_po": po.get("item_name"),
        "item_grn": grn.get("item_name"),
        "item_inv": inv.get("item_name"),
        "qty_po": po.get("qty"),
        "qty_grn": grn.get("qty"),
        "qty_inv": inv.get("qty"),
        "uom_po": po.get("uom"),
        "uom_grn": grn.get("uom"),
        "uom_inv": inv.get("uom"),
        "unit_price_po": po.get("unit_price_idr"),
        "unit_price_inv": inv.get("unit_price_idr"),
        "variance_idr": 0,
        "flag_type": FLAG_CLEAN,
        "agent_normalization_note": None,
    }

    uom_po, uom_grn, uom_inv = (
        _norm(comparison["uom_po"]),
        _norm(comparison["uom_grn"]),
        _norm(comparison["uom_inv"]),
    )
    if uom_po != uom_grn or uom_po != uom_inv:
        # Different units: never subtract quantities across them.
        comparison["flag_type"] = FLAG_UOM_MISMATCH
        return comparison

    names = (
        _norm(comparison["item_po"]),
        _norm(comparison["item_grn"]),
        _norm(comparison["item_inv"]),
    )
    if len(set(names)) > 1:
        comparison["flag_type"] = FLAG_ITEM_NAME_MISMATCH
        return comparison

    unit_price_po = comparison["unit_price_po"] or 0
    unit_price_inv = comparison["unit_price_inv"] or 0
    price_delta_pct = _pct_delta(unit_price_inv, unit_price_po) if unit_price_po > 0 else 0.0
    if unit_price_po > 0 and price_delta_pct > price_tol:
        comparison["flag_type"] = FLAG_PRICE_VARIANCE
        comparison["variance_idr"] = round(
            (unit_price_inv - unit_price_po) * comparison["qty_inv"]
        )
        return comparison

    qty_grn, qty_inv = comparison["qty_grn"] or 0, comparison["qty_inv"] or 0
    qty_delta_pct = _pct_delta(qty_inv, qty_grn) if qty_grn > 0 else 0.0
    if qty_inv > qty_grn and qty_delta_pct > qty_tol:
        comparison["flag_type"] = FLAG_QTY_VARIANCE
        comparison["variance_idr"] = round((qty_inv - qty_grn) * unit_price_po)
        return comparison

    return comparison


def run_deterministic_check(
    po_doc: dict,
    grn_doc: dict,
    invoice_doc: dict,
    paid_history: list[dict],
    *,
    price_tolerance_pct: float | None = None,
    qty_tolerance_pct: float | None = None,
) -> dict:
    """Run checks 1-4 in order and return the matching result contract."""
    price_tol = DEFAULT_PRICE_TOLERANCE_PCT if price_tolerance_pct is None else price_tolerance_pct
    qty_tol = DEFAULT_QTY_TOLERANCE_PCT if qty_tolerance_pct is None else qty_tolerance_pct

    anomalies: list[str] = []
    requires_agentic_reasoning = False
    recommended_status = STATUS_WAITING_HITL

    invoice_number = _norm(invoice_doc.get("doc_number"))
    po_number = _norm(po_doc.get("doc_number"))

    # -- Check 1: exact duplicate invoice in paid history ------------------ #
    paid_invoice_numbers = {
        _norm(entry.get("invoice_number"))
        for entry in paid_history
        if entry.get("invoice_number")
    }
    exact_duplicate = bool(invoice_number) and invoice_number in paid_invoice_numbers
    if exact_duplicate:
        recommended_status = STATUS_BLOCKED_DUPLICATE
        requires_agentic_reasoning = False
        anomalies.append(ANOMALY_DUPLICATE_INVOICE)
    else:
        # -- Check 2: potential near-duplicate (same PO, different invoice) - #
        for entry in paid_history:
            if (
                po_number
                and _norm(entry.get("po_number")) == po_number
                and _norm(entry.get("invoice_number")) != invoice_number
            ):
                requires_agentic_reasoning = True
                anomalies.append(ANOMALY_NEAR_DUPLICATE)
                break

    # -- Check 3: invoice arithmetic validation ---------------------------- #
    calculated_total = sum(
        round(item["qty"] * item["unit_price_idr"]) for item in invoice_doc.get("items", [])
    )
    arithmetic_error_idr = calculated_total - (invoice_doc.get("total_idr") or 0)
    if abs(arithmetic_error_idr) > 1:
        anomalies.append(ANOMALY_ARITHMETIC_ERROR)

    # -- Check 4: line-by-line 3-way match --------------------------------- #
    line_nos = sorted(
        {item.get("line_no") for doc in (po_doc, grn_doc, invoice_doc) for item in doc.get("items", [])}
    )
    line_comparisons = []
    for line_no in line_nos:
        po, grn, inv = (
            _line(po_doc, line_no),
            _line(grn_doc, line_no),
            _line(invoice_doc, line_no),
        )
        if po is None or grn is None or inv is None:
            # Line absent from one of the three documents.
            comparison = {
                "line_no": line_no,
                "item_po": po.get("item_name") if po else None,
                "item_grn": grn.get("item_name") if grn else None,
                "item_inv": inv.get("item_name") if inv else None,
                "qty_po": po.get("qty") if po else None,
                "qty_grn": grn.get("qty") if grn else None,
                "qty_inv": inv.get("qty") if inv else None,
                "uom_po": po.get("uom") if po else None,
                "uom_grn": grn.get("uom") if grn else None,
                "uom_inv": inv.get("uom") if inv else None,
                "unit_price_po": po.get("unit_price_idr") if po else None,
                "unit_price_inv": inv.get("unit_price_idr") if inv else None,
                "variance_idr": 0,
                "flag_type": FLAG_MISSING_LINE,
                "agent_normalization_note": None,
            }
            requires_agentic_reasoning = True
            anomalies.append(ANOMALY_MISSING_LINE)
            line_comparisons.append(comparison)
            continue

        comparison = _compare_line(
            line_no, po, grn, inv, price_tol=price_tol, qty_tol=qty_tol
        )
        if comparison["flag_type"] != FLAG_CLEAN:
            requires_agentic_reasoning = True
        line_comparisons.append(comparison)

    # -- Bundle totals ------------------------------------------------------ #
    po_total_idr = po_doc.get("total_idr") or 0
    invoice_total_idr = invoice_doc.get("total_idr") or 0
    financial_variance_idr = arithmetic_error_idr + sum(
        line["variance_idr"] for line in line_comparisons
    )
    payable_amount_idr = max(0, invoice_total_idr - financial_variance_idr)

    return {
        "po_total_idr": po_total_idr,
        "invoice_total_idr": invoice_total_idr,
        "financial_variance_idr": financial_variance_idr,
        "payable_amount_idr": payable_amount_idr,
        "recommended_status": recommended_status,
        "requires_agentic_reasoning": requires_agentic_reasoning,
        "anomalies": anomalies,
        "line_comparisons": line_comparisons,
    }
