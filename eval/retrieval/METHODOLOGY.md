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
   corrections, applied in commit `b32d61a` (three more M09 corrections follow below): R01 Spearmint 2>1, cypress-documentation 1>0,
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

## Second round of corrections (commit `aba47a8`)
M09 MultiplayerNetworkingResources, SlayArcade and "Nine quiet browser games" 1>0, because none
is a multiplayer browser game people can play together, which is what the M09 query asks for.
k8sgames stays 0. R01 karate stays 2 as agreed: it is an open-source tool that really performs
API testing (`api-testing`, `mock-server`, `contract-testing` tags).

## Decisions still open, flagged for Momin and Rafay
These are inconsistencies with the wording of the queries. Nothing below was changed.
- **M09, same rule as the three corrections.** The query asks for *multiplayer* browser games.
  These are still graded 1 although the evidence does not show multiplayer play:
  *GhostFleet* (Battleship against an AI opponent), *Memory is the only resource* (single-player
  browser game), *A browser game about trying to join a meeting* (single-player), *How I Organize
  a Free HTML5 Games Site...* (a games portal), *I Built a Page Where You Do Nothing With
  Strangers* (not a game). *Why a multiplayer party game doesn't need a backend* is about a
  multiplayer game's architecture and is arguably a fair 1. Apply the same rule or say why not.
- **R01 karate vs the end-user principle.** The query asks for *alternatives to Postman*, an
  end-user API client. karate is a developer test-automation framework. It was kept at 2 because
  it provides real API testing. That sits uneasily with the principle that developer libraries do
  not automatically get 2 for an end-user query, and with Spearmint (lowered to 1). The decision
  is the developers' and is recorded as such.
- **R10 and M10** were checked against their candidate text. None describes furniture
  restoration or carpet weaving, so 0 is supported by the evidence. The additional searches
  listed 12 more cards for each, which still need a human look.

## Cross-review (NOT YET DONE)
`python -m scripts.eval_crosscheck make` drew 5 random rows from each author's sheet (seed
`20261204`, rows chosen without looking at grades) and wrote blind sheets with grades and notes
removed: `crosscheck-for-momin.csv` (Rafay's candidates) and `crosscheck-for-rafay.csv`
(Momin's candidates). Instructions are in [CROSSREVIEW.md](CROSSREVIEW.md). **No one has graded
them yet, so there is no agreement figure.** When both are graded, run
`python -m scripts.eval_crosscheck compare` and record the result here. Five rows each is a small
spot check, not a reliability study.

## Additional searches for missing relevant cards
**Executed:** 60 searches (keyword, semantic and hybrid, 20 results each, filters applied, for
all 20 queries) on 2026-12-03 by `python -m scripts.eval_extra_search`. It ran them through the same
retriever as `scripts.kb_search`, in-process, because starting 60 separate processes would
reload the embedding model each time. Each search is logged in `extra-searches.csv`. They found
328 cards that are in neither candidate sheet. They are listed, **ungraded**, in
`extra-candidates.md` and `extra-candidates.csv`, strongest evidence first. That order is not a
relevance judgment.

**Not executed:** the human rewording searches. If you run any, log exactly what you ran in
`extra-searches.csv` and add relevant cards, with your own grade, to your sheet. Until the
extra candidates have been reviewed by a person, recall is measured against the pooled
candidates only, and the report must say so.

## Not yet done
Reviewing the extra candidates, the blind cross-review, importing grades into
`queries.human.yaml`, computing Recall@5, MRR and nDCG@5, writing a baseline and enabling the
regression gate. All wait for the human checks above.

## Evaluation limitations (to repeat in the report)
- First-pass grades were AI-assisted and then corrected by the developers. They are not
  independent human judgments until the cross-review and extra-candidate review are done.
- Only 20 queries, mostly one-author graders, with a 5-row cross-check per person.
- Candidates are pooled from the same four systems under test, so a relevant card that all of
  them miss is invisible unless the extra searches found it.
- The relevance floor and reranker weights were set on separate development queries (ADR 006)
  and have not been tuned on these queries.
