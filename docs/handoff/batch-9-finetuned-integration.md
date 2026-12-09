# Batch 9 · Fine-tuned model integration

Branch `feat/finetuned-model-integration`, from `origin/main` at `37147fe`. The provisional
Qwen3-1.7B LoRA adapter is now merged, converted, verified, served by M10 and used by the native
IdeAxis stack. Everything below was run on the development laptop (CPU only). Not run: Docker,
Kubernetes, hosted CI, any base/tuned/hosted accuracy comparison.

## Audit (what was true before this batch)

| Question | Finding |
| --- | --- |
| Adapter complete? | Yes. `ideaxis-m10-adapter-d0e5aae93e75.zip`: 392 FP32 tensors, rank 16, alpha 32, seven projections. SHA-256 `d0e5aae9…48f1d3` matches the training record. |
| Base available? | No local Qwen3 snapshot. The pinned `Qwen/Qwen3-1.7B@70d244cc…` (the exact revision the adapter was trained on) was downloaded once. No other model was downloaded. |
| Merge or load directly? | M10 serves GGUF through llama.cpp, so the adapter was merged (`safe_merge`, FP16) and converted with the matching llama.cpp tag `b12973`, then quantized to Q4_K_M. |
| Existing serving service? | Yes: M10 (`services/model`) already had the provider interface, schema-constrained output, retry once, queueing, and distinct errors (`model_unavailable`, `model_busy`, timeout, `model_output_invalid`). No new service was needed. |
| Did the app use the fine-tuned model? | **No.** Manifest, Compose and Kubernetes all pointed at the pretrained Qwen2.5 or Qwen3 GGUF. |

## What changed

| File | Change |
| --- | --- |
| `services/model/models.json` | New pinned entry `qwen3-1.7b-ft-q4_k_m` (kind `finetuned`, base revision, adapter SHA as `revision`, GGUF size and SHA-256). |
| `scripts/real_stack.py` (new) | Native launcher: real M6 snapshot with the real BGE embedder, llama.cpp on the fine-tuned GGUF behind M10 (`m10-prompt@v3`), M9, M7, M8, M12, M11, M2, M3, M1. `--serve` keeps it up for the website; `--journey FILE` runs the full user journey and saves after every stage. It **refuses to start** if the GGUF fails verification and never substitutes another model. |
| `services/model/service.py`, `providers.py` | Retry hardening (see below): the single retry now tells the model what the validator rejected, samples (temperature 0.4, seed 1) instead of repeating the greedy answer, and forbids a rejected gate field; a decoding-time schema makes field-consistency rules unbreakable; rejected outputs are logged with validator text only. **No validator changed.** |
| `scripts/m10_smoke.py` | `--prompt-version` option (the model was trained on v3) and the report writer no longer crashes on datetimes. |
| `services/ui/tests/real-browser.mjs`, `package.json` | `npm run browser:real` drives the real website against the real stack. |
| `tests/test_model_service.py`, `tests/test_real_stack.py` | Manifest pins the fine-tuned entry on the same base revision; launcher refuses missing, wrong-size or wrong-name weights. |
| `.env.example` | The three variables that select the fine-tuned model, and the native-run variables. |

