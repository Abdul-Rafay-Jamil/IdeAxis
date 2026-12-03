# Evaluation methodology (accurate record)

This file states what was done and, just as important, what has **not** been done yet. Update
it only with things that actually happened.

## Queries
20 queries (R01-R10 Abdul Rafay Jamil, M01-M10 Momin), approved by both developers and frozen
before any candidate existed. See [FREEZE.md](FREEZE.md). The fingerprint is unchanged by
everything below.

## Candidates
`python -m scripts.eval_candidates` pooled the top 8 results of each of the four retrieval modes
per query, removed duplicate cards, hid the mode and shuffled the order. 145 candidates for
M01-M10 and 146 for R01-R10. Dataset snapshot, embeddings and retrieval thresholds were not
changed.

## Grades: AI-assisted preliminary grading, then human review and corrections
1. **Preliminary grades.** The developers supplied a first set of grades for every candidate
   (0 irrelevant, 1 partially relevant, 2 highly relevant). They describe these as
   *AI-assisted preliminary grades*. They are recorded unchanged in commit `d57b76b`. The coding
   assistant that built this tooling did not assign any grade. It only validated format and flagged
   inconsistencies (see below).
2. **Review and corrections.** Momin and Rafay reviewed the preliminary grades and agreed 16
   corrections, applied in commit `b32d61a`: R01 Spearmint 2>1, cypress-documentation 1>0,
   puppeteer 1>0; R02 "The Retry Logic..." 1>0 and "3 bugs that only showed up..." 1>0; R05
   "On Simulating LLMs on Optical Hardware" 1>0; R06 personal-management-system 2>1,
   awesome-open-source-systems 1>0; R07 Draft Wink 1>0; R08 ally.js 2>1, accessible-autocomplete
   2>1; M02 Sidelong 2>1; M04 Code2Video 1>0; M05 youtube extension 2>1; M07 "People Already Ask
   for Product Recommendations" 1>0; M09 k8sgames 1>0. Only `grade` cells changed.
3. **Principles agreed for grading.** Grade 2 directly satisfies the query. Grade 1 is
   meaningfully related or partly satisfies the requested functionality. Grade 0 is irrelevant
   or only superficially related. Developer libraries do not automatically get 2 when the query
   asks for an end-user product. Expected-empty queries (R10, M10) are graded on evidence, not
   assumed 0.

The grades are therefore **not** purely human-authored. State this plainly in the report and
the viva. A genuinely independent human check is the cross-review below.

## Open decisions flagged for Momin and Rafay
- **M09 MultiplayerNetworkingResources (currently 1).** It is a curated reading list on
  multiplayer game *network programming*. It does not offer a game people can play, so by the
  agreed principle (resources for developers versus an end-user product) it does not
  meaningfully support the query as written. Left at 1 for now. Decide: 0 or keep 1.
- **M09 consistency.** k8sgames was lowered to 0 as single-player, but SlayArcade ("70 browser
  games, no sign-up") and "Nine quiet browser games..." remain 1 although they are also not
  multiplayer. k8sgames at least matches "browser, no install". Apply one rule to all three.
- **M05 `youtube` extension** is 1 under M05 and also 1 under M04. That is consistent.
- **R01 karate (2).** It is a test-automation framework, a developer library rather than an
  end-user API client. By the "libraries do not automatically get 2" principle it may deserve 1.
- **R10 and M10** were checked against their candidate text. None describes furniture
  restoration or carpet weaving (nearest: a Palm device restoration, photo restoration,
  "traditional" roguelike and font), so 0 is supported by the evidence.

## Cross-review (NOT YET DONE)
`python -m scripts.eval_crosscheck make` drew 5 random rows from each author's sheet (seed
`20261204`, rows chosen without looking at grades) and wrote blind sheets with grades and notes
removed: `crosscheck-for-momin.csv` (Rafay's candidates) and `crosscheck-for-rafay.csv`
(Momin's candidates). **No one has graded them yet, so there is no agreement figure.**
When both are graded, run `python -m scripts.eval_crosscheck compare`, which prints exact and
relevant-or-not agreement and lists disagreements. Resolve disagreements by discussion and
record the final grade here. Do not look at the original grade before grading.

## Additional searches for missing relevant cards (NOT YET DONE)
[EXTRA_SEARCH.md](EXTRA_SEARCH.md) lists the commands for every query. **None has been run for
this benchmark.** Record each session in `extra-searches.csv`. If nobody does this, say in the
report that recall is measured only against the pooled candidates.

## Not yet done
Importing grades into `queries.human.yaml`, computing Recall@5, MRR and nDCG@5, writing a
baseline and enabling the regression gate. All wait for the human checks above.
