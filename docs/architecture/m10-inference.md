# M10 model inference service (Batch 5A)

`services/model`: one pod, one deployable. See [ADR 007](../decisions/007-scoring-agents-and-model-inference.md).

## API (internal token required)

| Route | Result |
| --- | --- |
| `POST /internal/score` (`ModelScoreRequest`) | `200 ModelScoreResponse`: judgment, model identity, usage, latency, every attempt, `fallback_used`/`fallback_reason` |
| | `413 input_too_large` (rendered prompt above `max_input_chars`) |
| | `503 model_busy` + `Retry-After` (queue full or queue timeout) |
| | `503 model_unavailable` (runtime down or timed out, fallback not allowed) |
| | `502 model_output_invalid` (two invalid outputs and no fallback) |
| `GET /internal/model` | identity, prompt version, limits and counters |
| `GET /health`, `GET /ready` | ready only when llama.cpp reports the pinned artifact loaded |

## Providers (`providers.py`)

| `IDEAXIS_MODEL_PROVIDER` | Kind label | Use |
| --- | --- | --- |
| `llamacpp` | `pretrained` or `finetuned`, from the manifest | Production. Greedy, seed 0, JSON-schema grammar. |
| `hosted` | `hosted` | Every call goes through M5. For the base/tuned/hosted comparison. |
| `fixture` | `fixture` | Deterministic **TEST FIXTURE** output. The reason text says so. Never for real runs. |

Model tags look like `m10-<kind>:<name>@<revision12>`.

## Request handling (`service.py`)

1. Render the prompt and reject it if it is too large.
2. Take a slot. `max_concurrency` (default 1) runs at once, `max_queue` (default 8) wait, and
   the wait is bounded by `queue_timeout_seconds`. Cancellation releases the slot.
3. Generate with `generation_timeout_seconds`, then parse and check.
4. If the output is invalid, retry once.
5. If it is still invalid and `fallback=hosted`, call M5 and label the result
   (`fallback_used`, `model_fallback` log). If the runtime is unavailable, fall back only when
   `fallback_on_unavailable` is set.
6. Strip gate fields the dimension was not asked for.

The defaults keep the hosted fallback **off** (`fallback=none`).

## Hosted route in M5

`POST /internal/inference` and `GET /internal/inference/identity` live in `services/tools`.
Configuration: `IDEAXIS_TOOLS_INFERENCE_BASE_URL` (https only, a hostname, no credentials or
query), `_MODEL`, `_API_KEY` (Secret), `_PRICE_IN/OUT_PER_MTOK`, `_DAILY_REQUESTS` (200),
`_MAX_TOKENS` (600) and `_TIMEOUT_SECONDS` (60). Without a URL, model and key, the route answers
`503 hosted_inference_disabled`. The provider is not chosen yet.

## Provisioning weights (private; nothing goes in Git or an image)

1. Download the pinned artifact from the official repository at the revision in `models.json`
   (for example `huggingface-cli download Qwen/Qwen2.5-1.5B-Instruct-GGUF
   qwen2.5-1.5b-instruct-q4_k_m.gguf --revision 91cad51170dc346986eccefdc2dd33a9da36ead9`).
2. Verify it: `python -m services.model.verify_weights --models-dir <dir> --model-id
   qwen2.5-1.5b-instruct-q4_k_m` (size and SHA-256).
3. Copy it into the `model-weights` PVC, for example with a temporary pod that mounts the claim
   and `kubectl cp` with `--context ideaxis`. The init container verifies it again at every
   start.

## Running locally without containers (how the smoke test ran)

```
llama-server.exe -m E:/ideaxis-artifacts/m10/models/qwen2.5-1.5b-instruct-q4_k_m.gguf ^
  --host 127.0.0.1 --port 18080 --ctx-size 4096 --parallel 1 --threads 4 --jinja --no-ui
python -m scripts.m10_smoke --runtime-url http://127.0.0.1:18080 --probes 3 --out E:/ideaxis-artifacts/m10/smoke
```

Port 8080 was already taken by another service on Momin's laptop, so the smoke test used 18080.

## Resources (measured, laptop)

The llama.cpp process held about 2.2 GiB working set (about 1.4 GiB private) with a 4k context
and one slot. Prompt processing ran at about 62 tokens/s and generation at about 15 tokens/s on
4 threads of the i7-7700HQ. The overlay requests 1792 Mi and limits the sidecar to 2304 Mi. The
API container needs under 192 Mi. These container limits have **not** been checked in a cluster.
