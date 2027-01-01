# VeriTiga — Pencocokan Tiga Arah PO / GRN / Invoice

VeriTiga membandingkan tiga dokumen tagihan: Purchase Order (PO), Goods
Received Note (GRN), dan Invoice. Sistem menandai selisih kuantitas, harga,
satuan, dan faktur ganda. Sistem kemudian menyiapkan keputusan akhir untuk
 ditinjau oleh staf Accounts Payable (AP).

**Demo publik** (tanpa login):

- Aplikasi: <https://veritiga-web.onrender.com>
- API: <https://veritiga-api.onrender.com> (dokumen interaktif di `/docs`)

## 1. Ringkasan Proyek

Pencocokan tiga arah (3-way matching) memeriksa tagihan vendor sebelum
pembayaran. Pemeriksaan manual memakan waktu dan mudah melewatkan selisih.
VeriTiga memecahkan masalah ini dengan alur berikut:

1. Sistem memuat bundel yang berisi PO, GRN, dan Invoice.
2. Mesin aturan deterministik membandingkan isi ketiga dokumen tanpa LLM.
3. Agen AI menyelesaikan anomali yang butuh penalaran, seperti konversi
   satuan (`1 Dus = 6 keping`) dan kemiripan faktur historis.
4. Staf AP menyetujui, menahan, atau menolak tagihan melalui gerbang
   Human-in-the-Loop (HITL). Sistem membuat PDF voucher atau surat komplain.

Batasan MVP ini:

- Tidak ada login atau autentikasi. Demo terbuka untuk publik.
- Tidak ada object storage eksternal. Unggahan diproses di memori.

## 2. Arsitektur Hibrida & Alur Data

Arsitektur memisahkan dua jalur agar biaya LLM tetap rendah dan hasil dapat
diaudit:

- **Jalur deterministik** (`backend/services/deterministic.py`): aturan murni
  Python, 0 token LLM. Jalur ini memeriksa faktur ganda eksak, aritmetika
  invoice, dan setiap baris PO vs GRN vs Invoice dengan toleransi
  `DEFAULT_PRICE_TOLERANCE_PCT` (1,0%) dan `DEFAULT_QTY_TOLERANCE_PCT` (0,0%).
- **Jalur agen AI** (`backend/services/agent.py`): berjalan hanya bila mesin
  aturan meminta eskalasi (`requires_agentic_reasoning == true`). Agen
  memakai LangChain `bind_tools()` dengan tiga tool dan loop eksplisit
  maksimal 5 iterasi. Semua hitung Rupiah terjadi di dalam tool, bukan di
  teks LLM.

Tool agen:

| Tool | Fungsi |
| --- | --- |
| `normalize_uom` | Mengonversi qty GRN ke satuan PO dan menghitung kekurangan serta selisih Rupiah. |
| `check_paid_po_history` | Memeriksa faktur identik, pola revisi (contoh `INV-101` vs `INV-101-REV`), dan PO yang sama dengan faktur lunas berbeda. |
| `draft_dispute` | Menyusun draf surat komplain formal dalam Bahasa Indonesia. |

Setiap pemanggilan tool tersimpan ke tabel `agent_traces`
(`step_no`, `tool_name`, `tool_input`, `tool_output`, `reasoning`).

Gerbang HITL memutuskan status akhir bundel:

- `APPROVE_VOUCHER` → `APPROVED_VOUCHER`, PDF Payment Voucher.
- `HOLD_AND_DISPUTE` → `DISPUTED`, PDF Dispute Letter.
- `REJECT_DUPLICATE` → `REJECTED`, PDF Nota Penolakan.

Fitur Trace-to-Source di frontend menghubungkan anomali ke buktinya: strip
anomali melompat ke baris tabel yang disorot, tombol `Jejak Agen` membuka
langkah tool terkait, dan tombol `Lihat Sumber` membuka modal PO/GRN/Invoice
dari `extracted_docs`.

```mermaid
flowchart TD
    A["Unggah 3 file atau muat sampel"] --> B["extractor.py<br/>fast-path JSON tanpa LLM<br/>atau ChatOpenAI with_structured_output"]
    B --> C["deterministic.py<br/>4 pemeriksaan murni Python"]
    C -->|"anomali butuh penalaran"| D["agent.py<br/>LangChain bind_tools<br/>maks 5 iterasi"]
    C -->|"bersih"| E["Status: WAITING_HITL"]
    D --> E
    D --> F["agent_traces + draf komplain"]
    E --> G["Gerbang HITL<br/>Approve / Hold and Dispute / Reject"]
    G --> H["pdf_generator.py<br/>PDF sesuai keputusan"]
```

## 3. Tech Stack & Struktur Repositori

Backend (`backend/requirements.txt`):

