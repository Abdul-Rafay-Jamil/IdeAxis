# ADR 006 · Knowledge base: sources, embedding model, storage ownership and reranking

**Status** · Accepted for Batch 3C (2026-12-02). Builds on [ADR 002](002-postgres-hybrid-retrieval.md).

**Context** · Project §4 needs M4 scouts over ≥3 sources, M5 as the single internet exit, M6 hybrid
search with reranking and filters, and M6i ingestion of ≥1,500 deduplicated cards. Both laptops
are CPU-only for this work (Rafay: i5-7300U, 8 GB, ~3.75 GiB for Docker). No PyTorch, no CUDA,
no runtime downloads.

**Decisions**

1. **Sources** · Show HN via the official Algolia HN API, GitHub repository search via the
   official REST API, DEV.to articles (`showdev`, `buildinpublic`, `sideprojects`) via the
   official Forem API. All are public and need no credentials. Reddit and Product Hunt need keys
   and have restrictive terms, so they are not used. See [sources](../data/sources.md).
2. **Embedding model** · `BAAI/bge-base-en-v1.5` (MIT, 768 dimensions), quantized ONNX
   `Qdrant/bge-base-en-v1.5-onnx-Q` at revision `199291fdd1aa…`, loaded by FastEmbed on CPU.
   Every file's SHA-256 is pinned in `services/kb/model_manifest.json`. The measured cost was
   about 715 MiB peak RSS and 28–37 ms per query on the i7-7700HQ, which is practical. The
   fallback (`bge-small-en-v1.5`, 384-d) was not needed. Vectors carry the model tag, and the
   store refuses vectors from any other model or dimension.
3. **Storage ownership** · M6 owns schema `kb` in the shared PostgreSQL database and has its own
   Alembic history (`migrations_kb/`, version table `kb.alembic_version`). M2's tables and
   migrations are untouched. This requires a pgvector-enabled Postgres image (platform change).
4. **Retrieval** · Keyword: Postgres full-text (`ts_rank_cd`, OR of content words). Semantic:
   pgvector HNSW cosine. Fusion: reciprocal rank fusion (k = 60). Reranking: a separate second
   stage that re-scores the top 30 fused candidates with exact cosine, query-term coverage of
   the chunk and of the title, and the fusion score (weights 0.6 / 0.2 / 0.1 / 0.1). BGE cosines
   fall in a narrow band, so cosine is min-max scaled within the shortlist before weighting.
   Term coverage uses a small deterministic suffix stemmer, close to Postgres' Snowball. A
   relevance floor turns "nothing relevant" into an empty result with a reason. A hit needs
   cosine ≥ 0.55, or a keyword match covering ≥ 50% of the query's content words with cosine
   ≥ 0.45. The floor was calibrated on throwaway development queries, never the human benchmark:
   off-topic top hits scored 0.45–0.58, on-topic hits 0.66 and above. The benchmark then
   measures the result. A cross-encoder was not added because
   it would mean a second model in memory. It is a candidate if the benchmark shows the feature
   reranker is too weak.
5. **Identity and dedupe** · Records sharing a canonical project URL, or the same republished
   text, merge into one card with one source row per platform mention. Card ids are
   content-addressed (`card_<sha256[:16]>`) and evidence ids are `card_…#cN`. For verdict gates
   one card is one independent source, so mentions of the same project never count twice.
6. **Data at rest** · Raw records and the embedded snapshot live outside Git (developer drive,
   deployment volume). Only the snapshot *manifest* (counts, distribution, checksums) is
   committed.

**Consequences** · One model in memory (M6), shared by ingestion and queries. The M6 pod needs
about 0.75–1 GiB, so the full stack on the 8 GB laptop is tight and must be measured by Rafay.
Niche tags are a provisional keyword taxonomy until M7 clusters exist.
