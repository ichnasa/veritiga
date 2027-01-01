# Brief PIC Backend — branch `pic/be`

Branch kerja untuk PIC **BE**, dibuat dari `main`. Merge kembali via PR setelah DoD tercapai.

## Peta tim

| Branch | PIC | Tugas |
| --- | --- | --- |
| `pic/be` | BE | D-02, D-09, D-11 (bagian BE) |
| `pic/ai-1` | AI-1 | D-03, D-04 |
| `pic/ai-2` | AI-2 | D-05, D-06 |
| `pic/fe` | FE | D-07, D-08, D-11 (bagian FE) |

Integrasi akhir (D-10, semua PIC) dikerjakan di `main` setelah keempat branch merge.

## Sudah selesai di `main` — jangan dikerjakan ulang (D-01)

Skema 5 tabel PostgreSQL di `backend/schema.sql` (bundles, extracted_docs, line_comparisons, agent_traces, hitl_decisions), 7 endpoint FastAPI di `backend/main.py`, kontrak API `docs/api-contract.md`, `backend/.env.example`, dan deployment live Render Blueprint (https://veritiga-api.onrender.com). Catatan: DB adalah **PostgreSQL** (Render `veritiga-db`), bukan SQLite seperti rencana awal. Stub extractor/deterministic/agent/pdf sudah ter-wire di `POST /api/bundles/{id}/run`.

## D-02 — 4 Endpoint Inti & Seed 12 Bundel (tenggat 3 Jan)

Keempat endpoint (`POST /api/bundles`, `POST /api/bundles/{id}/run`, `GET /api/bundles/{id}`, `POST /api/bundles/{id}/decision`) sudah terimplementasi dan teruji. Sisa pekerjaan:

- [ ] Sumberkan `three_way_match_benchmark_12_bundles.json` (file kompetisi, **belum ada di repo**) → pecah per bundel ke `backend/data/BND-01.json` … `BND-12.json` sesuai format `SamplePayload` (docs/api-contract.md), atau buat skrip seeding `backend/scripts/seed.py` yang memanggil `POST /api/bundles` mode `sample_bundle_id` untuk 12 bundel.
- [ ] Seeding idempoten: bundel yang sudah ada (HTTP 409) di-skip.
- [ ] Smoke test alur penuh 12 bundel: create → run → detail → decision.

DoD: 12 bundel benchmark dapat dibuat dan diproses end-to-end via API; skrip seed aman dijalankan ulang.

## D-09 — Generator PDF Final (tenggat 4 Jan)

- [ ] Ganti stub `backend/services/pdf_generator.py` dengan implementasi ReportLab (tambah `reportlab` ke requirements.txt; hindari WeasyPrint — butuh library sistem yang tidak tersedia di Render).
- [ ] Endpoint baru `GET /api/bundles/{bundle_id}/pdf` (sudah dirujuk oleh `hitl_decisions.generated_pdf_url`): `APPROVE_VOUCHER` → PDF Payment Voucher; `HOLD_AND_DISPUTE` → PDF Dispute Letter (pakai `final_dispute_text`); tanpa keputusan → 404.
- [ ] Response ber-`Content-Type: application/pdf`; perbarui `docs/api-contract.md`.

DoD: URL PDF dari response decision mengunduh file PDF yang sesuai jenis keputusan.

## D-11 bagian BE — Live Deployment & Fallback (tenggat 5 Jan)

- [ ] Deploy tanpa login sudah jalan lewat Blueprint (`render.yaml`); pastikan tetap sehat setelah semua merge.
- [ ] Logging yang berguna pada `/run` (bundle id, jumlah flag, duplikat).
- [ ] README 9 bagian sudah ada — perbarui bila D-02/D-09 mengubah perilaku.

Koordinasi: jangan mengubah signature stub (`extract_document`, `compare_bundle`, `run_agent`, `voucher_pdf_url`) tanpa sinkronisasi dengan AI-1/AI-2; FE mengikuti `docs/api-contract.md`.
