# Platform runbook and verification plan

## Docker Compose

From the repository root:

```powershell
docker compose --parallel 1 build --provenance=false
docker compose up -d --wait
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
docker compose ps
docker compose logs --tail 15 gateway verdict
```

The gateway binds to loopback. The verdict port is internal. To check the worked example through Compose, use the gateway container to call the verdict service DNS name:

```powershell
$fixture = (Resolve-Path tests/fixtures/portfolio-verdict.json).Path
$payload = [Convert]::ToBase64String([IO.File]::ReadAllBytes($fixture))
@'
import base64, json, sys
from urllib.request import Request, urlopen

request = Request('http://verdict:8000/verdict', data=base64.b64decode(sys.argv[1]),
                  headers={'Content-Type': 'application/json'})
with urlopen(request, timeout=5) as response:
    result = json.load(response)
assert (result['verdict'], result['score'], result['confidence']) == ('GO', 70.5, 0.74)
print(result['verdict'], result['score'], result['confidence'])
'@ | docker compose exec -T gateway python - $payload
docker compose down
```

Copy `.env.example` to a local `.env` only when overriding defaults. Both images are multi-stage with a digest-pinned base, hash-checked runtime wheels and UID/GID 10001. The runtime stages pin the Debian security updates for PAM and Zstandard. Refresh the base digest and package pins when the security mirror supersedes them, then rescan both images. Compose uses read-only roots, dropped capabilities and no-new-privileges. The `foundation` tag is for local builds. CI images use commit SHAs.

## Isolated Kubernetes integration

Use only the `ideaxis` Minikube profile. The separate `minikube` profile holds RAHBAR work.

```powershell
minikube start -p ideaxis --driver=docker --cni=calico --cpus=2 --memory=2700 --keep-context --wait=all --wait-timeout=5m
minikube -p ideaxis image load ideaxis/gateway:foundation
minikube -p ideaxis image load ideaxis/verdict:foundation
kubectl --context=ideaxis apply -k k8s
kubectl --context=ideaxis -n ideaxis rollout status deploy/gateway --timeout=90s
kubectl --context=ideaxis -n ideaxis rollout status deploy/verdict --timeout=90s
kubectl --context=ideaxis -n ideaxis get pods,svc,networkpolicy
```

Check both services from two separate terminals with `kubectl --context=ideaxis -n ideaxis port-forward svc/gateway 8100:8000` and `kubectl --context=ideaxis -n ideaxis port-forward svc/verdict 8101:8000`. Run `python scripts/smoke.py --gateway http://127.0.0.1:8100 --verdict http://127.0.0.1:8101` from a Python 3.12 shell. Port forwarding is a development/API-server tunnel. It does not test pod-to-pod NetworkPolicy.

The base denies ingress and egress for all pods because neither service needs a peer to serve its current routes. To verify enforcement, try TCP 8000 from the gateway pod to the verdict pod IP. Expect a timeout alongside green probes. Add temporary label-scoped ingress and egress policies for gateway → verdict TCP 8000, rerun to get HTTP 200, remove the temporary policies and verify the timeout returns. Use DNS and workload selectors for upcoming service flows. After implementing M5, test a controlled external endpoint from a non-M5 pod and from the tool-layer pod and record blocked/allowed results.

If reusing the local image tag after a rebuild, load the replacement and roll out both deployments explicitly. Wait for the old pods to terminate before selecting a pod IP for the policy test. Releases should render registry image digests or commit-SHA tags. Stop `ideaxis` with `minikube stop -p ideaxis` when conserving RAM.

## Pull-request checks

`PR checks` runs on every PR to main with a read-only token. It runs lint, format validation, strict type checks, offline tests, SHA-tagged builds, Trivy vulnerability scans and strict schema validation of the rendered manifests. The scan fails for fixable HIGH/CRITICAL findings. Unfixed findings require triage. This workflow stays separate from release credentials. Add real Vitest component tests when the UI exists. Add a retrieval gate after labelling ≥20 queries and recording an agreed baseline and metric such as Recall@5. The retrieval job must fail if quality drops below that baseline.

## Future Jenkins delivery and cluster

