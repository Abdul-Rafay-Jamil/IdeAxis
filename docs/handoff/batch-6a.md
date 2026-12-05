# Batch 6A handoff: M7 niche and trend analyst, M8 idea debate (2026-12-05)

Branch `feat/real-scoring-agents` (local, unpushed). Decision: [ADR 008](../decisions/008-niche-analyst-and-idea-debate.md).
Batch 5B is paused; see [pause record](batch-5b-pause.md). Nothing here uses fine-tuning or a provider call.

## Status

| Item | State |
| --- | --- |
| M7 `services/analyst`, `shared/schemas/analysis.py` | **Completed offline**, verified natively on the real 3,541-card snapshot |
| M8 `services/ideation`, `shared/schemas/ideation.py` | **Completed offline** with rule-based roles; hosted-model roles **unverified live** (scripted completer only) |
| `scripts/discover_demo.py` | Completed: M7 then M8 on the real snapshot, no Docker |
| Dockerfiles and compose `discovery` profile | Written; `docker compose config` passes; images **not built** (Docker unavailable) |
| Kubernetes manifests for M7/M8 | **Not written** |
| M3 Discover wiring, `/discover` route, M12 review, UI | **Not started** |
| Real trends | **Unavailable**: most dated records fall in two months, so every niche is `insufficient_data` (response note says so) |

## Tests and checks (actual runs)

`tests/test_analyst.py` (11) and `tests/test_ideation.py` (15) pass. Ruff, format and strict mypy
clean for the new code. Full suite: 663 passed, 2 skipped.
Native smoke: `python -m scripts.discover_demo --snapshot E:/ideaxis-artifacts/data/snapshot`
gave 28 niches, 86 gaps, and 4 surviving ideas for the top niche with 0 model calls.

## Contracts

M7 `POST /internal/analyze`: `AnalysisRequest` to `AnalysisResponse` (niches, 12-month series,
trend, rank, gaps with evidence ids, `notes`). M8 `POST /internal/ideate`: `IdeationRequest`
(profile, gaps, evidence, trends, max_rounds up to 3) to `IdeationResponse` (survivors, dropped,
turns, `mode`, `model_calls`). Both are additive version 1. M10, M9, M11 and existing schemas unchanged.

## How it connects to Discover (for M3, not yet built)

1. M1 receives profile and optional niche; M3 starts a Discover run.
2. M3 calls M7 `/internal/analyze` (niche filter optional). Prefer niches ranked first; show the `notes`.
3. For each gap's `evidence_ids`, M3 fetches evidence from M6 `/internal/evidence/{id}` and builds `EvidenceItem`s.
4. M3 calls M8 `/internal/ideate` with profile, gaps, evidence and `trends` ({niche_id: trend}).
5. Each survivor becomes a generated idea (`IdeaOrigin.GENERATED`) and goes through the existing
   validate path (M9 to M11). `open_objection_ids` go to M12; only accepted objections reach M11 `/challenge`.
6. Dropped ideas stay in the trace (M13) with their objections.
Gap needed first: an M7 source that reads from the live M6 instead of a snapshot file (add an M6
cards listing route or mount the snapshot read-only, as the compose entry does).

## Known limits and next tasks

- Trends need months of scheduled ingestion; until then `insufficient_data` is the honest result.
- Gaps and deterministic roles are lexical heuristics; quality is unmeasured. Hosted roles need a
  Momin-approved provider run and a small human review before any claim about idea quality.
- Sparse-subtopic gaps can be generic (for example a language tag); tune after a human look.
- Next: M3 Discover workflow and `/discover` endpoint, M12 critic, k8s manifests, trace records (M13).
