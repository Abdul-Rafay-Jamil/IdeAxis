# ADR 002 · Use PostgreSQL full-text search and pgvector

**Status** · Accepted as the target, implementation and measurement pending.

**Context** · Retrieval must support lexical matching, semantic matching, reranking and exact citations. The integration machine has about 3.75 GiB available to Docker.

**Options** · Combine Chroma with Postgres and a keyword index. Use a dedicated hybrid search engine. Use Postgres full-text search and pgvector within the already-required Postgres instance.

**Decision** · Use Postgres full-text and pgvector, with reciprocal rank fusion and a bounded reranking step in M6. Use separate ownership for knowledge-base and application tables. Compare the paths on the hand-written retrieval set before setting a CI baseline.

**Consequences** · One fewer persistent service and easier metadata filtering. M6 depends on a Postgres distribution with pgvector and needs measured search/index tuning before scaling. Retrieval quality and latency have yet to be measured.

**AI use** · Codex drafted the record. Developer review and experimental validation are pending.
