# Batch 5B runbook: provider check, teacher generation and Kaggle fine-tuning

**Status 2026-12-05.** Everything here is implemented and tested **offline**. No provider account, key, quota or price has
been verified, no teacher draft exists, and no GPU run has happened. Anything marked **VERIFY** is a fact you must read
from the provider's own pages; do not trust a number in this repository. Rafay's approval of D1 to D11 is as Momin reported
it, not signed. D11 (deployment wiring) is Rafay's and is not part of this runbook.

Run every command from the repository root with the project interpreter (`.venv\Scripts\python.exe`). PowerShell syntax.
Private files go under `E:\ideaxis-artifacts\m10t\` and never into Git.

## 1. Provider verification (you do this; about 30 minutes)

1. **Account.** Create the account at the provider's console (Groq: `console.groq.com`). One person owns it. Use a
   password manager and two-factor authentication.
2. **Model.** In the model list, **VERIFY** that `openai/gpt-oss-20b` is available to your account and copy its exact id.
   If the id differs, use that id below. Note whether the model supports structured outputs with `strict` JSON schema, and
   whether it is listed as a reasoning model.
3. **Terms.** Read the provider's terms of service, privacy policy and acceptable-use policy. **VERIFY** three things and
   write the answers in `evidence/batch-5b-provider.md` (create it; no keys, no screenshots of keys):
   - may you send the public text excerpts the knowledge base holds (Hacker News, GitHub, DEV.to) as prompt input;
   - may you use the model's outputs to train another model (fine-tuning data), and does the licence of the model impose
     any condition on that use;
   - what the provider stores and for how long by default.
   If any answer is no or unclear, **stop**. The alternative is the private Qwen3-14B teacher on Kaggle (decision D2), which
   needs a different runner and is not built.
4. **Zero Data Retention.** In the console's data controls, **VERIFY** whether ZDR is available to your account tier, switch it
   on, and record the date and the setting in `evidence/batch-5b-provider.md`. If it is not available, record that and decide
   with Rafay whether to continue; the runner's `--zdr-confirmed` flag is an attestation, so only pass it when it is true.
5. **Quotas and prices.** On the limits page, **VERIFY** the requests per minute, requests per day and tokens per day for the
   model, and the price per million input and output tokens. Write them down with the date. The runner needs three
   numbers: `--rpm`, `--daily-tokens` and the two prices.
6. **API key.** Create a key named `ideaxis-teacher`, set an expiry if the console allows it, and a spend limit (decision
   D4 suggested a small cap, for example USD 5). **Never** type the key into a file, a chat, a commit message or this
   repository. It lives only in the process that starts M5 (step 2.1).

## 2. One synthetic compatibility call (needs your go-ahead)

All hosted calls go through M5, the only service allowed to reach the internet.

2.1 Start M5 with the provider settings in **one PowerShell window**, so the key exists only there:

```powershell
$key = Read-Host "Provider API key" -AsSecureString
$env:IDEAXIS_TOOLS_INFERENCE_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($key))
$env:IDEAXIS_TOOLS_INTERNAL_TOKEN = -join ((48..57 + 97..122) | Get-Random -Count 36 | % { [char]$_ })
$env:IDEAXIS_TOOLS_INFERENCE_BASE_URL = "https://api.groq.com/openai/v1"      # VERIFY on the provider's docs
$env:IDEAXIS_TOOLS_INFERENCE_MODEL = "openai/gpt-oss-20b"                     # the id you verified
$env:IDEAXIS_TOOLS_INFERENCE_REASONING_EFFORT = "low"
$env:IDEAXIS_TOOLS_INFERENCE_TOKEN_PARAM = "max_completion_tokens"            # use max_tokens if the docs say so
$env:IDEAXIS_TOOLS_INFERENCE_MAX_TOKENS = "4000"
$env:IDEAXIS_TOOLS_INFERENCE_PRICE_IN_PER_MTOK = "<input price you verified>"
$env:IDEAXIS_TOOLS_INFERENCE_PRICE_OUT_PER_MTOK = "<output price you verified>"
$env:IDEAXIS_TOOLS_INFERENCE_DAILY_REQUESTS = "<your verified daily request limit>"
.venv\Scripts\python.exe -m uvicorn services.tools.main:create_app --factory --host 127.0.0.1 --port 8005
```

2.2 In a **second** window (the token must be the same value; print it from the first window with
`$env:IDEAXIS_TOOLS_INTERNAL_TOKEN` and paste it only into this session):

```powershell
$env:IDEAXIS_TOOLS_INTERNAL_TOKEN = "<same token>"
.venv\Scripts\python.exe -m scripts.m10t_teacher compat --live --provider-terms-reviewed --zdr-confirmed
```

It sends **one invented request** (no real data) and prints validity, tokens and cost, never the model's text. Read the result:
`passes_all_checks: true` means the provider honours the schema well enough. `empty_reply: true` means the reasoning model
spent its whole budget thinking: raise `IDEAXIS_TOOLS_INFERENCE_MAX_TOKENS` and `--max-output-tokens`, keep effort `low`,
and run it again. If it fails on the schema (strict mode rejecting `maxItems` or `minimum`), set
`IDEAXIS_TOOLS_INFERENCE_STRICT_SCHEMA=false`, restart M5 and repeat. Do not go on until it passes.

## 3. The 47-request development pilot (needs your go-ahead; real evidence leaves the machine)

The pilot measures the teacher against the 47 provisional human references before anything else is trusted. The requests
are the labelled dev bundle's.

```powershell
# extract the requests from the private labelled bundle
Expand-Archive E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip E:\ideaxis-artifacts\m10t\dev-bundle -Force
Copy-Item E:\ideaxis-artifacts\m10t\dev-bundle\data\requests.jsonl E:\ideaxis-artifacts\m10t\pilot-requests.jsonl

