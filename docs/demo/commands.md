# Demo commands

Run from the repository root with the virtual environment active (`.venv\Scripts\activate` on
Windows). Paths assume Momin's laptop. Set `IDEAXIS_SNAPSHOT_DIR` and `IDEAXIS_KB_MODELS_DIR` if
the data lives elsewhere.

## Batch 3C · data, retrieval and real evidence

| # | Shows | Command | Live internet? |
| --- | --- | --- | --- |
| 0 | Model is the pinned, checksummed one | `python -m scripts.provision_model --dest E:/ideaxis-artifacts/models --verify-only` | No |
| 1 | Approved sources and M5 policy | open `docs/data/sources.md`, `services/tools/connectors.py` | No |
| 2 | Controlled M5 requests (allowed + refused) | `python -m pytest tests/test_tools.py -q` | No (offline fixtures) |
| 3 | Scout run through M5 (small, genuine) | `python -m services.scouts.collect --source devto --direct --max-records 20 --out E:/ideaxis-artifacts/data/demo` | **Yes** |
| 4 | Normalized records | open the JSONL written by step 3 (one `ScoutRecord` per line) | No |
| 5 | Dedupe and counts | open `docs/data/dataset-manifest.json` (raw, duplicates, cards per source) | No |
| 6 | Coverage, freshness, embedding model | `python -m scripts.kb_search --coverage` | No |
| 7 | Keyword search | `python -m scripts.kb_search "habit tracker" --mode keyword` | No |
| 8 | Semantic search | `python -m scripts.kb_search "help me stop procrastinating" --mode semantic` | No |
| 9 | Hybrid + reranking with signals | `python -m scripts.kb_search "help me stop procrastinating"` | No |
| 10 | Filters | `python -m scripts.kb_search "budget app" --source devto --after 2026-01-01 --niche finance` | No |
| 11 | Empty result with a reason | `python -m scripts.kb_search "submarine sonar firmware for whales"` | No |
| 12 | Evidence links | the URL printed under each hit; open one in a browser | Browser only |
| 13 | Retrieval metrics, per-query tables, best mode | `python -m scripts.eval_retrieval --report eval/retrieval/RESULTS.md` (see also `RESULTS.md`) | No |
| 13b | Regression gate | `python -m scripts.eval_retrieval --gate` | No |
| 13c | Cross-review agreement | `python -m scripts.eval_crosscheck compare` | No |
| 13d | Dataset, id, filter and citation integrity | `python -m scripts.kb_verify` | No |
| 14 | M3 with real evidence, mock scores | `python -m pytest tests/test_kb_provider.py -q -k live_run` | No |
| 15 | Insufficient evidence path | `python -m pytest tests/test_kb_provider.py -q -k insufficient` | No |
| 16 | Full stack (Rafay's machine) | `docker compose --profile app --profile kb up -d` then submit an idea; the run's `notice` says *real evidence, mock scorers* | Only M5 |

Steps 6 to 13 run against the stored, permitted snapshot in memory: no database, no network.
With `IDEAXIS_KB_DATABASE_URL` set they run against PostgreSQL and pgvector instead, and the first
output line names the backend.

Step 3 is the only step that calls external APIs. If the network is down, show the JSONL from
the original collection in `E:/ideaxis-artifacts/data/raw/` and say that it was **prerecorded**.
