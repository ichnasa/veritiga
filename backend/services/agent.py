"""Agentic investigation module (AI-2: D-05 & D-06).

Resolves only anomalies escalated by ``deterministic.run_deterministic_check``
(``requires_agentic_reasoning == True``) using OpenAI-compatible function
calling against the OpenCode API. All financial arithmetic happens inside the
deterministic tool functions below — the LLM never computes IDR amounts.

Tools:
- ``normalize_uom`` — convert a GRN quantity into the PO unit using a
  conversion factor extracted from item descriptions/notes, then compute the
  shortage and variance.
- ``check_paid_po_history`` — exact, revision-pattern ("INV-101" vs
  "INV-101-REV"), and shared-PO matching against paid history.
- ``draft_dispute`` — formal Indonesian dispute letter.

Without OpenCode credentials the module falls back to a deterministic local
planner that performs the same tool sequence (conversion parsing via regex,
paid-history check, dispute drafting) so the pipeline stays functional.

Every tool execution is recorded as a trace row for ``agent_traces``.
"""

import json
import os
import re

from langfuse import observe
from langfuse.openai import OpenAI

from .deterministic import ANOMALY_NEAR_DUPLICATE, FLAG_CLEAN, FLAG_UOM_MISMATCH

MAX_TOOL_ITERATIONS = 5
STATUS_BLOCKED_DUPLICATE = "BLOCKED_DUPLICATE"
STATUS_WAITING_HITL = "WAITING_HITL"

FLAG_UOM_AND_QTY_SHORTAGE = "UOM_AND_QTY_SHORTAGE"
FLAG_NEAR_DUPLICATE = "NEAR_DUPLICATE"

# Delimiters that introduce a revision suffix on an invoice number
# ("INV-101" -> "INV-101-REV"). Same-series numbers that merely share a long
# prefix ("INV/2026/0910" vs "INV/2026/0919") are NOT revisions.
_REVISION_SEPARATORS = "-/ _"

_CONVERSION_PATTERN = re.compile(
    r"1\s+([A-Za-z]+)\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s+([A-Za-z]+)", re.IGNORECASE
)