.venv\Scripts\python.exe -m scripts.m10t_teacher plan E:\ideaxis-artifacts\m10t\pilot-requests.jsonl `
    --price-in <in> --price-out <out> --daily-tokens <limit> --rpm <limit>
.venv\Scripts\python.exe -m scripts.m10t_teacher run E:\ideaxis-artifacts\m10t\pilot-requests.jsonl `
    --store E:\ideaxis-artifacts\m10t\pilot --live --provider-terms-reviewed --zdr-confirmed `
    --rpm <limit> --daily-tokens <limit> --max-cost-usd 1 --max-output-tokens 4000
.venv\Scripts\python.exe -m scripts.m10t_teacher report --store E:\ideaxis-artifacts\m10t\pilot
.venv\Scripts\python.exe -m scripts.m10t_teacher benchmark-raw E:\ideaxis-artifacts\m10t\pilot-requests.jsonl `
    --store E:\ideaxis-artifacts\m10t\pilot --candidate teacher-gpt-oss-20b `
    --out E:\ideaxis-artifacts\m10t\pilot-raw.jsonl
```

The pilot requests were built under prompt v2 but the teacher answers under **v3**, so its rows carry `m10-prompt@v3`; the
compare tool will refuse to put them beside the v2 results (that is intended). Score the teacher alone:
`python -m scripts.m10_benchmark_report --raw E:\ideaxis-artifacts\m10t\pilot-raw.jsonl --bundle E:\ideaxis-artifacts\m10\dev\ideaxis-m10-dev-labelled-bundle.zip --source <any results json> --out evidence/m10/teacher-pilot-analysis.json`.
Decide together whether the teacher is good enough (valid share, real-id share, MAE against the reference and the
constant-guess floor) **before** the full run. The reference is provisional and non-blind, so this is a sanity check, not proof.

> **Free-tier pacing (verified quotas, 2026-12-05: 30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD).** The runner enforces
> requests per minute and a daily token budget, not tokens per minute. At about 2,100 tokens a request (estimate), use
> `--rpm 3` so the 8,000 TPM limit is not hit, `--daily-tokens 190000` for headroom, and a smaller `--max-output-tokens`
> (for example 1500) once the pilot shows real output sizes. Whether Groq counts the reserved output cap toward TPM is
> **unverified**. The full set needs about 6 days of daily quota; resume by repeating the same `run`.

## 4. Full dataset generation (needs your go-ahead after the pilot)

