"""Benchmark evaluation runner for the 12 VeriTiga bundles (D-09).

Runs every benchmark bundle (BND-01..BND-12) against the live verification
pipeline, compares the results with ``data/three_way_match_ground_truth.csv``,
prints a Markdown summary (stdout + ``reports/benchmark_eval_summary.md``),
and — when Langfuse credentials are configured — upserts the ground truth as
the ``veritiga-benchmark-12`` dataset and records per-bundle accuracy scores
via the Langfuse v5 SDK.

Notes on the evaluation model:

- Historical paid bundles (``path == "historical"``) are never re-run — the
  pipeline refuses decided bundles and re-running them would destroy the paid
  history the duplicate/near-duplicate checks depend on. Their stored status
  is verified instead, and their zeroed stored totals are the expected values.
- ``expected_path`` reflects the pipeline's execution-path tagging:
  ``deterministic`` (no agent escalation), ``agentic`` (agent traces present),
  or ``historical`` (paid records kept as reference data).
- The "zero agent LLM calls" metric counts bundles the pipeline resolved
  without any agent escalation. When the server runs without ``OPENCODE_*``
  configured, agentic escalations also execute with zero LLM calls (the
  deterministic fallback planner), so the effective zero-LLM count is all
  bundles.

Uses only ``httpx`` (installed with the backend environment via langfuse)
and the standard library. No new third-party dependencies.
"""