def _norm(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


def _fmt_rp(amount) -> str:
    return f"Rp{int(amount):,}".replace(",", ".")


# --------------------------------------------------------------------------
# Deterministic tool functions (pure Python — the only place IDR is computed)
# --------------------------------------------------------------------------


@observe(name="tool-normalize-uom")
def normalize_uom(
    qty_po: float,
    uom_po: str,
    qty_grn: float,
    uom_grn: str,
    qty_inv: float,
    uom_inv: str,
    unit_price_po: int,
    conversion_factor: float,
) -> dict:
    """Convert a GRN quantity into the PO unit and compute the shortage.

    ``conversion_factor`` is the number of ``uom_grn`` units inside one
    ``uom_po`` unit (e.g. ``6.0`` for ``1 Dus = 6 keping``).
    """
    if not conversion_factor or conversion_factor <= 0:
        raise ValueError("conversion_factor must be a positive number")
    raw_converted = qty_grn / conversion_factor
    converted_grn_qty = round(raw_converted, 4)
    # Variance uses the unrounded shortage so "1 Dus = 6 keping" cases land on
    # exact IDR amounts (rounding first would give e.g. 199,998 vs 200,000).
    shortage_raw = max(0.0, qty_inv - raw_converted)
    shortage_in_po_uom = round(shortage_raw, 4)
    variance_idr = round(shortage_raw * unit_price_po)
    note = (
        f"GRN {qty_grn:g} {uom_grn} / {conversion_factor:g} = "
        f"{converted_grn_qty:g} {uom_po}; kekurangan {shortage_in_po_uom:g} {uom_po} "
        f"terhadap invoice {qty_inv:g} {uom_inv}"
    )
    if variance_idr:
        note += f" → selisih {_fmt_rp(variance_idr)}"
    else:
        note += " (GRN memenuhi invoice setelah konversi)"
    return {
        "converted_grn_qty": converted_grn_qty,
        "shortage_in_po_uom": shortage_in_po_uom,
        "variance_idr": variance_idr,
        "normalization_note": note,
    }


def _is_revision_pair(a: str, b: str) -> bool:
    """Exact match, or one number plus a separator-introduced suffix."""
    if a == b:
        return True
    for shorter, longer in ((a, b), (b, a)):
        if len(shorter) >= 4 and longer.startswith(shorter):
            rest = longer[len(shorter):]
            if rest and rest[0] in _REVISION_SEPARATORS:
                return True
    return False


@observe(name="tool-check-paid-po-history")
def check_paid_po_history(
    po_number: str, invoice_number: str, vendor_name: str, paid_history: list[dict]
) -> dict:
    """Match the current invoice/PO against already-paid bundles.

    Duplicate (``is_duplicate`` True): the invoice number was already paid, or
    is a revision of a paid one ("INV-101" vs "INV-101-REV"). A paid bundle
    sharing the PO number under a different invoice is NOT an outright
    duplicate — it is surfaced for HITL review.
    """
    po_norm, inv_norm = _norm(po_number), _norm(invoice_number)
    for entry in paid_history:
        entry_po, entry_inv = _norm(entry.get("po_number")), _norm(entry.get("invoice_number"))
        matched_id = entry.get("bundle_id") or entry.get("id")
        if inv_norm and entry_inv and _is_revision_pair(inv_norm, entry_inv):
            if inv_norm == entry_inv:
                reason = (
                    f"Faktur {invoice_number} identik dengan faktur "
                    f"{entry.get('invoice_number')} yang sudah dibayar (bundel {matched_id})."
                )
            else:
                reason = (
                    f"Faktur {invoice_number} tampak merupakan revisi dari faktur "
                    f"{entry.get('invoice_number')} yang sudah dibayar (bundel {matched_id})."
                )
            return {
                "is_duplicate": True,
                "matched_bundle_id": matched_id,
                "matched_invoice_number": entry.get("invoice_number"),
                "reason": reason,
            }
        if po_norm and entry_po and po_norm == entry_po and inv_norm != entry_inv:
            reason = (
                f"PO {po_number} sudah pernah dibayar dengan faktur "
                f"{entry.get('invoice_number')} (bundel {matched_id}); faktur saat ini "
                f"berbeda — perlu reviu HITL untuk mendeteksi penagihan ganda."
            )
            return {
                "is_duplicate": False,
                "matched_bundle_id": matched_id,
                "matched_invoice_number": entry.get("invoice_number"),
                "reason": reason,
            }
    return {
        "is_duplicate": False,
        "matched_bundle_id": None,
        "matched_invoice_number": None,
        "reason": "Tidak ditemukan faktur atau PO yang cocok pada riwayat pembayaran.",
    }


@observe(name="tool-draft-dispute")
def draft_dispute(
    vendor_name: str,
    po_number: str,
    grn_number: str,
    invoice_number: str,
    variance_idr: int,
    payable_amount_idr: int,
    reason_summary: str,
) -> dict:
    """Compose the formal Indonesian dispute letter draft."""
    letter = (
        f"Kepada Yth.\n{vendor_name}\n\n"
        f"Perihal: Sengketa Tagihan Invoice {invoice_number}\n\n"
        "Dengan hormat,\n\n"
        "Berdasarkan hasil pencocokan tiga arah (3-way match) atas dokumen "
        "berikut:\n"
        f"- Purchase Order: {po_number or '-'}\n"
        f"- Goods Received Note: {grn_number or '-'}\n"
        f"- Invoice: {invoice_number or '-'}\n\n"
        "kami menemukan ketidaksesuaian dengan rincian berikut:\n"
        f"{reason_summary}\n\n"
        f"Total selisih nilai tagihan: {_fmt_rp(variance_idr)}\n"
        f"Nilai yang kami usulkan untuk dibayarkan: {_fmt_rp(payable_amount_idr)}\n\n"
        "Sehubungan dengan hal di atas, kami menahan pembayaran atas invoice "
        "tersebut sampai menerima koreksi tagihan atau konfirmasi tertulis "
        "dari pihak Anda. Mohon kirimkan revisi invoice apabila terdapat "
        "kesalahan penagihan.\n\n"
        "Hormat kami,\nTim Accounts Payable"
    )
    return {"dispute_draft": letter}


# --------------------------------------------------------------------------
# OpenAI-compatible tool schemas
# --------------------------------------------------------------------------

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "normalize_uom",
            "description": (
                "Konversi qty GRN ke satuan PO dan hitung kekurangan serta "
                "selisih nilai dalam Rupiah. conversion_factor = jumlah unit "
                "satuan GRN dalam 1 unit satuan PO (contoh: 1 Dus = 6 keping "
                "berarti faktor 6)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "qty_po": {"type": "number"},
                    "uom_po": {"type": "string"},
                    "qty_grn": {"type": "number"},
                    "uom_grn": {"type": "string"},
                    "qty_inv": {"type": "number"},
                    "uom_inv": {"type": "string"},
                    "unit_price_po": {"type": "integer"},
                    "conversion_factor": {"type": "number"},
                },
                "required": [
                    "qty_po", "uom_po", "qty_grn", "uom_grn",
                    "qty_inv", "uom_inv", "unit_price_po", "conversion_factor",
                ],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_paid_po_history",
            "description": (
                "Periksa apakah invoice/PO saat ini duplikat dari bundel yang "
                "sudah dibayar: faktur identik, revisi faktur (contoh "
                "INV-101 vs INV-101-REV), atau PO yang sama dengan nomor "
                "faktur berbeda."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "po_number": {"type": "string"},
                    "invoice_number": {"type": "string"},
                    "vendor_name": {"type": "string"},
                    "paid_history": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "bundle_id": {"type": "string"},
                                "po_number": {"type": "string"},
                                "invoice_number": {"type": "string"},
                                "vendor_name": {"type": "string"},
                            },
                        },
                    },
                },
                "required": ["po_number", "invoice_number", "vendor_name", "paid_history"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_dispute",
            "description": (
                "Susun draf surat komplain formal (Bahasa Indonesia) kepada "
                "vendor atas ketidaksesuaian tagihan. Gunakan angka dari hasil "
                "tool lain, jangan hitung sendiri."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "vendor_name": {"type": "string"},
                    "po_number": {"type": "string"},
                    "grn_number": {"type": "string"},
                    "invoice_number": {"type": "string"},
                    "variance_idr": {"type": "integer"},
                    "payable_amount_idr": {"type": "integer"},
                    "reason_summary": {"type": "string"},
                },
                "required": [
                    "vendor_name", "po_number", "grn_number", "invoice_number",
                    "variance_idr", "payable_amount_idr", "reason_summary",
                ],
            },
        },
    },
]

