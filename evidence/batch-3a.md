# Batch 3A evidence · 2026-12-02

## Baseline and hosted checks

- `feat/platform-integration` started clean at `32ea97c28ab3410796fae6b13302a4ea6d94e29f`. The public `main` ref matched. PR #4 merged with 16 commits and 88 changed files. Its final head `835038e` had seven successful jobs: Python quality, all four image build and scan jobs, Kubernetes manifests, and PostgreSQL and Redis integration. [PR #4](https://github.com/Abdul-Rafay-Jamil/IdeAxis/pull/4) · [Hosted run](https://github.com/Abdul-Rafay-Jamil/IdeAxis/actions/runs/46706486898)
- Windows 10 Pro 22H2, Python 3.12.10 and i5-7300U with two physical cores and four logical threads. Docker reported four CPUs and 3.756 GiB. Initial free space was 36.6 GiB on C and 8.3 GiB on D. Docker Desktop and the `ideaxis` profile were stopped initially. The unrelated RAHBAR profile was outside the task.
- The real path is M1 → M2/M3 and M3 → M2/M11. M2 owns PostgreSQL and Redis. M3 orchestrates mock evidence and four mock scorers. Only M11 calculates the verdict.
- The hash-locked environment reproduced **227 passed, 1 skipped** on the baseline. After corrections, Ruff lint and format, strict mypy (68 source files), actionlint, and **229 passed, 1 skipped** succeeded. The offline skip is the integration module gated on PostgreSQL and Redis URLs. Pytest reported a Pydantic alias warning.

## Confirmed integration fixes

| Observation | Correction |
| --- | --- |
| Compose failed to resolve the probe-only stack because interpolation required app credentials even when the profile was disabled. | App-only values default to empty during interpolation. The application and datastore still enforce required credentials at startup. |
| The original Redis entrypoint failed with `chown: .: Operation not permitted` under the declared dropped capabilities. | Run the Redis process as non-root from the start. The configured read-only root and writable data tmpfs remain. |
| Profile could become ready on an unmigrated database because its probe only ran `SELECT 1`. The PostgreSQL socket probe could also see the temporary init server. | Profile checks the run field introduced by 0002. Compose gates Profile startup on successful Alembic completion, and PostgreSQL readiness checks the TCP listener. |
| M3 sent no token to M11 and deployed M11 accepted unauthenticated calculations. | M3 sends the shared token and the full deployment configures it on M11. HTTP probes remain token-free. |
| The shortened Compose app probes reported execution timeouts under load and aborted dependency startup even while the servers were becoming ready. | Extended the probe timeout and startup grace period. The next bounded startup reached healthy with no OOM or restart. |
| Without pipeline failure propagation, the integration step could lose pytest's exit status through `tee`. | Set `pipefail`. A local Bash check returned 0 before the change and 1 with it. The workflow's seven job names and scan policy remain intact. [GitHub shell semantics](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsshell) |

## Docker Compose

The sequential Compose build produced all four application images. Exact PostgreSQL 17 Bookworm and Redis 7.4 Alpine image digests pulled successfully. With Minikube stopped, `docker compose --profile app up -d --wait` brought up six healthy services. Alembic logged 0001 then 0002, the migration container exited 0, and a PostgreSQL query returned revision 0002. Redis returned PONG and held eight keys at the post-smoke sample. PostgreSQL held four verdict rows from the four-scenario run at that sample.

The Gateway bound only `127.0.0.1:8000`. Registration, login, anonymous public 401, profile creation, all four verdicts, SSE ending in success, idea listing and version reads passed. All verdict runs were labelled mock. Protected Profile, Orchestrator and Verdict routes each returned HTTP 401 without the token over reachable Compose networking. The four app containers ran as UID/GID 10001 with read-only roots, and there were zero restarts or OOM kills. An aggregate log check found none of the configured secret or URL values or a JWT-shaped value.

A post-smoke `docker stats --no-stream` sample recorded gateway 46.71 MiB, profile 77.54 MiB, orchestrator 45.95 MiB, verdict 53.08 MiB, PostgreSQL 54.58 MiB and Redis 3.89 MiB. These figures are a single observation. The private marker override was removed, the orchestrator reported `false`, and the default GO smoke passed again. Compose was stopped before Minikube startup. The `ideaxis_postgres-data` volume was preserved.

## Kubernetes deployment

The existing `ideaxis` node started with Docker, containerd 2.3.4, Kubernetes 1.37.0, Calico, two CPUs and 2700 MiB configured memory. Calico and CoreDNS reached Ready. Resource headroom at the cluster phase was about 33.9 GiB free on C and 7.6 GiB on D, with 7.9 GiB physical host RAM.

All four app images and the two exact datastore image digests were loaded from Docker Desktop archives. The initial PostgreSQL pod was briefly unscheduled while its storage claim was unbound. After binding, it hit a containerd `CreateContainerError` because the local archive import had generated a temporary index alias. Recovery used the canonical digest references, a reimport without the generated aliases, and one scoped containerd refresh inside the `ideaxis` node. PostgreSQL came up on the original 1 GiB RWO PVC. Redis was already Ready. The PVC and all three Secrets were preserved throughout the recovery.

