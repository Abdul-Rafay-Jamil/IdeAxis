# Batch 6B final platform integration

Scope is application deployment and delivery on `feat/final-platform-integration`, based on
`161f5d28`, synchronized with `origin/main` at `f44e48b`. Qwen3-1.7B LoRA training is complete. Artifact conversion, import and live serving remain separate.

## Workload inventory

| Profile | Added runtime images | Purpose |
| --- | --- | --- |
| Base | gateway (M1), profile (M2), orchestrator (M3), verdict (M11) | Fixture Validate with PostgreSQL and Redis. |
| Knowledge | tools (M5), kb (M6/M6i), scouts (M4) | Citing live retrieval with mock scores. PostgreSQL/pgvector holds vectors and cards. |
| Scoring | scorers (M9), model (M10) | Real scoring with one local llama.cpp sidecar and a verified private GGUF. |
| Full | analyst (M7), ideation (M8), critic (M12), ui (M1 browser app) | M3 calls M7/M8 during Discover and M12 for objections and claim review. M7 and M12 use the authenticated M6 API. M8 uses deterministic debating roles. |
| AgenticOps | Existing profile and kb images | M13 stays in M2/M3/M6. The full profile and the standalone knowledge-based AgenticOps overlay share report mounts, job access and replay retention. |

Backend services use the shared internal credential. The static UI runs unprivileged without that credential.
Kubernetes starts from default-deny. Agent routes allow only M3 to M7/M8/M12 and M7/M12 to M6.
M5 owns public HTTPS egress. The full-profile ingress admits the labelled controller pods in
`ideaxis-ingress` to the UI. The UI serves the SPA and proxies `/api/` to the internal M1
gateway on the same origin, preserving browser cookies and SSE streaming. Full Compose
publishes only the UI on loopback. Kubernetes supplies the enforced M5-only egress boundary.
Gateway auth throttling still uses the proxy peer address, so browser clients can share a
bucket. Per-client forwarding requires a separately trusted ingress configuration.

## Resource assessment

These are **configured single-node delivery floors**, calculated from requests, memory limits,
one rollout surge and preflight reserves. A measured minimum remains unavailable.
The full profile budgets three gateway replicas. Suspend and drain the scheduled workloads
during updates, and schedule measurement Jobs separately from rollouts.

| Profile | Allocatable memory | Allocatable CPU |
| --- | ---: | ---: |
| Base fixtures | 2,496 MiB | 800m |
| Knowledge | 4,160 MiB | 1,250m |
| Real scoring | 6,848 MiB | 2,350m |
| Full application | 7,904 MiB | 2,625m |

The laptop reported 8,050 MiB physical and approximately 703 MiB available before tests.
Prior Batch 4A evidence measured Docker startup pressure with about 3.75 GiB assigned to
Docker. Prior Batch 5A evidence measured approximately 2.2 GiB for native base-model
inference. For the full profile use a Linux/amd64 node with at least 8 GiB **allocatable**,
preferably 12–16 GiB of host RAM and at least four logical CPUs after allowing for node
overhead. Run Jenkins and sequential image builds outside the workload window or on a
separate authorized agent. Remeasure the selected model and its concurrency before release.

## Lightweight verification