_TOOL_FUNCTIONS = {
    "normalize_uom": normalize_uom,
    "check_paid_po_history": check_paid_po_history,
    "draft_dispute": draft_dispute,
}


def _execute_tool(name: str, args: dict) -> dict:
    if name not in _TOOL_FUNCTIONS:
        raise ValueError(f"unknown tool: {name}")
    return _TOOL_FUNCTIONS[name](**args)


# --------------------------------------------------------------------------
# Investigation planners — both produce a list of tool runs
# (name, args, output, reasoning)
# --------------------------------------------------------------------------


def _find_conversion_factor(line: dict, *docs: dict) -> float | None:
    """Extract ``1 <uom_po> = N <uom_grn>`` from item descriptions or notes."""
    sources = [
        line.get("item_po"), line.get("item_grn"), line.get("item_inv"),
        *(doc.get("notes") for doc in docs),
    ]
    uom_po, uom_grn = _norm(line.get("uom_po")), _norm(line.get("uom_grn"))
    for source in sources:
        if not isinstance(source, str):
            continue
        for match in _CONVERSION_PATTERN.finditer(source):
            unit_a, number, unit_b = match.groups()
            factor = float(number.replace(",", "."))
            if not factor:
                continue
            if _norm(unit_a) == uom_po and _norm(unit_b) == uom_grn:
                return factor
            if _norm(unit_a) == uom_grn and _norm(unit_b) == uom_po:
                return 1 / factor
    return None


def _line_reason(line: dict) -> str:
    """Concise Indonesian description of one flagged line."""
    flag = line.get("flag_type")
    no = line.get("line_no")
    name = line.get("item_inv") or line.get("item_po") or "-"
    if flag == "UOM_AND_QTY_SHORTAGE" or flag == "UOM_MISMATCH":
        base = f"Baris {no} ({name}): satuan berbeda {line.get('uom_po')} vs {line.get('uom_grn')}"
        if line.get("agent_normalization_note"):
            base += f" — {line['agent_normalization_note']}"
        return base
    if flag == "QTY_VARIANCE":
        return (
            f"Baris {no} ({name}): jumlah diterima {line.get('qty_grn'):g} "
            f"{line.get('uom_grn')} < ditagih {line.get('qty_inv'):g}, "
            f"selisih {_fmt_rp(line.get('variance_idr') or 0)}"
        )
    if flag == "PRICE_VARIANCE":
        return (
            f"Baris {no} ({name}): harga satuan PO {_fmt_rp(line.get('unit_price_po') or 0)} "
            f"vs invoice {_fmt_rp(line.get('unit_price_inv') or 0)}, "
            f"selisih {_fmt_rp(line.get('variance_idr') or 0)}"
        )
    if flag == "ITEM_NAME_MISMATCH":
        return (
            f"Baris {no}: deskripsi item berbeda — PO '{line.get('item_po')}', "
            f"GRN '{line.get('item_grn')}', Invoice '{line.get('item_inv')}'"
        )
    if flag == "MISSING_LINE":
        return f"Baris {no} ({name}): tidak ditemukan pada salah satu dokumen"
    if flag == FLAG_NEAR_DUPLICATE:
        return (
            line.get("agent_normalization_note")
            or f"Baris {no}: kemungkinan penagihan ganda atas PO yang sudah dibayar"
        )
    return f"Baris {no}: {flag}"


