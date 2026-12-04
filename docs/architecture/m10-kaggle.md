# Running the M10 benchmark on Kaggle (or Colab), notebook v2

Notebook: `jobs/m10/kaggle_m10_benchmark.ipynb`. It compares the shortlisted pretrained models in
FP16 on **one** T4. It does not train anything. **Run it only when Momin is present and agrees
to spend GPU quota.** Measured on 2026-12-04: 62 requests took about 7 minutes for Qwen2.5-1.5B
and about 10 minutes for Qwen3-1.7B (generation time only; model download and loading extra).
Results: [model selection](model-selection.md) and [evidence §5](../../evidence/batch-5a.md#5-kaggle-benchmark-2026-12-04).

## What changed in v2 (and why)

| Problem seen on 2026-12-04 | v2 behaviour |
| --- | --- |
| Kaggle extracted the uploaded zip, so `ideaxis-m10-bundle.zip` no longer existed and the loading cell failed (Momin patched it by hand on Kaggle). | `find_bundle()` searches `/kaggle/input` recursively for an **extracted** bundle (`data/requests.jsonl` next to `shared/`), then for a zip named `ideaxis-m10*.zip`. No dataset owner or username appears in any path. On Colab it searches `/content` and `/content/drive/MyDrive`. |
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
