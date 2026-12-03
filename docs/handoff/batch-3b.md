# Batch 3B handoff · 2026-12-02

**Branch** · `feat/verdict-completion`, based on the merged Batch 3A commit `cd472895b0e96fe4b14a43a4be4d0a5648fc0249`. Rafay should review the local commits before publishing a dedicated issue and linked PR. Request reciprocal review from Momin.

**Implementation commit** · `31674419f0bfba74dfac81c13bb2ec9021709c47`

**Start here** · [Algorithms and API](../architecture/verdict.md) · [Verification](../../evidence/batch-3b.md) · [Demo and viva](../demo/verdict.md) · [Calibration protocol](../academic/verdict-calibration.md)

- The default `POST /verdict` request and response fields are compatible with existing M3, M2 and stored verdicts. The detailed sensitivity output needs the `analysis=true` query flag. `POST /whatif` and `POST /challenge` are new internal contracts. The three analysis forms require the configured internal token.
- Show current stability and its tipping changes in the first frontend verdict card. Identify mock evidence, explain gates and leave null stability ungraded. Use the existing public Validate/SSE and history APIs for that milestone.
- Later, add M3/M12 identity and evidence checks to bind accepted objections to the actual run, record the refreshed result, and enforce ownership at the gateway. When applying a what-if proposal, create a new version and rerun affected scorers and M11. Save only the freshly verified result as the new verdict.
- Batch 3C can keep using `VerdictRequest` and the existing source/citation semantics. These commits touch no evidence provider, scorer, ingestion, database, M3 code or deployment manifest. Coordinate documentation conflicts in the shared traceability, architecture, progress and contribution files. Review KB provenance and abstention behavior against the unchanged M11 boundary.
- Both developers still need to label and reconcile cases, capture live scorer inputs and record the before/after and held-out metrics. Keep verdict labels separate from retrieval and training data.