Weights, the merged model, the GGUF and all run outputs stay in `E:\ideaxis-artifacts\m10\`
(outside Git). Nothing large was committed.

## Reproduce

Merge and conversion (one-off, in a separate venv with torch CPU, transformers 5.20.2, peft 0.21.2):
see [batch-5b-training.md](batch-5b-training.md). The resulting artifact:

| | |
| --- | --- |
| File | `qwen3-1.7b-ft-q4_k_m.gguf`, 1,107,408,832 bytes |
| SHA-256 | `e6a5fae190d2d4c9c7528a68dfe6c7cf42a636a3d08f0d28c6a4ad8cb309053b` |

```powershell
python -m services.model.verify_weights --models-dir E:\ideaxis-artifacts\m10\finetuned-gguf --model-id qwen3-1.7b-ft-q4_k_m --artifact qwen3-1.7b-ft-q4_k_m.gguf
# Website: terminal 1 (backend), terminal 2 (UI)
python -m scripts.real_stack --gguf E:\ideaxis-artifacts\m10\finetuned-gguf\qwen3-1.7b-ft-q4_k_m.gguf --serve --port 19200
cd services\ui; $env:IDEAXIS_UI_GATEWAY = "http://127.0.0.1:19209"; npm.cmd run dev -- --port 18730
# Open http://localhost:18730 (use localhost, not 127.0.0.1)
# Full journey without the browser
python -m scripts.real_stack --gguf <gguf> --journey E:\ideaxis-artifacts\m10\journey\journey.json
```

The first scoring request takes minutes: about 30 s per dimension call on this CPU.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `IDEAXIS_MODEL_MODEL_ID` / `IDEAXIS_MODEL_ARTIFACT` / `IDEAXIS_SCORING_PROMPT_VERSION` | `qwen3-1.7b-ft-q4_k_m` / `qwen3-1.7b-ft-q4_k_m.gguf` / `m10-prompt@v3`. Select the tuned model in Compose or the cluster. **Not the default** in this PR. |
| `IDEAXIS_MODEL_WEIGHTS_DIR` | Private directory holding the verified GGUF (outside Git). |
| `IDEAXIS_SNAPSHOT_DIR`, `IDEAXIS_KB_MODELS_DIR` | Private knowledge-base snapshot and the pinned BGE ONNX model, used by `scripts.real_stack`. |
| `IDEAXIS_LLAMA_SERVER` | Path to `llama-server` (release `b12973`) for `scripts.real_stack`. |
| `IDEAXIS_MODEL_MAX_QUEUE`, `IDEAXIS_SCORERS_MODEL_TIMEOUT_SECONDS`, `IDEAXIS_ORCHESTRATOR_SCORER_TIMEOUT_SECONDS` | Queue depth and waits for several users on one CPU slot. `real_stack` sets 48, 1800 and 1800. |

`scripts.real_stack` generates its own secrets and a throwaway SQLite database at start-up; nothing
secret is stored or committed.

## Verified results (actual runs, 2026-12-09)

| Check | Result |
| --- | --- |
| Weight verification | `weights verified: qwen3-1.7b-ft-q4_k_m` (size and SHA-256). |
| Real inference smoke (3 probe ideas × 6 dimensions, real KB retrieval, prompt v3) | 18 of 18 calls valid on the first attempt, 17 scored, 1 abstention, 0 injected items cited, median 33 s, max 97 s per call, mean 1,325 tokens in and 169 out. Identity `m10-finetuned:qwen3-1.7b-ft-q4_k_m@d0e5aae93e75`. |
| End-to-end journey (real KB snapshot, real BGE, fine-tuned model; no mocks) | Profile, Discover, selected idea, Validate, refined version 2, challenge: every stage completed. Times: Discover about 4.4 min, Validate 2.1 min, Refine 4.7 min. |
| Discover | 20 niches and 68 cited gaps from M7; M8 ran one deterministic round; the selected idea was scored by the model and received `PIVOT` (55.5, weakest dimension competition). |
| Validate version 1 | `INSUFFICIENT_EVIDENCE`: "3 sources on 1 platform", so M11's evidence gate failed. This is the engine working as designed, not a model failure. All six scores were still produced and cited. |
| Refined version 2 | `GO`, 71.0, confidence 0.69, stability BORDERLINE. History holds versions 1 and 2. |
| Challenge | The critic (M12) examined a counterevidence excerpt and **rejected** it ("citations do not establish this objection"), leaving the verdict unchanged. A rejected challenge is a valid outcome; an accepted challenge on real data was not exercised (it is covered by the fixture smoke). |
| Website against the real stack (`npm run browser:real`) | Passed: sign-up, onboarding, Validate, the six model-scored dimensions rendered, `models` = the fine-tuned tag only, `evidence_mode` live, persisted after refresh, listed in History. Verdict PIVOT (58.5). |
| Load: 3 users validating at once, one CPU model slot | After the fixes below: **3 of 3 runs succeeded** (890 s), 0 rejected outputs. Before the fixes the same test lost 1 to 2 runs of 3 every time (`scorer_invalid_output` or `scorer_unavailable`). All three verdicts were `INSUFFICIENT_EVIDENCE` (evidence gate: sources on one platform), which is a retrieval limit and not a model failure. |
| Backend tests (final code) | **802 passed, 2 skipped, 0 failed** with `--basetemp` on a fast drive that has no `.git` ancestor (7 min). On the same laptop the default temp folder gives 2 failures (`test_golden_capture`, `test_replay`): both assert the temp directory is "outside all Git worktrees", and the OS temp folder sits under a home directory that is itself a Git repository (a stray `.git` there). A temp folder on the slower second drive gives 2 different failures (`test_discover_records_open_m8_objection_review`, `test_concurrent_runs_all_complete_without_duplicates`: "run did not finish"), because that disk is too slow for their timing; both pass in 19 s on the fast drive. All four failures were reproduced and shown to depend only on where pytest writes its temp files. Hosted CI has **not** run on this branch; earlier PRs containing these tests passed hosted CI. |
| Frontend | ESLint, `tsc` and 21 Vitest tests pass; fixture browser check passes (use `localhost`). |

## Reliability findings on the fine-tuned model (measured, not assumed)

The first real website run failed. The cause was found from traces and logs, not guessed:

1. **The model over-fills two optional gate fields.** On the risk dimension it often names a
   `legal_or_safety_blocker` while scoring above 1; on competition it puts an evidence id where a
   product name belongs. The application's validators correctly reject both.
2. **The retry repeated the mistake.** Greedy decoding (temperature 0, seed 0) with an identical
   prompt gives the same answer, and a plain "reply again" note was not enough. When told to drop a
   field, the model sometimes also dropped its citations.
3. **Fixes, in order of effect:** (a) a decoding schema (`consistent_schema`) that makes the
   consistency rules unbreakable (a score must cite evidence; a named blocker needs a score of 1 or
   less; abstention carries no score), which removed every rejected output in the load test;
   (b) a retry that names the rejection, samples with a different seed and may not repeat the
   rejected gate field; (c) a 30-minute wait for queued calls, because with several users one CPU
   slot queues calls far beyond the earlier 7-minute client timeout.
4. **Validation is unchanged.** `check_judgment`, `parse_output` and the M9 rechecks run on every
   reply, including retries. The grammar only narrows what the runtime may emit.

Measured sequence on the same 3-user load test: 1 of 3 runs succeeded before any fix (two failed:
invalid output and unavailable); then 1 of 3; then 3 of 3 after (a), (b) and (c). Small samples:
treat these as evidence that the failure mode is fixed, not as a reliability guarantee.

**Behavioural cost to know about.** On a retry the rejected gate fields are forced to null, so a
reply that failed once cannot assert a duplicate product or a blocker. A genuine unlawful idea scores
low on the first attempt with its blocker, which passes and never reaches the retry. In a few
sampled retries the model also chose to abstain on risk; that is a valid, visible abstention, not a
hidden failure, but the risk dimension is then unscored for that run.

## Known limits (do not overstate)

- **The tuned model is unproven for accuracy.** Training used provisional labels and 3 hand checks; no base/tuned/hosted comparison exists. A valid, cited output is not a correct score.
- **The model is a scorer, not an idea generator.** It was trained to emit cited dimension judgments. Discover's idea generation and the Debate stay on M8's deterministic roles; the model scores the ideas they produce. Using it to write ideas or debate would be a different, untrained task.
- Discover evidence uses a snapshot with only two collection months, so trends are `insufficient_data`.
- CPU inference is slow (minutes per verdict) and serial: runs queue behind each other. The real-stack launcher raises the queue depth to 48 and the scorer, queue and Discover deadlines for that. A GPU or a second model replica is the real fix for several simultaneous users.
- Compose and Kubernetes defaults still select the pretrained model. Switch with the three variables in `.env.example`; the in-cluster path (PVC, init verification, `model-config`) is **not verified**.
- No dedicated Knowledge Base or Debate page exists in the UI; evidence and debate appear inside the Discover and verdict views.
- Hosted CI, Docker images and the cluster were not exercised.
