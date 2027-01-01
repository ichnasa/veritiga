# Brief PIC AI-1 — branch `pic/ai-1`

Branch kerja untuk PIC **AI-1**, dibuat dari `main`. Merge via PR setelah DoD tercapai.

## Peta tim

| Branch | PIC | Tugas |
| --- | --- | --- |
| `pic/be` | BE | D-02, D-09, D-11 (bagian BE) |
| `pic/ai-1` | AI-1 | D-03, D-04 |
| `pic/ai-2` | AI-2 | D-05, D-06 |
| `pic/fe` | FE | D-07, D-08, D-11 (bagian FE) |

Integrasi akhir (D-10, semua PIC) dikerjakan di `main` setelah keempat branch merge.

## Konteks

D-01 selesai di `main`: `POST /api/bundles/{id}/run` sudah memanggil stub kalian; kontrak payload ada di `docs/api-contract.md`; DB **PostgreSQL** (bukan SQLite seperti rencana awal).

## D-03 — Ekstraktor 3 Dokumen: PDF/Foto → JSON (tenggat 3 Jan) — SELESAI

- [x] `backend/services/extractor.py`: skema Pydantic ketat (`ExtractedItem`/`ExtractedDocument`), fast-path JSON terstruktur (tanpa LLM), jalur LLM via LangChain (`ChatOpenAI.with_structured_output(ExtractedDocument, method="function_calling")` dari `services/llm_client.get_llm()`, bagian file/gambar base64, generation ter-capture ke Langfuse via `CallbackHandler`), dan `extract_bundle_documents`. Bytes tidak pernah ditulis ke disk.
- [x] Skor keyakinan per dokumen tersimpan ke `extracted_docs.confidence_score` (1.0 fast-path; dari LLM untuk dokumen mentah).
- [x] Diverifikasi end-to-end dengan mock server OpenAI-compatible: ekstraksi PDF → LLM → skema (termasuk jalur retry), tanpa kredensial asli.
- [ ] Env: `OPENCODE_API_KEY` sudah diisi di Render, `OPENCODE_MODEL=GLM 5.3`, `OPENCODE_BASE_URL` masih kosong — sepakati nilainya dengan tim sebelum deploy.

DoD: file PDF/foto PO/GRN/Invoice → JSON valid sesuai `DocPayload` + confidence tersimpan; kegagalan ekstraksi menghasilkan error yang jelas.

## D-04 — Mesin Aturan Deterministik (tenggat 3 Jan) — SELESAI

`backend/services/deterministic.py` ditulis ulang murni (tanpa LLM/I/O) sebagai `run_deterministic_check(po, grn, inv, paid_history)` dengan kontrak output eksak (lihat docs/api-contract.md):

- [x] Check 1 duplikat eksak faktur vs riwayat lunas → `BLOCKED_DUPLICATE`, tanpa eskalasi agen.
- [x] Check 2 near-duplicate (PO sama, faktur berbeda yang sudah lunas) → eskalasi agen.
- [x] Check 3 validasi aritmetika invoice (selisih > Rp1 → `ARITHMETIC_ERROR`, masuk `financial_variance_idr`).
- [x] Check 4 pencocokan per baris: `UOM_MISMATCH` (variance dipaksa 0), `ITEM_NAME_MISMATCH`, `PRICE_VARIANCE` (> toleransi, naik saja), `QTY_VARIANCE` (`qty_inv > qty_grn`), `CLEAN`, plus `MISSING_LINE` untuk baris yang tidak ada di salah satu dokumen.
- [x] 28 unit check kasus batas lulus (batas toleransi tepat 1.0% tidak flag, harga turun tidak flag, over-receipt tidak flag, payable floor 0, dll.) + 73 assertion API untuk 12 bundel benchmark.

DoD tercapai untuk aturan (1)–(4). `three_way_match_ground_truth.csv` resmi belum tersedia — validasi terhadap file itu menunggu D-10.

Catatan integrasi (untuk AI-2): `agent.py` kini menerima hasil `run_deterministic_check` langsung (`run_agent(bundle, result, *, opencode_configured)`), flag baru `CLEAN`/`QTY_VARIANCE`/`PRICE_VARIANCE`/`ITEM_NAME_MISMATCH`/`MISSING_LINE`, dan `line_comparisons.agent_normalization_note` sudah disiapkan untuk D-05.