```powershell
.venv\Scripts\python.exe -m scripts.m10t_requests check E:\ideaxis-artifacts\m10t\ideas.json `
    --protect E:\ideaxis-artifacts\golden\golden.json --protect eval\m10\dev-ideas.json --protect eval\m10\probe-ideas.json
.venv\Scripts\python.exe -m scripts.m10t_requests coverage E:\ideaxis-artifacts\m10t\requests.jsonl
.venv\Scripts\python.exe -m scripts.m10t_teacher plan E:\ideaxis-artifacts\m10t\requests.jsonl --price-in <in> --price-out <out> --daily-tokens <limit> --rpm <limit>
.venv\Scripts\python.exe -m scripts.m10t_teacher run E:\ideaxis-artifacts\m10t\requests.jsonl `
    --store E:\ideaxis-artifacts\m10t\teacher --live --provider-terms-reviewed --zdr-confirmed `
    --rpm <limit> --daily-tokens <limit> --max-cost-usd <cap> --max-output-tokens 4000
```

**Resume after any interruption** (closed laptop, quota stop, network loss): run the same `run` command again with the same
`--store`. Finished requests are skipped; a half-written line is redone. A run stopped by `daily_token_budget_reached`
continues the next UTC day. A stop reason of `provider_refused` or `too_many_consecutive_failures` needs a look at M5 first.
`report` shows accepted, rejected, calls, tokens, cost and the top rejection reasons at any time.

Then, offline:

```powershell
.venv\Scripts\python.exe -m scripts.m10t_teacher assemble E:\ideaxis-artifacts\m10t\requests.jsonl --store E:\ideaxis-artifacts\m10t\teacher --out E:\ideaxis-artifacts\m10t\examples.jsonl
.venv\Scripts\python.exe -m scripts.m10t_dataset split E:\ideaxis-artifacts\m10t\examples.jsonl `
    --golden E:\ideaxis-artifacts\golden\golden.json --exclude eval\m10\dev-ideas.json --exclude eval\m10\probe-ideas.json `
    --dev-share 0.1 --test-share 0.1 --out E:\ideaxis-artifacts\m10t\split.jsonl
.venv\Scripts\python.exe -m scripts.m10t_dataset coverage E:\ideaxis-artifacts\m10t\split.jsonl --targets
.venv\Scripts\python.exe -m scripts.m10t_dataset review-sheet E:\ideaxis-artifacts\m10t\split.jsonl --count 60 `
    --between momin rafay --out E:\ideaxis-artifacts\m10t\review.csv
```

Each of you fills only the reviewer columns of your own sheet (about 30 rows). Then:

```powershell
.venv\Scripts\python.exe -m scripts.m10t_dataset apply-review E:\ideaxis-artifacts\m10t\split.jsonl `
    E:\ideaxis-artifacts\m10t\review-momin.csv E:\ideaxis-artifacts\m10t\review-rafay.csv --out E:\ideaxis-artifacts\m10t\reviewed.jsonl
.venv\Scripts\python.exe -m scripts.m10t_dataset export E:\ideaxis-artifacts\m10t\reviewed.jsonl --split train --out E:\ideaxis-artifacts\m10t\train.chat.jsonl
.venv\Scripts\python.exe -m scripts.m10t_dataset export E:\ideaxis-artifacts\m10t\reviewed.jsonl --split dev --out E:\ideaxis-artifacts\m10t\dev.chat.jsonl
.venv\Scripts\python.exe -m scripts.m10t_dataset verify-clean E:\ideaxis-artifacts\m10t\reviewed.jsonl `
    --golden E:\ideaxis-artifacts\golden\golden.json --exclude eval\m10\dev-ideas.json --exclude eval\m10\probe-ideas.json `
    --out E:\ideaxis-artifacts\m10t\verify-clean.json
