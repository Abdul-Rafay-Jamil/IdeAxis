# Human verdict calibration

The [calibration utility](../../scripts/evaluate_verdicts.py) compares two explicit rulesets on the same saved M11 inputs. It runs the actual decision engine and reports human decisions as matrix rows and engine decisions as columns. It also reports accuracy and false GO count and rate on human NO-GO cases. The rate is null when the set has no human NO-GO cases. No production settings or human labels were created in Batch 3B.

## Manual protocol

1. Rafay and Momin select public or properly sanitized ideas with profiles. Cover clear GO, PIVOT, NO-GO, borderline and thin-evidence cases. Freeze case IDs and an idea-disjoint tuning/holdout split before adjusting rules. Keep both splits separate from retrieval-relevance queries and scoring-model training data.
2. Each developer independently records their own label with a brief reason before seeing the other’s label or M11 output. Reconcile disagreements together and retain both original decisions, the agreed label and reconciliation authors and note. Collect more examples wherever the case distribution is sparse.
3. Capture genuine, versioned M3-to-M11 requests for these same cases once evidence retrieval and scorers are available. Compare baseline and candidate on identical frozen inputs. Do not tune with the demo data.
4. Tune thresholds, floor and weights on the tuning split with attention to false GO on human NO-GO. Report both matrices and review individual disagreements. Evaluate the selected candidate on held-out ideas and record any regressions. After joint review, apply the selected versioned values to the [ConfigMap](../../k8s/config.yaml) in a separate change.

The label JSON has `schema_version: 1`, `dataset_id`, `split` (`tuning` or `holdout`) and nonempty `cases`. Each case contains `case_id`, `kind` (`clear_go`, `clear_pivot`, `clear_no_go`, `borderline` or `thin_evidence`), `inputs` (a validated VerdictRequest), `labels` (one `reviewer` and `decision` per author), `reconciled_decision`, `reconciled_by` and `reconciliation_note`. Use developer handles or agreed identifiers, and keep source material and real user details outside Git. The original independent rationale can be retained in the private review record.

The rules JSON accepts six keys matching M11 settings: `go_threshold`, `no_threshold`, `confidence_threshold`, `floor`, `weights_version` and `weights` (a mapping of all three presets with six integer weights summing to 100 each). Keep immutable, distinctly named copies of the two rule files used in a comparison.

```powershell
.venv/Scripts/python -m scripts.evaluate_verdicts <labels.json> <baseline.json> <candidate.json>
```

Replace the three placeholders with quoted paths to the local files. Store sanitized aggregate reports and the ruleset identifiers with the academic results. Scorer agreement and retrieval quality use separate datasets and evaluation.
