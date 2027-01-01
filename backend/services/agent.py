"""Reasoning agent stub (AI-2 milestone).

The production agent runs a tool-use loop against the OpenCode API
(``OPENCODE_API_KEY`` / ``OPENCODE_BASE_URL`` / ``OPENCODE_MODEL``) to review
the deterministic comparison and draft the dispute letter. This stub records
the same steps as agent traces and drafts the letter from a deterministic
template so the pipeline works end to end before AI-2 lands.
"""

from .deterministic import FLAG_MATCH

STATUS_WAITING_HITL = "WAITING_HITL"
STATUS_BLOCKED_DUPLICATE = "BLOCKED_DUPLICATE"


def run_agent(bundle: dict, comparison: dict, *, duplicate_of: str | None = None,
              opencode_configured: bool = False) -> dict:
    """Review a comparison result.

    Returns ``{"status", "dispute_draft", "traces"}`` where ``status`` is
    ``BLOCKED_DUPLICATE`` or ``WAITING_HITL`` and ``traces`` is a list of
    ``agent_traces`` rows (without bundle_id).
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

    flagged = [line for line in comparison["lines"] if line["flag_type"] not in (None, FLAG_MATCH)]
    totals = comparison["totals"]

    trace(
        "compare_three_way",
        {"bundle_id": bundle["id"], **comparison["tolerances"]},
        {"lines_total": len(comparison["lines"]), "lines_flagged": len(flagged)},
        "Matched PO, GRN, and invoice lines by line number and applied the "
        "price and quantity tolerances.",
    )
    trace(
        "compute_totals",
        {"bundle_id": bundle["id"]},
        dict(totals),
        "Aggregated line amounts into PO total, invoice total, financial "
        "variance, and payable amount.",
    )
    trace(
        "check_duplicate_invoice",
        {"bundle_id": bundle["id"], "invoice_number": bundle["invoice_number"]},
        {"duplicate_of": duplicate_of},
        "Checked the invoice number against all other bundles."
        + (f" It matches bundle {duplicate_of}." if duplicate_of else " No duplicate found."),
    )

    if duplicate_of:
        trace(
            "recommend_decision",
            {"bundle_id": bundle["id"]},
            {"recommended_action": "REJECT_DUPLICATE"},
            f"Bundle {duplicate_of} already carries invoice {bundle['invoice_number']}; "
            "recommending to reject this bundle as a duplicate.",
        )
        return {"status": STATUS_BLOCKED_DUPLICATE, "dispute_draft": None, "traces": traces}

    recommended = "HOLD_AND_DISPUTE" if flagged else "APPROVE_VOUCHER"
    trace(
        "recommend_decision",
        {"bundle_id": bundle["id"]},
        {"recommended_action": recommended},
        "No duplicate invoice found; the bundle is routed to a human reviewer"
        + (" with a dispute draft." if flagged else " for voucher approval."),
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
    if flag == "QTY_MISMATCH":
        return (
            f"jumlah tidak sesuai (PO: {_fmt_qty(line['qty_po'])} {line['uom_po'] or ''}, "
            f"GRN: {_fmt_qty(line['qty_grn'])}, Invoice: {_fmt_qty(line['qty_inv'])})"
        ).strip()
    if flag == "PRICE_MISMATCH":
        return (
            f"harga satuan tidak sesuai (PO: {_fmt_idr(line['unit_price_po'])}, "
            f"Invoice: {_fmt_idr(line['unit_price_inv'])}, "
            f"selisih: {_fmt_idr(line['variance_idr'])})"
        )
    if flag == "UOM_MISMATCH":
        return (
            f"satuan berbeda (PO: {line['uom_po']}, GRN: {line['uom_grn']}, "
            f"Invoice: {line['uom_inv']})"
        )
    if flag == "ITEM_MISMATCH":
        return (
            f"deskripsi item berbeda (PO: {line['item_po']}, GRN: {line['item_grn']}, "
            f"Invoice: {line['item_inv']})"
        )
    if flag == "MISSING_IN_GRN":
        return "baris tidak ditemukan pada GRN"
    if flag == "MISSING_IN_INVOICE":
        return "baris tidak ditemukan pada invoice"
    if flag == "MISSING_IN_PO":
        return "baris tidak terdapat pada PO"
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