def _fallback_investigation(po_doc, grn_doc, inv_doc, det, paid_history) -> list[tuple]:
    """Deterministic planner used when OpenCode credentials are absent."""
    runs = []
    lines = det["line_comparisons"]

    for line in lines:
        if line.get("flag_type") != FLAG_UOM_MISMATCH:
            continue
        factor = _find_conversion_factor(line, po_doc, grn_doc, inv_doc)
        args = {
            "qty_po": line.get("qty_po"),
            "uom_po": line.get("uom_po"),
            "qty_grn": line.get("qty_grn"),
            "uom_grn": line.get("uom_grn"),
            "qty_inv": line.get("qty_inv"),
            "uom_inv": line.get("uom_inv"),
            "unit_price_po": line.get("unit_price_po") or 0,
            "conversion_factor": factor,
        }
        if factor is None:
            output = {
                "error": "conversion_factor tidak ditemukan pada deskripsi item "
                "atau catatan dokumen; selisih tidak dihitung lintas satuan."
            }
            reasoning = (
                f"Baris {line.get('line_no')}: satuan {line.get('uom_po')} vs "
                f"{line.get('uom_grn')} berbeda, tetapi faktor konversi tidak "
                "ditemukan pada dokumen — baris tetap tanpa selisih nilai."
            )
        else:
            output = normalize_uom(**args)
            reasoning = (
                f"Baris {line.get('line_no')}: satuan {line.get('uom_po')} vs "
                f"{line.get('uom_grn')}; faktor konversi {factor:g} dari deskripsi — "
                f"GRN setara {output['converted_grn_qty']:g} {line.get('uom_po')}, "
                f"kekurangan {output['shortage_in_po_uom']:g}, "
                f"selisih {_fmt_rp(output['variance_idr'])}."
            )
        runs.append(("normalize_uom", args, output, reasoning))

    if ANOMALY_NEAR_DUPLICATE in det["anomalies"]:
        args = {
            "po_number": po_doc.get("doc_number"),
            "invoice_number": inv_doc.get("doc_number"),
            "vendor_name": inv_doc.get("vendor_name") or po_doc.get("vendor_name") or "",
            "paid_history": paid_history,
        }
        output = check_paid_po_history(**args)
        runs.append((
            "check_paid_po_history", args, output,
            "Anomali POTENTIAL_NEAR_DUPLICATE: memeriksa riwayat pembayaran — " + output["reason"],
        ))

    return runs


SYSTEM_PROMPT = (
    "Kamu adalah agen investigasi tagihan untuk pencocokan tiga arah "
    "PO / GRN / Invoice. Aturan kerja:\n"
    "1. Jika ada baris dengan UOM_MISMATCH: cari conversion_factor dari "
    "deskripsi item atau catatan dokumen (contoh: '1 Dus = 6 keping'), lalu "
    "panggil normalize_uom untuk baris tersebut. conversion_factor = jumlah "
    "unit satuan GRN dalam 1 unit satuan PO.\n"
    "2. Jika anomali POTENTIAL_NEAR_DUPLICATE ada: panggil "
    "check_paid_po_history dengan riwayat pembayaran yang diberikan.\n"
    "3. Panggil draft_dispute jika financial_variance_idr > 0 atau ada "
    "ketidaksesuaian yang belum terselesaikan (termasuk near-duplicate yang "
    "belum terkonfirmasi sebagai duplikat).\n"
    "4. JANGAN pernah menghitung angka Rupiah sendiri; gunakan selalu hasil "
    "tool.\n"
    "Tanggapi tanpa tool call hanya bila investigasi sudah selesai."
)


