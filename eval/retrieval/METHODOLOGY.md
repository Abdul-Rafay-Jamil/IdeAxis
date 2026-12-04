# Evaluation methodology (accurate record)

This file says what was done and what was **not** done. Update it only with things that
actually happened. Results are in [RESULTS.md](RESULTS.md) and the baseline in
[baseline.json](baseline.json).

## Summary of the process
1. 20 developer-approved retrieval queries, frozen before any candidate existed.
2. Candidate pooling across the four retrieval modes.
3. Preliminary relevance grades supplied by the developers and described by them as
   **AI-assisted**, then **reviewed and corrected by both developers** (19 corrections).
4. A 10-row **human cross-review**, five judgments from each developer, with the existing grades
   reported as hidden during presentation, and reconciliation of the two disagreements.
5. Deeper extra searches to find cards missing from the pool. Executed. **Not yet judged by a
   person.**
6. Import of the grades, measurement of the four modes, and a **development** regression
   baseline.

The preliminary grades are **not** independently human-authored, and this process does not by
itself satisfy an independent human grading requirement. See GRADING.md.

## Queries
R01-R10 (Abdul Rafay Jamil) and M01-M10 (Momin). Wording, authors, filters and expected-empty
flags are frozen; the fingerprint in [FREEZE.md](FREEZE.md)
(`c4453935de0927db39d5a2a1e39b01ee59f6254dd479750e9a9d66c2e389d3b2`) is unchanged by every step
below and is checked by every script. The importer changed only the `judgments` field.

## Candidates
`python -m scripts.eval_candidates` pooled the top 8 results of each of the four modes per query,
removed duplicate cards, hid the mode and shuffled the order: 145 candidates for M01-M10 and 146
for R01-R10 (291 in total). The dataset snapshot, embeddings and retrieval thresholds were not
changed at any point.

## Grades: AI-assisted preliminary grading, then human review and corrections
1. **Preliminary grades**, recorded unchanged in commit `d57b76b`. The developers describe them
   as AI-assisted. The coding assistant that built the tooling did not assign any grade. It only
   validated the format and flagged inconsistencies.
2. **16 corrections** agreed by Momin and Rafay (commit `b32d61a`): R01 Spearmint 2>1,
   cypress-documentation 1>0, puppeteer 1>0; R02 "The Retry Logic..." 1>0 and "3 bugs that only
   showed up..." 1>0; R05 "On Simulating LLMs on Optical Hardware" 1>0; R06
   personal-management-system 2>1, awesome-open-source-systems 1>0; R07 Draft Wink 1>0; R08
   ally.js 2>1, accessible-autocomplete 2>1; M02 Sidelong 2>1; M04 Code2Video 1>0; M05 youtube
   extension 2>1; M07 "People Already Ask for Product Recommendations" 1>0; M09 k8sgames 1>0.
3. **Three M09 consistency corrections** (commit `aba47a8`): MultiplayerNetworkingResources,
   SlayArcade and "Nine quiet browser games" 1>0, because none is a multiplayer browser game
   people can play together. k8sgames stays 0. R01 karate stays 2.
4. **Principles:** 2 directly satisfies the query; 1 is meaningfully related or partly satisfies
   the requested functionality; 0 is irrelevant or only superficially related. Developer
   libraries do not automatically get 2 when the query asks for an end-user product.
   Expected-empty queries are graded on evidence. Final distribution over the 291 candidates:
   161 grade 0, 95 grade 1, 35 grade 2.

## Cross-review (carried out; 10 rows)
**What the generated sheets were and were not.** `crosscheck-for-momin.csv` and
`crosscheck-for-rafay.csv` (5 random rows each, seed `20261204`) were prepared as blind sheets.
They were **not** the ones used. The developers reviewed a different set of 10 candidates that
was presented outside the repository. The generated sheets are kept unchanged as historical
artifacts and are unused.

**What was used.** `crosscheck-results.csv` records the ten judgments exactly as reported by
Momin in the final-evaluation request. Momin's five were reported as submitted by Momin
(R04 Self-Hosting-Guide 1, R06 ExpenseOwl 2, R03 kubeedge 1, R08 "I made my visual resume" 0, R10
"Here I'm explaining..." 0). Rafay's five were reported as submitted by Rafay (M08 nordpool_diff
1, M09 FastStream 0, M07 "How I Built Hybrid Search..." 1, M04 youtube 2, M10 "A Feynman-technique
skill..." 0). Every row was matched by query ID and card ID against the frozen candidate sheets
(all ten exist, titles match) and compared with the grade that existed before reconciliation.

