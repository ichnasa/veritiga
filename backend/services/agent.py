"""Reasoning agent stub (AI-2 milestone: D-05/D-06).

The production agent runs a tool-use loop against the OpenCode API
(``OPENCODE_API_KEY`` / ``OPENCODE_BASE_URL`` / ``OPENCODE_MODEL``) to review
the deterministic result and draft the dispute letter. This stub records the
same steps as agent traces and drafts the letter from a deterministic
template so the pipeline works end to end before AI-2 lands.

It consumes the ``run_deterministic_check`` output contract directly
(``anomalies``, ``line_comparisons``, top-level totals).
"""

from .deterministic import (
    ANOMALY_DUPLICATE_INVOICE,
    ANOMALY_NEAR_DUPLICATE,
    FLAG_CLEAN,
)

STATUS_WAITING_HITL = "WAITING_HITL"


def run_agent(bundle: dict, result: dict, *, opencode_configured: bool = False) -> dict:
    """Review a deterministic result and record agent traces.

    Returns ``{"status", "dispute_draft", "traces"}``.
    """
    traces = []

    def trace(tool_name: str, tool_input: dict, tool_output: dict, reasoning: str) -> None:
        traces.append(
            {
                "step_no": len(traces) + 1,
                "tool_name": tool_name,
                "tool_input": tool_input,
                "tool_output": tool_output,
                "reasoning": reasoning,
            }
        )

    lines = result["line_comparisons"]
    flagged = [line for line in lines if line["flag_type"] not in (None, FLAG_CLEAN)]
    anomalies = result["anomalies"]
    totals = {key: result[key] for key in (
        "po_total_idr", "invoice_total_idr", "financial_variance_idr", "payable_amount_idr",
    )}

    trace(
        "compare_three_way",
        {"bundle_id": bundle["id"], "lines_total": len(lines)},
        {"lines_flagged": len(flagged), "anomalies": anomalies},
        "Reviewed the deterministic line-by-line comparison and its anomalies.",
    )
    trace(
        "compute_totals",
        {"bundle_id": bundle["id"]},
        dict(totals),
        "Aggregated PO total, invoice total, financial variance, and payable amount.",
    )

    duplicate = ANOMALY_DUPLICATE_INVOICE in anomalies
    near_duplicate = ANOMALY_NEAR_DUPLICATE in anomalies
    trace(
        "check_duplicate_invoice",
        {"bundle_id": bundle["id"], "invoice_number": bundle["invoice_number"]},
        {"duplicate_invoice": duplicate, "near_duplicate": near_duplicate},
        "Checked the invoice against paid history."
        + (" It matches an already paid invoice." if duplicate else "")
        + (" It shares a PO number with a paid invoice under a different invoice number." if near_duplicate else ""),
    )

    if near_duplicate:
        trace(
            "recommend_decision",
            {"bundle_id": bundle["id"]},
            {"recommended_action": "REJECT_DUPLICATE"},
            "The same PO number was already paid under a different invoice — "
            "flagging as a potential duplicate billing for the human reviewer.",
        )
    elif flagged:
        trace(
            "recommend_decision",
            {"bundle_id": bundle["id"]},
            {"recommended_action": "HOLD_AND_DISPUTE"},
            "No duplicate billing detected; the bundle is routed to a human "
            "reviewer with a dispute draft.",
        )
    else:
        trace(
            "recommend_decision",
            {"bundle_id": bundle["id"]},
            {"recommended_action": "APPROVE_VOUCHER"},
            "No line-level anomalies remain after normalization; approving is "
            "recommended pending human confirmation.",
        )

    dispute_draft = None
    if flagged:
        dispute_draft = _draft_dispute(bundle, flagged, totals)
        trace(
            "draft_dispute",
            {"bundle_id": bundle["id"], "flagged_lines": [line["line_no"] for line in flagged]},
            {"dispute_draft_chars": len(dispute_draft)},
            f"Drafted a dispute letter for {len(flagged)} flagged line(s)"
            + (
                " using the deterministic template (OpenCode LLM not configured)."
                if not opencode_configured
                else "."
            ),
        )

    return {"status": STATUS_WAITING_HITL, "dispute_draft": dispute_draft, "traces": traces}


def _fmt_idr(amount) -> str:
    return "-" if amount is None else f"Rp{int(amount):,}".replace(",", ".")


def _fmt_qty(qty) -> str:
    if qty is None:
        return "-"
    return f"{qty:g}" if isinstance(qty, float) else str(qty)


def _describe_flag(line: dict) -> str:
    flag = line["flag_type"]
    if flag == "QTY_VARIANCE":
        return (
            f"jumlah diterima kurang dari tagihan (PO: {_fmt_qty(line['qty_po'])} {line['uom_po'] or ''}, "
            f"GRN: {_fmt_qty(line['qty_grn'])}, Invoice: {_fmt_qty(line['qty_inv'])}, "
            f"selisih nilai: {_fmt_idr(line['variance_idr'])})"
        ).strip()
    if flag == "PRICE_VARIANCE":
        return (
            f"harga satuan tidak sesuai (PO: {_fmt_idr(line['unit_price_po'])}, "
            f"Invoice: {_fmt_idr(line['unit_price_inv'])}, "
            f"selisih nilai: {_fmt_idr(line['variance_idr'])})"
        )
    if flag == "UOM_MISMATCH":
        return (
            f"satuan berbeda (PO: {line['uom_po']}, GRN: {line['uom_grn']}, "
            f"Invoice: {line['uom_inv']})"
        )
    if flag == "ITEM_NAME_MISMATCH":
        return (
            f"deskripsi item berbeda (PO: {line['item_po']}, GRN: {line['item_grn']}, "
            f"Invoice: {line['item_inv']})"
        )
    if flag == "MISSING_LINE":
        return "baris tidak ditemukan pada salah satu dokumen"
    return flag.lower().replace("_", " ")


def _draft_dispute(bundle: dict, flagged: list[dict], totals: dict) -> str:
    """Draft the vendor dispute letter (Bahasa Indonesia) from flagged lines."""
    bullets = "\n".join(
        f"- Baris {line['line_no']} ({line['item_inv'] or line['item_po'] or '-'}): "
        f"{_describe_flag(line)}"
        for line in flagged
    )
    return (
        f"Kepada Yth. {bundle['vendor_name']},\n"
        "\n"
        "Dengan ini kami sampaikan hasil pencocokan tiga arah (3-way match) "
        "atas dokumen berikut:\n"
        f"- Purchase Order: {bundle['po_number'] or '-'}\n"
        f"- Goods Received Note: {bundle['grn_number'] or '-'}\n"
        f"- Invoice: {bundle['invoice_number'] or '-'}\n"
        "\n"
        "Ditemukan ketidaksesuaian pada item berikut:\n"
        f"{bullets}\n"
        "\n"
        f"Nilai sesuai PO: {_fmt_idr(totals['po_total_idr'])}; "
        f"total invoice: {_fmt_idr(totals['invoice_total_idr'])}; "
        f"selisih: {_fmt_idr(totals['financial_variance_idr'])}.\n"
        "\n"
        "Sebagaimana ketentuan PO, mohon koreksi tagihan atau konfirmasi atas "
        "selisih di atas. Setelah koreksi diterima, kami akan memproses "
        "pembayaran sesuai jumlah barang yang diterima dan harga yang disepakati "
        f"(indikasi nilai bayar: {_fmt_idr(totals['payable_amount_idr'])}).\n"
        "\n"
        "Hormat kami,\n"
        "Tim Accounts Payable"
    )
