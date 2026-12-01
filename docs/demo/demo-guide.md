# Demo guide

A 10-minute walkthrough. Exact commands are in [commands.md](commands.md), and likely
questions are in [viva-guide.md](viva-guide.md). Say clearly which parts are **real**, **mocked**
or **prerecorded**.

## Batch 3C · from public data to cited evidence

| Step | What to say | What to show |
| --- | --- | --- |
| 1. Sources | "Three official, keyless public APIs: Show HN, GitHub repository search, DEV.to project posts. We keep only short public text and the link." | `docs/data/sources.md` |
| 2. M5 | "The only internet exit. Scouts name a source and endpoint; they can't give it a URL." | `services/tools/connectors.py`; run the M5 tests (command 2) and point at the SSRF, redirect, robots and injection tests |
| 3. Scout run (live, optional) | "A real collection through M5, normalized into one record format." | Command 3, then open the JSONL. If offline: the **prerecorded** raw JSONL |
| 4. Dedupe and counts | "4,973 raw records became 3,541 unique cards. The same project on two platforms is one card with two sources." | `docs/data/dataset-manifest.json` |
| 5. Embeddings and storage | "Each chunk has a 768-number BGE vector, stored in PostgreSQL with pgvector next to a full-text index." | Command 6 (coverage), `migrations_kb/versions/kb0001_initial.py` |
| 6. Search modes | "Keyword finds words, semantic finds meaning, hybrid fuses both, and reranking re-scores the top 30." | Commands 7, 8, 9: same query, compare the lists and the `signals` |
| 7. Filters, links, empty | "Filter by source, date or niche. Every hit links to its source. Nonsense returns nothing, with a reason." | Commands 10, 11, open a URL |
| 8. Quality | "We wrote 20+ queries ourselves and graded the results." | Command 13 table (only after the human benchmark is done) |
| 9. Validate | "M3 now cites real cards. The scorers are still mocks and the run says so. M11 still decides alone." | Command 14, or on Rafay's stack: a run whose `notice` says real evidence, mock scorers |
| 10. Insufficient evidence | "No relevant evidence means no fake evidence: the verdict is INSUFFICIENT_EVIDENCE." | Command 15 |

## Real vs mocked (Batch 3C)

| Part | Status |
| --- | --- |
| Source data, cards, chunks, embeddings, search | Real |
| Evidence ids and URLs in a live Validate run | Real |
| Dimension scores (four scorers) | **Mock** (`mock-scorer@v1`) |
| Verdict | Real M11 rules applied to mock scores, so it is **not** a real judgement |
| Retrieval metrics | Pending human queries and judgments |
| Cluster deployment of M4–M6 | Pending Rafay's verification |