The migration Job applied 0001 and 0002 with PostgreSQL transactional DDL and completed 1/1 in 53 seconds. PostgreSQL reported revision 0002 and Redis returned PONG. The first deployment showed one early liveness restart on each of the four app pods. Kubelet events showed connection refusal before Uvicorn started and readiness timeouts while downstream services were starting. Startup probes now hold liveness until the listener responds, and readiness has a longer HTTP timeout. Requests and limits are unchanged.

Server-side dry run accepted all 29 final Kustomize resources. After applying the startup probes, all four replacement pods became Ready with zero restarts. The Gateway's default-only smoke passed again with the marker flag explicitly verified as `false`.

The readiness exercise scaled only the stateless Verdict Deployment to zero in `ideaxis`. Kubernetes marked Orchestrator and Gateway unready. The first direct Gateway diagnostic timed out at ten seconds while both readiness conditions already showed false. With a longer diagnostic timeout, Profile returned health/readiness 200/200, while Orchestrator and Gateway returned 200/503. Restoring Verdict to one replica restored all readiness conditions. Final state was six running ready pods with zero restarts, the migration Job complete, and the 1 GiB PVC bound.

A capped Kubernetes log sample found no configured secret, database URL or JWT-shaped value. Temporary loopback forwards were closed. The cluster remains running for review. Compose remains stopped and its volume is retained.

## Calico and internal HTTP authentication

These checks ran with `kubectl exec` inside the application pods. TCP probes used Service DNS names, except for the external IP. The node itself connected to the sampled external TCP endpoint. No temporary workload or policy was needed.

| Source | TCP connections allowed | TCP connections timed out | Reachable protected API without token |
| --- | --- | --- | --- |
| Gateway | Profile:8000, Orchestrator:8000 | PostgreSQL:5432, Redis:6379, Verdict:8000, 1.1.1.1:443 | Profile and Orchestrator returned HTTP 401 |
| Orchestrator | Profile:8000, Verdict:8000 | PostgreSQL:5432, 1.1.1.1:443 | Profile and Verdict returned HTTP 401 |
| Profile | PostgreSQL:5432, Redis:6379 | 1.1.1.1:443 | — |
| Verdict | Scoped DNS | Profile:8000, 1.1.1.1:443 | — |

DNS resolved every named destination from the relevant source pods, including the services whose TCP connections timed out. The migration Job reached PostgreSQL through its separate policy. The checks demonstrated sampled application egress denial. M5 is outside this batch.

To reproduce a pair of allow/deny checks, use:

```powershell
kubectl --context=ideaxis -n ideaxis exec deploy/gateway -- python -c "import socket; socket.create_connection(('profile', 8000), 3).close(); print('connected')"
kubectl --context=ideaxis -n ideaxis exec deploy/gateway -- python -c "import socket; socket.create_connection(('postgres', 5432), 3).close()"
```

## Public API and resource samples

The native smoke script passed through the Kubernetes Gateway loopback port-forward with markers disabled. It exercised registration, login, anonymous rejection, profile creation, a GO verdict, SSE completion and stored history. Two concurrent Validate requests succeeded, and a resubmission through Gateway produced idea versions 1 and 2. All these runs used mock evidence and scorers.

The real datastore integration module passed **3 tests in 9.29 seconds** through temporary loopback forwards to PostgreSQL and Redis. It used a dedicated scratch PostgreSQL database and Redis database 15. The scratch database was removed after the test. The application database and PVC stayed in place.

Samples came from the kubelet `stats/summary` endpoint on the isolated node, after the first rollout was ready and before the startup-probe adjustment. Values are maximum sampled working-set MiB and CPU millicores within each phase. The idle sample had no test traffic. The authentication phase issued two concurrent register/login pairs in 2.5 seconds. The parallel phase completed two concurrent Validate requests in 8.6 seconds. The kubelet updates some fields on its own interval, so adjacent samples can share a value. These observations can miss short peaks.

| Workload | Idle MiB / mCPU (1 sample) | Auth MiB / mCPU (10 samples) | Parallel Validate MiB / mCPU (15 samples) |
| --- | ---: | ---: | ---: |
| Node, including system workloads | 1951.2 / 856.5 | 1979.5 / 1490.6 | 1979.5 / 1490.6 |
| Gateway | 46.1 / 6.9 | 45.8 / 8.8 | 46.8 / 51.9 |
| Profile | 96.5 / 74.4 | 117.1 / 66.2 | 117.1 / 66.2 |
| Orchestrator | 54.0 / 26.0 | 54.0 / 26.0 | 54.0 / 26.0 |
| Verdict | 42.5 / 60.7 | 42.5 / 60.7 | 42.5 / 60.7 |
| PostgreSQL | 64.4 / 68.1 | 64.4 / 59.3 | 78.3 / 150.7 |
| Redis | 26.2 / 38.7 | 26.2 / 38.7 | 26.2 / 61.5 |

No OOM events were observed in these checks. The short samples supported keeping the existing requests, limits and Minikube allocation. They do not establish production capacity.

## Local image scans

Trivy 0.75.0 exited 0 for Profile, Orchestrator and Verdict with zero fixable HIGH or CRITICAL findings. These are the three changed application images. Gateway's source and build configuration were unchanged, so its scan evidence remains the passing hosted PR #4 job. The local scans used the same fixable HIGH/CRITICAL gate and did not measure total vulnerability count.
