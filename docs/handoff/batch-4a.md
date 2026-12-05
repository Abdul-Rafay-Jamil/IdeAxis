# Batch 4A handoff · 2026-12-03

**Branch** · `feat/jenkins-delivery`, based on merged PR #8 at `905263dd8d4a7024c08c4d34b4de104b9be18a7c`. Review local commits before publishing and request Momin's review when available.

**Implementation** · `9c6cf4df48174561d0afd38a57b2d07dee9d8ed1`

[Delivery runbook](../architecture/delivery.md) · [Observed checks](../../evidence/batch-4a.md) · [Demo and viva guide](../demo/delivery.md)

- Restart the installed local controller and capture the completed Declarative validation, verify, nightly and controlled release failure results. Use the local job `ideaxis-batch4a-validation` builds #2–#4. The controller was stopped to give Docker all available host resources.
- Confirm the four GHCR package destinations and visibility, add scoped credentials, and use the isolated `ideaxis` context with the RBAC and namespace UID. Run full development delivery and verify the digest-pinned rollout and recovery. Record runtime sampling and keep prior Batch 3A evidence separate.
- Integrate BGE, real M4/M5/M6/M6i services and pgvector after Batch 3C is reviewed. Add real services to the inventory, verify migration against a scratch database and rebuild policy and resource evidence. Momin owns frontend and RAG. Both developers still need benchmark and human calibration data.
- The intentional PR conflict is still a collaboration task. Once both developers are available, create two issue-linked branches from the same main SHA and edit the same sentence in a demo document differently. Open both PRs and obtain reciprocal reviews. After one merges, capture the second PR's conflict, resolve it on the feature branch and record the actual review.
