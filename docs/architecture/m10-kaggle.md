# Running the M10 benchmark on Kaggle (or Colab), notebook v2

Notebook: `jobs/m10/kaggle_m10_benchmark.ipynb`. It compares the shortlisted pretrained models in
FP16 on **one** T4. It does not train anything. **Run it only when Momin is present and agrees
to spend GPU quota.** Measured on 2026-12-04: 62 requests took about 7 minutes for Qwen2.5-1.5B
and about 10 minutes for Qwen3-1.7B (generation time only; model download and loading extra).
Results: [model selection](model-selection.md) and [evidence §5](../../evidence/batch-5a.md#5-kaggle-benchmark-2026-12-04).

## What changed in v2 (and why)

| Problem seen on 2026-12-04 | v2 behaviour |
| --- | --- |
| Kaggle extracted the uploaded zip, so `ideaxis-m10-bundle.zip` no longer existed and the loading cell failed (Momin patched it by hand on Kaggle). | The loader searches `/kaggle/input` recursively for an **extracted** bundle (`data/requests.jsonl` next to `shared/`), then for a zip named `ideaxis-m10*.zip`. No dataset owner or username appears in any path. On Colab it searches `/content` and `/content/drive/MyDrive`. |
| Both the old and the new dataset were attached; the loader picked the **old** one, which had no `scripts/m10_benchmark_report.py`, and failed (Momin detached it by hand, 2026-12-04). | The loader lists **every** attached bundle (sha, request count, labelled count, commit, build time, usable or not). With exactly one usable bundle it uses it and still prints the others. With **more than one usable bundle it stops** and asks you to set `BUNDLE` (a sha prefix or folder name) in the configuration cell; it never guesses. A bundle without the v2 report module is reported as not usable instead of failing later. A zip and its extracted folder count as one. Covered by `tests/test_notebook_bundle_loader.py`. |
| The first full attempt ended in a kernel crash. All results were in memory and were lost. The cause is unknown. | Each finished request is appended to `m10-results/raw-<bundle sha>-<candidate>.jsonl` and flushed (`fsync`) at once. Re-running the cell skips the request keys already written. A line cut off mid-write is ignored and redone. |
| Both models ran in one session. | `RUN = [...]` selects the candidate(s). Run **one per session** if sessions are short. Weights are downloaded only for `RUN`. |
| A crash's cause could not be checked. | Every row records GPU allocated, peak allocated, peak reserved and device-used memory (nvidia-smi), plus process RSS and available host RAM. |
| Memory might not be released between candidates. | `release()` moves the model to the CPU, deletes it, collects garbage, empties the CUDA cache and resets the peak counters. |
| `fabricated_id_rate` ignored outputs that failed the schema. | Metrics come from `scripts/m10_benchmark_report.py` inside the bundle, the same code as the local re-analysis. They add `unsupplied_id_row_rate`, `real_id_share`, over-cap, fence and truncation counts, abstention agreement, and MAE and within-1 when human targets exist. |

A bundle built before v2 has no `scripts/m10_benchmark_report.py`. The notebook stops and asks
you to rebuild it.

## 1. Build the private input bundle (on the laptop, from a committed tree)

```
python -m scripts.m10_kaggle_bundle --out E:/ideaxis-artifacts/m10/kaggle
```

This writes `ideaxis-m10-bundle.zip`: the M10 requests that the real M9 agents built for the
ideas file (default: the 12 probes), each with a `request_key`, plus the minimal IdeAxis source
the notebook imports. For the dev comparison, add `--ideas eval/m10/dev-ideas.json --labels
eval/m10/dev-labels.json --name ideaxis-m10-dev-bundle` (see [model selection](model-selection.md)).
The manifest records the commit and whether the tree was dirty. Build from a clean, committed
tree. The bundle contains **third-party excerpts** and must stay private.

### The labelled dev bundle (built 2026-12-05)

```
python -m scripts.m10_dev_set apply E:/ideaxis-artifacts/m10/dev/ideaxis-m10-dev-bundle.zip \
    E:/ideaxis-artifacts/m10/dev/dev-sheet-momin-reviewed.csv \
    E:/ideaxis-artifacts/m10/dev/dev-sheet-rafay-reviewed.csv \
    --require-complete --out eval/m10/dev-labels.json
python -m scripts.m10_kaggle_bundle --ideas eval/m10/dev-ideas.json \
    --labels eval/m10/dev-labels.json --name ideaxis-m10-dev-labelled-bundle \
    --out E:/ideaxis-artifacts/m10/dev
```

The result is `E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip` (47 requests,
each with its `target`, grade `provisional_human_reviewed_development_reference`). Its requests
are the ones the reviewers saw, so both candidates run on identical requests and references.

## 2. Upload it as a PRIVATE Kaggle dataset

Kaggle → *Datasets* → *New Dataset* → upload the zip. Set **Visibility: Private**, then
*Create*. Kaggle extracts the zip, and v2 handles that. To replace an old bundle, use *New
Version* on the same dataset. Never make it public, and never attach it to a public notebook.

## 3. Open the notebook

Kaggle → *Code* → *New Notebook* → *File* → *Import Notebook* → upload the `.ipynb`. Then:

- *Settings → Accelerator*: **GPU T4 x2** or GPU T4 (only `cuda:0` is used).
- *Settings → Internet*: **On** (only to download the Apache-2.0 models; no token needed).
- *Input → Add Input → Your Datasets*: the bundle dataset.
- Keep the notebook **Private**.
- Edit `RUN` in the first cell, for example `["qwen3-1.7b"]`.

On **Colab**, upload the zip to `/content/` or mount Drive (the zip or extracted folder may be
anywhere under `MyDrive`), and choose a GPU runtime.

## 4. Run, and recover from interruptions

Run all cells in order. If the package cell installs something, restart the kernel and run
again from the top. Use `MAX_REQUESTS = 12` for a quick pass, but note that the first 12 requests
are **not representative**: they contain none of the 8-evidence-item requests (evidence §5.2).

- **Kernel crash or restart:** run all cells again. The run cell prints how many requests are
  already done for each candidate and continues from there.
- **Session ended (`/kaggle/working` is gone):** if you downloaded `raw-<sha>-<candidate>.jsonl`
  earlier, upload it as another **private** dataset and add it as an input. The notebook
  imports rows that match this bundle, revision, prompt version and token limit, and skips
  them. This import path has **not** yet been exercised on Kaggle.
- **Kaggle "Save Version → Save & Run All"** runs the whole notebook again in the background
  and keeps `/kaggle/working` as that version's output. It spends GPU quota again. It is the
  way to make outputs persist without staying in the session.

### Running the labelled dev benchmark (one candidate per session is fine)

1. Upload `ideaxis-m10-dev-labelled-bundle.zip` as a **new private dataset** (not a new version
   of the unlabelled one: the notebook names its raw files by the bundle hash, so old and new
   rows never mix).
2. Import the notebook, GPU T4, Internet on, add that dataset as input, keep the notebook private.
3. Set `RUN = ["qwen3-1.7b"]` and run all cells; save the output; then repeat with
   `RUN = ["qwen2.5-1.5b-instruct"]` (or run both in one session). Leave `MAX_REQUESTS = None`:
   all **47** requests must run, because the 8-evidence requests are not in the first 12.
4. The first cells print `human targets on 47 request(s)`. If it prints another number, stop:
   the wrong bundle is attached.
5. The last cell prints, per candidate, and saves in `results-<stamp>.json`:
   - **Schema compliance** (valid JSON, schema valid, checks pass): of all 47 requests.
   - **Evidence grounding**: real-id share of cited ids (denominator printed) and the share of
     parseable rows citing an unsupplied id.
   - **Latency** p50 and p95 over the rows that were timed, and peak GPU and CPU memory.
   - **Numeric score**, over the **41** requests where the human gave a score: how many got a
     schema-valid score, how many the model abstained on, how many gave no usable output; **MAE**
     and mean signed error over the scored rows (denominator printed); **within one point**
     both over the scored rows and over all 41 (so an abstention or a parse failure counts
     against the model in the second figure).
   - **Abstention**, kept apart: agreement over the **readable** rows (unreadable outputs are
     counted and excluded, and printed); how many of the **6** human abstentions the model
     matched; how many of the 41 human-scored rows it abstained on.
6. Download `results-<stamp>.json` (aggregates only; may be committed under `evidence/m10/`)
   and each `raw-<sha>-<candidate>.jsonl` (**private**, keep under `E:/ideaxis-artifacts/m10/`).

Read the result as agreement with a **provisional, non-blind, human-reviewed reference**. With
41 scored and 6 abstention rows from 12 ideas it can rank two models roughly. It cannot establish
accuracy. Report both candidates' numbers with their denominators and no more.

## 5. Bring results back

As soon as a candidate finishes, download from the Output panel (or the file browser under
`/kaggle/working/m10-results/`):

- `results-<stamp>.json` (also inside `m10-benchmark-<stamp>.zip`): aggregates, versions,
  pins and memory only. It may be committed under `evidence/m10/`.
- `raw-<sha>-<candidate>.jsonl`: model outputs that quote evidence. Keep it in
  `E:/ideaxis-artifacts/m10/` and **do not commit it**. Re-analyse it locally with:

```
python -m scripts.m10_benchmark_report --raw <raw.jsonl> --bundle <bundle.zip or folder> \
    --source results-<stamp>.json --out evidence/m10/benchmark-<stamp>-analysis.json
```

Add the numbers to [model selection](model-selection.md) and the evidence file, with the date,
the GPU and who ran it.
