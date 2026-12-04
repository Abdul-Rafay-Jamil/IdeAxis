# ADR 007 · Scoring agents (M9), model inference (M10) and hosted egress

**Status** · Proposed for Batch 5A (2026-12-04). It needs Rafay's review because it adds two
deployables, one additive field in `ScoringResponse` and one new M5 route. The choice of hosted
provider is **open** (see 6).

**Context** · Project §3–4 and Guide §2.2, §3 and §6 require four parallel scoring agents over six
dimensions, plus a 1B–3B scoring model (LoRA/QLoRA later) in its own container. Every output must
be validated, retried once if invalid, then sent to a logged hosted fallback. The project also
needs a base/fine-tuned/hosted comparison. All internet access goes through M5, and only M11
computes the verdict. Both laptops are CPU-only for serving, and the integration machine has about
3.75 GiB for Docker. Kaggle (2× T4) is available for benchmarks and, later, training.

**Decisions**

1. **Two deployables.** M9 `services/scorers` holds the four agents. They share rubrics, feature
   computation, citation checks and one model client. M10 `services/model` is the inference API.
   M9 has no weights. M10 owns the prompt template, generation, validation, retries, fallback,
   queueing and accounting.
2. **One model call per dimension.** That makes six calls per run. A 1.5B model on CPU handles one
   focused rubric reliably, and the training data uses the same unit, so train and serve match.
3. **Runtime.** llama.cpp `llama-server` b12973 serves the pinned GGUF from an official image,
   pinned by digest. It runs as a sidecar in the M10 pod, bound to `127.0.0.1`, as a non-root
   user with a read-only root filesystem. Generation is greedy (temperature 0, seed 0) and uses
   a JSON-schema grammar (`response_format: json_schema`). The schema limits cited ids to the
   supplied ones and puts `evidence_ids` and `reason` before the decision fields. Ollama is not
   used.
4. **Weights.** They never go in Git or an image. They are provisioned privately into the
   `model-weights` PVC. An init container checks size and SHA-256 against
   `services/model/models.json` and refuses to start on any mismatch. Readiness also confirms
   that llama.cpp loaded exactly that artifact.
5. **Validation (defence in depth).** `shared/inference_checks.py` is shared by M10, M9 and the
   M10t evaluation. It accepts only a bare JSON object and checks bounds, 0.5 steps, abstention
   consistency, ids that exist, duplicates, ids named in the reason, the gate fields each
   dimension needs and the duplicate-product quote. M10 retries once on invalid output. M9
   re-runs the same checks on every response. A valid id does **not** prove support; that
   remains M12's job.
6. **Hosted fallback through M5.** M10 never reaches the internet. It calls M5
   `POST /internal/inference`. M5 holds the API key (a Secret), allows exactly one configured
   HTTPS host, checks that DNS resolves to public addresses, disables redirects, caps the
   response size, enforces a daily request quota and computes cost from configured prices. The
   fallback is **disabled by default** and off in `k8s-scoring`. Which provider to use (and so
   whether idea text and profile fields may leave the cluster) is a **human decision still
   open**. Enabling it needs this ADR updated with the provider, its data-use terms, the key
   location and the price. Options researched on 2026-12-04 (no account, key or call):
   [hosted provider options](../architecture/hosted-provider-options.md).
7. **No silent fallback to mock.** M3 `scorer_provider` is `mock` or `m9`. With `m9`, a model
   outage fails the run with a stable error (`scorer_unavailable`/`invalid_scorer_output`).
   Fixture scores are never substituted. A run with the `fixture` provider is labelled
   `m10-fixture:…` throughout.
8. **Identity and labelling.** Each score carries a model tag such as
   `m10-pretrained:qwen2.5-1.5b-instruct-q4_k_m@91cad51170dc`. M2 derives the user-visible notice
   from those tags (pretrained, fine-tuned, hosted, fixture). The scorer identity (rubric set,
   model tag and artifact hash) is part of the scoring cache key, so changing the model
   invalidates cached scores.
9. **Concurrency.** M3 still runs the four agents in parallel. M10 bounds real inference
   (default 1 slot and 8 waiting, queue timeout 300 s). It answers `503 model_busy` instead of
   overloading memory, and cancellation releases the slot.
10. **Contracts.** `ScoringResponse` gained an optional `usage` field (model calls, fallbacks,
    tokens, cost, models). This change is additive, so `schema_version` stays 1. M11's request
    and rules are unchanged. New M10 contracts live in `shared/schemas/inference.py`, and the
    M10t example schema lives in `shared/schemas/training.py`.
11. **Base model for fine-tuning: Qwen3-1.7B (decided 2026-12-05).** It is Apache-2.0 and ran
    both Kaggle benchmarks without a crash. On 47 labelled dev requests it was clearly better on
    format and grounding (schema-valid 68.1% against 27.7%, real evidence-id share 99.5% against
    40.3%) and tied on score error (MAE 1.09 against 1.13 on the 32 requests both answered). Neither model
    beats a fixed guess of 3 (MAE 0.78), so **the choice rests on format and grounding, not on
    accuracy**, and the references are provisional and not blind. Fine-tuning uses the chat template
    with `enable_thinking=false`: the training text equals the inference prompt plus the answer and
    `<|im_end|>`, so the loss mask is the prompt length (checked at template level, not in a training
    run). **Not yet demonstrated:** serving the Qwen3 GGUF through llama.cpp with the schema
    grammar, its CPU latency and its memory at Q8_0 (1.83 GB) against the 3.75 GiB budget. The
    serving default in `models.json` therefore stays `qwen2.5-1.5b-instruct-q4_k_m` until that
    is measured. Details and numbers: [model selection](../architecture/model-selection.md).

**Consequences** · Real runs take minutes on a laptop CPU, not seconds (see
[evidence](../../evidence/batch-5a.md)). M3 timeouts are raised in the overlay. M10 needs about
2.2 GiB, so the full knowledge and scoring stack does not fit in the integration machine's
3.75 GiB Docker budget; see the [handoff](../handoff/batch-5a.md). Fine-tuning will change only
the manifest entry (kind `finetuned`, new artifact hash), not the code.

**Rejected** · Ollama (cannot be repaired on the laptop, and pinning is weaker). One call scoring
all six dimensions (too long for a 1.5B model and different from the training unit). M9 calling
a provider directly (breaks the M5 egress rule). Falling back to mock scores (hides failure).
Qwen2.5-3B (research licence) and Llama-3.2-3B (gated, custom licence); see
[model selection](../architecture/model-selection.md).
