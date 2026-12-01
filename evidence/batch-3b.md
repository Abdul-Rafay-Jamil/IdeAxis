# Batch 3B verification · 2026-12-02

The clean `feat/verdict-completion` branch initially pointed at Batch 2. Its base fast-forwarded to merged Batch 3A `cd472895b0e96fe4b14a43a4be4d0a5648fc0249`. The original briefs were read locally and stayed ignored. Python 3.12.10 ran the native checks.

## Newly executed

| Check | Observed result |
| --- | --- |
| `.venv/Scripts/python -m pytest -q -rs` | 268 passed and 1 skipped in 122.67 s. The skip was the real PostgreSQL/Redis module because its URLs were unset. |
| `.venv/Scripts/python -m pytest -q tests/test_verdict_analysis.py tests/test_verdict_analysis_http.py tests/test_verdict_calibration.py` | 39 passed in 1.28 s. Covers perturbation arithmetic and ordering, immutability, stability, duplicate gate scenarios, challenge bounds/validation, confidence, optimization/replay at thresholds, shared HTTP schemas/authentication and calibration metrics. |
| `.venv/Scripts/python -m ruff check .` | All checks passed. |
| `.venv/Scripts/python -m ruff format --check .` | 101 files already formatted. |
| `.venv/Scripts/python -m mypy` | Strict check passed for 78 source files. |
| Native M11 HTTP smoke | Uvicorn listened on an ephemeral loopback port with a disposable random token and terminated after the run. The [smoke script](../scripts/smoke_verdict.py) verified readiness (200), what-if without a token (401), and seven successful requests with the token across verdict, detailed verdict, challenge and what-if. |
| Git hygiene | Checked ignored briefs, local environment files, credential patterns and evaluation output paths. No original brief, environment secret, key, model weight or local dataset was added. The only tracked environment file is `.env.example`. |

## Synthetic HTTP results

| Scenario | Result |
| --- | --- |
| Portfolio | 70.5, confidence 0.74, GO/BORDERLINE. Four of 14 scenarios flipped with the fixture’s tied confidences. |
| Reduce Feasibility weight 25% → 20% | 69.8667, PIVOT. |
| Reduce tied lowest-confidence Demand score 3.5 → 2.5 | 67.5, PIVOT. |
| Separate synthetic Competition 2 → 3 fixture | 73.5, GO/STABLE. |
| 1 accepted Feasibility objection | Dimension score 4 → 3.5, confidence 0.8 → 0.7, recalculated PIVOT. |
| 3 accepted Feasibility objections | Dimension score 4 → 3 after the cap, confidence 0.8 → 0.5, recalculated PIVOT. |
| What-if from six scores of 3.4 | 68 PIVOT → hypothetical 70 GO, Feasibility 3.4 → 3.8. |
| Legal/safety blocker | NO-GO, `risk` blocker, no projection. |

The fixture and calibration unit-test labels are synthetic test inputs. Real human calibration and hosted Batch 3B checks are pending. Batch 3A Compose, Kubernetes, Calico, Trivy and datastore results are prior evidence. No container build, real datastore test, Trivy scan, cluster check or actionlint run was needed for this native batch. The deployment and Actions files are unchanged. [Batch 3A evidence](batch-3a.md) · [Demo commands](../docs/demo/verdict.md)