Use the existing Python 3.12 virtual environment and run these commands sequentially. The
Discover smoke starts ten loopback Python processes, SQLite and fixtures. Check actual
available RAM before running it.

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m scripts.smoke_discover --challenge --startup-timeout 90
.\.venv\Scripts\python -m scripts.evaluate_agenticops behavior --output delivery-results/agenticops-behavior.json
docker compose --env-file .env.example --profile app config --quiet
kubectl kustomize k8s-full
.\.venv\Scripts\python -m scripts.deploy_release --validate-overlays
```

On a host with sufficient headroom for Docker, initialize the ignored `.env` as described in
the [platform runbook](../architecture/platform.md) and use the fixture backend:

```powershell
docker compose --parallel 1 --profile app build gateway profile verdict orchestrator
docker compose --profile app up -d --wait --wait-timeout 180
.\.venv\Scripts\python -m scripts.smoke_validate --gateway http://127.0.0.1:8000 --default-only
docker compose --profile app down
```

## Original Batch 6B verification

- Full pytest rerun: 768 passed, three skipped, two Pydantic warnings in 268.18 seconds.
  The skips were pgvector, PostgreSQL/Redis and the private analyst snapshot.
- Ruff lint and formatting, strict mypy (235 source files), Actionlint, and a local Groovy
  parse of the Jenkinsfile passed. Declarative pipeline execution remains unverified.
- Compose v5.5.1 validated the base, combined profiles and full override. The static image-context
  check resolved 68 local COPY sources across 12 Dockerfiles and confirmed only the two public
  frozen retrieval files were included from eval.
- Kustomize, delivery inventory and policy checks, and strict kubeconform validated 39 base,
  70 knowledge, 86 scoring and 113 full resources, including generated delivery candidates
  and scoped RBAC. The standalone AgenticOps overlay and measurement Job validated 55 and one.
- All 11 synthetic AgenticOps scenarios passed. Final evaluation reported unavailable and
  exited 1 because compatible retrieval, replay and drift inputs were absent.
- The standalone ten-process smoke, local image builds and scans, and live cluster
  verification remain pending due to available host memory.

## Integration verification on the updated base

- Targeted delivery, scoring deployment, migrations, API, Discover/Critic and component tests passed: 140 passed, six Pydantic warnings, 172.84 seconds.
- Native Discover and Critic smoke passed with a 90-second startup allowance after the
  default 30-second readiness check expired. SQLite upgraded through `0007`. Discover
  returned three ranked fixture verdicts. Critic verified review, revised history, duplicate
  rejection and traces.
- UI lint, all 19 component tests, type checking and the production bundle passed. Ruff,
  strict mypy and Actionlint passed. Compose validation confirmed the UI-only loopback port.
  Strict Kustomize and delivery validation passed for 118 full-profile resources.
- The hosted workflow is configured to build and scan the pinned non-root UI image. Hosted CI, ingress, Secure-cookie
  and deployed SSE checks remain pending. Use the configured HTTPS ingress for browser testing.

## Complete application on an authorized host

For full Compose development supply both database URLs and the shared credentials through the
ignored environment file. Use a fresh pgvector volume or follow the backup/conversion runbook
before reusing a volume. Set `IDEAXIS_MODEL_WEIGHTS_DIR` and
`IDEAXIS_EVALUATION_REPORTS_DIR` to private directories outside the clone. The latter needs
UID 10001 write access for KB and read access for Profile. Load the approved KB snapshot
after M6 migrates to populate Discover and Validate with representative evidence.

```powershell
$files = @('-f','docker-compose.yml','-f','docker-compose.full.yml')
$profiles = @('--profile','app','--profile','kb','--profile','scoring','--profile','discovery','--profile','integration')
docker compose @files @profiles config --quiet
docker compose --parallel 1 @files @profiles build
docker compose @files @profiles up -d --wait --wait-timeout 600
.\.venv\Scripts\python -m scripts.smoke_validate --gateway http://127.0.0.1:8000/api --delivery-profile full
```

Supply an approved `IDEAXIS_DELIVERY_SMOKE_IDEA` with known cited KB coverage before a real
smoke. The deterministic roles and local-only admission are the deployed defaults.

For Kubernetes, follow the [Batch 4B staged bootstrap](batch-4b.md) with
`IDEAXIS_DELIVERY_PROFILE=full` and `k8s-full`. The initial bootstrap needs an approved
Calico-capable context named `ideaxis`, the delivery node `ideaxis`, Metrics Server for HPA,
and private volumes and Secrets. Provision the standard secrets plus a narrowly scoped
database role for `replay-retention-db/database-url`. Grant only the replay table read
permissions needed for expiry and payload presence, plus update on the payload column. Use
database row policies to restrict the update to expired rows and require a cleared payload. Set `agenticops-operators/user-ids` only
for approved report readers. A standalone measurement Job uses
`agenticops-evaluation-db/database-url` with KB read permissions. Publish final report
aggregates separately from protected replay bundles. Use the same node for Pods sharing
the ReadWriteOnce report PVC.

Configure the ingress class, TLS Secret and real hostname on the operator's ingress resource;
the repository uses a reserved hostname. Install the corresponding controller under the
label and namespace declared in the NetworkPolicy. Apply infrastructure and verify backups
before changes. Use verified published digests from the authorized build, then render:

```powershell
$env:IDEAXIS_DELIVERY_PROFILE = 'full'
python -m scripts.delivery trust
python -m scripts.delivery build
python -m scripts.delivery publish
python -m scripts.deploy_release --render-only --snapshot-restore-manifest
$rendered = Get-Content -Raw delivery-results/rendered.json | ConvertFrom-Json -AsHashtable
```

On first activation, apply the infrastructure resources from the full overlay, using the
Batch 4B runbook for the PostgreSQL conversion and scoped RBAC. Apply the rendered snapshot
check, M2 migration through `0008`, independent M6 migration, snapshot restore and weights
verification in that order. Install the digest-rendered Deployments and the four suspended CronJobs after the prerequisite
Jobs complete. On a clean bootstrap with the approved private artifacts:

```powershell
$snapshotCheck = @($rendered.Keys | Where-Object { $_ -like 'snapshot-check-*' })
$weightsCheck = @($rendered.Keys | Where-Object { $_ -like 'weights-check-*' })
if ($snapshotCheck.Count -ne 1 -or $weightsCheck.Count -ne 1) { throw 'Check the rendered prerequisites' }
foreach ($key in @($snapshotCheck[0], 'migrate', 'kb-migrate', 'snapshot-restore', $weightsCheck[0])) {
    $job = $rendered[$key]
    $job | ConvertTo-Json -Depth 100 | kubectl --context=ideaxis -n ideaxis create -f -
    if ($LASTEXITCODE) { throw "Job creation failed for $key" }
    kubectl --context=ideaxis -n ideaxis wait --for=condition=complete "job/$($job.metadata.name)" --timeout=240s
    if ($LASTEXITCODE) { throw "Job failed for $key" }
}
```


```powershell
$apps = @('profile','verdict','tools','kb','scouts','model','scorers','analyst','ideation','critic','orchestrator','gateway','ui')
foreach ($name in $apps) {
    $rendered[$name] | ConvertTo-Json -Depth 100 | kubectl --context=ideaxis -n ideaxis apply -f -
    if ($LASTEXITCODE) { throw "Apply failed for $name" }
    kubectl --context=ideaxis -n ideaxis rollout status "deployment/$name" --timeout=240s
    if ($LASTEXITCODE) { throw "Rollout failed for $name" }
}
foreach ($name in @('scout-hackernews','scout-github','scout-devto','replay-retention')) {
    $rendered[$name] | ConvertTo-Json -Depth 100 | kubectl --context=ideaxis -n ideaxis apply -f -
    if ($LASTEXITCODE) { throw "Apply failed for $name" }
}
kubectl --context=ideaxis -n ideaxis port-forward svc/ui 18000:8000
```

In another terminal run `python -m scripts.smoke_validate --gateway http://127.0.0.1:18000/api --delivery-profile full`
then use the configured HTTPS hostname to verify browser sign-in, session revocation, Discover,
approval, challenges, and operator report access with approved users.
Confirm M7/M12 can reach KB and cannot reach the public internet. Verify HPA metrics, readiness,
actual CPU and memory, report volume access, and the scout and retention job outputs. Enable
verified schedules only after approval. Run the standalone retrieval measurement Job on
demand, substituting the **verified KB digest** from the rollout:

```powershell
$kbImage = $rendered['kb'].spec.template.spec.containers[0].image
kubectl set image --local -f k8s-agenticops/evaluation-job.yaml "evaluation=$kbImage" -o yaml |
    kubectl --context=ideaxis -n ideaxis create -f -
kubectl --context=ideaxis -n ideaxis wait --for=condition=complete job/agenticops-retrieval-evaluation --timeout=240s
```

## Batch 7 follow-up

For clarification rollout, migrate M2 through `0008` before starting updated services. See the [functional completion handoff](batch-7-functional.md) for protected evaluation publication and remaining inputs.

## Jenkins, model handoff and submission

- Run `MODE=verify, DELIVERY_PROFILE=full` first. Run `MODE=images` on a healthy Docker host
  with sequential builds/scans. Approved current-main delivery requires the existing
  registry credential, restricted kubeconfig, verified PostgreSQL backup, reviewed
  schema/rollback compatibility and the approved snapshot digest. Use
  `MODE=development` on a test cluster and `MODE=release` only with all four compatible
  final evaluation suites. Nightly also runs the AgenticOps fixture harness. An approved
  final report and candidate producer still need operator input. [Delivery runbook](../architecture/delivery.md)
- For rollout/rollback evidence use a disposable authorized test cluster and two scanned
  digests from schema-compatible revisions. Record the starting pod image IDs, deploy the
  newer digest with Jenkins, then run
  `kubectl --context=ideaxis -n ideaxis rollout undo deployment/gateway` and
  `kubectl --context=ideaxis -n ideaxis rollout status deployment/gateway --timeout=240s`.
  Verify original image IDs and rerun smoke. For automatic rollback evidence use the
  existing controlled candidate-smoke failure path. Roll back database schemas separately
  under the verified backup procedure.
- For Qwen3-1.7B fine-tuned readiness, add a reviewed manifest entry with kind
  `finetuned`, actual size and SHA-256, then select the ID, matching filename and v3
  prompt in M9 and M10. The verifier checks the runtime filename and the artifact before
  startup. Rebuild approved images and verify readiness, scorer compatibility, response
  identity, trace provenance and resources with the actual GGUF. Hosted fallback remains
  disabled by default. An approved operator can set base URL, model, explicit prices and
  request and output limits in M5's optional `hosted-inference-config` ConfigMap, and put
  the key in `tools-secrets/inference-api-key`. The protected Compose environment has
  the same M5 variables. Existing budget admission rejects managed
  requests with unbounded hosted spend. No fine-tuned artifact was available for this batch.
- Capture dated, sanitized evidence with commit SHA and a one-line caption. The submission
  needs protected main and required checks, a conflict PR, green/failing Actions and
  Jenkins, all workloads and actual resource readings, a rollout and rollback, and the
  positive/negative Calico test. Record profile, Discover, verdict, challenge, what-if and
  insufficient-evidence screens, redacted trace/dashboard/drift, retrieval results and model
  comparison when available. Keep signed contributions and private payloads outside Git.
