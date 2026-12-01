# AI usage log

| Date | Tool | Requested work and generated output | Human changes | Why |
| --- | --- | --- | --- | --- |
| 2026-11-29 | Codex | Read both local briefs, scaffold the monorepo, design module/API boundaries, implement the gateway and deterministic rules/contracts/tests, set up Compose/K8s/PR checks, and document requirements and handoff. | Review and edits pending. | Establish an offline-testable baseline and give both developers a shared architecture. |
| 2026-11-29 | Codex | Correct the final review findings for evidence origins, response precision, OpenAPI, run status, credential ignores and traceability. Add regression tests and verify the revised images. | Human review pending. | Resolve the confirmed issues before the first public PR. |
| 2026-11-30 | Claude Code | Batch 2 on `feat/core-validate-workflow`: M2 persistence/auth/cache, M3 Validate workflow, M1 application routes, mock evidence and scorers, Alembic migration, 115 tests, Compose/Kubernetes/CI additions, ADR 004, evidence and handoff documents. Ran the checks and a native smoke test. | Human review pending. | Deliver a working offline Validate flow on a machine without containers and leave verified, unverified and mocked parts explicit. |
| 2026-11-30 | Claude Code | Review of the eight Batch 2 commits and corrections: split M2 and M3 into internal services, spec-aligned scorers, mock gating, security and recovery fixes, new tests, infrastructure updates and documentation (ADR 005). | Human review pending. | Resolve the architecture and security findings before the public PR. |
| 2026-12-01 | Claude Code | PR #4 CI fix: read the failed Trivy logs for run 46705449208 and pinned zlib1g 1:1.2.13.dfsg-1+deb12u1 in the four runtime Dockerfiles (CVE-2026-85091). Updated the evidence record. | Human review pending. | Pass the image vulnerability gate without weakening it. |
| 2026-12-02 | Codex | Integrated the merged M1/M2/M3/M11 deployment, corrected startup sequencing and internal authentication, added regressions, and recorded runtime evidence. | Human review and academic screenshots pending. | Verify the four-service mocked Validate stack before additional product development. |

For each subsequent change, record the issue or PR, what the tool generated, what the developer verified or changed, and why. Keep private prompts and secrets out of the log.