**Provenance limits.** Rafay's five judgments reached this repository through Momin, not from
Rafay directly. That the existing grades were hidden when the cards were presented is reported
by the developers and cannot be verified from the repository. Five rows each is a small spot
check, not a reliability study.

**Agreement, recomputed independently by `python -m scripts.eval_crosscheck compare`:**

| Reviewer | Exact | Relevant-or-not |
| --- | --- | --- |
| Momin (on Rafay's sheet) | 4/5 | 4/5 |
| Rafay (on Momin's sheet) | 4/5 | 5/5 |
| Combined | 8/10 (80%) | 9/10 (90%) |

These match the reported figures. No discrepancy was found.

**Reconciliation.** Both disagreements kept the query author's grade, so the sheets did not
change and each reviewer's submitted grade is preserved in the agreement calculation.
- **R03 kubeedge:** first-pass 0, Momin 1, reconciled 0. kubeedge is a Kubernetes-native
  edge-computing framework (device management, MQTT), not a tool for monitoring Docker containers
  or Kubernetes applications.
- **M04 youtube (code-charity):** first-pass 1, Rafay 2, reconciled 1. The listing describes a
  YouTube extension with a `subtitles` tag among playback tweaks. Nothing in it says it
  generates subtitles automatically, so it only partly satisfies the query.

## Additional searches for missing relevant cards
**Executed:** 60 searches (keyword, semantic and hybrid, 20 results each, filters applied, for
all 20 queries) on 2026-12-03 UTC by `python -m scripts.eval_extra_search`. They ran through the
same retriever as `scripts.kb_search`, in-process, using the existing snapshot with no
recollection or re-embedding. Each is logged in `extra-searches.csv`. They found **328 cards in
neither candidate sheet** (`extra-candidates.csv`/`.md`). A concise review sheet,
`extra-review.csv`, holds 100 of them: those found by two or more of the three searches plus the
three best-ranked per query. That filter reflects retrieval agreement only, not relevance.

**Not done:** nobody has judged any of the extra candidates, no grade was assigned to them, and
no human rewording searches were run. Titles in the review sheet include some that look on-topic
(for example R03 kuberhealthy, netdata and glance; M01 Trilium and QOwnNotes; R06 budget), which
means **recall is probably overstated**: relevant cards outside the pool count as not relevant.

## Metrics, baseline and results
`python -m scripts.eval_retrieval --report eval/retrieval/RESULTS.md --write-baseline` was run
against the judged pool on the in-memory snapshot backend. Results and per-query tables are in
RESULTS.md. The baseline is a **development regression baseline**
(`final_human_evaluation_complete: false`). It must not be presented as a final human-evaluated
baseline or used to satisfy a release gate that requires one.

## Decisions still open
- **M09, same rule as the three corrections.** The query asks for *multiplayer* browser games.
  These are still graded 1 although the evidence does not show multiplayer play: GhostFleet
  (Battleship against an AI opponent), Memory is the only resource (single-player),
  A browser game about trying to join a meeting (single-player), How I Organize a Free HTML5 Games
  Site (a games portal), I Built a Page Where You Do Nothing With Strangers (not a game). "Why a
  multiplayer party game doesn't need a backend" is about a multiplayer game's architecture and
  is arguably a fair 1. They were left unchanged and affect M09 only.
- **R01 karate (2).** It really does API testing, but it is a developer framework and the query
  asks for alternatives to Postman, an end-user client. Kept at 2 by decision of the developers.

## Evaluation limitations (repeat in the report)
- First-pass grades were AI-assisted. Independent human grading is a 10-row cross-review.
- 20 queries (18 judged for ranking, 2 expected-empty). Differences of a few points between
  modes are not statistically meaningful.
- Candidates were pooled from the four systems under test. Unreviewed relevant cards count as
  not relevant, so recall is against the judged pool, **not corpus-level recall**.
- Recall@5 cannot exceed 5 divided by the number of relevant cards. Queries with more than five
  relevant cards (for example M01 with 15) have a ceiling below 1.
- Some queries have few or only weak relevant cards (M03 has one; M07 has three, all graded 1).
- Measured on the in-memory backend (BM25 and exact cosine). PostgreSQL full-text and pgvector
  HNSW rankings can differ. Latencies were measured on this backend on a laptop CPU and do not
  describe the deployed system.
- Retrieval thresholds and reranker weights were set on separate development queries (ADR 006)
  and were not tuned on this benchmark.
