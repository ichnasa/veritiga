# Panduan Penggantian Provider & Model LLM (Google AI Studio ↔ OpenCode)

VeriTiga memakai satu titik konfigurasi LLM di [`backend/services/llm_client.py`](../backend/services/llm_client.py) (`get_llm_config()` dan `get_llm()`), sehingga perpindahan antara **Google AI Studio**, **OpenCode Console (Free / Pay-as-you-go)**, dan **OpenCode Go** cukup dilakukan lewat environment variable tanpa mengubah kode.

---

## Cara Kerja `llm_client.py`

- Membaca `LLM_BASE_URL`, `LLM_API_KEY`, dan `LLM_MODEL` dari `backend/.env` (lokal) atau Environment Variables Render (`veritiga-api`). *(Masih mendukung fallback ke nama lama `OPENCODE_*` jika `LLM_*` belum disetel.)*
- **Dukungan Google AI Studio (Gemini 3.x)**: `_ToolExtraContentTransport` menyimpan dan mengirim ulang `extra_content.google.thought_signature` pada `tool_calls` di loop multi-turn `agent.py`, sehingga model seperti `gemini-3.8-flash` berjalan normal lewat `ChatOpenAI`.
- **Dukungan OpenCode Go**: jika `LLM_BASE_URL` mengandung `opencode.ai`, header `x-opencode-session` otomatis ditambahkan.

---

## Pilihan Konfigurasi

### 1. Google AI Studio (Gemini 3.8 Flash)

```env
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=<GEMINI_AI_STUDIO_API_KEY>
LLM_MODEL=gemini-3.8-flash
```

### 2. OpenCode Console / Free Models

```env
LLM_BASE_URL=https://opencode.ai/inference/openai/v1
LLM_API_KEY=<OPENCODE_CONSOLE_API_KEY>
LLM_MODEL=deepseek-v4.1-flash-free
```

Alternatif model gratis lain yang mendukung `tools`, `structured_output`, dan `temperature=0`: `nemotron-3.5-lightning-free`, `big-pickle`.

### 3. OpenCode Go (Subscription)

```env
LLM_BASE_URL=https://opencode.ai/inference/go/openai/v1
LLM_API_KEY=<OPENCODE_GO_API_KEY>s
LLM_MODEL=deepseek-v4.1-flash
```

Alternatif model Go lain yang kompatibel: `deepseek-v4.1-flash-fast`, `glm-5.3`, `glm-5.4`, `step-5`, `hy4-flash`.

---

## Langkah Berpindah Provider

### Lokal
1. Ubah `LLM_BASE_URL`, `LLM_API_KEY`, dan `LLM_MODEL` di `backend/.env`.
2. Restart server backend (`uvicorn main:app --host 0.0.0.0 --port 8000`).

### Produksi (Render.com)
1. Buka dashboard Render → service **`veritiga-api`** → tab **Environment**.
2. Ubah nilai `LLM_BASE_URL`, `LLM_API_KEY`, dan `LLM_MODEL`.
3. Klik **Save Changes** (Render akan otomatis redeploy dengan nilai baru).
