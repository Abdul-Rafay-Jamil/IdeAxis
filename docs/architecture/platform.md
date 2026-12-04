# Platform runbook

The active application comprises M1 Gateway, M2 Profile, M3 Orchestrator, M11 Verdict, PostgreSQL and Redis. See [Batch 3A evidence](../../evidence/batch-3a.md) for observed results.

## Compose on Windows

Run this phase while Minikube is stopped. Save an ignored .env file using .env.example as a template. Use strong independent random values for IDEAXIS_INTERNAL_TOKEN, IDEAXIS_AUTH_SECRET and IDEAXIS_POSTGRES_PASSWORD. Use the same PostgreSQL password in IDEAXIS_PROFILE_DATABASE_URL and set IDEAXIS_GATEWAY_PROFILE_URL to http://profile:8000. Preserve credentials for a previously initialized database volume.

```powershell
docker compose --parallel 1 --profile app build --provenance=false gateway profile orchestrator verdict
docker compose --profile app pull postgres redis
docker compose --profile app up -d --wait --wait-timeout 180
docker compose --profile app ps -a
docker compose --profile app logs migrate
docker compose exec -T postgres psql -U ideaxis -d ideaxis -Atc 'select version_num from alembic_version'
docker compose exec -T redis redis-cli PING
.\.venv\Scripts\python scripts/smoke_validate.py --gateway http://127.0.0.1:8000 --default-only
```

Compose waits for PostgreSQL's TCP listener before running Alembic. Profile waits for the migration to exit successfully and Redis to become healthy. The migration container should finish with exit 0, and the revision query should return 0002. Gateway is the only loopback-published service. The slower-machine health budget leaves time for cold starts and short host contention.

For all four mocked scenarios in a private development stack, set IDEAXIS_MOCK_MARKERS_ENABLED=true for the Compose startup shell and run the smoke script without --default-only. Remove that override, recreate the orchestrator with Compose and check that its marker environment is false. Both production-style configurations default to disabled.

```powershell
docker compose --profile app down
```

A normal down preserves the PostgreSQL volume. Stop the stack before starting Minikube.

## Isolated Minikube deployment

Use the ideaxis profile and context. The separate minikube profile holds unrelated coursework. This procedure uses the existing Docker driver, Calico, two CPUs and 2700 MiB of memory.

```powershell
minikube start -p ideaxis --driver=docker --cni=calico --cpus=2 --memory=2700 --keep-context --wait=all --wait-timeout=5m
kubectl --context=ideaxis -n ideaxis apply -f k8s/namespace.yaml
kubectl --context=ideaxis -n ideaxis get statefulset,job,pvc
foreach ($service in @('gateway','profile','orchestrator','verdict')) {
    minikube -p ideaxis image load "ideaxis/${service}:foundation" --overwrite=true
    if ($LASTEXITCODE) { throw "Could not load $service" }
}
```

Keep the PostgreSQL and Redis digest references from the manifests. If needed, preload the exact Linux/amd64 images from Docker Desktop into the node's container runtime. Confirm the digest references resolve before applying the workloads. For a named OCI archive, import the canonical names without generating extra digest aliases for the archive index. Batch 3A records the node-cache failure that an extra alias caused.

Create the following Opaque Secrets in the ideaxis namespace. Preserve existing credentials when a PVC already exists. For a fresh setup, generate random values in ignored local files and use kubectl create secret generic with --from-file, or use kubectl create -f - and send the Secret via stdin. Check only Secret names or keys in shared output.

| Secret | Required keys |
| --- | --- |
| postgres-credentials | password |
| profile-secrets | database-url (PostgreSQL URL using the same password), auth-secret |
| internal-auth | token (shared by all four services) |

