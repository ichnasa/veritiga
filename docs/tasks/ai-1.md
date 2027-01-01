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

## D-03 — Ekstraktor 3 Dokumen: PDF/Foto → JSON (tenggat 3 Jan)

- [ ] Implementasikan `backend/services/extractor.py`: terima file PO/GRN/Invoice (PDF/gambar), panggil Vision/LLM OpenCode API dengan structured output, kembalikan JSON bersih sesuai skema: `doc_number` (po_number), `items[{line_no, item, qty, uom, unit_price}]`, `total_amount`.
- [ ] Simpan skor keyakinan per dokumen ke kolom `extracted_docs.confidence_score` (stub sekarang selalu 1.000).
- [ ] Fallback tanpa LLM untuk input JSON benchmark (path saat ini) tetap berfungsi.
- [ ] Env: `OPENCODE_API_KEY` sudah diisi di Render, `OPENCODE_MODEL=GLM 5.3`, `OPENCODE_BASE_URL` masih kosong — sepakati nilainya dengan tim.

DoD: file PDF/foto PO/GRN/Invoice → JSON valid sesuai `DocPayload` + confidence tersimpan; kegagalan ekstraksi menghasilkan error yang jelas.

## D-04 — Mesin Aturan Deterministik (tenggat 3 Jan)

`backend/services/deterministic.py` sudah mengimplementasikan dasarnya (fungsi murni, tanpa LLM): toleransi harga ≤1% dan kuantitas 0% (`_within_tolerance`), flag UoM/item mismatch dan missing-line, `financial_variance_idr`, `payable_amount_idr` (min qty terima × harga PO), dan prioritas flag. Cek duplikat eksak nomor faktur ada di `main.py::run_bundle`.

Sisa pekerjaan:

- [ ] Pindahkan cek duplikat eksak nomor faktur ke modul deterministik sebagai fungsi murni (query DB tetap dilakukan pemanggil/BE).
- [ ] Uji 12 bundel benchmark vs `three_way_match_ground_truth.csv` — cocokkan angka & flag, perbaiki deviasi.
- [ ] Unit test kasus batas: selisih harga tepat 1.0%, selisih qty 0%, satuan/deskripsi beda, baris hilang di salah satu dokumen.

DoD: aturan (1)–(4) dari brief kompetisi teruji terhadap ground truth; fungsi tetap murni (tanpa I/O/LLM).