```

Rejected rows are dropped, corrected rows replace the draft, and only the `train` split trains. The human-checked rows of the
`test` split are the evaluation set. To publish the dataset, dehydrate it:
`python -m scripts.m10t_dehydrate dehydrate <rows> --out eval/m10t/<name>.jsonl`, then `verify`.

## 5. Kaggle fine-tuning (needs your GPU quota; Momin present)

1. **Bundle.** `.venv\Scripts\python.exe -m scripts.m10t_train_bundle train --train E:\ideaxis-artifacts\m10t\train.chat.jsonl --dev E:\ideaxis-artifacts\m10t\dev.chat.jsonl --clean-report E:\ideaxis-artifacts\m10t\verify-clean.json --out E:\ideaxis-artifacts\m10t\bundles`
   It refuses unless the protected-idea check reported zero leaks. Build from a clean, committed tree.
2. **Dataset.** Kaggle > Datasets > New Dataset > upload `ideaxis-m10-train-bundle.zip`, **Visibility: Private**.
3. **Notebook.** Code > New Notebook > File > Import Notebook > `jobs/m10/kaggle_m10_finetune.ipynb`. Settings: Accelerator
   **GPU T4**, Internet **On** (downloads Apache-2.0 Qwen3-1.7B and training libraries), Persistence **Files only**, notebook
   **Private**. Add the dataset as input.
4. **Run all cells.** If the package cell installs something it tells you to restart the kernel; do, and run again from the top.
   It asserts the real tokenizer and the loss mask before training; **if an assertion fails, stop and report it**.
5. **Interruptions.** Checkpoints are written every 50 steps to `/kaggle/working/m10-ft/checkpoints`. If the session ends, use
   Save Version (Save & Run All) next time, or download the newest `checkpoint-N` folder, upload it as a private dataset,
   attach it and run again: the notebook copies the newest complete checkpoint in and resumes.
6. **Outputs.** Download `training_record.json` (aggregates only; may be committed under `evidence/m10/`, with the GPU name,
   runtime, loss curves, peak memory, library versions, dataset hashes and which mode ran) and `ideaxis-m10-adapter-*.zip`
   (**private**, under `E:\ideaxis-artifacts\m10t\adapters\`). Do not trust the numbers until you have seen them in that file.
7. **Evaluate like for like.** Build the evaluation bundle from the human-checked test examples
   (`m10t_train_bundle eval ... --prompt-version m10-prompt@v3`), upload it as another private dataset together with the adapter,
   and run `jobs/m10/kaggle_m10_benchmark.ipynb` with `RUN = ["qwen3-1.7b", "qwen3-1.7b-ft"]`. Add the hosted teacher with
   `m10t_teacher benchmark-raw`. Compare with `m10_benchmark_compare`. Only after that is a claim about improvement allowed, and
   the golden holdout stays untouched until a final, agreed evaluation.

## 6. Stop conditions

Stop and ask if: the terms do not allow the use in step 1.3; ZDR is unavailable and Rafay and you disagree on continuing; the
compatibility call is empty or schema-rejected twice; the pilot teacher is no better than always guessing 3; spend or token caps
trip earlier than the plan said; a leakage report is not empty; or any notebook assertion fails.

## 7. Several teachers, one dataset

Each teacher model gets its own store and its own M5 start (`IDEAXIS_TOOLS_INFERENCE_MODEL` names the model; verify that it
supports strict structured output and read its own quota on the Limits page). Run `m10t_teacher run` with a different
`--store` per model, then merge in priority order:

```powershell
.venv\Scripts\python.exe -m scripts.m10t_merge --requests E:\ideaxis-artifacts\m10t\permitted-requests.jsonl `
    --store groq-gpt-oss-20b=E:\ideaxis-artifacts\m10t\teacher `
    --store groq-<other>=E:\ideaxis-artifacts\m10t\teacher-<other> `
    --out E:\ideaxis-artifacts\m10t\examples-merged.jsonl
```

One accepted draft per `request_key` is kept (the first store listed that has one); later duplicates are counted and dropped,
and every row keeps its teacher model and time. Then run `m10t_dataset split` and `verify-clean` on the merged file.

## 8. Course requirement on the data source (checked 2026-12-05 against the local PDFs)

Project_Guide §6.1 asks for "at least 300 (idea, evidence, dimension) examples **from your knowledge base**, covering all six
dimensions and all score levels", and Project.pdf asks for at least 300 training examples with at least 60 checked by hand.
Examples built on invented evidence are not knowledge-base examples, so they cannot stand in for the 300. They could only
supplement them, labelled synthetic. The 96 accepted no-evidence drafts cover two dimensions only. The knowledge-base
examples need real excerpts to leave the machine, which is the open Q1 decision.

