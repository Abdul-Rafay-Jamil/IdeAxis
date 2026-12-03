# Batch 3C evidence · Knowledge base, data collection and RAG

Branch `feat/knowledge-base-rag`, based on `main` at `cd47289` (Batch 3A merge). Everything below
was executed on Momin's laptop (Windows, i7-7700HQ, 16 GB, Python 3.12.10, no Docker) unless
marked otherwise. Items marked **pending** have not been run.

## 1. Embedding model provisioning and measurement

- `python -m scripts.provision_model --dest E:/ideaxis-artifacts/models`: downloaded
  `Qdrant/bge-base-en-v1.5-onnx-Q` at revision `199291fdd1aa89faf9c20b722dc72ad5e17aa0d0`
  (5 files, **218.5 MB**; `model_optimized.onnx` is 217,824,172 bytes,
  SHA-256 `4e556722…339c7`). `--verify-only` re-checked all five checksums: pass.
- `python -m scripts.measure_embedder --threads N --documents 64` (≈160-token documents):

| threads | load | peak RSS after load | peak RSS after documents | documents/s | query median | query p95 |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | 2.33 s | 621.5 MiB | 713.6 MiB | 3.06 | 37.3 ms | 41.4 ms |
| 4 | 2.30 s | 621.7 MiB | 712.7 MiB | 4.63 | 27.6 ms | 35.3 ms |

  Dimension 768. Decision: keep BGE base (the bge-small fallback was not needed). Container
  sizing: request 768Mi, limit 1Gi. **Pending:** the same measurement inside the kb container on
  Rafay's laptop.

## 2. Genuine collection through the M5 code path

Command: `python -m services.scouts.collect --source all --direct --max-records 1000 --out …/raw`
(M5's `Fetcher` in-process: same allow-list, robots, spacing, quotas and sanitiser as the
deployed service). Then a second pass for GitHub (60 per topic) and DEV.to (4 pages per tag) to
widen domain coverage.

| Run (UTC 2026-12-01) | Source | Requests | Items fetched | Normalized | Rejected | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| 21:03:59–21:04:21 | hackernews | 20 | 2,000 | 1,000 | 933 (points < 2 or malformed) | none |
| 21:04:21–21:05:37 | github | 11 | 1,100 | 1,000 | 43 (fork, archived, no description) | none |
| 21:05:37–21:05:49 | devto | 11 | 1,100 | 1,000 | 0 | none |
| second pass | github | 16 | 900 | 819 | 39 | `search_repositories: rate_limited` (GitHub limit; scout stopped cleanly) |
| second pass | devto | 12 | 1,200 | 1,154 | 0 | none |

Total raw normalized records: **4,973**. A preliminary sample run (20 per source) is in
`E:/ideaxis-artifacts/data/sample/`.

## 3. Dataset (M6i)

Command: `python -m services.kb.snapshot build --raw …/raw --out …/snapshot --models … --threads 4 --cache …/vector-cache.tsv`
(real BGE embeddings, model `BAAI:bge-base-en-v1.5@199291fdd1aa`, dimension 768).

| Measure | Value |
| --- | --- |
| Raw records (parsed, 0 unparseable) | 4,973 (devto 2,154, github 1,819, hackernews 1,000) |
| Unique source record ids | 3,571 |
| Rejected by validation | 0 |
| Duplicates (already-seen record or same project) | 1,432 |
| Records merged into an existing card as another source | 30 |
| **Accepted unique cards** | **3,541** |
| Cards by primary source | devto 1,357, github 1,197, hackernews 987 |
| Cards mentioning each source | devto 1,357, github 1,197, hackernews 988 |
| Cards on more than one platform | 1 |
| Chunks = embeddings | 3,811 |
| Published date range | 2008-03-10 to 2026-12-01 |
| Published years | 2008: 1, 2009: 1, 2010: 16, 2011: 7, 2012: 23, 2013: 53, 2014: 42, 2015: 67, 2016: 79, 2017: 75, 2018: 85, 2019: 77, 2020: 119, 2021: 85, 2022: 84, 2023: 89, 2024: 62, 2025: 81, 2026: 2495 |
| Niche tags (provisional) | ai_ml 1155, devtools 801, other 647, productivity 566, self_hosted 414, media 399, data 309, games 269, finance 248, education 214, social 205, ecommerce 158, security 143, health 126, sustainability 123, iot_hardware 110, accessibility 107 |
| Snapshot file | `cards.jsonl.gz`, 13.2 MB, SHA-256 `f8a13c5ed1c7c2e2ef53a2b8a2518bae924cd947e720702718dc63d9f49953f1` (outside Git) |

