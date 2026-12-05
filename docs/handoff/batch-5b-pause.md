# Batch 5B pause record (2026-12-05)

Teacher generation and fine-tuning are paused until the Groq daily quotas reset. Nothing below is
deleted or reset. All work is local; nothing from this batch has been pushed.

## State at the pause

| Item | State |
| --- | --- |
| Accepted teacher drafts (rule checks only, no human review yet) | 213: GPT-OSS 20B 111, GPT-OSS 120B 42, Qwen3.8-27B 60 |
| Of those, from knowledge-base evidence | about 117; the other 96 carry no evidence and do not meet the course wording |
| Course requirement | 300 knowledge-base examples, 60 hand-checked; **not reached** |
| Tier-1 requests left | 177 (`kb-allam.jsonl`); 117 + 177 = 294 is below 300 even if all pass |
| Tier 2 (DEV excerpts) | undecided; `kb-allam-tier2.jsonl` holds 198 requests, **do not run** until decided |
| Q1 sign-off (right to send excerpts) | blank; Momin and Rafay fill it in themselves |
| Allam 2 7B | prepared, **compat not yet passed**. Last failure: `abstain: Field required` before the example-reply change `b4c8fb1`; not retested |
| Human review, split, leakage check, Kaggle fine-tune, D11 | not started |

Private artifacts (outside Git, untouched): `E:\ideaxis-artifacts\m10t\` with stores `teacher`,
`teacher-120b`, `teacher-qwen`, `teacher-backup-2026-12-05`, request files `kb-*.jsonl`,
`permitted-requests.jsonl`, and `examples-*.jsonl`; private record `evidence/batch-5b-provider.md`.

## Resume (when quotas reset)

1. Window 1: start M5 for the model you want (Qwen: `IDEAXIS_TOOLS_INFERENCE_MODEL=qwen/qwen3.8-27b`,
   `IDEAXIS_TOOLS_INFERENCE_REASONING_EFFORT=none`; Allam: see the runbook and set
   `IDEAXIS_TOOLS_INFERENCE_RESPONSE_FORMAT=json_object`, no reasoning effort).
2. Window 2, Qwen: rerun `scripts.m10t_teacher run E:\ideaxis-artifacts\m10t\kb-qwen.jsonl
   --store E:\ideaxis-artifacts\m10t\teacher-qwen --live --provider-terms-reviewed --zdr-confirmed
   --rpm 3 --daily-tokens 190000 --max-cost-usd 1 --max-output-tokens 600`. Finished requests are
   skipped. A daily-limit 429 now stops the run cleanly.
3. Allam: retest `compat`, then a 10-request pilot into `teacher-allam-pilot`, then the full set.
4. Merge in priority order with `scripts.m10t_merge`, then split by idea, `verify-clean`, hand-check
   at least 60, then the Kaggle fine-tune. See `batch-5b-runbook.md` sections 7 and 8.

Teacher-only changes since the last pushed commit: M5 diagnostics for provider errors, strict
provider schema, `json_object` response format, daily-limit stop, and the teacher hint with a
complete example reply. The student prompt, rubric and validation are unchanged.