| Library | Fungsi |
| --- | --- |
| `fastapi`, `uvicorn[standard]`, `pydantic` | API dan validasi skema. |
| `psycopg[binary]` | Koneksi PostgreSQL. |
| `langchain-core`, `langchain-openai`, `openai` | Klien LLM OpenCode dan tool calling. |
| `langfuse` (v5, `>=5.4,<6.0`) | Observabilitas LLM via OTLP. |
| `reportlab` | Pembuatan PDF voucher, surat komplain, dan nota penolakan. |
| `python-multipart`, `python-dotenv` | Unggahan file dan pembacaan `.env`. |

Frontend (`frontend/package.json`): React 19, Vite 6, TypeScript, Tailwind
CSS 4, dan 7 komponen `shadcn/ui` (`table`, `tabs`, `accordion`, `button`,
`input`, `textarea`, `dialog`) di atas `radix-ui`.

```text
veritiga/
├── render.yaml                  # Blueprint Render: db + api + web
├── README.md
├── docs/
│   └── api-contract.md           # Kontrak JSON seluruh endpoint
└── backend/
    ├── .env.example
    ├── requirements.txt
    ├── schema.sql               # 5 tabel PostgreSQL, idempotent
    ├── database.py               # Koneksi + get_db + init_db
    ├── seed.py                  # Auto-seed 12 bundel benchmark
    ├── main.py                  # 8 endpoint FastAPI
    ├── data/
    │   ├── three_way_match_benchmark_12_bundles.json
    │   └── three_way_match_ground_truth.csv
    ├── reports/
    │   └── benchmark_eval_summary.md
    ├── scripts/
    │   ├── eval_benchmark.py    # Evaluasi 12 bundel + skor Langfuse
    │   └── smoke_test_prod.py   # Smoke test produksi
    └── services/
        ├── llm_client.py        # get_llm() + get_langfuse_handler()
        ├── extractor.py         # Fast-path JSON + with_structured_output
        ├── deterministic.py     # 4 aturan murni, 0 token LLM
        ├── agent.py             # @tool x3 + bind_tools + loop maks 5
        └── pdf_generator.py     # PDF on-the-fly via reportlab
```

Frontend memakai struktur `frontend/src/components/`
(`BundleDashboard.tsx`, `CreateBundleDialog.tsx`, `BundleDetailView.tsx`,
`ui/`) dan `frontend/src/lib/` (`api.ts`, `mockData.ts`, `format.ts`,
`utils.ts`).

## 4. Skema Database & Kontrak API

Lima tabel PostgreSQL (`backend/schema.sql`, semua
`CREATE TABLE IF NOT EXISTS` sehingga aman dijalankan berulang):

| Tabel | Isi |
| --- |
| `bundles` | Satu bundel. `status` dibatasi `CHECK` ke 7 nilai: `UPLOADED`, `PROCESSING`, `WAITING_HITL`, `BLOCKED_DUPLICATE`, `APPROVED_VOUCHER`, `DISPUTED`, `REJECTED`. Menyimpan total tagihan, selisih, nilai layak bayar, dan draf komplain. |
| `extracted_docs` | Dokumen PO/GRN/INVOICE per bundel (`raw_json` JSONB, `confidence_score`). |
| `line_comparisons` | Perbandingan per baris: qty, satuan, harga, `flag_type`, `variance_idr`, `agent_normalization_note`. |
| `agent_traces` | Jejak setiap pemanggilan tool agen (input, output, reasoning). |
| `hitl_decisions` | Keputusan reviewer. `action` dibatasi ke `APPROVE_VOUCHER`, `HOLD_AND_DISPUTE`, `REJECT_DUPLICATE`. Satu baris per bundel (upsert). |

Endpoint dari `backend/main.py`:

| Method | Path | Fungsi |
| --- | --- | --- |
| `GET` | `/` | Status layanan. |
| `GET` | `/health` | Cek koneksi PostgreSQL. |
| `GET` | `/api/bundles` | Daftar semua bundel. |
| `POST` | `/api/bundles` | Buat bundel. Mode sampel (`{"sample_bundle_id": ...}`) atau unggah 3 file (`po_file`, `grn_file`, `invoice_file`). Respons `201`. |
| `POST` | `/api/bundles/{id}/run` | Jalankan pipeline: ekstraksi, aturan deterministik, lalu agen bila perlu. |
| `GET` | `/api/bundles/{id}` | Detail bundel: `line_comparisons`, `agent_traces`, `dispute_draft`, `hitl_decision`, dan `extracted_docs` (bukti sumber untuk modal Trace-to-Source). |
| `POST` | `/api/bundles/{id}/decision` | Simpan keputusan HITL (upsert) dan kembalikan `generated_pdf_url`. |
| `GET` | `/api/bundles/{id}/pdf` | Unduh PDF sesuai keputusan. `404` bila bundel belum punya keputusan. |

