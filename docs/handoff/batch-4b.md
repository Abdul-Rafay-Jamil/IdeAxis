# Batch 4B.1 handoff

The local branch `feat/platform-real-services` starts from Batch 4A PR #10 at
`64d528ed5a78bd5538c7216bc6b83f7b5eb236a6`. GitHub confirmed PR #10 was open at that SHA.
PR #10 later merged as `36392f1`. The publication branch includes that merge; the PR diff contains the Batch 4B.1 changes.
Batch 5B data generation and training can proceed separately.

## Delivery profiles

| Jenkins `DELIVERY_PROFILE` | Overlay | Delivery |
| --- | --- | --- |
| `base` (default) | `k8s` | Profile, Verdict, Orchestrator and Gateway with fixture evidence and scorers. |
| `knowledge` | `k8s-knowledge` | Base plus Tools, KB and Scouts. Real cited evidence, explicitly labelled mock scoring. |
| `scoring` | `k8s-scoring` | Knowledge plus Model and Scorers, with local scored Validate and hosted fallback disabled. |

App images build and scan one at a time for linux/amd64. Publication uses the tested full
revision and verifies pulled digests. The llama.cpp index resolves to one linux/amd64 manifest
whose scan and image identity are required before scoring workloads can be rendered. GitHub
Actions has a separate sidecar job. A live rollout requires the current upstream main revision
and an already healthy installation of the same profile. Rollback covers workloads and
runtime identity, while applied database migrations require a separate recovery decision.

## Approved later rehearsal

Use an authorized higher-memory Windows machine or trusted Windows Jenkins executor. Use the
existing [Jenkins setup](../architecture/delivery.md), Java 21, Jenkins LTS, one executor,
Git, Python 3.12, Docker with Buildx, Trivy, kubectl and kubeconform. Put them on the executor
PATH. Keep Minikube stopped for `images` mode. This host had about 332 MiB available in the
initial preflight and a Docker cap of about 3.75 GiB. The scoring preflight requires at least
6 GiB of **allocatable node memory**, or more if the calculated workload budget exceeds it,
plus sufficient CPU. Allow separate headroom for the OS, Docker, Jenkins and image scans.
The preflight measures configured workload and node capacity. Profile coexistence, storage
and host paging still need real measurements.

For a reviewed feature SHA, configure an isolated Jenkins SCM job to check out that exact
commit and build with `MODE=verify, DELIVERY_PROFILE=scoring`, then
`MODE=images, DELIVERY_PROFILE=scoring`. These modes need no registry or cluster write
credentials. Use the actual reviewed commit and preserve its full SHA in the job record.
Archive `delivery-results/tests.xml`, `images.json` and the ten Trivy reports, including
`trivy-llama.json`. A failed image or sidecar scan ends the job.

