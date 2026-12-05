# Batch 7 handoff

Base commit `c0640e1` on `feat/real-scoring-agents`. The local handoff listed no Batch 7 issue or
PR. [ADR 010](../decisions/010-critic-and-claim-challenges.md)

- Run M12 with `uvicorn services.critic.main:create_app --factory`. Set
  `IDEAXIS_CRITIC_INTERNAL_TOKEN`, `IDEAXIS_CRITIC_KB_URL` and
  `IDEAXIS_ORCHESTRATOR_CRITIC_URL`. M3 uses the existing live M6/M9 configuration and
  authenticated M11 client. Apply the M2 migration to head.
- Read `GET /ideas/{id}/versions` for the creation run ID, version, verdict, and claim findings.
  Send an authenticated `POST /ideas/{id}/challenge` with `base_run_id`, `version` and
  `dimension`. By default it rechecks the score's evidence. For a counterexample, supply
  `kind: counterevidence`, M6 `evidence_ids`, and the verbatim `excerpt`.
- Follow progress through `GET /runs/{id}/events`. The completed `GET /runs/{id}` includes
  the disposition, critic report, any rerun dimensions, and the revised verdict on acceptance.
  `GET /runs/{id}/traces` exposes redacted steps, timing and scoring usage.
- Run `python -m scripts.smoke_discover --challenge` for a native ten-service demonstration
  using only loopback, SQLite, the synthetic M6 corpus and fixture M10.

## Verification

- Full Pytest suite on Python 3.12 with a fresh system `--basetemp` and `-p no:cacheprovider`
  passed with 680 tests and 2 skips.
- Ruff lint and format checks passed. Strict mypy checked 203 source files.
- `python -m scripts.smoke_discover --challenge` passed on loopback with three ranked
  Discover fixture verdicts and an accepted challenge, preserved history, duplicate rejection,
  and trace reads. The suite also verified a one-dimension rerun and cumulative penalties
  calculated from the raw baseline.

The deterministic rules verify quote and provenance checks and selected counterevidence patterns.
They leave inferred claims unverified. Broad semantic claim adjudication, M12 adjudication of
previously dropped M8 ideas, generalized paid approvals and model calibration remain pending.
PostgreSQL, Docker, Kubernetes and inference with model weights require separate verification.
Historical verdicts predating migration 0004 remain readable through the existing history API.
