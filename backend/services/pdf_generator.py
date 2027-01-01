"""On-the-fly decision PDF generation (BE milestone: voucher & dispute).

Renders the PDF for a bundle's recorded HITL decision with ReportLab:

- ``APPROVE_VOUCHER``  -> Payment Voucher (bundle metadata, line summary,
  financial totals, approval sign-off).
- ``HOLD_AND_DISPUTE`` -> Dispute Letter (the final dispute text as
  recorded by the reviewer).
- ``REJECT_DUPLICATE`` -> Rejection memo (duplicate-billing notice).

The endpoint (``GET /api/bundles/{bundle_id}/pdf``) generates bytes on
request; nothing is written to disk.
"""

import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

VOUCHER_PDF_PATH = "/api/bundles/{bundle_id}/pdf"


def voucher_pdf_url(bundle_id: str) -> str:
    """Return the download URL for a bundle's decision voucher PDF."""
    return VOUCHER_PDF_PATH.format(bundle_id=bundle_id)


def _fmt_idr(amount) -> str:
    return f"Rp{int(amount or 0):,}".replace(",", ".")


def _fmt_dt(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).strftime(
            "%d %b %Y %H:%M UTC"
        )
    except ValueError:
        return str(iso)


def _base_styles() -> dict[str, ParagraphStyle]:
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "VtTitle", parent=styles["Title"], fontSize=16, spaceAfter=6
        ),
        "subtitle": ParagraphStyle(
            "VtSubtitle", parent=styles["Normal"], fontSize=9, textColor=colors.grey
        ),
        "body": ParagraphStyle(
            "VtBody", parent=styles["Normal"], fontSize=10, leading=14
        ),
        "letter": ParagraphStyle(
            "VtLetter", parent=styles["Normal"], fontSize=10, leading=15
        ),
        "small": ParagraphStyle(
            "VtSmall", parent=styles["Normal"], fontSize=8, textColor=colors.grey
        ),
    }


def _meta_table(bundle: dict, style: dict[str, ParagraphStyle]) -> Table:
    rows = [
        ["ID Bundel", bundle.get("id", "-")],
        ["Vendor", bundle.get("vendor_name", "-")],
        ["Purchase Order", bundle.get("po_number") or "-"],
        ["Goods Received Note", bundle.get("grn_number") or "-"],
        ["Invoice", bundle.get("invoice_number") or "-"],
    ]
    table = Table(rows, colWidths=[45 * mm, 115 * mm])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _line_table(lines: list[dict]) -> Table:
    header = ["Baris", "Item", "Qty INV", "Harga INV", "Selisih (IDR)", "Flag"]
    rows = [header]
    for line in lines:
        rows.append(
            [
                str(line.get("line_no", "-")),
                str(line.get("item_inv") or line.get("item_po") or "-"),
                f"{line.get('qty_inv') or '-'} {line.get('uom_inv') or ''}".strip(),
                _fmt_idr(line.get("unit_price_inv") or 0),
                _fmt_idr(line.get("variance_idr") or 0),
                str(line.get("flag_type") or "-"),
            ]
        )
    table = Table(rows, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def generate_bundle_pdf(
    action: str, bundle: dict, decision: dict, lines: list[dict] | None = None
) -> bytes:
    """Render the decision PDF for one bundle; returns the raw bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, title=f"VeriTiga {action} {bundle.get('id', '')}"
    )
    styles = _base_styles()
    story: list = []

    if action == "APPROVE_VOUCHER":
        story.append(Paragraph("PAYMENT VOUCHER", styles["title"]))
        story.append(
            Paragraph("VeriTiga — 3-Way Matching PO / GRN / Invoice", styles["subtitle"])
        )
        story.append(Spacer(1, 8 * mm))
        story.append(_meta_table(bundle, styles))
        story.append(Spacer(1, 6 * mm))
        if lines:
            story.append(Paragraph("Rincian Barang", styles["body"]))
            story.append(Spacer(1, 2 * mm))
            story.append(_line_table(lines))
            story.append(Spacer(1, 6 * mm))
        totals = Table(
            [
                ["Total Invoice", _fmt_idr(bundle.get("invoice_total_idr"))],
                ["Selisih Finansial", _fmt_idr(bundle.get("financial_variance_idr"))],
                ["Nilai Layak Bayar", _fmt_idr(bundle.get("payable_amount_idr"))],
                ["Status", str(bundle.get("status", "-"))],
            ],
            colWidths=[45 * mm, 115 * mm],
        )
        totals.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(totals)
        story.append(Spacer(1, 10 * mm))
        story.append(
            Paragraph(
                f"Disetujui oleh: {decision.get('reviewer_name', '-')}<br/>"
                f"Waktu keputusan: {_fmt_dt(decision.get('decided_at'))}",
                styles["body"],
            )
        )
        if decision.get("reviewer_note"):
            story.append(Spacer(1, 3 * mm))
            story.append(
                Paragraph(f"Catatan: {decision['reviewer_note']}", styles["body"])
            )
    elif action == "HOLD_AND_DISPUTE":
        story.append(Paragraph("SURAT KOMPLAIN (DISPUTE LETTER)", styles["title"]))
        story.append(
            Paragraph("VeriTiga — 3-Way Matching PO / GRN / Invoice", styles["subtitle"])
        )
        story.append(Spacer(1, 8 * mm))
        story.append(_meta_table(bundle, styles))
        story.append(Spacer(1, 8 * mm))
        text = decision.get("final_dispute_text") or ""
        for raw_line in text.splitlines():
            story.append(Paragraph(raw_line.replace("&", "&amp;"), styles["letter"]))
        story.append(Spacer(1, 8 * mm))
        story.append(
            Paragraph(
                f"Reviewer: {decision.get('reviewer_name', '-')} — "
                f"{_fmt_dt(decision.get('decided_at'))}",
                styles["small"],
            )
        )
    else:
        story.append(Paragraph("NOTA PENOLAKAN (REJECTION MEMO)", styles["title"]))
        story.append(
            Paragraph("VeriTiga — 3-Way Matching PO / GRN / Invoice", styles["subtitle"])
        )
        story.append(Spacer(1, 8 * mm))
        story.append(_meta_table(bundle, styles))
        story.append(Spacer(1, 6 * mm))
        story.append(
            Paragraph(
                "Tagihan ditolak karena terindikasi penagihan ganda "
                "(duplikat faktur atau PO yang sudah pernah dibayar). "
                "Dokumen tidak diproses lebih lanjut.",
                styles["body"],
            )
        )
        story.append(Spacer(1, 6 * mm))
        if lines:
            story.append(_line_table(lines))
            story.append(Spacer(1, 6 * mm))
        story.append(
            Paragraph(
                f"Ditolak oleh: {decision.get('reviewer_name', '-')} — "
                f"{_fmt_dt(decision.get('decided_at'))}",
                styles["body"],
            )
        )
        if decision.get("reviewer_note"):
            story.append(Spacer(1, 3 * mm))
            story.append(
                Paragraph(f"Catatan: {decision['reviewer_note']}", styles["body"])
            )

    doc.build(story)
    return buffer.getvalue()