def _llm_investigation(po_doc, grn_doc, inv_doc, det, paid_history, key, base, model) -> list[tuple]:
    """Tool-calling loop against the OpenCode API (max 5 iterations)."""
    context = {
        "po": po_doc, "grn": grn_doc, "invoice": inv_doc,
        "deterministic_result": {
            "anomalies": det["anomalies"],
            "po_total_idr": det["po_total_idr"],
            "invoice_total_idr": det["invoice_total_idr"],
            "financial_variance_idr": det["financial_variance_idr"],
            "line_comparisons": det["line_comparisons"],
        },
        "paid_history": paid_history,
    }
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
    ]
    # langfuse-wrapped client: LLM calls are traced as generation spans
    # without changing the wire format of the request.
    client = OpenAI(api_key=key, base_url=base, timeout=60, max_retries=0)
    runs: list[tuple] = []
    for _ in range(MAX_TOOL_ITERATIONS):
        message = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            temperature=0,
        ).choices[0].message
        tool_calls = message.tool_calls or []
        if not tool_calls:
            break
        # SDK tool calls are objects; normalize to dicts once for both the
        # assistant message and the execution loop below.
        tool_calls_payload = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            for call in tool_calls
        ]
        messages.append({
            "role": "assistant",
            "content": message.content or "",
            "tool_calls": tool_calls_payload,
        })
        for call in tool_calls_payload:
            name = call["function"]["name"]
            raw_args = call["function"]["arguments"]
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                output = _execute_tool(name, args)
                reasoning = _compose_reasoning(name, args, output)
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                args, output = {}, {"error": str(exc)}
                reasoning = f"Pemanggilan {name} gagal: {exc}"
            runs.append((name, args, output, reasoning))
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "name": name,
                "content": json.dumps(output, ensure_ascii=False),
            })
    return runs


def _compose_reasoning(name: str, args: dict, output: dict) -> str:
    """Concise Indonesian explanation of a tool call and its finding."""
    if "error" in output:
        return f"{name}: {output['error']}"
    if name == "normalize_uom":
        return (
            f"Konversi {args.get('uom_grn')} → {args.get('uom_po')} dengan faktor "
            f"{args.get('conversion_factor'):g}: GRN setara "
            f"{output['converted_grn_qty']:g} {args.get('uom_po')}, kekurangan "
            f"{output['shortage_in_po_uom']:g}, selisih {_fmt_rp(output['variance_idr'])}."
        )
    if name == "check_paid_po_history":
        return "Memeriksa riwayat pembayaran — " + output["reason"]
    if name == "draft_dispute":
        return (
            f"Menyusun draf komplain kepada {args.get('vendor_name')}: selisih "
            f"{_fmt_rp(args.get('variance_idr') or 0)}, usulan bayar "
            f"{_fmt_rp(args.get('payable_amount_idr') or 0)}."
        )
    return f"{name} dipanggil."


# --------------------------------------------------------------------------
# Orchestration and result merging
# --------------------------------------------------------------------------


def _opencode_config() -> tuple[str | None, str | None, str | None]:
    return (
        os.environ.get("OPENCODE_API_KEY"),
        os.environ.get("OPENCODE_BASE_URL"),
        os.environ.get("OPENCODE_MODEL"),
    )