The full manifest, with raw-file checksums, is committed at `docs/data/dataset-manifest.json`.

## 4. Automated tests

Final local run (after all fixes): `ruff check .` passed, `ruff format --check .` reported 133 files
already formatted, `mypy` (strict) found no issues in 102 source files, and `pytest -q` gave **336 passed, 2 skipped** in 135 s.
The 2 skipped modules are `tests/integration/test_postgres_redis.py` and
`tests/integration/test_kb_pgvector.py`, which need real PostgreSQL/pgvector and Redis and
run in hosted CI. Baseline before the batch: 229 passed. New: 107 tests (`test_tools.py` 48,
`test_scouts.py` 16, `test_kb.py` 32, `test_kb_provider.py` 11), plus the pgvector module.

`docker compose --profile app --profile kb config -q` is valid, and the `app` profile still lists
the same 7 services. `kubectl kustomize k8s` renders 29 resources (unchanged) and
`kubectl kustomize k8s-knowledge` renders 50. actionlint is not installed here, so the
workflow was only YAML-parsed.

### Real-model retrieval sanity checks (development queries, NOT the benchmark)

Memory backend loaded from the snapshot in 5.7 s. Semantic and hybrid queries took about
0.1–0.5 s (numpy cosine over 3,811 vectors plus one BGE query embedding). Observations with BGE base:

- Off-topic queries ("recipe for grandma's lemon cake", nonsense strings) give an empty result
  with "30 candidate(s) fell below the relevance floor".
- "self-hosted photo backup" (niche `self_hosted`): *Self-hosted photos app for the Indie Web*,
  *immich*, *Imgt*, *awesome-selfhosted*.
- "tracking my running workouts": workout trackers (*GymMane*, *free-fitness*, a zero-network
  workout tracker).
- "budget tracker" with `sources=[devto]` and `published_after=2026-01-01`: only DEV.to posts
  from 2026.
- The first calibration showed the 0.55 floor plus generic-word keyword matches were wrong for
  BGE's narrow cosine band. This was fixed before any human grading with extra stopwords,
  coverage-qualified keyword rescue, shortlist-scaled cosine in the reranker and light
  stemming. See ADR 006.
- Known gap: some conversational queries (for example about procrastination) find few direct
  matches because the dataset rarely uses those words. The benchmark should include such
  queries.

## 5. Defects found and fixed during the batch

- A robots.txt fetch error hid a blocked destination as `robots_unavailable`. Security and
  rate-limit errors now pass through unchanged (`test_dns_answer_pointing_inside_the_network_is_blocked`).
- HTML stripping removed `<|im_start|>`-style tokens before the injection check, so they
  vanished without being flagged. Detection now runs before and after stripping.
- The model tag `BAAI/bge-base-en-v1.5@…` failed the shared `VersionTag` pattern (`/` not
  allowed). This surfaced only after a full embedding run, which was lost. Fixed by using
  `BAAI:bge-…`, with a regression test, and the build now writes each vector to an append-only
  cache so a late failure cannot discard finished embeddings.
- `#` in `/internal/evidence/{id}` must be percent-encoded. This is documented and tested.

## 5b. Retrieval benchmark status (no metrics yet)

- 20 human-approved queries frozen (fingerprint in `eval/retrieval/FREEZE.md`). 145 and 146
  pooled candidates (four modes, de-duplicated, modes hidden).
- First-pass grades were supplied by the developers as AI-assisted preliminary grades,
  recorded unchanged in commit `d57b76b`. Momin and Rafay reviewed them and agreed 19
  corrections (`b32d61a`, `aba47a8`). The record is `eval/retrieval/METHODOLOGY.md`. This is
  not independent human grading.
- Blind cross-review sheets (5 rows each) exist and are **ungraded**. No agreement figure.
- 60 deeper searches were **executed** (`python -m scripts.eval_extra_search`, 2026-12-03 UTC,
  logged in `extra-searches.csv`) and found 328 cards in neither sheet. They are ungraded.
- Grades are **not imported** and **no Recall, MRR or nDCG has been computed**.

## 6. Not executed here (pending)

- Docker builds, Trivy scans and the offline smoke runs of the three new images (hosted CI).
- PostgreSQL/pgvector integration tests (`tests/integration/test_kb_pgvector.py`, hosted CI).
- Compose `kb` profile, `k8s-knowledge` rollout, NetworkPolicy egress tests and resource
  measurement (Rafay).
- Retrieval metrics: they need the handwritten queries and human relevance judgments.
