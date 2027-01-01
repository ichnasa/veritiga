"""Production smoke test for the deployed VeriTiga stack (D-11).

Verifies the public Render backend and frontend end-to-end without
authentication: health, seeded benchmark data, the four core demo
scenarios (BND-01, BND-04, BND-09, BND-11), HITL decision persistence,
Trace-to-Source ``extracted_docs``, and on-the-fly PDF generation.

Usage:

    python backend/scripts/smoke_test_prod.py \
        --api-url https://veritiga-api.onrender.com \
        --fe-url https://veritiga-web.onrender.com [--reset-samples]

``PROD_API_URL`` / ``PROD_FRONTEND_URL`` environment variables work as
alternatives to the CLI flags. The script fails fast (exit 1) without an
API URL.

Notes on scenario expectations (aligned with the verified API contract in
docs/api-contract.md):

- BND-09 is the canonical UoM case (Keramik 40x40 Putih, "1 Dus = 6
  keping", GRN 280 keping): expected financial_variance_idr is 200000.
- BND-11 shares a PO with the paid BND-12 under a different invoice, so
  the pipeline escalates it for human review: expected status is
  WAITING_HITL with a check_paid_po_history trace (not an outright
  block).
- Every scenario first resets its bundle via sample mode so the smoke can
  run repeatedly against a decided demo state; the reset also refreshes
  the stored benchmark documents.
"""

import argparse
import os
import sys
from typing import Any

import httpx
from dotenv import load_dotenv

from pathlib import Path

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

HTTP_TIMEOUT = 60.0  # Render Free Tier cold starts
DEMO_SCENARIOS = ("BND-01", "BND-04", "BND-09", "BND-11")

results: list[tuple[bool, str]] = []


def check(condition: bool, label: str, detail: str = "") -> bool:
    """Record one assertion and print its status line."""
    line = f"[{'PASS' if condition else 'FAIL'}] {label}"
    if detail and not condition:
        line += f" — {detail}"
    print(line)
    results.append((condition, label))
    return condition


def reset_sample(client: httpx.Client, api_url: str, bundle_id: str) -> bool:
    """Sample-mode reset: back to UPLOADED with fresh benchmark documents."""
    response = client.post(
        f"{api_url}/api/bundles", json={"sample_bundle_id": bundle_id}
    )
    return response.status_code in (200, 201)


def run_bundle(client: httpx.Client, api_url: str, bundle_id: str) -> dict[str, Any]:
    response = client.post(f"{api_url}/api/bundles/{bundle_id}/run")
    check(
        response.status_code == 200,
        f"{bundle_id} POST /run -> 200",
        f"got HTTP {response.status_code}: {response.text[:120]}",
    )
    return response.json() if response.status_code == 200 else {}


def bundle_detail(client: httpx.Client, api_url: str, bundle_id: str) -> dict[str, Any]:
    response = client.get(f"{api_url}/api/bundles/{bundle_id}")
    check(
        response.status_code == 200,
        f"{bundle_id} GET detail -> 200",
        f"got HTTP {response.status_code}",
    )
    return response.json() if response.status_code == 200 else {}


def decide(
    client: httpx.Client,
    api_url: str,
    bundle_id: str,
    action: str,
    expected_status: str,
) -> None:
    response = client.post(
        f"{api_url}/api/bundles/{bundle_id}/decision",
        json={"action": action, "reviewer_name": "Smoke Test"},
    )
    ok = response.status_code == 200
    check(ok, f"{bundle_id} decision {action} -> 200", f"HTTP {response.status_code}")
    if ok:
        payload = response.json()
        check(
            payload.get("status") == expected_status,
            f"{bundle_id} status -> {expected_status}",
            f"got {payload.get('status')}",
        )


def fetch_pdf(client: httpx.Client, api_url: str, bundle_id: str) -> None:
    response = client.get(f"{api_url}/api/bundles/{bundle_id}/pdf")
    ok = response.status_code == 200
    check(ok, f"{bundle_id} GET /pdf -> 200", f"HTTP {response.status_code}")
    if not ok:
        return
    check(
        response.headers.get("content-type", "").startswith("application/pdf"),
        f"{bundle_id} /pdf Content-Type application/pdf",
        response.headers.get("content-type", ""),
    )
    check(
        response.content.startswith(b"%PDF-"),
        f"{bundle_id} /pdf body starts with %PDF-",
        response.content[:8].decode("latin-1", "replace"),
    )


def scenario_bnd01(client: httpx.Client, api_url: str) -> None:
    print("\n— Skenario 1: BND-01 (jalur deterministik bersih)")
    reset_sample(client, api_url, "BND-01")
    run_bundle(client, api_url, "BND-01")
    detail = bundle_detail(client, api_url, "BND-01")
    if detail:
        check(
            detail.get("status") == "WAITING_HITL", "BND-01 status WAITING_HITL",
            f"got {detail.get('status')}",
        )
        check(
            detail.get("financial_variance_idr") == 0,
            "BND-01 financial_variance_idr == 0",
            f"got {detail.get('financial_variance_idr')}",
        )
        check(
            detail.get("agent_traces") == [],
            "BND-01 agent_traces == []",
            f"got {detail.get('agent_traces')}",
        )
        docs = detail.get("extracted_docs") or {}
        check(
            all(docs.get(key) for key in ("PO", "GRN", "INVOICE")),
            "BND-01 extracted_docs berisi PO, GRN, INVOICE",
            f"keys: {list(docs)}",
        )
    decide(client, api_url, "BND-01", "APPROVE_VOUCHER", "APPROVED_VOUCHER")
    fetch_pdf(client, api_url, "BND-01")


