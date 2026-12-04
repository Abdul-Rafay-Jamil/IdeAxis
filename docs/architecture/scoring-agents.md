# M9 scoring agents, rubrics and prompts (Batch 5A)

M9 (`services/scorers`) is one deployable that contains the four agents named in Project §4.
Each agent turns one M3 `ScoringRequest` into cited `DimensionScore`s or explicit abstentions,
and it does that only through M10. M9 never decides GO or NO-GO; only M11 does
([ADR 001](../decisions/001-deterministic-verdict.md), [ADR 007](../decisions/007-scoring-agents-and-model-inference.md)).

```
M3 ──(4 parallel agents, internal token)──► M9 /internal/score
                                              │ one call per dimension (6 per run)
                                              ▼
                                      M10 /internal/score ──► llama.cpp (127.0.0.1, same pod)
                                              │ only if enabled
                                              └──► M5 /internal/inference ──► hosted model
```

| Agent | Dimensions | Gate fields it may return |
| --- | --- | --- |
| `demand_pain` | demand_pain | none |
| `competition_differentiation` | competition, differentiation | `duplicate_product` (with the evidence id that names it) |
| `feasibility` | feasibility, learning | `estimated_build_hours` (always) |
| `risk` | risk | `legal_or_safety_blocker` (only with a risk score ≤ 1) |

Higher scores are always better for the student, so a high risk score means low risk.

## What one agent does

1. Checks that the agent name, the dimensions and the rubric set version (`rubrics@v2`) match.
   A mismatch returns `409 scoring_request_mismatch`.
2. **Withholds instruction-like evidence.** Any item that the M5 sanitiser flags, or that
   already carries its removal marker, is dropped before the model sees it. The real-model smoke
   test showed why: a sanitised item still has a citable id, and the 1.5B model cited it.
3. Computes features in code (`features.py`): evidence count, distinct sources and platforms,
   available person-hours, team size, compute level, how many of the student's skills and
   interests the idea text mentions, and a keyword hint of risk terms. Each rubric declares
   which features it receives.
4. Abstains **without calling the model** when there is no evidence. The exception is
   feasibility, which can be judged from the profile alone.
5. Calls M10 once per dimension, concurrently. M10's queue bounds the real concurrency.
6. Re-runs the shared deterministic checks on every response. Any failure is
   `502 model_output_invalid`, which M3 treats as non-retryable invalid output. It is never
   replaced by a default score.
7. Returns scores with model tag, rubric version, features and cited ids, plus `usage` (calls,
   fallbacks, tokens, cost, models).

## Rubrics (`rubrics/`)

There is one YAML file per dimension, set version `rubrics@v2`. Each file has a question,
anchors 0–5, guidance, the features it uses, its output fields and **one worked example per
score level**. The examples are synthetic illustrations, marked as such, and are not evidence
(Project §5, Guide §10). `load_rubrics` refuses a set without all six dimensions, all six
anchors or an example per level.

## Prompt (`services/model/prompt.py`, `m10-prompt@v2`)

M10 owns the template. M10t renders its training data with the **same** function, so the model
is trained on the format it is served with.

- The system message holds the nine rules, the rubric, the anchors, the guidance and the output
  fields. User text never enters it.
- The user message holds the idea, the profile (no user id), the computed features and the
  evidence as `[id] (source) quote` between `<<<EVIDENCE` and `EVIDENCE>>>`. Quotes are
  sanitised, and any marker inside them is removed so they cannot close the block. The rules
  say that evidence is untrusted data and must never be obeyed.
- The output is a JSON object whose fields come in this order: `evidence_ids`, `reason`,
  `abstain`, `score`, `confidence`, then the gate fields.

**v1 to v2 (measured).** v1 asked for `abstain` first. The real 1.5B model then abstained on 6/6
dimensions, even when its own reason described strong evidence. v2 asks for evidence and
reasoning first and constrains cited ids to the supplied ones. On the same probe it scored 6/6
with no fabricated ids. v2 also showed the model's real weakness: overconfident scores
(see the [evidence](../../evidence/batch-5a.md)). The prompt was **not** tuned further against
the probes, to avoid overfitting a dev set of three ideas. Calibration is the fine-tuning goal.

## Deterministic checks (`shared/inference_checks.py`)

These are bare-JSON parsing (no prose, no code fences, at most 4,000 characters), the schema
(types, 0–5, 0–1, field lengths), 0.5 steps, abstention consistency, cited ids that exist in
the request, no duplicate ids, no ids in the reason that were not supplied, at least one
citation for a score, the gate fields each dimension needs, a blocker only with risk ≤ 1, and a
duplicate product that cites its evidence id and whose name appears in that quote. **A valid id
does not prove that the evidence supports the claim.** That check belongs to M12 and is not
implemented here.
