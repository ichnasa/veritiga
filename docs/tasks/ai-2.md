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

Stub `backend/services/agent.py` sudah menghasilkan 5 trace (compare_three_way, compute_totals, check_duplicate_invoice, recommend_decision, draft_dispute) dan draf dispute deterministik; dipanggil dari `/run` sebagai `run_agent(bundle, comparison, *, duplicate_of, opencode_configured)`. Setiap trace tersimpan ke tabel `agent_traces` (step_no, tool_name, tool_input JSONB, tool_output JSONB, reasoning). DB **PostgreSQL** (bukan SQLite).

## D-05 — Normalisasi Satuan & Nama via Tool Calling (tenggat 3 Jan)

- [ ] Tool agen untuk mencocokkan variasi nama barang (`Kabel Putih` ↔ `Kabel NYM`) dan mengonversi satuan (`Box`↔`pcs`, `Dus`↔`keping`, `Roll`↔`glg`) ketika AI-1 mendeteksi mismatch.
- [ ] Kembalikan hasil konversi + alasan → mesin deterministik menghitung ulang (sepakati interface dengan AI-1).
- [ ] Isi kolom `line_comparisons.agent_normalization_note` dengan alasan normalisasi per baris.
- [ ] Setiap pemanggilan tool menghasilkan baris `agent_traces`.

DoD: baris bermasalah yang ternyata hanya beda penamaan/satuan menjadi MATCH setelah normalisasi; konversi + alasannya terlihat di trace dan note.

## D-06 — Near-Duplicate, Draf Dispute, & Trace (tenggat 3 Jan)

- [ ] Tool kueri riwayat PO/faktur lunas di PostgreSQL (bukan SQLite; lihat `backend/database.py`) untuk menangkap near-duplicate — kasus uji `BND-11`.
- [ ] Tool penyusun draf surat dispute khusus baris bermasalah (template Bahasa Indonesia sudah ada di stub: `_draft_dispute`) — tingkatkan menjadi LLM tool-calling via OpenCode API.
- [ ] Pastikan SEMUA pemanggilan tool (input, output, reasoning) tersimpan ke `agent_traces`; draf final disimpan ke `bundles.dispute_draft`.

DoD: `BND-11` terdeteksi sebagai near-duplicate dari riwayat; draf dispute tersimpan; trace lengkap dan siap dirender FE (panel Agent Trace).

Env: `OPENCODE_API_KEY` terisi, `OPENCODE_MODEL=GLM 5.3`, `OPENCODE_BASE_URL` masih kosong — sepakati nilainya dengan tim.
