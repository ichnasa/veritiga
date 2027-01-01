# VeriTiga

**VeriTiga** is a 3-way matching web application for accounts payable teams. It reconciles **Purchase Orders (PO)**, **Goods Received Notes (GRN)**, and **vendor invoices** into a single bundle, flags every discrepancy, drafts the dispute letter, and routes the final call to a human reviewer (HITL — human in the loop).

## Key Features

- **3-way matching** — line-by-line reconciliation of PO ↔ GRN ↔ invoice with configurable price and quantity tolerances.
- **Discrepancy flags** — quantity, unit price, unit of measure, item description, and missing-line mismatches.
- **Duplicate invoice detection** — an invoice number already seen on another bundle blocks the bundle automatically.
- **AI-assisted pipeline** — document extraction and dispute drafting via the OpenCode API (stub modules are wired now; the LLM behavior lands with the AI-1 / AI-2 milestones).
- **Agent audit trail** — every pipeline step is stored as a trace with tool name, input, output, and reasoning.
- **Human in the loop** — approve the voucher, hold & dispute, or reject the duplicate; every decision is recorded with the reviewer's name and note.
- **One-command deploy** — the Render Blueprint in `render.yaml` provisions PostgreSQL, the API, and the web app.

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | React, Vite, TypeScript, Tailwind CSS, shadcn/ui |
| Backend | Python, FastAPI, Pydantic, Uvicorn, LangChain |
| Database | PostgreSQL (psycopg 3) |
| AI | OpenCode API (extraction + dispute agent) |
| Hosting | Render (Blueprint) |

## System Prerequisites

- **Python 3.11+**
- **PostgreSQL 14+** reachable via `DATABASE_URL` (local install or Render)
- **Node.js 20+** with npm (frontend build)
- A **Render** account (only needed for deployment)

## Environment Variables

Copy `backend/.env.example` to `backend/.env` and fill in:

| Variable | Example | Description |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql://user:password@host:5432/veritiga?sslmode=require` | PostgreSQL connection string. |
| `OPENCODE_API_KEY` | `oc-...` | OpenCode API key for LLM calls. |
| `OPENCODE_BASE_URL` | `https://api.opencode.ai/v1` | OpenCode API base URL. |
| `OPENCODE_MODEL` | `qwen/qwen3-coder` | Model used for extraction and dispute drafting. |
| `ALLOWED_ORIGINS` | `*` | Comma-separated allowed CORS origins. |
| `DEFAULT_PRICE_TOLERANCE_PCT` | `1.0` | Allowed unit-price deviation (%) before flagging a line. |
| `DEFAULT_QTY_TOLERANCE_PCT` | `0.0` | Allowed quantity deviation (%) before flagging a line. |
| `LANGFUSE_PUBLIC_KEY` | `pk-lf-...` | Optional. Langfuse project key for LLM observability. Tracing is silently skipped when unset. |
| `LANGFUSE_SECRET_KEY` | `sk-lf-...` | Optional. Langfuse secret key. |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Optional. Langfuse Cloud region or self-host URL (OTLP ingestion). |

The frontend reads `VITE_API_URL`; on Render it is injected automatically by the Blueprint. Locally it defaults to `http://localhost:8000`.

## Getting Started

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then set DATABASE_URL
uvicorn main:app --host 0.0.0.0 --port 8000
```

The schema is applied automatically at startup (`schema.sql` is idempotent), then the 12 benchmark bundles (`BND-01`..`BND-12`) are auto-seeded from `backend/data/three_way_match_benchmark_12_bundles.json` — idempotently, so restarts never duplicate rows. Interactive API docs: <http://localhost:8000/docs>.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

The dev server shows the backend connection status by calling `GET /health`.

### 3. Deploy to Render

Push the repository, then in Render choose **New → Blueprint** and select it. `render.yaml` provisions:

- `veritiga-db` — PostgreSQL (Singapore, free plan)
- `veritiga-api` — FastAPI service (Singapore, free plan, `/health` check)
- `veritiga-web` — static React build with the `/*` → `/index.html` rewrite

You will be prompted for the three `OPENCODE_*` values during setup.

## Usage Example

The 12 benchmark bundles are seeded at startup. Load a sample (or upload your own documents), run the matching, review, and decide:

```bash
# 1. Load a sample bundle (resets it to UPLOADED) — or upload three files
curl -X POST http://localhost:8000/api/bundles \
  -H "Content-Type: application/json" -d '{"sample_bundle_id": "BND-09"}'
# or: curl -X POST http://localhost:8000/api/bundles \
#        -F po_file=@po.pdf -F grn_file=@grn.pdf -F invoice_file=@invoice.pdf

# 2. Run extraction + deterministic matching + agent dispute draft
curl -X POST http://localhost:8000/api/bundles/BND-09/run

# 3. Review comparisons, agent traces, and the dispute draft
curl http://localhost:8000/api/bundles/BND-09

# 4. Record the human decision
curl -X POST http://localhost:8000/api/bundles/BND-09/decision \
  -H "Content-Type: application/json" \
  -d '{"action": "HOLD_AND_DISPUTE", "reviewer_name": "Staf AP"}'
```

Full request/response examples: [`docs/api-contract.md`](docs/api-contract.md).

## Demo Credentials

**No login is required.** VeriTiga ships without authentication — open the web app or call the API directly. Add an authentication layer before processing real financial data in production.

## License & Acknowledgments

VeriTiga is released under the **MIT License** (add the `LICENSE` file before publishing the repository).

Built on [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/), [psycopg](https://www.psycopg.org/), [LangChain](https://python.langchain.com/), [React](https://react.dev/), [Vite](https://vite.dev/), [Tailwind CSS](https://tailwindcss.com/), [shadcn/ui](https://ui.shadcn.com/), and [Render](https://render.com). AI features are powered by the OpenCode API; LLM observability via [Langfuse](https://langfuse.com).
