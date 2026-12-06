# Batch 5B dataset recovery · 2026-12-06

The provisional Qwen3-1.7B bundle completed a private three-epoch Kaggle run.
See the [training results and deployment runbook](batch-5b-training.md).
The project dataset and independent benchmark requirements remain open.

## Audit

Matched and screened all 479 accepted drafts against their original request packets.
Screening checked citations, copied prompt phrasing, numeric assertions, weak demand
support, confidence, rubric constraints, and excluded scopes. Codex relabelled 84 Allam
rows from the original rubric and inputs and quarantined 22 Allam rows. The copied
complaint phrase appeared in 63 Allam drafts. Across all teachers, 290 drafts passed
automated triage, 102 were quarantined, and three had genuine human decisions
(one accepted, one corrected, one rejected). Claude's 60 earlier AI-only reviews remain
separate from the candidate and the human decisions.

The 376 usable rows cover all six dimensions. There are 282 KB-bearing requests, 186
non-abstaining cited judgments, 53 of those with an explicit Codex or human review,
128 abstentions, 62 profile-based judgments, and 94 supplementary rows without KB
evidence. The remaining cited judgments passed automated triage and need an independent
semantic check. The split by idea and near variant is 278 train, 51 dev, 47 test. Both
held-out splits cover six dimensions and contain one genuine human reference each.
Supplementary rows are in train. No protected ideas or near variants were found in
the candidate against 48 protected texts. This check is heuristic for near variants.

The specification calls for 300 training examples and 60 hand checks. The guide
requires 300 KB-based idea/evidence/dimension examples. Train has 184 KB-bearing requests
before judging their grounding. Only two of the three human decisions yield usable
references. The candidate supports testing the pipeline and exploratory training.

## Private files and launch

Outputs are under `E:/ideaxis-artifacts/m10t/recovery-codex-20261206`. Keep the
training ZIP, evaluation ZIP, rules, judgments, and exports private. The teacher
stores remain unchanged. Reproduce with the following command from the repository,
using a new output directory.

```powershell
$pool = 'E:/ideaxis-artifacts/m10t/recovery-codex-20261206'
.venv/Scripts/python -m scripts.m10t_recover --root E:/ideaxis-artifacts/m10t --rules "$pool/private-label-rules.json" --out "$pool/another-output"
```

1. Create a **private** Kaggle dataset from `bundles/ideaxis-m10-provisional-recovery.zip`.
   Create a private notebook from `jobs/m10/kaggle_m10_finetune.ipynb` and attach the
   dataset. Use a T4 accelerator and Internet access for the pinned base and dependencies.
2. Keep `MAX_LENGTH=2048`, `MODE="lora_fp16"`, and `AUTO_FALLBACK=True` (4-bit
   QLoRA). For a smoke run set `MAX_TRAIN_RECORDS=64`, `EPOCHS=1.0` and
   `SAVE_STEPS=2`. Run all cells and check for finite loss and a saved adapter.
3. For an exploratory full run use a fresh output, set `MAX_TRAIN_RECORDS=None`,
   `EPOCHS=3.0` and `SAVE_STEPS=10`. Save the private notebook outputs, including
   `m10-ft/adapter`, `m10-ft/checkpoints`, and the run report. To resume, attach the
   saved checkpoint output from the same bundle, settings, and mode to the notebook.
   Check the detected checkpoint and step before resuming. GPU resume remains unverified.

## Evaluation

Use a separate private notebook from `jobs/m10/kaggle_m10_benchmark.ipynb` with
`bundles/ideaxis-m10-human-test-smoke.zip` and the trained adapter attached. Set
`RUN = ["qwen3-1.7b", "qwen3-1.7b-ft"]` and `MAX_REQUESTS = None`. The ZIP contains
one human-checked test record, enough to smoke-test the comparison. Extend the frozen
reference set with genuine independent checks across all six dimensions before
reporting accuracy. For the hosted arm, use the approved M5 path when configured, with
the same frozen request keys, rubric, prompt, and references. Report validation,
abstentions, grounding, score error, latency and cost by arm. Hosted execution remains
pending.

## Local verification

All 376 exports passed template-prefix and answer-only loss checks using the pinned
Qwen tokenizer and Transformers 4.51.3 on CPU. The largest train, dev and test
sequences were 1,949, 1,937 and 2,037 tokens respectively. None exceeded 2,048.
The teacher, dataset, review and SFT test files passed 61 tests with an external
pytest temporary directory. Live hosted evaluation and deployment remain pending.
