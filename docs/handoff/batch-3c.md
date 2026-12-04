# Handoff · Batch 3C · Knowledge base, data collection and RAG

**Branch** `feat/knowledge-base-rag` (from `main` at `cd47289`). Not pushed. No PR yet.
**Author** Momin Shafique (Claude Code-assisted, see the [AI-usage log](../ai-usage-log.md)).

## Delivered

- **M5** `services/tools/`: the controlled internet exit (see the [ADR](../decisions/006-knowledge-base-implementation.md) and [sources](../data/sources.md)).
- **M4** `services/scouts/`: three source scouts, CronJob CLI and an on-demand API.
- **M6i/M6** `services/kb/`, `migrations_kb/`: ingestion, dedupe, chunking, BGE embeddings, a pgvector/full-text store, hybrid retrieval, reranking, filters, citations, coverage, a snapshot and the benchmark tooling.
- **M3** `services/orchestrator/kb_provider.py`: real evidence for Validate. Scores remain mock and are labelled as such.
- Platform: three Dockerfiles, `requirements-kb.txt`, the Compose `kb` profile, the `k8s-knowledge/` overlay and CI changes.
- Docs: ADR 006, the [data sources](../data/sources.md), the [dataset manifest](../data/dataset-manifest.json), the [demo guide](../demo/demo-guide.md), [commands](../demo/commands.md), the [viva guide](../demo/viva-guide.md), [evidence](../../evidence/batch-3c.md) and the [benchmark instructions](../../eval/retrieval/README.md).

## Touched shared files (review with Rafay)

| File | Change | Conflict risk |
| --- | --- | --- |
| `shared/schemas/kb.py` | New file with the v1 contracts for M4–M6 | None |
| `services/profile/service.py` | Live runs now carry a "real evidence, mock scorers" notice (previously none) | Low |
| `services/orchestrator/settings.py`, `container.py` | `evidence_provider` accepts `m6`, plus kb and scouts URLs and readiness | Low |
| `tests/test_services.py` | One assertion now checks the new live notice | Low |
| `docker-compose.yml`, `.env.example` | New `kb` profile; evidence mode env vars with mock defaults | Medium if Rafay edits Compose |
| `.github/workflows/pr-checks.yml` | pgvector service image, KB test URL, three matrix entries plus an offline smoke step, overlay validation | Medium |
| `requirements-dev.in/.txt` | `pyyaml` only | Low |
| `.dockerignore`, `pyproject.toml` | New paths; mypy override for fastembed, huggingface_hub and yaml | Low |

Batch 3C makes no change to M11 (its Batch 3B analysis work is merged separately), its contract, the base `k8s/` or the Compose `app` service list.

## Exact verification

Details and numbers are in the [evidence](../../evidence/batch-3c.md). Run locally: Ruff, format, strict mypy, the offline suite, the genuine collection and embedding build, `scripts.kb_verify` (12/12 integrity checks on the real snapshot), the retrieval evaluation and gate, and `docker compose config` for `app` + `kb`. `kubectl kustomize` rendered 29 base and 50 overlay resources. **Not run:** Docker builds, Trivy, PostgreSQL/pgvector tests, Compose or Kubernetes deployment, NetworkPolicy tests.

## Retrieval evaluation status (what is and is not done)

| Item | Status |
| --- | --- |
| 20 frozen human-approved queries | Done. Fingerprint checked by every script. |
| Candidate pool (291 cards) with grades | Done. Grades began **AI-assisted**, then reviewed and corrected by both developers (19 corrections). |
| Cross-review | Done for 10 rows: 8/10 exact, 9/10 relevant-or-not. Reported, not repository-verifiable. |
| Extra searches | Executed (60). 328 cards outside the pool, 100 in `eval/retrieval/extra-review.csv`. **Not judged.** |
| Metrics | Measured. Hybrid best on every metric; the reranker did not beat plain hybrid. `eval/retrieval/RESULTS.md`. |
| Baseline | `development_regression_baseline` only. **Not** a final human-evaluated baseline. |
| Independent human grading requirement | **Not established.** Do not claim it. |

## Remaining human tasks (compulsory, not done)

1. Someone judges `eval/retrieval/extra-review.csv` (100 cards) or the team accepts and states the recall limitation in the report.
2. Decide the remaining M09 grades (five cards at 1 that show no multiplayer play) and confirm R01 karate. See `METHODOLOGY.md`.
3. Re-read each platform's current API terms (checkbox in `docs/data/sources.md`).
4. Write in the PR description how the queries were drafted and whether either of you saw search results first.
5. Capture the academic screenshots (list in the final report).
6. Decide how CI obtains the snapshot for a per-PR retrieval gate. **Investigated, recommendation:** the repository is public, so a release asset, a CI cache or vectors in Git would republish third-party text, which is unconfirmed (see `docs/data/sources.md`). Re-collecting is not reproducible (live APIs change). The exact snapshot can only be transferred privately: keep `cards.jsonl.gz` and `manifest.json` on a private volume (the Jenkins host or the cluster PVC), load it with `python -m services.kb.snapshot load`, which refuses a checksum or model mismatch, and run `--gate`, which refuses a baseline recorded for a different snapshot SHA-256 (`f8a13c5e…53f1`). **Hosted GitHub CI therefore runs only the offline fixture checks** (unit tests, fixture retrieval tests, pgvector tests on fixture vectors). The real-snapshot regression gate is **pending** and belongs in the Jenkins stage. Until then `--gate` runs locally only. Jenkins (`feat/jenkins-delivery`) is not merged; any release gate that needs a **final** baseline must not accept the current development baseline.

