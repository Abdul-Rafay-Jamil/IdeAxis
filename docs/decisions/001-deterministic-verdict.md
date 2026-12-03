# ADR 001 · Isolate deterministic verdict decisions

**Status** · Accepted for Batch 1, pending developer review.

**Context** · The brief requires explainable, repeatable results, a separately deployable M11, and unit tests that run on both laptops.

**Options** · One model prompt could return a verdict. A rules library inside the gateway could provide deterministic output. A separately deployed pure rules engine can expose a typed internal API.

**Decision** · Use a pure Python implementation behind an internal FastAPI service. Use the starting weights and thresholds and mount rule settings through a ConfigMap. Models provide scores with citations. Validate provenance at the upstream boundary and keep the rule calculation independent of inference.

**Consequences** · Decision paths can be tested entirely offline and versioned. An additional service boundary requires contract tests and tracing. Batch 3B extends M11 in place and reuses its evaluator for all scenarios. Strict legacy clients get the original response shape, and token-authenticated clients can opt into scenario details. Portfolio score 70.5 is covered by the synthetic test. Calibration has yet to run. [Algorithms and edge cases](../architecture/verdict.md)

**AI use** · Codex drafted the record and implementation. Human review and edits are pending.
