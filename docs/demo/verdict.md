# Verdict Engine demo and viva

Use the existing Python 3.12 development environment. This demo uses [synthetic Portfolio inputs](../../tests/fixtures/portfolio-verdict.json) and runs M11 by itself.

In a PowerShell terminal, start the local server with a disposable demo token:

```powershell
$env:IDEAXIS_VERDICT_INTERNAL_TOKEN = 'local-verdict-demo-fixture-only-0000'
.venv/Scripts/python -m uvicorn services.verdict.main:create_app --factory --host 127.0.0.1 --port 8011 --no-access-log
```

In a second PowerShell terminal, run the checked examples against the server:

```powershell
$env:IDEAXIS_VERDICT_INTERNAL_TOKEN = 'local-verdict-demo-fixture-only-0000'
.venv/Scripts/python -m scripts.smoke_verdict
```

Stop Uvicorn with Ctrl+C after the demo. The runner checks readiness and proves that a request without the token returns 401 before it submits the examples.

| Show | What to say |
| --- | --- |
| Portfolio returns 70.5, confidence 0.74, GO/BORDERLINE | The score is the weighted sum divided by five. The configured gates, threshold and floors determine GO. |
| Feasibility weight goes from 25 to 20, score becomes 69.8667, PIVOT | A 20% relative reduction frees five weight points. The other weights share those points proportionally. |
| Demand score drops from 3.5 to 2.5, PIVOT | All fixture confidence values tie, so the first dimension is selected. The original verdict stays GO. |
| Manually change the synthetic Competition score from 2 to 3, see 73.5 and STABLE | All 14 tested alternatives now stay GO. Under the same lowered Feasibility weight, the score is about 73.07. |
| One accepted objection changes Feasibility 4 to 3.5 and its confidence 0.8 to 0.7 | The critic identifies the supported objection. M11 applies a fixed arithmetic rule and recalculates to PIVOT. |
| Three accepted objections change Feasibility 4 to 3 and confidence 0.8 to 0.5 | The score decrease stops at 1.0 for the dimension. Each distinct objection still reduces its confidence. |
| What-if moves Feasibility 3.4 to 3.8 and projects 68 PIVOT to 70 GO | The hypothetical target uses the largest weight after meeting all minimum scores. A real rerun would need to verify that higher mark. |
| What-if with a legal/safety blocker returns NO-GO and no projection | Even six maximum scores cannot clear this rule. The student must address the blocker and rerun. |

For screenshots, capture the summary output, the 25 → 20 weight scenario and lower-score scenario in the authenticated JSON response, the STABLE result, the accepted-objection audit and capped values, and the hypothetical GO alongside the blocked response. Use the [API examples](../architecture/verdict.md#internal-api-examples) and keep tokens out of screenshots. The academic screenshots for a public challenge and an applied what-if producing version 2 need the subsequent workflow and UI.

## Likely viva questions

**Why code for the verdict?** A model can estimate evidence-backed scores. Code always applies the same rules, which can be tested at each gate and threshold.

**Why test sensitivity? What makes a verdict borderline?** Small changes in assumptions can reverse a result. If any of the 14 test cases changes the decision, the original is labelled BORDERLINE and identifies the changes.

**Why cap challenge adjustments?** Several valid objections about one dimension should not erase its entire score unchecked. The cap limits the score effect, and each accepted objection affects the dimension’s confidence.

**Why can high scores still give NO-GO?** A gate can fail before any weighted score is computed. A legal blocker or an effort estimate over the profile’s hours cannot be waived by ratings in unrelated dimensions.

**How does a what-if differ from a new version?** A simulation holds evidence and confidence fixed. A new version has to record the student’s change and rerun affected scorers and M11.

**Why human calibration?** Thresholds and weights start as assumptions. Independently judged cases show where those assumptions disagree with people and help measure costly false GO decisions. [Calibration protocol](../academic/verdict-calibration.md)