## What Rafay must provide and verify (exact requirements)

| Area | Requirement |
| --- | --- |
| Postgres image | Replace the base image with `pgvector/pgvector:0.8.7-pg17-bookworm@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd` in `k8s/postgres.yaml` and `docker-compose.yml`. Same data directory and PVC. The `kb` migration runs `CREATE EXTENSION IF NOT EXISTS vector` and needs the database owner. |
| Migrations | M6 owns schema `kb` with its own history (`alembic_kb.ini`, `migrations_kb/`, table `kb.alembic_version`, revision `kb0001`). Run the `kb-migrate` Job or Compose service before `kb` starts. M2's migrations are untouched. Vector column is `vector(768)`. |
| Model provisioning | `BAAI/bge-base-en-v1.5` quantized ONNX (`Qdrant/bge-base-en-v1.5-onnx-Q`), revision `199291fdd1aa89faf9c20b722dc72ad5e17aa0d0`, 218.5 MB, five files with pinned SHA-256 in `services/kb/model_manifest.json`. Downloaded once at image build (`python -m scripts.provision_model --dest /models`, run by `services/kb/Dockerfile`). The runtime runs with `HF_HUB_OFFLINE=1` and must not download. CI proves it loads with `--network none`. |
| Resources (measured on Momin's laptop, 2 threads) | M6: about 622 MiB resident after load, 714 MiB peak while embedding, query embedding about 28-37 ms. Manifests request 768Mi and limit 1Gi, 250m to 1 CPU, startup allowance of about 3 minutes. M4 and M5: 64Mi request, 192Mi limit. Expect about +0.9 to 1.1 GiB on the node. **Measure it on your 3.75 GiB Docker allocation.** If it does not fit, run `kb` only for demos or fall back to `bge-small-en-v1.5` (new manifest, revision and migration). |
| Data load | Copy the snapshot (`cards.jsonl.gz`, 13.2 MB, SHA-256 `f8a13c5e...53f1`, kept outside Git) to a pod or host and run `python -m services.kb.snapshot load --snapshot <dir>` with `IDEAXIS_KB_DATABASE_URL`. No re-embedding. It refuses a different model or a checksum mismatch. |
| M5-only egress | In `k8s-knowledge/network-policy.yaml` only `app: tools` has an internet route (TCP 443, private, link-local and CGNAT ranges excluded). Prove: from `tools`, `https://hn.algolia.com` works; from `kb`, `scouts`, `orchestrator` and `profile` it fails; `scouts` to `tools` and `kb`, `orchestrator` to `kb` and `scouts`, `kb` to `postgres` succeed; `gateway` to `kb` and `tools` to `postgres` fail. Run a CronJob manually twice and confirm the second ingestion adds nothing. |
| Kubernetes deployment | Always scope to the project: `kubectl --context ideaxis -n ideaxis ...` (never the `minikube` profile). Order: (1) swap the Postgres image and wait for ready; (2) `kubectl apply -k k8s-knowledge` creates `tools`, `scouts`, `kb`, the `kb-migrate` Job and the NetworkPolicy; (3) wait for `kb-migrate` to complete; (4) load the snapshot into the database (Data load row); (5) the overlay already patches `orchestrator-config` (`IDEAXIS_ORCHESTRATOR_EVIDENCE_PROVIDER=m6`, `..._KB_URL`, `..._SCOUTS_URL`) and `profile-config` (`IDEAXIS_PROFILE_EVIDENCE_MODE=live`), so restart the orchestrator and profile deployments, then submit an idea. The run's `notice` must say real evidence, mock scorers. |
| Jenkins service inventory (when `feat/jenkins-delivery` is reviewed and merged) | Add `tools`, `scouts` and `kb` to the image build, Trivy scan and offline smoke inventory (they are the 5th to 7th images, so the inventory goes from four to seven). Add the `kb-migrate` Job and the `k8s-knowledge` overlay to deploy and rollback. Add a **separate** retrieval stage that runs on a private snapshot volume (never a public cache or release), loads it, verifies SHA-256 `f8a13c5e…53f1`, and runs `python -m scripts.eval_retrieval --gate`. A **release** gate that needs a final baseline must reject `baseline.json` while `baseline_kind` is `development_regression_baseline` or `final_human_evaluation_complete` is false. Do not weaken the existing gates. |
| Secrets | `kb-secrets` (`database-url`), optional `tools-secrets` (`github-token`, no scopes), shared `internal-auth`. Never commit them. |
| Hosted CI | First run of the pgvector integration tests (`tests/integration/test_kb_pgvector.py`, runs in CI), the seven image build, scan and offline-smoke jobs, and overlay validation. New base-image and package pins are **unverified until Trivy runs**; patch any fixable HIGH or CRITICAL finding rather than ignoring it. |

## Touched shared files

See the table above in this document (`docker-compose.yml`, CI workflow, `services/profile/service.py`, `requirements-dev.*`, `.dockerignore`, `pyproject.toml`). The merge with Batch 3B (`7789e9b`) conflicted only in documentation and was resolved by combining both sides.

## Next concrete task

Review or accept the limitation of the extra candidates, then publish Batch 3C after Rafay's platform checks. The next product milestone is M9/M10 real scoring agents that consume the cited evidence, then the frontend.