```powershell
kubectl --context=ideaxis -n ideaxis apply -f k8s/postgres.yaml -f k8s/redis.yaml -f k8s/network-policy.yaml
kubectl --context=ideaxis -n ideaxis rollout status statefulset/postgres --timeout=180s
kubectl --context=ideaxis -n ideaxis rollout status deploy/redis --timeout=120s
kubectl --context=ideaxis -n ideaxis apply -k k8s
kubectl --context=ideaxis -n ideaxis wait --for=condition=complete job/migrate --timeout=180s
foreach ($service in @('verdict','profile','orchestrator','gateway')) {
    kubectl --context=ideaxis -n ideaxis rollout status "deploy/$service" --timeout=180s
    if ($LASTEXITCODE) { throw "Rollout failed for $service" }
}
kubectl --context=ideaxis -n ideaxis get pods,service,pvc,job,networkpolicy
kubectl --context=ideaxis -n ideaxis port-forward --address=127.0.0.1 svc/gateway 8100:8000
```

Run python scripts/smoke_validate.py --gateway http://127.0.0.1:8100 --default-only in a separate terminal. Keep mock scenario markers disabled in Kubernetes. When reusing the foundation tag, reload the corrected images, check the runtime image IDs and restart unchanged Deployment templates if they are still running older builds. Inspect an existing migration Job before replacing it. Replace only the finished Job when a later image requires a fresh migration run. Keep existing PVCs and Secrets.

### Policy and resource checks

Use kubectl --context=ideaxis -n ideaxis exec deploy/<source> -- python to connect to the target Service DNS name and port from the source pod. Resolve DNS separately. Compare positive paths against negative paths with bounded connection timeouts. Expected application paths are Gateway → Profile/Orchestrator, Orchestrator → Profile/Verdict, Profile → PostgreSQL/Redis, and migration Job → PostgreSQL. Verify that a reachable protected endpoint responds 401 when the token is omitted. Use direct pod traffic for the policy test. Gateway port forwarding is for the public smoke test.

Read node and per-pod samples from kubectl --context=ideaxis get --raw /api/v1/nodes/ideaxis/proxy/stats/summary when Metrics Server is unavailable. Record idle and workload samples in separate phases and confirm pod restart counts. For the readiness cascade, use a private integration namespace and temporarily scale only the stateless Verdict deployment to zero. Verify that Orchestrator and Gateway become unready while Profile remains ready. Restore the replica and verify readiness before continuing.

Stop the cluster with `minikube stop -p ideaxis` before running the next full Compose session.

### Real datastore integration tests

Use a newly created scratch PostgreSQL database and a separate Redis logical database. The PostgreSQL fixture drops and recreates tables in the configured test database. Batch 3A used loopback API-server forwards from the isolated cluster for these tests. Close the forwards afterwards.

```powershell
# Start each forward in its own terminal.
kubectl --context=ideaxis -n ideaxis port-forward --address=127.0.0.1 svc/postgres 15432:5432
kubectl --context=ideaxis -n ideaxis port-forward --address=127.0.0.1 svc/redis 16379:6379
# Populate IDEAXIS_TEST_DATABASE_URL in the test shell using the scratch database.
$env:IDEAXIS_TEST_REDIS_URL='redis://127.0.0.1:16379/15'
$env:IDEAXIS_REQUIRE_INTEGRATION='1'
.\.venv\Scripts\python -m pytest tests/integration -q -rs
```

## Pull-request checks

PR checks runs on every PR to main with a read-only token. It runs lint, format, strict type and offline tests, real PostgreSQL (pgvector image) and Redis integration including the `kb` schema, SHA-tagged builds, an offline (`--network none`) smoke run and Trivy scans for the seven images, and strict Kubernetes schema validation of both `k8s` and `k8s-knowledge`. The scan gate fails for fixable HIGH or CRITICAL findings. Add Vitest component tests with the UI. The retrieval gate (`python -m scripts.eval_retrieval --gate`) is ready but needs the human judgments and an agreed way to give CI the snapshot (see Knowledge base below).

## Knowledge base (Batch 3C) — platform steps for Rafay