import csv
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Local convenience: pick up backend/.env when present (never overrides the
# process environment, so CI can still inject everything via env vars).
load_dotenv(BACKEND_DIR / ".env", override=False)

GROUND_TRUTH_PATH = BACKEND_DIR / "data" / "three_way_match_ground_truth.csv"
REPORT_PATH = BACKEND_DIR / "reports" / "benchmark_eval_summary.md"

BENCHMARK_IDS = [f"BND-{index:02d}" for index in range(1, 13)]
HISTORICAL_PATH = "historical"
DATASET_NAME = "veritiga-benchmark-12"
SCORE_METRICS = ("variance_exact_match", "payable_exact_match", "status_match")

API_BASE_URL = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")


def load_ground_truth() -> dict[str, dict[str, Any]]:
    """Read the expected outcomes keyed by bundle_id."""
    with open(GROUND_TRUTH_PATH, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    ground_truth: dict[str, dict[str, Any]] = {}
    for row in rows:
        ground_truth[row["bundle_id"]] = {
            "expected_status": row["expected_status"],
            "expected_variance_idr": int(row["expected_variance_idr"]),
            "expected_payable_idr": int(row["expected_payable_idr"]),
            "expected_path": row["expected_path"],
        }
    missing = [bundle_id for bundle_id in BENCHMARK_IDS if bundle_id not in ground_truth]
    if missing:
        raise SystemExit(f"Ground truth missing entries: {', '.join(missing)}")
    return ground_truth


def reset_bundle(client: httpx.Client, bundle_id: str) -> None:
    """Sample-mode reset so decided bundles can run again."""
    response = client.post(
        f"{API_BASE_URL}/api/bundles",
        json={"sample_bundle_id": bundle_id},
        timeout=60,
    )
    response.raise_for_status()


def evaluate_bundle(
    client: httpx.Client, bundle_id: str, expected: dict[str, Any]
) -> dict[str, Any]:
    """Run one bundle through the pipeline and score the result."""
    row: dict[str, Any] = {
        "bundle_id": bundle_id,
        "path": expected["expected_path"],
        "latency_ms": 0.0,
        "expected_variance_idr": expected["expected_variance_idr"],
        "actual_variance_idr": None,
        "expected_payable_idr": expected["expected_payable_idr"],
        "actual_payable_idr": None,
        "expected_status": expected["expected_status"],
        "actual_status": None,
        "agent_tools": [],
        "error": None,
    }

    if expected["expected_path"] == HISTORICAL_PATH:
        detail = client.get(
            f"{API_BASE_URL}/api/bundles/{bundle_id}", timeout=60
        )
        detail.raise_for_status()
        payload = detail.json()
    else:
        reset_bundle(client, bundle_id)
        started = time.perf_counter()
        run = client.post(
            f"{API_BASE_URL}/api/bundles/{bundle_id}/run", timeout=120
        )
        row["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
        if run.status_code >= 500:
            row["error"] = f"HTTP {run.status_code} on /run"
            return row
        run.raise_for_status()
        detail = client.get(
            f"{API_BASE_URL}/api/bundles/{bundle_id}", timeout=60
        )
        detail.raise_for_status()
        payload = detail.json()

    row["actual_status"] = payload.get("status")
    row["actual_variance_idr"] = payload.get("financial_variance_idr")
    row["actual_payable_idr"] = payload.get("payable_amount_idr")
    row["agent_tools"] = [
        trace.get("tool_name") for trace in payload.get("agent_traces", [])
    ]

    row["variance_exact_match"] = (
        row["actual_variance_idr"] == row["expected_variance_idr"]
    )
    row["payable_exact_match"] = (
        row["actual_payable_idr"] == row["expected_payable_idr"]
    )
    row["status_match"] = row["actual_status"] == row["expected_status"]
    row["all_pass"] = (
        row["variance_exact_match"]
        and row["payable_exact_match"]
        and row["status_match"]
    )
    return row


def langfuse_enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def sync_langfuse(rows: list[dict[str, Any]], ground_truth: dict[str, dict[str, Any]]) -> None:
    """Upsert the dataset, dataset items, and per-bundle scores to Langfuse."""
    from langfuse import get_client

    client = get_client()

    try:
        client.get_dataset(name=DATASET_NAME)
    except Exception:
        client.create_dataset(
            name=DATASET_NAME,
            description=(
                "VeriTiga 3-way matching benchmark — 12 bundles with expected "
                "status, variance, payable amount, and execution path."
            ),
        )

    for row in rows:
        expected = ground_truth[row["bundle_id"]]
        client.create_dataset_item(
            dataset_name=DATASET_NAME,
            id=f"gt-{row['bundle_id']}",
            input={"bundle_id": row["bundle_id"]},
            expected_output={
                "expected_status": expected["expected_status"],
                "expected_variance_idr": expected["expected_variance_idr"],
                "expected_payable_idr": expected["expected_payable_idr"],
                "expected_path": expected["expected_path"],
            },
        )
        for metric in SCORE_METRICS:
            if metric == "status_match":
                comment = (
                    f"expected={expected['expected_status']}, "
                    f"actual={row['actual_status']}"
                )
            elif metric == "variance_exact_match":
                comment = (
                    f"expected={row['expected_variance_idr']}, "
                    f"actual={row['actual_variance_idr']}"
                )
            else:
                comment = (
                    f"expected={row['expected_payable_idr']}, "
                    f"actual={row['actual_payable_idr']}"
                )
            client.create_score(
                name=metric,
                value=1.0 if row[metric] else 0.0,
                session_id=row["bundle_id"],
                data_type="NUMERIC",
                comment=comment,
            )


def render_report(rows: list[dict[str, Any]]) -> str:
    """Markdown summary table plus aggregate metrics."""
    lines = [
        "# VeriTiga Benchmark Evaluation — 12 Bundel",
        "",
        "| Bundle ID | Path | Latency (ms) | Expected Variance | Actual Variance | Expected Payable | Actual Payable | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| {bundle_id} | {path} | {latency} | {ev} | {av} | {ep} | {ap} | {result} |".format(
                bundle_id=row["bundle_id"],
                path=row["path"],
                latency=(
                    f"{row['latency_ms']:.1f}"
                    if row["path"] != HISTORICAL_PATH
                    else "—"
                ),
                ev=row["expected_variance_idr"],
                av=row["actual_variance_idr"] if row["actual_variance_idr"] is not None else "—",
                ep=row["expected_payable_idr"],
                ap=row["actual_payable_idr"] if row["actual_payable_idr"] is not None else "—",
                result=("PASS" if row.get("all_pass") else "FAIL"),
            )
        )

    passed = sum(1 for row in rows if row.get("all_pass"))
    latencies = {
        "deterministic": [
            row["latency_ms"]
            for row in rows
            if row["path"] == "deterministic" and row["latency_ms"]
        ],
        "agentic": [
            row["latency_ms"]
            for row in rows
            if row["path"] == "agentic" and row["latency_ms"]
        ],
    }
    zero_agent = sum(1 for row in rows if not row["agent_tools"])

    lines.extend(
        [
            "",
            f"**Akurasi keseluruhan: {passed} / {len(rows)}**",
            "",
            f"- Rata-rata latency `path:deterministic`: "
            f"{statistics.fmean(latencies['deterministic']):.1f} ms "
            f"({len(latencies['deterministic'])} bundel)"
            if latencies["deterministic"]
            else "- Rata-rata latency `path:deterministic`: —",
        ]
    )
    lines.append(
        f"- Rata-rata latency `path:agentic`: "
        f"{statistics.fmean(latencies['agentic']):.1f} ms "
        f"({len(latencies['agentic'])} bundel)"
        if latencies["agentic"]
        else "- Rata-rata latency `path:agentic`: —"
    )
    lines.extend(
        [
            f"- Bundel tanpa panggilan LLM agen: {zero_agent} "
            "(tanpa eskalasi agen sama sekali; bila server berjalan tanpa "
            "`OPENCODE_*`, eskalasi agentic pun memakai planner fallback "
            "deterministik sehingga total panggilan LLM adalah 0).",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    ground_truth = load_ground_truth()
    rows: list[dict[str, Any]] = []

    with httpx.Client() as client:
        for bundle_id in BENCHMARK_IDS:
            rows.append(
                evaluate_bundle(client, bundle_id, ground_truth[bundle_id])
            )

    server_errors = [row for row in rows if row["error"]]
    if server_errors:
        for row in server_errors:
            print(f"ERROR {row['bundle_id']}: {row['error']}", file=sys.stderr)

    if langfuse_enabled():
        sync_langfuse(rows, ground_truth)
        from langfuse import get_client

        get_client().flush()
        print("Skor akurasi tersinkron ke Langfuse (dataset veritiga-benchmark-12).")
    else:
        print(
            "WARNING: LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY tidak diset — "
            "evaluasi lokal tetap berjalan tanpa scoring Langfuse."
        )

    report = render_report(rows)
    print(report)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report + "\n", encoding="utf-8")
    print(f"\nLaporan tersimpan di {REPORT_PATH}")

    passed = sum(1 for row in rows if row.get("all_pass"))
    return 0 if passed == len(rows) and not server_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