@observe(name="agentic-investigation")
def run_agentic_investigation(
    po_doc: dict, grn_doc: dict, invoice_doc: dict,
    deterministic_result: dict, paid_history: list[dict],
) -> dict:
    """Resolve escalated anomalies and return the merged investigation result.

    Consumes the ``run_deterministic_check`` output contract and returns:
    ``po_total_idr``, ``invoice_total_idr``, ``financial_variance_idr``,
    ``payable_amount_idr``, ``recommended_status``, ``dispute_draft``,
    ``line_comparisons`` (updated), ``agent_traces``.
    """
    key, base, model = _opencode_config()
    if key and base and model:
        runs = _llm_investigation(
            po_doc, grn_doc, invoice_doc, deterministic_result,
            paid_history, key, base, model,
        )
    else:
        runs = _fallback_investigation(
            po_doc, grn_doc, invoice_doc, deterministic_result, paid_history
        )

    lines = [dict(line) for line in deterministic_result["line_comparisons"]]

    # Apply normalize_uom outputs to their UOM_MISMATCH lines (matched by the
    # uom pair; the spec's tool signature carries no line_no).
    consumed: set[int] = set()
    for name, args, output, _ in runs:
        if name != "normalize_uom" or "error" in output:
            continue
        for line in lines:
            if id(line) in consumed:
                continue
            if (
                _norm(line.get("uom_po")) == _norm(args.get("uom_po"))
                and _norm(line.get("uom_grn")) == _norm(args.get("uom_grn"))
            ):
                line["variance_idr"] = output["variance_idr"]
                if output["shortage_in_po_uom"] > 0:
                    line["flag_type"] = FLAG_UOM_AND_QTY_SHORTAGE
                line["agent_normalization_note"] = output["normalization_note"]
                consumed.add(id(line))
                break

    history_checks = [
        output for name, _, output, _ in runs
        if name == "check_paid_po_history" and "error" not in output
    ]
    near_duplicate = history_checks[0] if history_checks else None

    if near_duplicate and near_duplicate.get("matched_bundle_id"):
        for line in lines:
            if line.get("flag_type") in (None, FLAG_CLEAN):
                line["flag_type"] = FLAG_NEAR_DUPLICATE
                line["agent_normalization_note"] = near_duplicate["reason"]

    # Draft the dispute letter for unresolved discrepancies. When the LLM
    # already drafted one, keep it and do not draft a second time.
    already_drafted = any(
        name == "draft_dispute" and "dispute_draft" in output
        for name, _, output, _ in runs
    )
    dispute_draft = next(
        (
            output["dispute_draft"]
            for name, _, output, _ in reversed(runs)
            if name == "draft_dispute" and "dispute_draft" in output
        ),
        None,
    )
    if not already_drafted and not (near_duplicate and near_duplicate.get("is_duplicate")):
        financial_variance_idr = sum(line.get("variance_idr") or 0 for line in lines)
        unresolved = [
            line for line in lines
            if line.get("flag_type") not in (None, FLAG_CLEAN)
        ]
        if financial_variance_idr > 0 or unresolved or (
            near_duplicate and near_duplicate.get("matched_bundle_id")
        ):
            reasons = [_line_reason(line).rstrip(".") for line in unresolved]
            if (
                near_duplicate
                and near_duplicate.get("matched_bundle_id")
                and near_duplicate["reason"].rstrip(".") not in reasons
            ):
                reasons.append(near_duplicate["reason"].rstrip("."))
            invoice_total_idr = deterministic_result["invoice_total_idr"]
            draft_args = {
                "vendor_name": invoice_doc.get("vendor_name")
                or po_doc.get("vendor_name") or "",
                "po_number": po_doc.get("doc_number"),
                "grn_number": grn_doc.get("doc_number"),
                "invoice_number": invoice_doc.get("doc_number"),
                "variance_idr": financial_variance_idr,
                "payable_amount_idr": max(0, invoice_total_idr - financial_variance_idr),
                "reason_summary": "; ".join(reasons) + ".",
            }
            draft_output = draft_dispute(**draft_args)
            dispute_draft = draft_output["dispute_draft"]
            reasoning = (
                f"Menyusun draf komplain kepada {draft_args['vendor_name']}: "
                f"selisih {_fmt_rp(financial_variance_idr)}, usulan bayar "
                f"{_fmt_rp(draft_args['payable_amount_idr'])}."
            )
            runs.append(("draft_dispute", draft_args, draft_output, reasoning))

    # Recompute totals with pure Python.
    financial_variance_idr = sum(line.get("variance_idr") or 0 for line in lines)
    payable_amount_idr = max(
        0, deterministic_result["invoice_total_idr"] - financial_variance_idr
    )
    if near_duplicate and near_duplicate.get("is_duplicate"):
        recommended_status = STATUS_BLOCKED_DUPLICATE
    else:
        recommended_status = STATUS_WAITING_HITL

    traces = [
        {
            "step_no": index,
            "tool_name": name,
            "tool_input": args,
            "tool_output": output,
            "reasoning": reasoning,
        }
        for index, (name, args, output, reasoning) in enumerate(runs, start=1)
    ]

    return {
        "po_total_idr": deterministic_result["po_total_idr"],
        "invoice_total_idr": deterministic_result["invoice_total_idr"],
        "financial_variance_idr": financial_variance_idr,
        "payable_amount_idr": payable_amount_idr,
        "recommended_status": recommended_status,
        "dispute_draft": dispute_draft,
        "line_comparisons": lines,
        "agent_traces": traces,
    }
