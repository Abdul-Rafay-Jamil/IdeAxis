# Query freeze record

fingerprint: `c4453935de0927db39d5a2a1e39b01ee59f6254dd479750e9a9d66c2e389d3b2`

Frozen on 2026-12-03, **before** any candidate list was generated and before any judgment
existed. The fingerprint covers every query's id, author, wording, filters and `expect_empty`
flag (not its judgments). `scripts/eval_candidates.py` and `scripts/eval_retrieval.py` refuse to
run if `queries.human.yaml` no longer matches it.

## How the queries were prepared (as far as the repository can show)

- 10 queries (R01-R10) are attributed to Abdul Rafay Jamil and 10 (M01-M10) to Momin.
- Both developers reviewed and approved the full set of 20, and Momin supplied it to the
  coding assistant in a message on 2026-12-03. The assistant copied the wording verbatim and
  did not write, reword or add any query.
- The assistant added only the YAML structure, the `type` labels (descriptive, not used by any
  metric) and the filters stated in that message: R06 GitHub only, M06 DEV.to only, R07 and
  M07 published 2026-01-01 to 2026-12-02, R10 and M10 expected empty.
- The repository does not record how each author drafted their queries beforehand or whether
  they had seen search results. **Momin and Rafay: confirm in the PR description how you wrote
  them and whether either of you looked at search output first.** Do not claim more than
  was true.
- Retrieval thresholds were calibrated on separate throwaway queries earlier (ADR 006) and
  are **not** to be changed after seeing these queries' results.

To change a query after this point, make a new commit that updates the file and this record's
fingerprint, state why in the commit message, and say so in the evidence document.
