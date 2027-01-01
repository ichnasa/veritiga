# Brief PIC Frontend — branch `pic/fe`

Branch kerja untuk PIC **FE**, dibuat dari `main`. Merge via PR setelah DoD tercapai.

## Peta tim

| Branch | PIC | Tugas |
| --- | --- | --- |
| `pic/be` | BE | D-02, D-09, D-11 (bagian BE) |
| `pic/ai-1` | AI-1 | D-03, D-04 |
| `pic/ai-2` | AI-2 | D-05, D-06 |
| `pic/fe` | FE | D-07, D-08, D-11 (bagian FE) |

Integrasi akhir (D-10, semua PIC) dikerjakan di `main` setelah keempat branch merge.

## Konteks

Stack: React 19 + Vite + TypeScript di `frontend/`; saat ini masih placeholder health-check (`src/App.tsx`). Kontrak API lengkap dengan contoh JSON (kasus BND-09): `docs/api-contract.md`. `VITE_API_URL` otomatis di-inject Render; lokal default `http://localhost:8000`.

## D-07 — Layar 1 & 2: Dasbor & Unggah/Demo (tenggat 3 Jan) — SELESAI

- [x] Dasbor daftar bundel dari `GET /api/bundles`: total tagihan (invoice_total_idr), total risiko rupiah tertahan (agregasi bundel berstatus tertahan/blocked), status 7 nilai (plain uppercase mono, lihat lifecycle di api-contract).
- [x] Halaman unggah 3 file (multipart: po_file, grn_file, invoice_file) + tab pilihan sampel benchmark BND-01..BND-12 (field sample_bundle_id).
- [x] Dikembangkan dengan fallback mock (BND-01/09/11) saat backend offline — lihat `src/lib/mockData.ts`.

DoD tercapai: dua layar render dengan data live/mock; angka benar; `npm run build` lolos (tsc 0 error). Layar 3 (D-08) juga sudah terbangun di sesi yang sama: Perbandingan 3-Way, panel Agent Trace (accordion + blok JSON), editor draf dispute, 3 tombol keputusan HITL, dan output keputusan (timestamp + tautan Unduh PDF).

### Ekstensi Trace-to-Source (HITL yang dapat dijelaskan)

- [x] Navigasi terkontrol: `activeTab`, `openTraceStep` (accordion), `highlightedLineNo` (sorot baris tabel 3-Way), `sourceModalLineNo` (modal bukti).
- [x] Strip Anomali (`Terdeteksi N Anomali`) di atas Tabs dan di dalam tab HITL: tombol `Baris #N · FLAG ->` melompat ke baris (highlight `#F7F7F7` + outline 2px + scrollIntoView); tombol `Duplikat · Cek Riwayat ->` membuka trace `check_paid_po_history` (graceful bila tidak ada trace).
- [x] Kolom Aksi baris ber-flag: `Jejak Agen` membuka accordion tool terkait, `Lihat Sumber` membuka modal Bukti Dokumen Sumber (3 kolom PO/GRN/INVOICE dari `extracted_docs` + `Buka Bundel Historis` bila ada `matched_bundle_id`).
- [x] `extracted_docs` disediakan backend (GET detail, fast-path tanpa LLM); mockData memuat record penuh BND-01/09/11 selaras kontrak live.
- [x] Diverifikasi live (browser): BND-09 rantai lengkap (sorot → normalize_uom → modal "1 Dus = 6 keping" + "280 keping"), BND-11 (near-dup → navigasi BND-12), BND-08 (duplikat tanpa trace → pesan kosong), alur keputusan HITL + PDF; mode mock offline lulus; nol error console.

## D-08 — Layar 3: Investigasi 3-Way Match & Gerbang HITL (tenggat 4 Jan) — SELESAI

- [x] Perbandingan PO vs GRN vs Invoice sebelah-menyamping (`line_comparisons`), sorot baris bermasalah per flag_type (highlight dari strip anomali / tombol Aksi).
- [x] Panel Agent Trace (step_no, tool_name, tool_input, tool_output, reasoning) — accordion terkontrol dari navigasi Trace-to-Source.
- [x] Editor draf dispute (pre-fill `dispute_draft`, bisa disunting sebelum kirim).
- [x] 3 tombol keputusan HITL: Approve / Hold & Dispute / Reject → `POST /api/bundles/{id}/decision`; tampilkan timestamp + `generated_pdf_url`.

DoD tercapai: alur penuh pilih bundel → investigasi → keputusan tersambung ke BE live (diverifikasi di browser, nol error).

## D-11 bagian FE — Fallback UI (tenggat 5 Jan) — SELESAI (via D-10)

- [x] Error handling ekstraksi: kotak error monokrom untuk `ApiError`; HTTP 422 menampilkan detail backend (`ExtractionError`) + aksi `Unggah Ulang Dokumen` / `Gunakan Sampel Benchmark` (dialog terbuka otomatis di tab yang diminta); opsi edit manual PATCH menyusul bila diperlukan.
- [x] Fallback saat BE tidur: baris status >3 detik "Menghubungkan ke server / menjalankan verifikasi... (hingga 60 detik pada cold start)" + timeout `AbortController` 60 detik; error jaringan menampilkan tombol `Coba Lagi` yang mengulang request.
- [x] Build produksi (`npm run build`) lolos (tsc 0 error) dan `veritiga-web` di Render memuat dengan benar.
- [x] Diverifikasi browser vs API live: dasbor nol error CORS (mode `*` dan origins eksplisit), rantai BND-01/04/09/11 + keputusan instan + PDF valid, alur 422 dengan kedua aksi pemulihan, API mati → `Coba Lagi` pulih, baris cold-start via proxy delay 5 detik.
