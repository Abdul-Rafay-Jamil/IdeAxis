# Batch 4A evidence · 2026-12-03

The clean local feature branch started at `905263dd8d4a7024c08c4d34b4de104b9be18a7c`, which matched upstream main. The remote branch inventory had no Batch 3C branch. The original PDFs remained ignored. Application Dockerfiles, the base Kustomize bundle, Compose and all seven PR jobs remained unchanged.

## Checks

| Check | Observed result |
| --- | --- |
| Native offline pytest | 286 passed, 1 datastore-module skip, 128.20 seconds. An earlier parallel Docker startup and test attempt failed with Windows loopback bind error 10013. The isolated rerun passed with Docker unavailable. |
| Focused delivery tests | 18 passed. Covers source and registry identity, credential redaction, scan failure, namespace guard, render, migration failure, rollback, smoke exit and evaluation regression. |
| Ruff and mypy | Lint and format checks passed, and strict mypy passed for 82 source files. |
| Kubernetes schema | Kubeconform 0.8.0 strict validation with Kubernetes 1.36 schemas accepted all five RBAC objects and all five candidate objects rendered from the checked-in base with synthetic digest references. No live state was changed by these schema checks. |
| Jenkins tooling | Verified SHA-256 of Jenkins LTS 2.580.3 and Plugin Installation Manager 2.17.0. Java 21.0.11 ran the controller on 127.0.0.1:8081. Anonymous access returned 403. The authenticated Declarative linter reported `Jenkinsfile successfully validated.` |
| Jenkins build #2 | `verify` SUCCESS in 335.01 seconds on commit `9c6cf4df`. Ruff, mypy (82 files), and 286 passing tests plus one expected skip succeeded. Test time was 134.29 seconds. |
| Jenkins build #3 | Manually triggered `nightly` SUCCESS in 210.32 seconds. 50 fixture tests passed in 15.15 seconds. The archived report marked mandatory evaluation `unavailable`. The wall-clock timer was configured and was not waited on. |
| Jenkins build #4 | Controlled `release` FAILURE in 10.58 seconds on the local feature SHA. The upstream-main check failed and all Python, evaluation, image, registry and deployment stages were skipped. |
| Independent release evaluation check | Ran the release evaluator from the clean validation checkout. All 50 fixture tests passed in 21.24 seconds, then the program exited 1 because mandatory baselines were unavailable. The report marked fixtures `passed` and mandatory evaluation `unavailable`. |
| Trivy tooling | Verified the Windows 0.75.0 executable by SHA-256 and ran `trivy --version`. |
| Repository safety | Checked the committed/staged path list and added lines for sensitive paths and common credential fingerprints. Both PDFs, local credentials, Jenkins state and delivery artifacts stayed outside tracked files. |

## Runtime and resources

- Windows reported 7.86 GiB of physical RAM and 0.82 GiB free initially. Free disk was approximately 27.10 GiB on C: and 7.98 GiB on D:. Docker Desktop reported 3.756 GiB assigned and four logical CPUs. The existing Docker/Calico `ideaxis` profile reports two CPUs and 2700 MiB configured.
- After the Docker Desktop cache inspection, Windows reported about 221 MiB available. The first isolated Minikube start reached base image preparation, then the Docker engine pipe became unavailable. The native tests and controller verification were staged separately. No RAHBAR commands or workload mutations were made.
- Jenkins runs with one executor and a 512 MiB heap cap. The first controller observation was 525.9 MiB working set and 557.7 MiB peak. In the shorter home during the verification run, another observation was 370.1 MiB working set and 411.4 MiB peak. These are Windows process observations for two controller sessions, not build or cluster peaks.
- Local Jenkins validation uses a dedicated Git mirror and controller. The first job failed before checkout completed because the nested Windows workspace exceeded the Git path limit. The controller was moved to the shorter `D:/IdeAxis-Jenkins-4A/home` for verification.
- After the successful verify and nightly runs and the controlled failure, Jenkins was stopped gracefully. Windows then reported about 1,624 MiB of free physical RAM before the next Docker attempt. Docker Desktop reached a responsive engine at 3.756 GiB configured capacity. While starting it, Windows reported about 110 MiB available. Docker listed no running workloads and the isolated profile reported its host, kubelet and API server stopped. The cluster was left stopped rather than attempting a build and rollout under that headroom. No images were built, scanned or published in Batch 4A. The default Ollama cache had five blobs totaling 0.26 GiB and was left untouched.

