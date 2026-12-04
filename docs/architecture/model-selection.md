# M10 model selection (Batch 5A)

The brief asks for a 1B–3B model fine-tuned with LoRA/QLoRA and served from its own container
(Project §4, Guide §6.2). This page records the candidates, the licence checks and what has
**actually been measured**. **No winner is chosen yet.** The choice waits for the Kaggle
comparison and, for accuracy, a human-checked dev set, which does not exist yet.

## Candidates (facts from the official Hugging Face model cards, read 2026-12-04)

| Model | Params | Licence | Access | Context | Notes | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen/Qwen2.5-1.5B-Instruct | 1.54B (1.31B non-embedding) | Apache-2.0 | open | 32,768 (8,192 generation) | Card claims structured/JSON output. Official GGUF repo. | **Shortlisted** |
| Qwen/Qwen3-1.7B | 1.7B (1.4B non-embedding) | Apache-2.0 | open | 32,768 | Thinking mode on by default; IdeAxis disables it (`enable_thinking=False`). Official GGUF is Q8_0 only. | **Shortlisted** |
| Qwen/Qwen2.5-3B-Instruct | 3.09B | Qwen Research Licence (non-commercial) | open | 32,768 | Licence is incompatible with a possible startup use. | Rejected |
| meta-llama/Llama-3.2-3B-Instruct | 3.21B | Llama 3.2 Community Licence | gated | 128k | Gated access and a custom licence add friction for both developers and CI. | Rejected |
| HuggingFaceTB/SmolLM3-3B | 3B | Apache-2.0 | open | 64k | No official GGUF, so we would have to self-quantise and verify. | Not shortlisted now |

All candidates ship BF16 tensors. The T4 has no fast BF16, so Kaggle runs use **FP16**.

## Pinned artifacts (`services/model/models.json`)

| Id | Base revision | GGUF repository revision | Artifact | Bytes | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| `qwen2.5-1.5b-instruct-q4_k_m` | `989aa7980e4c…` | `91cad51170dc…` | `qwen2.5-1.5b-instruct-q4_k_m.gguf` | 1,117,320,736 | `6a1a2eb6…9407e` |
| `qwen3-1.7b-q8_0` | `70d244cc86cc…` | `90862c4b9d27…` | `Qwen3-1.7B-Q8_0.gguf` | 1,834,426,016 | `061b54da…0cb1a` |

## Measured so far (laptop CPU, genuine inference)

Only Qwen2.5-1.5B q4_k_m has been run (llama.cpp b12973, i7-7700HQ, 4 threads, 4k context). The
numbers are in the [Batch 5A evidence](../../evidence/batch-5a.md). In short: the output is
valid JSON, and the M10 checks pass on almost every call. Real ids are cited, and no fabricated
id has appeared. Generation runs at about 15 tokens/s, roughly 20–70 s per dimension call, with
about 2.2 GiB resident. The scores are poorly calibrated: high confidence and the same number of
citations every time. This is the expected weakness of an untuned model and the motivation for
fine-tuning. Qwen3-1.7B has not been run yet.

## How the choice will be made

1. Kaggle notebook (`jobs/m10/kaggle_m10_benchmark.ipynb`), FP16 on one T4, the same 62 probe
   requests for both shortlisted models. Measures JSON validity, check pass rate, fabricated
   ids, abstention rate, score spread, latency and peak memory.
2. Laptop CPU check of the GGUF form of the leading candidate (the serving form).
3. After the first ≥60 human-checked examples exist: MAE and within-1 accuracy on the dev split,
   base against fine-tuned against hosted (Guide §6.3), including at least one case where
   fine-tuning did not help.

A decision will be recorded here with the measurements, the date and who decided.