Contoh permintaan dan respons lengkap tersedia di
[`docs/api-contract.md`](docs/api-contract.md). Dokumen interaktif tersedia
di `GET /docs` saat server berjalan.

## 5. Prasyarat & Variabel Lingkungan

Prasyarat:

- Python 3.10 atau lebih baru.
- Node.js 20 atau lebih baru.
- PostgreSQL 14 atau lebih baru.

Salin `backend/.env.example` menjadi `backend/.env`, lalu isi:

| Variabel | Contoh | Status | Fungsi |
| --- | --- | --- | --- |
| `DATABASE_URL` | `postgresql://user:password@host:5432/veritiga?sslmode=require` | Wajib | Koneksi PostgreSQL. |
| `LLM_API_KEY` | `sk-...` | Wajib untuk ekstraksi file mentah | Kunci API LLM (OpenAI-compatible: Google AI Studio, OpenCode, OpenAI, dll.). |
| `LLM_BASE_URL` | `https://opencode.ai/inference/openai/v1` | Wajib untuk ekstraksi file mentah | Base URL OpenAI-compatible provider. |
| `LLM_MODEL` | nama model | Wajib untuk ekstraksi file mentah | Model untuk ekstraksi dan agen. |
| `ALLOWED_ORIGINS` | `*` | Wajib | Daftar origin CORS, pisahkan dengan koma. Default lokal: `http://localhost:5173,http://127.0.0.1:5173`. |
| `DEFAULT_PRICE_TOLERANCE_PCT` | `1.0` | Opsional | Toleransi kenaikan harga satuan sebelum ditandai. |
| `DEFAULT_QTY_TOLERANCE_PCT` | `0.0` | Opsional | Toleransi kelebihan kuantitas invoice atas GRN. |
| `LANGFUSE_PUBLIC_KEY` | `pk-lf-...` | Opsional | Kunci publik Langfuse. Kosongkan untuk mematikan observabilitas. |
| `LANGFUSE_SECRET_KEY` | `sk-lf-...` | Opsional | Kunci rahasia Langfuse. |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Opsional | Host Langfuse Cloud (pilih region) atau self-host. |

Frontend membaca `VITE_API_URL`. Render mengisi nilai ini otomatis dari
Blueprint. Di lokal, setel saat menjalankan dev server (lihat bagian 6).
Frontend juga mengenal `VITE_USE_MOCK=true` untuk mode demo offline
(`mockData.ts`) tanpa backend.

## 6. Panduan Menjalankan Secara Lokal

1. Salin environment contoh dan siapkan database:

   ```bash
   createdb veritiga
   cp backend/.env.example backend/.env
   ```

2. Isi `DATABASE_URL` pada `backend/.env`, lalu jalankan backend:

   ```bash
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn main:app --host 0.0.0.0 --port 8000
   ```

   Skema 5 tabel dibuat otomatis saat startup, lalu 12 bundel benchmark
   (`BND-01` sampai `BND-12`) di-seed secara idempoten.

3. Jalankan frontend di terminal terpisah:

   ```bash
   cd frontend
   npm install
   VITE_API_URL=http://127.0.0.1:8000 npm run dev
   ```

4. Buka <http://localhost:5173>. Cek kesehatan API di
   <http://127.0.0.1:8000/health>.

Build produksi frontend:

```bash
cd frontend && npm run build   # hasil di frontend/dist/
```

## 7. Panduan Deployment (Render.com)

`render.yaml` di root repositori mendefinisikan tiga layanan:

| Layanan | Tipe | Ringkas |
| --- | --- | --- |
| `veritiga-db` | PostgreSQL | Database `veritiga`, plan free, region singapore. |
| `veritiga-api` | Web (Python) | `rootDir: backend`, build `pip install -r requirements.txt`, start `uvicorn main:app --host 0.0.0.0 --port $PORT`, health check `/health`. |
| `veritiga-web` | Static | `rootDir: frontend`, build `npm install && npm run build`, publish `dist`, rewrite `/*` ke `/index.html`. |

Langkah deploy:

1. Push repositori ke GitHub.
2. Buka Render, pilih **New → Blueprint**, lalu pilih repositori ini.
3. Isi variabel rahasia bertanda `sync: false` secara manual di dashboard
   Render: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, dan
   (opsional) `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`.
4. Klik **Apply**. `DATABASE_URL` dan `VITE_API_URL` terisi otomatis dari
   Blueprint.

`ALLOWED_ORIGINS` pada `render.yaml` bernilai `*` untuk akses publik tanpa
login. Fitur Auto-Deploy menyinkronkan setiap push ke branch utama.

## 8. Panduan Smoke Test & Skenario Demo

