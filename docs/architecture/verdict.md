# M11 verdict analysis

M11 uses the scoring and gate order in Project §5.2–5.4, the wire conventions in Guide §2–3 and the calibration process in Guide §10. Deployment still loads its starting weights, thresholds and floor from the [Verdict ConfigMap](../../k8s/config.yaml).

## Scoring and precision

- Evaluate evidence, feasibility, legal/safety risk and duplication in that order. Evidence needs three independent origins across two platforms. Feasibility compares estimated person-hours to the profile budget. A similar same-user product fails the last gate unless Differentiation is at least 3. If the score needed for that exception is unavailable, abstain.
- With all six scores present, divide the weighted sum by 5. Confidence is 70% of the arithmetic mean of the six confidence values plus 30% of the independent-source count divided by 5, capped at 1 for that source fraction. Abstain below the configured confidence threshold. GO includes equality at its score threshold and floor. The floor applies to the first five dimensions. A scored result at or above the NO-GO threshold that cannot reach GO is PIVOT. A lower result is NO-GO.
- Reuse the [threshold precision policy](contracts.md#verdict-numeric-precision). Internally the weighted score and redistributed weights use exact fractions. Wire weights in scenarios are descriptive binary64 values and can sum to 100 only within display precision. Scenario scores use exact internal weights. The `m11@v1` tag still identifies the same base rules and `w1` still identifies the same deployed weight presets.

## Sensitivity and stability

For each dimension in schema order, run +20% relative weight, then −20%. Share the remaining weight in proportion to the other weights. A zero weight stays zero. A 100% weight cannot increase, and its decrease splits the released weight equally among the five zero-weight dimensions because they have no proportions. Use a 100% ceiling if a relative increase exceeds 100%.

Then run +1 and −1 on the dimension with the lowest confidence. Ties use schema order (Demand, Competition, Differentiation, Feasibility, Risk, Learning). Clip scores to [0, 5]. A clipped no-op still counts as a scenario. Each of the 14 scenarios starts from the same baseline and calls the normal evaluator. A changed gate can short-circuit a scenario, such as a lower Differentiation score triggering a duplicate failure.

Any changed verdict means BORDERLINE. An unchanged set means STABLE for an evaluated GO, PIVOT or scored NO-GO. Gate-decided, incomplete and low-confidence verdicts have null stability and no scenarios. A STABLE result describes the tested perturbations. Evidence sufficiency and confidence have their own fields.

The synthetic Portfolio example is GO at 70.5 with 0.74 confidence. At 20% Feasibility weight, it becomes PIVOT at 69.8667. In a separate fixture where Competition rises from 2 to 3, it is STABLE GO at 73.5. The same Feasibility perturbation gives 73.0667.

## Challenge adjustments

An authenticated internal caller submits decisions already accepted by the critic, with a review ID, stable objection ID, a target scored dimension, unique citations resolving to the baseline evidence, and a reason. M11 trusts the authorized caller’s classification. M12 and the workflow will have to verify support and bind the review record to the idea/version before making this call. There is no public route.

For each distinct accepted objection, subtract 0.5 from that dimension’s score, capped at 1.0 total per dimension. Subtract 0.1 from that dimension’s confidence per accepted objection. The brief places the cap on the score. Both values stop at zero. Repeated identical IDs count once, and conflicting content under the same ID or rejected/unsupported input fails validation. The response records the accepted objections and old/new values, the original verdict, and a recalculated verdict with sensitivity. It does not save changes or allocate a version.

## What-if proposals

The objective is the minimum total increase across the six 0–5 scores to achieve nominal GO. The evaluation keeps the original profile, evidence, dimension confidences, hours estimate and gate signals. If the current verdict is already GO, the endpoint returns it with stability and no change proposal. The guide’s Competition example demonstrates reinforcing an existing GO, as shown separately in the demo.

First test the maximum-scoring input to identify the first remaining blocker in engine order. If a score-only change is feasible, raise dimensions to the required floors and, when relevant, to the duplicate rule’s Differentiation minimum. That exception requires evidence of a genuine feature gap for the same user. Allocate any remaining score deficit to the highest-weight dimension with headroom, then proceed in descending weight, breaking ties in schema order. Each additional point gives weight divided by 5, so spending a point on a lower-weight dimension first cannot reduce the total increase. The final proposed score is emitted at or above the exact target for its last increment, using the next representable number when necessary. The evaluator verifies each projected GO and reports its stability. The optimization is over continuous rubric scores up to JSON-number precision.

The proposal lists target scores, magnitudes and rubric actions a student can investigate. The projected verdict and its score objects represent a simulation. Their original citations provide provenance for the baseline and do not verify the hypothetical increases. A later M3 workflow must collect the change, create a new version, rerun affected scorers against appropriate evidence and obtain a fresh M11 result.

## Internal API examples

Use the [Portfolio request fixture](../../tests/fixtures/portfolio-verdict.json) as the body of `POST /verdict` or `POST /whatif`. Each service deployment supplies `X-Internal-Token`. The default verdict shape is unchanged, with its previously nullable fields populated when applicable. Opting into `POST /verdict?analysis=true` adds `sensitivity_scenarios`. Each row includes kind, direction, dimension, old/new value, adjusted weights or scores, resulting score, verdict, gates and whether it flipped.

`POST /challenge` wraps the same request as `baseline` and accepts an array named `accepted_objections`. For example, one array entry for the synthetic fixture is:

```json
{
  "objection_id": "demo_objection",
  "critic_review_id": "demo_review",
  "disposition": "accepted",
  "dimension": "feasibility",
  "evidence_ids": ["card_0#c0"],
  "reason": "Synthetic demonstration of an accepted review."
}
```

The response contains `original`, `adjusted` and `adjustments`. On the synthetic request above, Feasibility changes from 4 to 3.5 and its confidence from 0.8 to 0.7. The adjusted result is 68, PIVOT.

For a what-if request with all six scores set to 3.4, the response has `current.verdict = "PIVOT"`, `current.score = 68`, `target_score = 70`, one entry in `changes` (Feasibility from 3.4 to 3.8), `projected.verdict = "GO"`, `projected.score = 70` and no blockers. A legal/safety failure instead has a `risk` blocker, empty changes and a null projection. M1 has no public challenge or what-if routes yet.
