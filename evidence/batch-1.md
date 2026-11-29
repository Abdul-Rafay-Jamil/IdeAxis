# Batch 1 verification · 2026-11-29

The first sections record the original foundation verification. The final section records checks executed after the review corrections.

## Starting environment

- `main` matched `origin/main` at `3c77ac3`. The tracked tree contained a README and Python ignore template. Both local requirements PDFs were untracked. Git was configured under Abdul Rafay Jamil's identity.
- Windows 10 Pro 22H2, PowerShell, i5-7300U (2 cores, 4 threads), Python 3.12.10 and 3.14 side by side. Docker Engine 29.7.2 / Compose 5.5.1, about 3.75 GiB available to Docker, about 39.3 GiB free on C and 8.6 GiB on D. Minikube 1.39.0 and kubectl 1.36.1 available.
- The earlier `minikube` profile was stopped before and after verification. Operations used the separate `ideaxis` profile and kube context. Both source PDFs remain local, and `git check-ignore -v` matched their exact paths and the venv and dotenv files.

## Local and Compose

| Check | Result |
| --- | --- |
| Python 3.12 local environment | Hash-locked development requirements installed; `pip check` reported no broken requirements. |
| Ruff | Lint passed. Format check reported 34 files already formatted. |
| mypy | No issues in 19 source files. |
| Pytest | 53 passed in 0.97 seconds on the final run. Tests include six dimension contracts, all four gate failures, gate precedence, confidence under/over and inclusive thresholds, floor boundaries, three goal presets, and stable results when input order changes. |
| Native live HTTP | Both probes returned HTTP 200 on each service; internal `POST /verdict` returned HTTP 200, GO, score 70.5 and confidence 0.74. |
| Docker | Both images built using Linux Python 3.12.16. Compose reported healthy for both patched containers; Docker inspect confirmed UID/GID 10001 and read-only roots. Gateway probes returned 200 on loopback. Verdict probes and worked example returned 200 over Compose service DNS. |
| Image scanning | Trivy 0.75.0 exited 0 for each patched image with zero fixable HIGH or CRITICAL findings under the PR gate's scan settings. |
| Workflow | actionlint 1.7.12 passed locally. GitHub Actions has no run for this unpublished branch. |
| Documentation | All 27 relative Markdown links resolve. |
| Kubernetes manifests | Kustomize rendered 8 resources. Kubeconform strict mode reported 8 valid, zero invalid/errors/skipped. Server dry run also accepted all 8 after the namespace existed. |

The initial Trivy scan timed out on the gateway while downloading the vulnerability database. The verdict scan found five fixable HIGH findings across the base image's PAM packages and libzstd1. Both Dockerfiles now pin the Debian security fixes. [Debian PAM advisory](https://security-tracker.debian.org/tracker/CVE-2025-6020) · [Debian Zstandard advisory](https://security-tracker.debian.org/tracker/CVE-2026-124851)

## Kubernetes

`ideaxis` ran Kubernetes 1.37.0 using Docker, containerd and Calico at 2 CPUs and 2700 MiB. The node and both Calico components were Ready. Minikube reported difficulty reaching registry.k8s.io from its node during startup, then finished starting. Loading both local service images into the profile let the workloads start without external image pulls.

Both deployments rolled out, each pod reached `1/1 Running` with zero restarts, and both ClusterIP services were available. The named service port forwards returned HTTP 200 for `/health` and `/ready` on both services and the same GO/70.5/0.74 from `POST /verdict`. Both pods reported UID 10001. The patched images were reloaded and rolled out with container config digests `b877db72e02c` (gateway) and `46614938d5e6` (verdict). Initial CPU and memory settings are budget estimates. Load-based sizing is pending.

### NetworkPolicy control

The same TCP/8000 HTTP probe was sent from the gateway pod to the verdict pod IP under three policy states.

| Policy state | Observed result |
| --- | --- |
| Default deny ingress and egress | Connection timed out. |
| Added temporary ingress and egress allows for gateway → verdict TCP/8000 only | HTTP 200, `{"status":"ok","service":"verdict"}`. |
| Removed both temporary policies | Connection timed out again. Only `default-deny` remained. |

The same control passed again on the patched pods after the earlier pods finished terminating. This establishes pod-to-pod enforcement. The final non-M5-versus-M5 external egress demonstration is pending implementation of M5. Use the [platform runbook](../docs/architecture/platform.md) to repeat the checks.

The `ideaxis` profile remains running for review. The local Compose containers and temporary port forwards have been stopped.

## Final review corrections · 2026-11-29

| Check rerun for the correction | Result |
| --- | --- |
| Offline quality | Ruff lint passed, format check found 34 formatted files, and mypy found no issues in 19 source files. Pytest passed all 86 cases in 3.84 seconds. Local actionlint passed. |
| Regression coverage | Conflicting fragments are rejected. Repeated links with a consistent origin leave the source count and confidence unchanged. Tests exercise score, confidence and floor edges, the HTTP error envelope, and valid and invalid run result shapes. |
| Compose | Both images rebuilt using cached dependency and Debian layers. Both reached healthy with UID/GID 10001 and read-only roots. The gateway also returned HTTP 200 on both probes through the host binding. |
| Kubernetes | Reloaded both corrected images on the isolated `ideaxis` profile. Both deployments reached 1/1 ready with zero pod restarts. The running container config digests were `0630dc3ee571` for gateway and `382fe5f4a0e2` for verdict. A server dry run accepted all eight manifests. |
| Revised HTTP behavior | Compose and Kubernetes returned HTTP 200 for both probes on both services, with the shared 500 schema present. M11 returned HTTP 200 and GO/70.5/0.74 for the worked example, HTTP 422 with the documented envelope for conflicting document origins, and PIVOT with a serialized score of 69.99999999999999 for the near-GO case. |
| Final image scans | Trivy 0.75.0 scanned both corrected images with a freshly downloaded vulnerability database and the PR gate's settings. Both exited 0 with zero fixable HIGH or CRITICAL findings. |
| Public-PR hygiene | Both PDFs, dotenv files, restored credential paths and representative local secrets, keys, databases and model files match ignore rules. The focused branch scan found no sensitive tracked paths or common credential signatures. |

The previously verified Calico deny/allow control remains the network evidence. The NetworkPolicy and Kubernetes manifests had no changes in this correction, so the full connectivity experiment was skipped. The deployed namespace still shows only the default-deny policy. Hosted GitHub Actions remains pending the first public PR.
