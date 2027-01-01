"""Idempotent benchmark seeder.

Reads ``backend/data/three_way_match_benchmark_12_bundles.json`` and inserts
each bundle (``BND-01`` .. ``BND-12``) at startup:

- ``bundles`` rows use ``ON CONFLICT (id) DO NOTHING`` — re-seeding never
  duplicates or overwrites existing rows;
- PO/GRN/INVOICE payloads go into ``extracted_docs`` only when the bundle has
  zero extracted documents;
- status is ``UPLOADED`` for work-in-progress bundles and
  ``APPROVED_VOUCHER`` for records marked ``"historical_paid": true``
  (paid history used by the AI-2 near-duplicate detection).

A missing benchmark file is not an error: the seeder warns and returns so
the service still boots without benchmark data.
"""

import json
import logging
from pathlib import Path

from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, ValidationError

from database import connect_db

logger = logging.getLogger(__name__)

BENCHMARK_PATH = (
    Path(__file__).resolve().parent / "data" / "three_way_match_benchmark_12_bundles.json"
)
DEFAULT_STATUS = "UPLOADED"
HISTORICAL_PAID_STATUS = "APPROVED_VOUCHER"

DOC_KEYS = (("PO", "po"), ("GRN", "grn"), ("INVOICE", "invoice"))


class _SeedDoc(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[dict]


class _SeedBundle(BaseModel):
    # Lenient on purpose: the benchmark file may carry extra metadata fields.
    model_config = ConfigDict(extra="ignore")

    id: str
    vendor_name: str
    vendor_id: str | None = None
    po_number: str | None = None
    grn_number: str | None = None
    invoice_number: str | None = None
    historical_paid: bool = False
    po: _SeedDoc
    grn: _SeedDoc
    invoice: _SeedDoc


def load_benchmark_bundles() -> list[dict] | None:
    """Return the raw benchmark bundle dicts, or None when the file is absent."""
    if not BENCHMARK_PATH.is_file():
        return None
    data = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON array of bundles in {BENCHMARK_PATH.name}.")
    return data


def seed_bundle(conn: Connection, bundle: dict, *, status: str | None = None) -> None:
    """Insert one benchmark bundle idempotently; the caller owns the transaction.

    ``status`` overrides the dataset's own status derivation (sample mode
    always resets to ``UPLOADED``).
    """
    validated = _SeedBundle.model_validate(bundle)
    bundle_status = status or (
        HISTORICAL_PAID_STATUS if validated.historical_paid else DEFAULT_STATUS
    )
    conn.execute(
        "INSERT INTO bundles (id, vendor_id, vendor_name, po_number, grn_number, "
        "invoice_number, status) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (id) DO NOTHING",
        (
            validated.id,
            validated.vendor_id,
            validated.vendor_name,
            validated.po_number,
            validated.grn_number,
            validated.invoice_number,
            bundle_status,
        ),
    )
    stored = conn.execute(
        "SELECT COUNT(*) AS n FROM extracted_docs WHERE bundle_id = %s", (validated.id,)
    ).fetchone()["n"]
    if stored:
        return
    for doc_type, key in DOC_KEYS:
        conn.execute(
            "INSERT INTO extracted_docs (bundle_id, doc_type, raw_json) VALUES (%s, %s, %s)",
            (validated.id, doc_type, Jsonb(bundle[key])),
        )


def seed_benchmark_bundles() -> None:
    """Seed all benchmark bundles in a single transaction (startup hook)."""
    bundles = load_benchmark_bundles()
    if bundles is None:
        logger.warning("Benchmark file %s not found — skipping auto-seed.", BENCHMARK_PATH)
        return
    with connect_db() as conn:  # one transaction, committed on success
        for bundle in bundles:
            try:
                seed_bundle(conn, bundle)
            except ValidationError as exc:
                raise RuntimeError(
                    f"Malformed benchmark bundle {bundle.get('id', '?')}: {exc}"
                ) from exc
    logger.info("Benchmark seed complete: %d bundle(s) processed.", len(bundles))