## Pending evidence

GHCR writes require explicit destination and visibility approval plus the scoped Jenkins credential. Full delivery uses merged main and requires a scoped Kubernetes credential and private pull Secret. Cluster rollout, live rollback, new deployment resource peaks and final nightly quality gates need separate evidence. Batch 3A deployment, Calico and image-scan results remain historical. [Batch 3A](batch-3a.md) · [Delivery runbook](../docs/architecture/delivery.md)

## Batch 4A.1 image rehearsal preflight · 2026-12-03

The local validation mirror was fast-forwarded to published PR #10 head `462f4a2ada4a2129bbf5b14dc9d6a6b1cd08ac37`. Its Jenkins job tracks `feat/jenkins-delivery`. The Jenkinsfile's `images` mode allows this checkout and skips registry and deploy stages. The maintainer closed optional apps and Windows was sampled about every five seconds.

| Phase | Available physical RAM | Peak commit | Peak page reads/s |
| --- | ---: | ---: | ---: |
| Settled, before Docker | 2,360–2,389 MiB | 9,956 of 17,284 MiB | 7 |
| Docker startup, eight samples | 234–1,257 MiB | 13,205 of 17,284 MiB | 3,113 |

Right before starting Docker, available RAM was 2,377 MiB. The Docker/WSL 2 engine reached 4,033,400,832 bytes of capacity and four logical CPUs with no running workloads. Sampled group working-set maxima were 2,014.7 MiB for `vmmem*` and 928.7 MiB for Docker-named processes. These are host process readings and may include shared pages. They are not measurements of image build consumption. Windows also reported a peak 232 page-write operations per second during startup. Physical RAM and paging pressure blocked further work even with commit headroom remaining.

The rehearsal stopped at Docker preflight. Jenkins was never started, so there is no Batch 4A.1 build number, image ID, runtime, scan result or Jenkins memory sample. Trivy 0.75.0 was present. The controller's prior 557.7 MiB peak is Batch 4A history. The isolated profile's host, kubelet and API server remained stopped. Docker Desktop was stopped after checking there were no running workloads. A post-stop sample showed 3,012 MiB available, 9,869 MiB committed and zero page reads per second. No profile, registry, credential, or GitHub state changed.

With Docker stopped, the focused native delivery suite passed **22 tests in 0.85 seconds**, including scan failure propagation. This verifies the mocked failure path. The real pipeline build and scan stages remain pending.

On the requested retry, Windows had 2,826 MiB available immediately before Docker started. The engine became responsive with no running workloads, and the `ideaxis` host, kubelet and API server were still stopped. Host availability fell to 295 MiB and stayed below 400 MiB across six consecutive samples. The sample peak was 2,152 page reads per second and 2,084 MiB of WSL VM working set. Docker Desktop was stopped again before starting Jenkins. No images-mode build was queued.

The raw measurements and operator helper files remain in protected local storage. [Operator checklist and restart guidance](../docs/handoff/batch-4a-publication.md#batch-4a1-operator-checklist)

### Final controlled preflight · 2026-12-03

Windows reported the same boot timestamp as the two prior attempts. The initial point reading was 2,494 MiB available, with 10,459 MiB committed against a 17,284 MiB limit. Chrome and VS Code were the largest application groups sampled, at approximately 1,207 and 1,164 MiB of working set respectively. Group totals can include shared pages.

| Phase | Available physical RAM | Commit range | Peak page reads/s |
| --- | ---: | ---: | ---: |
| Initial preflight, three samples | 2,484–2,503 MiB | 10,408–10,460 MiB | 51 |
| Recheck, two samples | 2,366–2,428 MiB | 10,410–10,453 MiB | 0 |

The recheck confirmed that Docker's WSL 2 distribution was stopped. Available RAM remained below the approximately 3.5 GiB preflight target. Both previous Docker-only starts had already demonstrated sustained pressure with greater initial headroom than this recheck. Docker and Jenkins were left stopped, and build and scan verification remains pending. The historical rehearsal used `462f4a2ada4a2129bbf5b14dc9d6a6b1cd08ac37`. The earlier Jenkins, GitHub Actions and focused test results remain separate evidence. [Portable rehearsal runbook](../docs/handoff/batch-4a-images-portable.md)