def scenario_bnd04(client: httpx.Client, api_url: str) -> None:
    print("\n— Skenario 2: BND-04 (normalisasi UoM agentic)")
    reset_sample(client, api_url, "BND-04")
    run_bundle(client, api_url, "BND-04")
    detail = bundle_detail(client, api_url, "BND-04")
    if detail:
        check(
            detail.get("status") == "WAITING_HITL", "BND-04 status WAITING_HITL",
            f"got {detail.get('status')}",
        )
        tools = [trace.get("tool_name") for trace in detail.get("agent_traces", [])]
        check(
            "normalize_uom" in tools and "draft_dispute" in tools,
            "BND-04 traces berisi normalize_uom + draft_dispute",
            f"got {tools}",
        )
        check(
            bool(detail.get("dispute_draft")),
            "BND-04 dispute_draft terisi",
        )
    decide(client, api_url, "BND-04", "HOLD_AND_DISPUTE", "DISPUTED")
    fetch_pdf(client, api_url, "BND-04")


def scenario_bnd09(client: httpx.Client, api_url: str) -> None:
    print("\n— Skenario 3: BND-09 (variance kuantitas lintas satuan, kasus kanonik)")
    reset_sample(client, api_url, "BND-09")
    run_bundle(client, api_url, "BND-09")
    detail = bundle_detail(client, api_url, "BND-09")
    if detail:
        check(
            detail.get("status") == "WAITING_HITL", "BND-09 status WAITING_HITL",
            f"got {detail.get('status')}",
        )
        check(
            detail.get("financial_variance_idr") == 200000,
            "BND-09 financial_variance_idr == 200000 (kasus 1 Dus = 6 keping)",
            f"got {detail.get('financial_variance_idr')}",
        )
        tools = [trace.get("tool_name") for trace in detail.get("agent_traces", [])]
        check(
            "draft_dispute" in tools,
            "BND-09 traces berisi draft_dispute",
            f"got {tools}",
        )


def scenario_bnd11(client: httpx.Client, api_url: str) -> None:
    print("\n— Skenario 4: BND-11 (near-duplicate, eskalasi HITL)")
    reset_sample(client, api_url, "BND-11")
    run_bundle(client, api_url, "BND-11")
    detail = bundle_detail(client, api_url, "BND-11")
    if detail:
        check(
            detail.get("status") == "WAITING_HITL",
            "BND-11 status WAITING_HITL (near-duplicate, reviu HITL)",
            f"got {detail.get('status')}",
        )
        tools = [trace.get("tool_name") for trace in detail.get("agent_traces", [])]
        check(
            "check_paid_po_history" in tools,
            "BND-11 traces berisi check_paid_po_history",
            f"got {tools}",
        )
    decide(client, api_url, "BND-11", "REJECT_DUPLICATE", "REJECTED")
    fetch_pdf(client, api_url, "BND-11")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=os.environ.get("PROD_API_URL"))
    parser.add_argument("--fe-url", default=os.environ.get("PROD_FRONTEND_URL"))
    parser.add_argument(
        "--reset-samples",
        action="store_true",
        help="Reset BND-01/04/09/11 ke UPLOADED setelah pengujian (demo bersih untuk juri).",
    )
    args = parser.parse_args()

    if not args.api_url:
        print(
            "[FAIL] PROD_API_URL tidak diset — berikan --api-url atau environment "
            "PROD_API_URL.",
            file=sys.stderr,
        )
        return 1

    api_url = args.api_url.rstrip("/")
    fe_url = (args.fe_url or "").rstrip("/")
    print(f"Target API : {api_url}")
    print(f"Target FE   : {fe_url or '(tidak diuji)'}")

    with httpx.Client(timeout=HTTP_TIMEOUT) as client:
        print("\n— Kesehatan layanan & data ter-seed")
        response = client.get(f"{api_url}/health")
        ok = check(response.status_code == 200, "GET /health -> 200", f"HTTP {response.status_code}")
        if ok:
            payload = response.json()
            check(
                payload.get("status") == "healthy" and payload.get("database") == "connected",
                "PostgreSQL terhubung (status healthy / database connected)",
                f"got {payload}",
            )

        response = client.get(f"{api_url}/api/bundles")
        ok = check(response.status_code == 200, "GET /api/bundles -> 200", f"HTTP {response.status_code}")
        if ok:
            bundles = response.json()
            check(
                len(bundles) >= 12,
                f"Minimal 12 bundel ter-seed (ditemukan {len(bundles)})",
            )
            ids = {bundle.get("id") for bundle in bundles}
            missing = [
                f"BND-{index:02d}"
                for index in range(1, 13)
                if f"BND-{index:02d}" not in ids
            ]
            check(not missing, "BND-01..BND-12 semuanya ada", f"missing: {missing}")

        if fe_url:
            response = client.get(fe_url)
            ok = check(response.status_code == 200, "GET frontend -> 200", f"HTTP {response.status_code}")
            if ok:
                check(
                    '<div id="root">' in response.text,
                    "Frontend memuat shell React (<div id=\"root\">)",
                )

        scenario_bnd01(client, api_url)
        scenario_bnd04(client, api_url)
        scenario_bnd09(client, api_url)
        scenario_bnd11(client, api_url)

        if args.reset_samples:
            print("\n— Reset sampel demo untuk juri")
            for bundle_id in DEMO_SCENARIOS:
                check(
                    reset_sample(client, api_url, bundle_id),
                    f"{bundle_id} di-reset ke UPLOADED",
                )

    passed = sum(1 for condition, _ in results if condition)
    failed = len(results) - passed
    print(f"\nRingkasan: {passed} PASS, {failed} FAIL dari {len(results)} pemeriksaan.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
