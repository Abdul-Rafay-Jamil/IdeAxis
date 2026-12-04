# Retrieval evaluation results (development evaluation)

Measured 2026-12-03T20:09:17.124516+00:00 on `memory (BM25 + exact cosine) from snapshot`. 18 judged queries and 2 expected-empty queries. Means are over judged queries that have at least one relevant card. See [METHODOLOGY.md](METHODOLOGY.md) for how the grades were produced and their limits.

## Overall

| Mode | Recall@5 | MRR | nDCG@5 | Abstains on expected-empty | Filter violations | Latency median / p95 (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| keyword | 0.427 | 0.787 | 0.558 | 0.000 | 0 | 343.6 / 419.8 |
| semantic | 0.435 | 0.824 | 0.560 | 1.000 | 0 | 209.2 / 274.8 |
| hybrid | 0.538 | 0.928 | 0.660 | 1.000 | 0 | 552.0 / 690.0 |
| hybrid_rerank | 0.487 | 0.888 | 0.611 | 1.000 | 0 | 572.9 / 643.1 |

## Best mode per metric

- **recall@5**: hybrid (0.538)
- **mrr**: hybrid (0.928)
- **ndcg@5**: hybrid (0.660)

## Per query

### recall@5

| Query | Relevant cards | keyword | semantic | hybrid | hybrid_rerank |
| --- | --- | --- | --- | --- | --- |
| R01 | 9 | 0.444 | 0.333 | 0.444 | 0.444 |
| R02 | 5 | 0.000 | 0.600 | 0.400 | 0.600 |
| R03 | 11 | 0.364 | 0.455 | 0.364 | 0.455 |
| R04 | 5 | 0.400 | 0.600 | 0.800 | 0.800 |
| R05 | 7 | 0.286 | 0.286 | 0.429 | 0.429 |
| R06 (filtered) | 7 | 0.714 | 0.429 | 0.714 | 0.429 |
| R07 (filtered) | 2 | 1.000 | 0.000 | 1.000 | 1.000 |
| R08 | 9 | 0.222 | 0.556 | 0.556 | 0.444 |
| R09 | 8 | 0.000 | 0.625 | 0.625 | 0.625 |
| M01 | 15 | 0.333 | 0.333 | 0.333 | 0.333 |
| M02 | 8 | 0.375 | 0.250 | 0.375 | 0.250 |
| M03 | 1 | 1.000 | 1.000 | 1.000 | 1.000 |
| M04 | 11 | 0.364 | 0.273 | 0.364 | 0.273 |
| M05 | 6 | 0.667 | 0.500 | 0.667 | 0.500 |
| M06 (filtered) | 5 | 0.400 | 0.600 | 0.400 | 0.400 |
| M07 (filtered) | 3 | 0.333 | 0.333 | 0.333 | 0.000 |
| M08 | 9 | 0.444 | 0.333 | 0.333 | 0.444 |
| M09 | 9 | 0.333 | 0.333 | 0.556 | 0.333 |

### mrr

| Query | Relevant cards | keyword | semantic | hybrid | hybrid_rerank |
| --- | --- | --- | --- | --- | --- |
| R01 | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| R02 | 5 | 0.000 | 1.000 | 1.000 | 1.000 |
| R03 | 11 | 1.000 | 1.000 | 1.000 | 1.000 |
| R04 | 5 | 1.000 | 1.000 | 1.000 | 1.000 |
| R05 | 7 | 1.000 | 1.000 | 0.500 | 1.000 |
| R06 (filtered) | 7 | 1.000 | 1.000 | 1.000 | 1.000 |
| R07 (filtered) | 2 | 0.333 | 0.000 | 1.000 | 0.500 |
| R08 | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| R09 | 8 | 0.000 | 1.000 | 1.000 | 1.000 |
| M01 | 15 | 1.000 | 1.000 | 1.000 | 1.000 |
| M02 | 8 | 0.500 | 0.500 | 1.000 | 0.333 |
| M03 | 1 | 1.000 | 0.500 | 1.000 | 1.000 |
| M04 | 11 | 1.000 | 1.000 | 1.000 | 1.000 |
| M05 | 6 | 1.000 | 1.000 | 1.000 | 1.000 |
| M06 (filtered) | 5 | 1.000 | 1.000 | 1.000 | 1.000 |
| M07 (filtered) | 3 | 1.000 | 0.333 | 0.200 | 0.143 |
| M08 | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| M09 | 9 | 0.333 | 0.500 | 1.000 | 1.000 |

### ndcg@5

| Query | Relevant cards | keyword | semantic | hybrid | hybrid_rerank |
| --- | --- | --- | --- | --- | --- |
| R01 | 9 | 0.869 | 0.610 | 0.658 | 0.658 |
| R02 | 5 | 0.000 | 0.343 | 0.348 | 0.332 |
| R03 | 11 | 0.613 | 0.774 | 0.628 | 0.774 |
| R04 | 5 | 0.734 | 0.431 | 0.468 | 0.509 |
| R05 | 7 | 0.330 | 0.505 | 0.316 | 0.583 |
| R06 (filtered) | 7 | 0.876 | 0.659 | 0.876 | 0.668 |
| R07 (filtered) | 2 | 0.493 | 0.000 | 0.797 | 0.587 |
| R08 | 9 | 0.470 | 1.000 | 1.000 | 0.854 |
| R09 | 8 | 0.000 | 1.000 | 1.000 | 1.000 |
| M01 | 15 | 0.842 | 0.409 | 0.516 | 0.409 |
| M02 | 8 | 0.515 | 0.384 | 0.723 | 0.316 |
| M03 | 1 | 1.000 | 0.631 | 1.000 | 1.000 |
| M04 | 11 | 0.622 | 0.684 | 0.706 | 0.738 |
| M05 | 6 | 0.869 | 0.616 | 0.786 | 0.640 |
| M06 (filtered) | 5 | 0.624 | 0.646 | 0.679 | 0.577 |
| M07 (filtered) | 3 | 0.469 | 0.235 | 0.181 | 0.000 |
| M08 | 9 | 0.394 | 0.653 | 0.343 | 0.597 |
| M09 | 9 | 0.321 | 0.495 | 0.861 | 0.748 |

## Expected-empty queries (cards returned; 0 means the mode abstained)

| Query | keyword | semantic | hybrid | hybrid_rerank |
| --- | --- | --- | --- | --- |
| R10 | 10 | 0 | 0 | 0 |
| M10 | 10 | 0 | 0 | 0 |

## Limitations

- First-pass grades were AI-assisted and then corrected by the developers; independent human grading is limited to a 10-row cross-review (8/10 exact, 9/10 relevant-or-not agreement).
- Only 20 queries (18 judged for ranking, 2 expected-empty), so differences between modes of a few points are not statistically meaningful.
- Candidates were pooled from the four systems under test. Cards that none of them returned and that nobody reviewed count as not relevant, so recall is measured against the judged pool and is not corpus-level recall.
- 100 extra candidates from deeper searches were prepared but have not been human-judged.
- Measured on the in-memory backend (BM25 and exact cosine over the snapshot). Deployed PostgreSQL full-text and pgvector HNSW rankings can differ and are not covered.
