# ADR 010 · Critic and claim challenges

**Status** · Implemented locally in Batch 7, awaiting peer review.

M12 is a separate stateless service. It resolves bounded batches of citations in M6, compares
live provenance and quote bytes with the saved evidence when available, and excludes
instruction-like material. Exact quoted claims can be supported. An inference that the
deterministic checks cannot establish is marked unverified. Missing, changed, or unsafe
support can invalidate a claim. Counterevidence requires a verbatim excerpt that matches the
idea topic and the challenged dimension. M8 competition objections require two independent,
topic-matched product records. A niche-wide saturation claim cannot be established from
individual excerpts.

Configure M12 explicitly for live Validate and Discover. M3 audits scoring claims before M11,
withdraws unsupported scores and sends applicable open M8 objections to M11. When the critic
is configured, an unavailable critic fails the run. Prior fixture-only configurations continue
to work. M8's debate lifecycle stays unchanged. M12 reviews open objections from survivors.

A user challenge pins the displayed verdict's run, idea version and dimension. A rejected
challenge records a finding and leaves the version history intact. An accepted challenge
publishes a new version with the same idea text and a recalculated verdict. For citation
withdrawal, M3 invokes only the affected M9 dimensions with the stored profile and rubric
version, using local inference. It preserves the existing gate inputs for effort, blockers
and duplicate-product signals. M11 owns all gate evaluation and objection arithmetic.

M2 retains a reviewed pre-penalty evaluation and a source-deduplicated active objection ledger.
Each recalculation sends that baseline and each still-valid accepted objection once to M11.
M2 atomically publishes the version, result, and evaluation, guarded by the prior latest
version and verdict. Previous verdicts survive unchanged. Pre-migration verdicts still read
normally and require a fresh live evaluation before they can be challenged.

Batch 7 caps a review at 30 items, 60 citations and a challenge at six selective dimensions,
bounded attempts, a deadline, and zero hosted spend. Public callers submit one action per run.
M12 is model-independent. The M10 JSON contract, scoring rubrics, and M11 rules are retained.
M9 adds an opt-in local-only dimension subset. Roll out M1/M2/M3/M8/M9 together with migration
0004. Deployment verification and semantic claim evaluation remain follow-on work.