For authorized registry/cluster work after merge, configure [the two Jenkins credentials,
namespace UID and the registry write gate](../architecture/delivery.md#registry-and-deployment-credentials).
Set `IDEAXIS_SNAPSHOT_DIGEST=sha256:<approved compressed snapshot checksum>` from a separate
trusted source, and choose `IDEAXIS_DELIVERY_SMOKE_IDEA` that yields existing real citations
and at least one cited score. Check both the old and candidate installations with that idea.
Bind the verified-restore confirmation `IDEAXIS_BACKUP_VERIFIED=true` only after the operator
rehearsal below. Choose `MODE=development` with the selected profile and
`SCHEMA_COMPATIBLE=true` after reviewing both schema histories. Choose `MODE=release` only
when final evaluation exists. All four suites in the active policy must be marked
`kind: "final"`, with matching exact revision, dataset versions and metrics.

For optional snapshot retrieval evaluation, set `IDEAXIS_SNAPSHOT_DIR` to the private
directory holding `manifest.json` and `cards.jsonl.gz`, and `IDEAXIS_KB_MODELS_DIR` to
the checksum-verified BGE files. Keep both directories outside the Jenkins workspace.
`python -m scripts.delivery_evaluation nightly` runs fixtures and the retrieval development
gate if configured. Human and final evidence must come from approved runners and datasets.

## First activation of a real-service profile

1. Work with an operator on the dedicated `ideaxis` context/namespace. Disable scouting
   schedules and application writes for the database transition. Record previous templates,
   digest identities and claim/volume IDs. Retain the existing PVC, credentials and
   `PGDATA`. Protect a PostgreSQL 17 custom-format dump outside Git, confirm
   `pg_restore --list`, and rehearse a restore on an isolated PostgreSQL 17 pgvector
   instance using credentials supplied by a protected file. Verify representative existing
   records, both Alembic states and application rollback compatibility. Use a recovery
   window if switching back across an extension dependency.
2. Render the chosen overlay and review its individual resources. As operator, apply only
   its infrastructure (Services, ConfigMaps, NetworkPolicies, PVCs and scoped delivery RBAC).
   Use the existing secrets and provision `kb-secrets` from the operator's secret store.
   Update only the Postgres StatefulSet image as shown below. M2 runs before M6, whose
   migration requires permission to create the vector extension. Database rollback is an
   operator operation using the verified dump and known-good image when required.
3. Provision the private, read-only inputs in the declared `kb-snapshot` and, for scoring,
   `model-weights` PVCs. Supply the approved GGUF referenced by `model-config`, readable by
   UID 10001. Verify weights against the application model manifest. Keep hosted fallback
   disabled. Keep the private snapshot writer stopped while any verifier or restore runs.
4. On the trusted current-main checkout, use matching published, pull-verified image evidence.
   For the initial installation, an authorized operator uses the same build and publication
   commands shown below before generating candidate manifests. Do not apply the raw Kustomize
   app templates. Create the rendered checksum verifier, wait for completion, then the two
   rendered migration Jobs in order, then the explicit snapshot restore Job against the
   approved database. Restore loads cards incrementally. Rehearse on a scratch database and
   recover from the verified backup if interrupted before accepting live traffic. Confirm
   card count, embedding metadata, both Alembic histories and citation lookups.
5. For scoring, run and wait for the rendered weights check. Apply app manifests individually
   in the inventory order, waiting for readiness after each. Apply the rendered scout
   CronJobs suspended. Run the positive and negative Calico checks and the profile smoke
   before approving any later automated update. Resume scout schedules as a separate
   approved action after verification.

Back up via a scoped port-forward from a protected operator shell with PostgreSQL 17
client tools. Set `PGPASSFILE` to the protected password file, and select the production
and scratch users and database names from the approved service configuration:

```powershell
# Keep this running in a separate terminal during the backup.
kubectl --context=ideaxis -n ideaxis port-forward svc/postgres 15432:5432
```

```powershell
pg_dump --host=127.0.0.1 --port=15432 --username=$databaseUser --dbname=$databaseName --no-password --format=custom --file=$protectedDump
pg_restore --list $protectedDump
pg_restore --host=$scratchHost --port=$scratchPort --username=$scratchUser --dbname=$scratchDatabase --no-password --exit-on-error --single-transaction $protectedDump
```

Use an empty, isolated scratch database with the appropriate roles and pgvector available.
The dump may contain private data. Keep it under the operator's storage and retention policy.

Representative PowerShell commands for the authorized operator:

```powershell
$env:IDEAXIS_DELIVERY_PROFILE = 'scoring' # or 'knowledge'
$overlay = 'k8s-' + $env:IDEAXIS_DELIVERY_PROFILE
kubectl --context=ideaxis -n ideaxis kustomize $overlay
$pgImage = 'pgvector/pgvector:0.8.7-pg17-bookworm@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd'
kubectl --context=ideaxis -n ideaxis set image statefulset/postgres "postgres=$pgImage"
kubectl --context=ideaxis -n ideaxis rollout status statefulset/postgres --timeout=120s

python -m scripts.delivery build
python -m scripts.delivery publish
python -m scripts.deploy_release --render-only --snapshot-restore-manifest
$rendered = Get-Content -Raw delivery-results/rendered.json | ConvertFrom-Json -AsHashtable
```

Use PowerShell 7 for `-AsHashtable`. Populate the registry credential through the approved
secret binding before `publish`. Each shell command must succeed before proceeding. Create
each selected Job in the order above, for example:

```powershell
$job = $rendered['migrate']
$job | ConvertTo-Json -Depth 100 | kubectl --context=ideaxis -n ideaxis create -f -
kubectl --context=ideaxis -n ideaxis wait --for=condition=complete "job/$($job.metadata.name)" --timeout=240s
$rendered['profile'] | ConvertTo-Json -Depth 100 | kubectl --context=ideaxis -n ideaxis apply -f -
kubectl --context=ideaxis -n ideaxis rollout status deployment/profile --timeout=180s
```

Verify real enforcement using approved public HTTPS and matching controls. A denied socket
is useful only if the same destination is reachable from Tools at the time of testing.

```powershell
kubectl --context=ideaxis -n ideaxis exec deploy/tools -- python -c "import urllib.request; print(urllib.request.urlopen('https://hn.algolia.com/api/v1/search?query=ideaxis',timeout=10).status)"
kubectl --context=ideaxis -n ideaxis exec deploy/orchestrator -- python -c "import urllib.request; print(urllib.request.urlopen('https://hn.algolia.com/api/v1/search?query=ideaxis',timeout=10).status)"
kubectl --context=ideaxis -n ideaxis exec deploy/orchestrator -- python -c "import urllib.request; print(urllib.request.urlopen('http://kb:8000/health',timeout=5).status)"
kubectl --context=ideaxis -n ideaxis exec deploy/gateway -- python -c "import socket; socket.create_connection(('kb',8000),5).close()"
kubectl --context=ideaxis -n ideaxis port-forward svc/gateway 18000:8000
```

From a second terminal, with the approved smoke idea configured:

```powershell
python -m scripts.smoke_validate --gateway http://127.0.0.1:18000 --delivery-profile scoring
kubectl --context=ideaxis -n ideaxis get deploy,statefulset,cronjob,job,pod,pvc
```

Check allowed paths, expected timeouts, immutable identities for all ready pods and the model
init/sidecar, and absence of restarts or OOM. Rehearse a controlled failure and verify the old
runtime identities and smoke. Archive sanitized build/scan/rollout JSON, elapsed durations,
resource readings and recovery outcomes with the full commit SHA.

## Evidence and remaining work

Ruff lint and formatting passed. Strict mypy passed across 157 source files. The offline
Python 3.12.10 suite passed 539 tests, with two datastore integration modules skipped
because their URLs were unset and three Pydantic schema warnings. The 39 focused delivery
tests (17 added) simulate failed scans, missing artifact evidence, migration failures and
rollback. Kubectl 1.36.1 and kubeconform 0.8.0 validated 39 base, 70 knowledge and 86 scoring
resources, including rendered candidates, artifact jobs and delivery RBAC, without a cluster.
Actionlint 1.7.12 passed for the modified workflow. This batch did not run Jenkins, build or scan images,
publish to GHCR, restore private data, deploy, test live Calico enforcement, call a hosted
provider or run a private/final evaluation. Earlier Batch 3A and 4A verification remains
in their handoffs. First run the authorized images rehearsal after peer review, then
rehearse bootstrap and rollback on the adequately sized target.

## AgenticOps deployment dependency

The Batch 6A AgenticOps overlay adds NetworkPolicies, report mounts, configuration, and
evaluation and retention workloads outside the 4B.1 inventory. The current preflight
requires the policies for the selected delivery profile, and rollout replaces complete
pod templates. Deliver the 4B.1 profiles independently of the AgenticOps overlay until
a follow-up extends the inventory, policy verification and rollout validation to cover
the combined target. The Jenkins nightly path also needs the reviewed M13 artifact
producer and compatible evaluation evidence before final release.
