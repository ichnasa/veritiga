# Brief PIC AI-2 — branch `pic/ai-2`

Branch kerja untuk PIC **AI-2**, dibuat dari `main`. Merge via PR setelah DoD tercapai.

## Peta tim

| Branch | PIC | Tugas |
| --- | --- | --- |
| `pic/be` | BE | D-02, D-09, D-11 (bagian BE) |
| `pic/ai-1` | AI-1 | D-03, D-04 |
| `pic/ai-2` | AI-2 | D-05, D-06 |
| `pic/fe` | FE | D-07, D-08, D-11 (bagian FE) |

Integrasi akhir (D-10, semua PIC) dikerjakan di `main` setelah keempat branch merge.

## Konteks

Module `backend/services/agent.py` ditulis ulang untuk D-05/D-06 (stub lama `run_agent` dihapus): orkestrasi `run_agentic_investigation(po, grn, inv, deterministic_result, paid_history, bundle_id)` dengan 3 tool murni ber-`@tool` (LangChain) + `bind_tools` dengan loop eksplisit maks 5 iterasi (tanpa `AgentExecutor`) + planner fallback tanpa LLM. Dipanggil dari `/run` hanya bila `requires_agentic_reasoning`; `get_langfuse_handler(bundle_id, "path:agentic")` mencatat generation agen ke Langfuse. Setiap trace tersimpan ke `agent_traces` (step_no, tool_name, tool_input JSONB, tool_output JSONB, reasoning). DB **PostgreSQL** (bukan SQLite).

## D-05 — Normalisasi Satuan via Tool Calling (tenggat 3 Jan) — SELESAI

- [x] Tool `normalize_uom` (murni, satu-satunya tempat hitung Rupiah): `converted_grn_qty = round(qty_grn / faktor, 4)`, `shortage = max(0, qty_inv − konversi)`, `variance_idr = shortage × harga PO` — variance dihitung dari hasil bagi belum dibulatkan agar kasus "1 Dus = 6 keping" tepat Rp200.000 (pembulatan awal menghasilkan Rp199.998).
- [x] Faktor konversi diekstrak dari deskripsi item/notes (regex `1 A = N B`, dua arah) oleh LLM (prompt) atau planner fallback; `agent_normalization_note` terisi per baris; baris kekurangan berubah jadi `UOM_AND_QTY_SHORTAGE`.
- [x] Kasus uji: BND-04 `Cat Tembok (1 Box = 4 pcs)` → GRN 100 pcs = 25 BOX, kekurangan 75 BOX, variance Rp13.875.000.
- [x] Setiap pemanggilan tool menghasilkan baris `agent_traces` (step_no, tool_name, tool_input, tool_output, reasoning).

Catatan: variasi nama barang (`Kabel Putih` ↔ `Kabel NYM`) tetap flag `ITEM_NAME_MISMATCH` dan masuk draf komplain — sesuai scope D-05/D-06 spec saat ini (normalisasi satuan saja); kecocokan nama barang lintas-dokumen sudah dinormalisasi case/trim oleh mesin deterministik.

## D-06 — Near-Duplicate, Draf Dispute, & Trace (tenggat 3 Jan) — SELESAI

- [x] Tool `check_paid_po_history` (murni): faktur identik atau pola revisi (`INV-101` vs `INV-101-REV`) → `is_duplicate: true` → `BLOCKED_DUPLICATE`; PO sama dengan faktur lunas berbeda → `is_duplicate: false` + `matched_bundle_id` → tetap `WAITING_HITL` untuk reviu HITL. Rasio string polos sengaja tidak dipakai: `INV/2026/0910` vs `INV/2026/0919` (BND-11 vs BND-12) punya kemiripan 0.86 dan akan salah diblokir.
- [x] Tool `draft_dispute`: surat formal Bahasa Indonesia (perihal, dokumen, rincian per baris, selisih & usulan bayar Rp, permintaan revisi). Dipanggil LLM via function-calling OpenCode (maks 5 iterasi, `temperature 0`) atau planner fallback; orkestrator tidak menyusun draf kedua bila LLM sudah menyusun.
- [x] `BND-11` terdeteksi near-duplicate (PO-2026-1111 pernah dibayar INV/2026/0919, bundel BND-12); baris berflag `NEAR_DUPLICATE` + note; draf dispute tersimpan ke `bundles.dispute_draft`; trace lengkap siap dirender FE.
- [x] Terverifikasi via mock server function-calling OpenAI-compatible: urutan tool LLM benar (normalize → draft → selesai), cap 5 iterasi berhenti tepat, tanpa kredensial asli.

DoD tercapai untuk D-05 & D-06.

Env: `OPENCODE_API_KEY` terisi, `OPENCODE_MODEL=GLM 5.3`, `OPENCODE_BASE_URL` masih kosong — sepakati nilainya dengan tim.
