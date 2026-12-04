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

Final local run (2026-12-04, after merging Batch 3B and finishing the evaluation tooling):
`ruff check .` passed; `ruff format --check .` reported 162 files already formatted; strict
`mypy` found no issues in 118 source files; `pytest -q` gave **380 passed, 2 skipped** in 85 s.
The 2 skipped modules are `tests/integration/test_postgres_redis.py` and
`tests/integration/test_kb_pgvector.py`, which need real PostgreSQL/pgvector and Redis and run
in hosted CI. The 380 include Rafay's Batch 3B M11 tests and the M3-with-real-M11 flows.
Before Batch 3C the suite had 229 passing tests. Other checks run: `scripts.eval_import_grades
--check` (291 grades, 0 missing), `scripts.eval_crosscheck compare` (8/10, 9/10),
`scripts.eval_retrieval --gate` (passed), `scripts.kb_verify` (12/12), `docker compose --profile
app --profile kb config -q` (valid), `kubectl kustomize` (29 base resources, 50 in the overlay).
actionlint is not installed here, so the workflow was only parsed as YAML.

Retrieval sanity checks on development queries (not the benchmark) are in section 4b. The
recorded benchmark metrics are in section 5b.

## 4b. Real-model retrieval sanity checks (development queries, NOT the benchmark)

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

## 5b. Retrieval benchmark (development evaluation)

Full method, provenance and limits: `eval/retrieval/METHODOLOGY.md`. Per-query tables:
`eval/retrieval/RESULTS.md`. Baseline: `eval/retrieval/baseline.json`.

- 20 frozen, human-approved queries (fingerprint `c4453935...3d2`, checked by every script).
  291 pooled candidates (145 M, 146 R). Grades: 161 zero, 95 one, 35 two.
- Grades began as developer-supplied **AI-assisted preliminary grades** (commit `d57b76b`),
  reviewed and corrected by Momin and Rafay (19 corrections, `b32d61a`, `aba47a8`). This is not
  independent human grading.
- **Cross-review:** 10 rows, reported by Momin as submitted by each developer, presented outside
  the repo. Agreement recomputed by `scripts.eval_crosscheck compare`: Momin 4/5 exact and 4/5
  relevant-or-not, Rafay 4/5 and 5/5, combined **8/10 and 9/10**, matching the reported figures.
  Disagreements (R03 kubeedge, M04 youtube) were reconciled to the query author's grade.
- **Additional searches:** 60 executed (2026-12-03 UTC), 328 cards found outside both sheets,
  100 in `extra-review.csv`. **Not judged by anyone.** Recall is therefore against the judged
  pool, not corpus-level recall.
- Grades imported (`eval_import_grades`: 291 grades, 0 missing, 0 duplicates, only `judgments`
  changed). Metrics from `python -m scripts.eval_retrieval` on the in-memory snapshot backend:

| Mode | Recall@5 | MRR | nDCG@5 | Abstains on R10/M10 | Filter violations | Latency median / p95 |
| --- | --- | --- | --- | --- | --- | --- |
| keyword | 0.427 | 0.787 | 0.558 | 0/2 | 0 | 357 / 456 ms |
| semantic | 0.435 | 0.824 | 0.560 | 2/2 | 0 | 207 / 243 ms |
| hybrid | **0.538** | **0.928** | **0.660** | 2/2 | 0 | 589 / 644 ms |
| hybrid + rerank | 0.487 | 0.888 | 0.611 | 2/2 | 0 | 561 / 616 ms |

- **Best mode:** plain hybrid on all three metrics. **The feature reranker did not help on this
  benchmark**: it scored below plain hybrid (Recall@5 -0.051, MRR -0.040, nDCG@5 -0.049), though
  with 18 queries these gaps are not statistically meaningful. Against plain hybrid it raised nDCG@5
  on R03, R04, R05 and M04 and Recall@5 on R02, R03 and M08, and lowered them on others (for
  example R06, R07, R08, M02, M05, M07 and M09). No threshold or weight was
  changed in response. A cross-encoder (ADR 006) is the next candidate if reranking is to show a
  benefit.
- **Expected-empty:** keyword returned 10 near-miss cards for both R10 and M10 (it has no
  relevance floor); semantic, hybrid and hybrid+rerank returned none.
- **Filters:** 0 violations across the filtered queries R06 (GitHub), M06 (DEV.to), R07 and
  M07 (2026-01-01 to 2026-12-02) in every mode.
- **Hardest query:** M07 (date-filtered, "open-source tools for building recommendation systems"):
  hybrid+rerank Recall@5 0 and MRR 0.143, with only three weakly relevant cards (all grade 1).
- **Baseline:** `development_regression_baseline`, hybrid+rerank Recall@5 0.487, MRR 0.888
  (nDCG@5 0.611), tolerance 0.02, bound to the query fingerprint, the snapshot SHA-256
  `f8a13c5e...53f1` and model `BAAI:bge-base-en-v1.5@199291fdd1aa`. **Not** a final human-evaluated
  baseline (`final_human_evaluation_complete: false`). `--gate` passed against it.

## 5c. Dataset and citation verification

`python -m scripts.kb_verify` on the real snapshot: 12 of 12 checks passed. 3,541 cards,
3,811 chunks, one model and dimension (768), every card has a chunk and a source row, every
primary URL is on its platform, 0 duplicate canonical primary URLs, the first 500 chunk ids
resolve, 40 probe hits all resolve to stored chunks, the source and date filters hold, and a
nonsense query abstains with a reason ("30 candidate(s) fell below the relevance floor").
Insufficient-evidence handling end to end is covered by `tests/test_kb_provider.py`.

## 6. Not executed here (pending)

- Docker builds, Trivy scans and the offline smoke runs of the three new images (hosted CI).
- PostgreSQL/pgvector integration tests (`tests/integration/test_kb_pgvector.py`, hosted CI).
- Compose `kb` profile, `k8s-knowledge` rollout, NetworkPolicy egress tests and resource
  measurement (Rafay).
- Human judgment of the 100 extra candidates, and any independent re-grading beyond the 10-row
  cross-review. The measured metrics are a development evaluation until then.
