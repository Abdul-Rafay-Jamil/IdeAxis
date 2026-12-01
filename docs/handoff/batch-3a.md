# Batch 3A handoff · 2026-12-02

**Branch** · `feat/platform-integration`, based on merged PR #4 at `32ea97c`. The implementation commits are `6afb6c2` (startup and authentication) and `f1513b8` (startup probes). Use a dedicated Batch 3A issue when opening the PR.

**Start here** · [Evidence](../../evidence/batch-3a.md) · [Platform runbook](../architecture/platform.md) · [API contracts](../architecture/contracts.md) · [Requirement matrix](../academic/traceability.md)

## Integration changes

The application still uses M1 → M2/M3 and M3 → M2/M11. In the full stack, M11 now requires the configured internal token, and M3 forwards it. Its health probes retain their previous contract. Profile readiness checks the migrated run schema. Compose starts M2 after Alembic completes and allows more time for probes after the observed cold-start timeouts. Redis starts non-root. The hosted integration step propagates pytest failures through its logging pipeline.

Run `scripts/smoke_validate.py --default-only` when markers are disabled. Only a private Compose session should enable the four-scenario markers. Preserve `ideaxis_postgres-data`, the Kubernetes PVC and their matching credentials.

## PR and academic evidence

- Rafay reviews the local diff and opens the linked feature PR when ready. Ask Momin to review. Check all seven hosted jobs for the new PR and confirm the integration check is required in the ruleset. [Prior merged PR](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/4)
- Capture the approved PR and check summary, plus the earlier failed and final passing hosted image runs. Use the GitHub UI for protected-branch evidence. [Passing hosted run](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)
- Capture `docker compose --profile app ps -a` and the Alembic log, the four-scenario smoke output, the Minikube deployment/Job/PVC table, actual pod-to-pod allow/deny observations, and the readiness recovery. Use the sampled resource table for the laptop constraint. Keep Secrets, bearer tokens, real accounts and raw traces out of captures.
- Full CI/CD rollback evidence, Jenkins, the UI and M5-only egress are still future work.

## Next work

1. **Rafay** · Add tested M11 sensitivity (weight variation and least-confident dimension) and what-if thresholds against the project examples. Keep decisions deterministic and tie proposed changes to idea versions. Coordinate the challenge and calibration contracts with Momin.
2. **Rafay and Momin** · Wire the first React/Vite Validate flow to the existing gateway contract. Cover registration/profile, SSE and the verdict card, including explicit mock labels and the insufficient-evidence state. Add component tests and keep unsupported actions out of the first UI.
3. **Momin** · Continue approved source collection and knowledge-base work behind M3's evidence port. Keep retrieval, data ingestion and evaluation in their assigned batches.