The base `k8s/` and the Compose `app` profile are unchanged. The new modules are in the `k8s-knowledge/` overlay and the Compose `kb` profile.

1. **Postgres image with pgvector.** Replace `postgres:17-bookworm@sha256:1eff563f…` in `k8s/postgres.yaml` and `docker-compose.yml` with `pgvector/pgvector:0.8.7-pg17-bookworm@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd`. This is the official Postgres 17 Debian image plus the extension. Data directory, user and entrypoint are the same, so the existing PVC is reused. The `kb` migration runs `CREATE EXTENSION IF NOT EXISTS vector`, which needs the database owner (the current `ideaxis` user is the image superuser).
2. **Secrets.** `kubectl -n ideaxis create secret generic kb-secrets --from-literal=database-url='postgresql+psycopg://ideaxis:<password>@postgres:5432/ideaxis'`. Optional: `tools-secrets` with key `github-token` (a no-scope token). Compose: set `IDEAXIS_KB_DATABASE_URL` in `.env`.
3. **Images.** `docker build -f services/{tools,scouts,kb}/Dockerfile -t ideaxis/<name>:foundation .`. The kb build downloads the pinned model (~218 MB) once and verifies checksums. The image runs with `HF_HUB_OFFLINE=1`.
4. **Deploy.** `kubectl apply -k k8s-knowledge` (adds 21 resources: tools, scouts plus 3 CronJobs, kb, kb-migrate Job, 3 ConfigMaps and 8 additive NetworkPolicies, and switches M3 to `evidence_provider=m6` and M2 to `evidence_mode=live`). Compose: `docker compose --profile app --profile kb up -d` with `IDEAXIS_EVIDENCE_PROVIDER=m6` and `IDEAXIS_EVIDENCE_MODE=live`.
5. **Load the dataset** (no re-embedding): copy the snapshot folder to a pod or the host and run `python -m services.kb.snapshot load --snapshot <dir>` with `IDEAXIS_KB_DATABASE_URL` set (the kb image contains the code).
6. **Resources (measured on Momin's laptop, to be confirmed on Rafay's):** M6 peaks at about 715 MiB RSS (request 768Mi, limit 1Gi), and M4 and M5 are small (64Mi/192Mi). Expect roughly +0.9–1.1 GiB on the node. With the measured ~1.98 GiB baseline working set this should fit in 3.75 GiB, but it is tight, so measure it. If it does not fit, keep the base stack up, set `kb` replicas to 0 when you are not demonstrating, or fall back to `bge-small-en-v1.5`, which needs a new manifest, revision and migration.
7. **Verify:** kb pod ready only after the model loads and `kb-migrate` completes; `tools` can reach `https://hn.algolia.com` while `kb`, `scouts`, `orchestrator` pods cannot reach the internet; scouts→tools, scouts→kb, orchestrator→kb, orchestrator→scouts, kb→postgres allowed; other paths (e.g. gateway→kb, tools→postgres) denied; one CronJob triggered manually (`kubectl create job --from=cronjob/scout-devto scout-devto-manual`) ingests without duplicates on a second run.

## Future Jenkins delivery and cluster

1. Poll protected main for merges or use a controlled webhook. Check out the exact SHA, build, tag and scan each module image, then push to the registry. Use scoped Jenkins credentials for registry access and a test-cluster kubeconfig.
2. Apply manifests with immutable SHA or digest references, await rollout and smoke-test an end-to-end run. Fail without promotion on errors. Undo a bad rollout and verify the previous version.
3. On a nightly trigger, run the evaluation Job against an isolated candidate deployment. Compare quality, behavior and cost with the stored baseline, record results and fail on regression.
4. Add ingress, gateway HPA, pgvector, JSONL trace storage, scout and ingestion CronJobs, and evaluation and artifact-import Jobs. Use Secrets for credentials and ConfigMaps for budgets, weights and rubric versions.
5. Retain default-deny policies and narrow service permissions. Demonstrate M5-only external egress once M5 exists.
