# Running the M10 benchmark on Kaggle (or Colab)

Notebook: `jobs/m10/kaggle_m10_benchmark.ipynb`. It compares the two shortlisted pretrained
models in FP16 on **one** T4. It does not train anything. **Run it only when Momin is present
and agrees to spend GPU quota** (about 30 GPU-hours a week). Expect roughly 20–40 minutes for
both models on 62 requests. That figure is an estimate and has not been measured.

## 1. Build the private input bundle (on the laptop)

```
python -m scripts.m10_kaggle_bundle --out E:/ideaxis-artifacts/m10/kaggle
```

This writes `ideaxis-m10-bundle.zip`. The zip holds the 62 M10 requests that the real M9 agents
built for the 12 probe ideas in `eval/m10/probe-ideas.json`, using local snapshot evidence. It
also holds the minimal IdeAxis source the notebook imports. It contains **third-party
excerpts**, so it must stay private.

## 2. Upload it as a PRIVATE Kaggle dataset

Kaggle → *Datasets* → *New Dataset* → upload the zip, title `ideaxis-m10-bundle`. Set
**Visibility: Private**, then *Create*. Never make it public, and never attach it to a public
notebook.

## 3. Open the notebook

Kaggle → *Code* → *New Notebook* → *File* → *Import Notebook* → upload
`kaggle_m10_benchmark.ipynb`. Then set:

- *Settings → Accelerator*: **GPU T4 x2** (the notebook uses `cuda:0` only) or GPU T4.
- *Settings → Internet*: **On** (only to download the two Apache-2.0 models from Hugging Face; no
  token is needed).
- *Input → Add Input → Your Datasets*: `ideaxis-m10-bundle`.
- Keep the notebook **Private**.

On **Colab**, upload the zip to `/content/` (or mount Drive) and choose a GPU runtime. The
notebook finds the bundle in either place.

## 4. Run

Run all cells in order. If step 3–4 installs a package, restart the kernel and run again. Use
`MAX_REQUESTS = 12` for a quick pass first. Model files are cached in `/kaggle/tmp/hf`, so
re-running the cells in the same session does not download them again.

## 5. Bring results back

From the *Output* panel, download:

- `m10-benchmark-<stamp>.zip` → `results-<stamp>.json`. This file holds only aggregates,
  versions and pins, so it may be committed under `evidence/`.
- `raw-<stamp>.jsonl`. It holds model outputs that quote evidence, so keep it in
  `E:/ideaxis-artifacts/m10/kaggle/` and **do not commit it**.

Add the numbers to [model selection](model-selection.md) and the evidence file, with the date,
the GPU and who ran it.
