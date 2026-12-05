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