Smoke test produksi memeriksa kesehatan layanan, 12 bundel ter-seed, dan
empat skenario kunci, lalu mengunduh PDF:

```bash
python backend/scripts/smoke_test_prod.py \
  --api-url https://veritiga-api.onrender.com \
  --fe-url https://veritiga-web.onrender.com \
  --reset-samples
```

Tanpa `--api-url`, skrip keluar dengan kode `1`. Tambahkan `--reset-samples`
agar keempat bundel demo kembali ke status `UPLOADED` setelah pengujian.

Empat skenario kunci sesuai data benchmark aktual:

| Bundel | Skenario | Hasil yang diharapkan |
| --- | --- | --- |
| `BND-01` | Jalur deterministik bersih. | `WAITING_HITL`, selisih `Rp 0`, `agent_traces` kosong, `extracted_docs` berisi PO/GRN/INVOICE. Keputusan `APPROVE_VOUCHER` menghasilkan PDF Payment Voucher. |
| `BND-04` | Eskalasi agen: normalisasi satuan (`Cat Tembok 25kg Interior (1 Box = 4 pcs)`, GRN tercatat 100 pcs). | `agent_traces` berisi `normalize_uom` lalu `draft_dispute`; GRN setara 25 BOX, kekurangan 75 BOX, selisih `Rp 13.875.000`, nilai layak bayar `Rp 4.625.000`. Keputusan `HOLD_AND_DISPUTE` menghasilkan PDF Dispute Letter. |
| `BND-09` | Konversi satuan dan kekurangan kuantitas (`Keramik 40x40 Putih (1 Dus = 6 keping)`, GRN tercatat 280 keping). | `WAITING_HITL`; agen mengonversi 280 keping menjadi 46,6667 Dus, menemukan kekurangan 3,3333 Dus; selisih `Rp 200.000`, nilai layak bayar `Rp 2.800.000`; `agent_traces` berisi `normalize_uom` dan `draft_dispute`. |
| `BND-11` | Deteksi near-duplicate: PO yang sama dengan bundel lunas `BND-12`, nomor faktur berbeda. | `WAITING_HITL` dengan `agent_traces` berisi `check_paid_po_history` dan `draft_dispute`; baris ditandai `NEAR_DUPLICATE`. Keputusan `REJECT_DUPLICATE` menghasilkan PDF Nota Penolakan. |

Uji cepat satu bundel via `curl`:

```bash
curl -X POST http://127.0.0.1:8000/api/bundles \
  -H 'Content-Type: application/json' -d '{"sample_bundle_id": "BND-04"}'
curl -X POST http://127.0.0.1:8000/api/bundles/BND-04/run
curl http://127.0.0.1:8000/api/bundles/BND-04 | jq '.agent_traces[].tool_name'
```

## 9. Observabilitas, Evaluasi, & Tim

**Observabilitas (Langfuse).** Backend memakai Langfuse SDK v5 melalui OTLP.
Setiap run membentuk satu trace `veritiga-3way-match` dengan atribut
`session_id` (ID bundel) dan tag jalur: `path:deterministic` atau
`path:agentic`. Panggilan LLM terekam sebagai generasi `OpenAI-generation`.
Bila `LANGFUSE_PUBLIC_KEY` atau `LANGFUSE_SECRET_KEY` kosong, klien mati
dengan satu peringatan dan aplikasi tetap berjalan normal.

**Evaluasi 12 bundel.** Skrip `backend/scripts/eval_benchmark.py`
membandingkan hasil pipeline dengan
`backend/data/three_way_match_ground_truth.csv`, mencatat latensi per
jalur, lalu menulis ringkasan ke `backend/reports/benchmark_eval_summary.md`:

```bash
cd backend && python scripts/eval_benchmark.py
```

Bila kunci Langfuse tersedia, skrip juga membuat dataset
`veritiga-benchmark-12`, memasukkan ground truth sebagai item dataset, dan
mengirim skor `variance_exact_match`, `payable_exact_match`, dan
`status_match` (1,0 / 0,0) per `session_id` bundel.

**Tim.** Isi tabel ini sesuai peran anggota:

| Peran | Nama | Tanggung Jawab |
| --- | --- | --- |
| BE | _diisi_ | API FastAPI, skema PostgreSQL, seeding, PDF, deployment. |
| FE | _diisi_ | Dasbor, dialog unggah, investigasi 3-way, Trace-to-Source. |
| AI-1 | _diisi_ | Ekstraksi dokumen (LLM + fast-path), mesin aturan deterministik. |
| AI-2 | _diisi_ | Agen tool calling: normalisasi satuan, riwayat PO, draf komplain. |

---

VeriTiga dirilis dengan lisensi MIT. AI berjalan di atas OpenCode API;
observabilitas oleh Langfuse; hosting oleh Render.
