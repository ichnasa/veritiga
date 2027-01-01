# VeriTiga Benchmark Evaluation — 12 Bundel

| Bundle ID | Path | Latency (ms) | Expected Variance | Actual Variance | Expected Payable | Actual Payable | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BND-01 | deterministic | 19.6 | 0 | 0 | 18200000 | 18200000 | PASS |
| BND-02 | agentic | 15.2 | 600000 | 600000 | 13500000 | 13500000 | PASS |
| BND-03 | agentic | 16.1 | 560000 | 560000 | 13440000 | 13440000 | PASS |
| BND-04 | agentic | 16.0 | 13875000 | 13875000 | 4625000 | 4625000 | PASS |
| BND-05 | agentic | 15.2 | 0 | 0 | 3800000 | 3800000 | PASS |
| BND-06 | agentic | 15.7 | 0 | 0 | 24600000 | 24600000 | PASS |
| BND-07 | historical | — | 0 | 0 | 0 | 0 | PASS |
| BND-08 | deterministic | 13.6 | 0 | 0 | 19500000 | 19500000 | PASS |
| BND-09 | agentic | 17.3 | 200000 | 200000 | 2800000 | 2800000 | PASS |
| BND-10 | agentic | 15.6 | 2000000 | 2000000 | 20600000 | 20600000 | PASS |
| BND-11 | agentic | 16.1 | 0 | 0 | 12500000 | 12500000 | PASS |
| BND-12 | historical | — | 0 | 0 | 0 | 0 | PASS |

**Akurasi keseluruhan: 12 / 12**

- Rata-rata latency `path:deterministic`: 16.6 ms (2 bundel)
- Rata-rata latency `path:agentic`: 15.9 ms (8 bundel)
- Bundel tanpa panggilan LLM agen: 4 (tanpa eskalasi agen sama sekali; bila server berjalan tanpa `OPENCODE_*`, eskalasi agentic pun memakai planner fallback deterministik sehingga total panggilan LLM adalah 0).

