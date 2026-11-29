# Batch 1 handoff

**Branch** · `feat/project-foundation`. Inspect the local commits with `git log --oneline main..HEAD`. The branch is prepared for developer review before publishing.

**Where to start** · [README](../../README.md), [contracts](../architecture/contracts.md), [requirements](../academic/traceability.md), [verification](../../evidence/batch-1.md).

The final review corrections cover evidence origin consistency, threshold precision, the OpenAPI error contract, run result validation, credential ignores and traceability. Review the correction commits and the latest evidence before publishing. The gateway still serves probes, and the smoke test calls M11 directly.

## Review and GitHub setup

1. Rafay reviews the local diff with `git diff main...feat/project-foundation` and reruns the README checks. Review the effort interpretation, source independence and floor/threshold precedence with Momin.
2. On GitHub, create one issue per task with the requirement IDs, acceptance criteria and evidence expected. Create an issue for this foundation and link its PR using `Closes #<issue-number>` where appropriate. Once Rafay approves the branch for publishing, push `feat/project-foundation` and open the PR against main with tests, limitations and the evidence link. Have Momin review Rafay's PR and Rafay review Momin's PRs.
3. After the first workflow run exposes the check names, configure the main branch ruleset or protection in Settings. Require PRs, one approval, stale approval dismissal or approval of the latest reviewable push, and the four checks `Python quality`, `Image build and scan (gateway)`, `Image build and scan (verdict)`, and `Kubernetes manifests`. Require the other member to review each PR. Disallow direct/force pushes and bypasses as available in repository settings. Verify the rule against an actual PR. [GitHub ruleset documentation](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
4. During the term, use two small issue-linked branches to create and resolve the required deliberate merge conflict. Save a screenshot of the PR conflict and resolution. Record authors/reviewers and actual hours in the contribution tracker.

## Next batch

- **Rafay** · Draft M2 persistence and migration boundaries and M3 workflow states with idempotent run transitions. Wire the real M11 contract into a thin Validate path. Review application PRs and integrate through the ideaxis cluster.
- **Momin** · Build application routes and the offline Validate client/fixtures against the shared contracts. Start the typed evidence/scorer ports and fixture-driven rule integration. Review the M11 request and rejection paths with Rafay.
- Agree on the issue split and contract changes before coding. Demonstrate creating a profile, submitting an idea, observing workflow progress and receiving a reproducible M11 verdict from mocked evidence/scorers. Keep real source collection and training in their assigned batches.
- Each handoff includes issue/PR link, branch/SHA, schema changes, verification commands/results, gaps and next task. Use the [contribution tracker](../academic/contributions.md) and [AI log](../ai-usage-log.md).
