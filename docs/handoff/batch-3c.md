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

See the [evidence](../../evidence/batch-3c.md). Locally: Ruff, format, strict mypy, the offline suite, the genuine collection, the embedding build and `docker compose config` for `app` + `kb`. `kubectl kustomize` rendered 29 base and 50 overlay resources.

## Blockers and pending work

1. **Human (compulsory):** the 20 approved queries are frozen (`eval/retrieval/FREEZE.md`) and the candidate sheets exist. the candidate sheets carry **AI-assisted preliminary grades that Momin and Rafay reviewed and corrected** (19 corrections in total; see `eval/retrieval/METHODOLOGY.md`). That does not necessarily satisfy an independent human grading requirement. Still to do by people: the blind cross-review (`eval/retrieval/CROSSREVIEW.md`, 5 rows each), review of the 328 extra candidates in `eval/retrieval/extra-candidates.md`, and the open M09/R01 consistency decisions. Then run `eval_crosscheck compare`, `eval_import_grades`, `eval_retrieval` and `--write-baseline`. **No agreement figure, import or retrieval metric exists yet.**
2. **Decision:** how CI gets the snapshot for a per-PR retrieval gate. The embedded snapshot is too large for Git. Options: (a) a release asset, (b) commit float16 vectors (~5–6 MB), (c) run the gate in Jenkins nightly as the guide also describes, with a lightweight gate in Actions.
3. **Rafay:** steps 1–7 in [platform.md § Knowledge base](../architecture/platform.md): pgvector image swap, secrets, images, `k8s-knowledge` rollout, snapshot load, NetworkPolicy egress proofs and resource measurement.
4. **Hosted CI:** the first run of the pgvector integration tests and the three new image scans. The new image pins are unverified until Trivy runs.

## Next concrete task

Write the handwritten queries, then grade them. In parallel, Rafay verifies the platform. After that, record the baseline and wire the retrieval gate.
