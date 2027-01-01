"""Voucher PDF generation (BE milestone).

Stub scope: resolves the URL at which the approval voucher PDF will be
served once generation is implemented. No PDF bytes are produced yet; the
endpoint behind the URL lands with the BE milestone.
"""

VOUCHER_PDF_PATH = "/api/bundles/{bundle_id}/pdf"


def voucher_pdf_url(bundle_id: str) -> str:
    """Return the download URL for a bundle's decision voucher PDF."""
    return VOUCHER_PDF_PATH.format(bundle_id=bundle_id)