1. Poll protected main for merges (or use a controlled webhook). Check out the exact SHA, build, tag and scan each module image, then push to the registry. Use scoped Jenkins credentials for registry access and for a test-cluster kubeconfig.
2. Apply manifests with immutable SHA or digest references to the test cluster, await rollout and smoke-test health plus an end-to-end run. Fail without promotion on errors; explicitly undo a bad rollout and verify the previous version. Demonstrate a green and a failing run and record the rollout and rollback.
3. On a separate nightly trigger, launch the full evaluation Job against an isolated candidate/test deployment. Compare quality, behavior and cost to a stored baseline, record results and fail the run on regression. Keep gating and promotion separate so a failed eval cannot promote a candidate.
4. Add single ingress, gateway HPA, PVC-backed Postgres with pgvector, Redis, JSONL trace storage, module deployments, scout and ingestion CronJobs, evaluation and artifact-import Jobs. Use Secrets for passwords/API keys and ConfigMaps for budgets, weights and rubric versions. Deployments use probes, measured resources and RollingUpdate with zero unavailable. Capture `kubectl top` measurements when load and metrics-server are available.
5. Deny namespace ingress and egress by default. Allow narrowly scoped DNS and service flows, UI→API only, and external egress only for M5 with connector domain checks. Test allowed and denied paths before considering network isolation complete.

## Batch 2 application deployment (not yet verified)

Batch 2 deploys four application images (gateway, profile, orchestrator, verdict), PostgreSQL, Redis, a migration Job and explicit NetworkPolicies. None of it has been run on a container runtime or cluster. It was written on a machine without Docker or Kubernetes, so treat it as unverified until the checks below pass.

1. Build `ideaxis/gateway`, `ideaxis/profile`, `ideaxis/orchestrator` and `ideaxis/verdict` with tag `foundation` and load them into the `ideaxis` profile. The migration Job reuses the profile image.
2. Create the Secrets in the `ideaxis` namespace. Do not commit them.

```powershell
kubectl --context=ideaxis -n ideaxis create secret generic postgres-credentials --from-literal=password=<generated>
kubectl --context=ideaxis -n ideaxis create secret generic profile-secrets `
  --from-literal=database-url="postgresql+psycopg://ideaxis:<generated>@postgres:5432/ideaxis" `
  --from-literal=auth-secret=<token_urlsafe(48)>
kubectl --context=ideaxis -n ideaxis create secret generic internal-auth --from-literal=token=<token_urlsafe(48)>
```

3. `kubectl --context=ideaxis apply -k k8s`, wait for `statefulset/postgres` and `deploy/redis`, then confirm `job/migrate` completes (delete the finished Job before re-applying it for a later image). Then wait for `deploy/profile`, `deploy/orchestrator` and `deploy/gateway`. The gateway is ready only when profile and orchestrator are ready, and the orchestrator only when profile and verdict are ready.
4. Port-forward only the gateway and run `scripts/smoke_validate.py`. It uses `[mock:...]` markers, which the ConfigMap disables. In a private cluster, enable `IDEAXIS_ORCHESTRATOR_MOCK_MARKERS_ENABLED` temporarily, or check only the default scenario. Never leave markers on.
5. Repeat the Calico exercise for the allowed paths: gateway to profile and orchestrator, orchestrator to profile and verdict, profile to PostgreSQL and Redis. Confirm these stay blocked: gateway to PostgreSQL, Redis or verdict, orchestrator to PostgreSQL, verdict to anything, and any pod to the internet. Confirm an internal route answers 401 without `X-Internal-Token`.
6. Measure memory during logins and parallel runs. Argon2id at 19 MiB per hash is set in the profile ConfigMap, with a 384 MiB profile limit. Limits are estimates.
7. PostgreSQL and Redis are pinned by index digest, resolved from the registry without pulling. Confirm the digests pull on the cluster architecture.

Compose uses the `app` profile for the same services. Put `IDEAXIS_GATEWAY_PROFILE_URL=http://profile:8000`, `IDEAXIS_INTERNAL_TOKEN`, `IDEAXIS_AUTH_SECRET`, `IDEAXIS_POSTGRES_PASSWORD` and `IDEAXIS_PROFILE_DATABASE_URL` in a local `.env`, run `docker compose --profile app run --rm migrate`, then `docker compose --profile app up`. Only the gateway publishes a port.
