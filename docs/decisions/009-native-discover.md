# ADR 009 · Discover orchestration and persistence

**Status** · Implemented locally, awaiting peer review.

M6 exposes an authenticated catalog of citable cards. It rejects catalogs above 5,000 cards or
256 dated source records per card so trends never use an unmarked sample. M7 hashes the validated
catalog and reuses analysis by revision. Snapshot mode remains available.

M3 selects gaps by profile interests, niche rank and gap support, then resolves up to 60
citations. M8 runs deterministic roles for up to three rounds. Survivors use the existing
M6 retrieval, M9 scoring and M11 decision stages. Discover disables scouting and hosted fallback
and requires a local M10 primary. Decision class, score, confidence and idea ID order the
results. Open objections remain available for future M12 review.

M2 snapshots the profile and request before dispatch. Requests for three or four ideas require
approval before work begins. Approval queues the run and decline cancels it. Four ideas, zero
dollars of model spend, a 40-step scoring budget, bounded retries and a run deadline cap work.
M9 evidence and M10 input/output limits bound tokens per call.

M2 atomically stores generated idea versions, verdicts, debate history and success. A dependency
failure closes the run without publishing partial history. No citable gap or no survivors
produces an explicit empty result. Existing recovery handles abandoned and queued runs.

Migration 0003 adds Discover request and result fields, allows a run without an input idea,
and keys verdicts by (run ID, idea ID). Downgrade refuses to proceed while Discover rows exist.
Roll out strict v1 consumers together. M10's JSON inference contract is unchanged. M9 conveys
the local-only policy using an authenticated request header.
