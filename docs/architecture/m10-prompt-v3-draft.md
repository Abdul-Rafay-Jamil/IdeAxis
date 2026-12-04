# M10 prompt v3 (D1): design record

> **Update 2026-12-05: implemented** behind `IDEAXIS_MODEL_PROMPT_VERSION` (default v2). See [m10-finetune.md](m10-finetune.md). The text below is the review draft; section 3 "companion changes" is now done as described there.

**Status 2026-12-05: DRAFT. Nothing here is wired in.** `m10-prompt@v2` is unchanged (`services/model/prompt.py`,
rules hash `537bc0be…` guarded by a test) and remains the only prompt that is served or benchmarked. This
document is for Rafay's review of D1; it needs his agreement and then Momin's go-ahead before any code changes.
Requirement context: [model selection](model-selection.md), [batch 5B decisions](../handoff/batch-5b-decisions.md).

## 1. D1 as proposed (Momin, 2026-12-05; pending Rafay's agreement)

1. Score normally when relevant evidence supports the assessment.
2. Weak but relevant evidence can support a low score with appropriately reduced confidence.
3. Ignore irrelevant evidence.
4. Abstain on evidence-dependent dimensions when relevant and informative evidence is unavailable.
5. Feasibility may be assessed from the supplied student profile, skills, hours, team size and computing
   constraints even when market evidence is missing. Express uncertainty where appropriate.
6. Preserve identifiable legal and safety risks without inventing evidence ids or unsupported legal claims.
7. Keep the M11 evidence gate and the other hard gates unchanged.
8. Never treat missing evidence as proof of low demand or high competition.

## 2. What differs from v2

v2 rules 6 and 7 say: *"If some evidence is relevant, score it, using a low confidence when it is thin"* and
*"Set abstain true only when no supplied evidence bears on this dimension at all"*. The dev benchmark showed the
consequence: both models abstained on all 5 no-evidence feasibility requests (the humans scored 2.5 to 4.0), and
neither abstained on the 6 requests the humans abstained on for indirect evidence.

Proposed wording (replaces rules 6 and 7 and adds two rules; the rest of v2 is unchanged):

> 6. First pick the evidence ids that bear on this dimension and write the reason. Ignore evidence that does not bear
>    on it. If relevant evidence is thin, still give a low score and a low confidence.
> 7. Set "abstain": true when no supplied evidence is both relevant and informative for this dimension; then leave
>    score and confidence null, cite nothing and say what is missing. Missing evidence is never a reason to give a
>    low score for demand or a high one for competition.
> 7a. Feasibility is the exception: you may score it from the STUDENT PROFILE alone (skills, hours per week, weeks,
>     team size, compute) when no evidence bears on it. Cite nothing, state the uncertainty in the reason and keep
>     confidence at 0.6 or below. Always give estimated_build_hours.
> 7b. If the idea itself plainly involves a legal or safety problem, name it in legal_or_safety_blocker in plain words.
>     Do not cite a law, case or figure that is not in the input, and do not invent an evidence id.

Wording is a proposal; the rubric text must not be bent to improve numbers, and the final wording is for review.

## 3. Companion changes the prompt cannot do alone

These are **not approved and not implemented**. Scenarios s06, s07 and s10 cannot pass without them.

| Change | Why | Where |
| --- | --- | --- |
| `check_judgment` must allow a score with no cited id and with no supplied evidence for feasibility and for a named blocker, and keep rejecting it elsewhere | today: *"scored without any supplied evidence; must abstain"* and *"a score must cite at least one evidence id"* | `shared/inference_checks.py` |
| `DimensionScore.evidence_ids` requires at least one id | a profile-based feasibility score has none; the M9 to M11 contract must say how it is represented (for example a profile pseudo-source, or an optional list for feasibility only) | `shared/schemas/verdict.py`, M9 scorers, M11 |
| The constrained-decoding schema must allow an empty id list in those cases | v2 constrains ids to an enum with `maxItems` 6 | `services/model/prompt.py: json_schema` |
| M11 must not count a profile-based score as evidence | the evidence gate stays unchanged (D1 item 7) | `services/verdict/engine.py` (a test, no code change expected) |
| New `PROMPT_VERSION = "m10-prompt@v3"`, new teacher targets and training data, new benchmark | `prompt.py` states that a change means a new version, new data and a new evaluation | prompt, M10t |

A schema change belongs in `shared/schemas/` with its version-compatibility note, as the repository rules require.

## 4. Test scenarios

[`eval/m10/prompt-v3-scenarios.json`](../../eval/m10/prompt-v3-scenarios.json) lists 13 scenarios, one or more per
rule, with what is expected and what the current deterministic checks do. They contain no model output and no
label. `needs_change: true` marks the scenarios that need a companion change. Scenario s12 (a fabricated id) and s13
(the evidence gate) must keep failing and holding under v3. `tests/test_prompt_v3_draft.py` checks that the file is
well formed, that every D1 rule has a scenario, that v2 is intact, and that the current checks reject exactly the
behaviour the proposal wants to allow (so the gap is recorded as a test, not as an opinion).

## 5. Keeping results from different prompts apart

- Every raw benchmark row already records `prompt_version`, and the committed results files record it too
  (`m10-prompt@v2`). `reassess` now carries it into the reassessed rows.
- `scripts/m10_benchmark_compare.py` **refuses** to compare candidates whose rows carry different prompt versions
  (or a mix of a named version and an unrecorded one), unless `--allow-mixed-prompts` is given, in which case the
  output says `prompt_versions_differ: true`. The output also lists `prompt_versions` per candidate.
- The Kaggle notebook skips cached rows whose `prompt_version` differs from the one in the bundle, and names raw files
  by bundle hash, so v2 and v3 rows never mix inside one file.
- The existing results (`evidence/m10/results-*.json`, `benchmark-*-compare.json`) are v2 results and are not edited.
- A v3 benchmark must use a **new bundle** (the prompt source is inside it) and be reported next to v2 as a separate
  experiment with the same 47 requests. A v3 gain over v2 is a prompt effect, not a model effect, and must say so.
  The dev reference is still provisional and non-blind.

## 6. What is not done

No prompt is changed, no model has seen v3, no teacher draft exists, no benchmark was run, no holdout case was used,
and D2 to D11 remain open.
