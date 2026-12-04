# Batch 5B: decisions needed before teacher drafts and training

**Status 2026-12-05.** Qwen3-1.7B is the base model (decided; see [model selection](../architecture/model-selection.md)).
**Nothing below has started.** No provider account, key, external call, teacher draft or training run exists, and the
AI wrote no label. Research behind it: [hosted provider options](../architecture/hosted-provider-options.md) and the
[dataset plan](../architecture/m10t-dataset.md).

## Status update 2026-12-05 (later)

Momin reported that **Rafay approved D1 to D11**, the golden reference verdicts including g02 and g14, and the
profile-based feasibility representation (an empty evidence list with `basis: "profile"`). That approval is reported, not
signed. What exists now: D1 and D6 implemented; D2, D4, D5, D7, D9, D10 supported by the pipeline and notebook but
**nothing has run**; **D3, D4 and D5 still need a person to read the provider's terms, create the account and switch Zero
Data Retention on before the first live call** (the runner refuses without `--provider-terms-reviewed` and
`--zdr-confirmed`); D8 is implemented (dehydrated requests and ideas in `eval/m10t/`, exact rehydration); D11 (Rafay's deployment wiring) is **not implemented** and stays with Rafay. Live steps: [runbook](batch-5b-runbook.md). Details:
[M10 prompt v3, teacher pipeline and fine-tuning](../architecture/m10-finetune.md).

## 0. D1 (was: proposed by Momin 2026-12-05, pending Rafay; now approved and implemented)

Score normally when relevant evidence supports the assessment; weak but relevant evidence can support a low score with
reduced confidence; ignore irrelevant evidence; abstain on evidence-dependent dimensions when no relevant, informative
evidence exists; feasibility may be scored from the profile (skills, hours, team size, compute) without market evidence,
with stated uncertainty; keep legal and safety risks without inventing ids or legal claims; the M11 evidence gate and the
other hard gates are unchanged; missing evidence is never proof of low demand or high competition. Draft wording,
13 scenarios and the companion changes it needs (validator and the `DimensionScore` contract) are in the
[prompt v3 draft](../architecture/m10-prompt-v3-draft.md). **D2 to D11 stay open.**

## 1. Decisions, with a recommendation for each

| # | Decision | Why it blocks | Recommendation | Who |
| --- | --- | --- | --- | --- |
| D1 | **What the scorer should do when evidence is missing or only indirect.** The dev benchmark showed a mismatch: the prompt says "abstain when no supplied evidence bears on the dimension", so both models abstained on all 5 no-evidence **feasibility** requests, where the humans scored feasibility from the profile (2.5 to 4.0). And neither model abstained on the 6 requests the humans abstained on (indirect evidence). | The teacher and the training targets must encode the **intended** behaviour. Training on the wrong rule bakes it in. Changing the prompt makes `m10-prompt@v3` and the rubric text must not be bent to improve numbers. | Decide two rules in writing: (a) feasibility without evidence is scored from the profile, with a stated confidence; (b) weak or indirect evidence abstains. Then change the prompt once, before any teacher draft. | Both |
| D2 | **Teacher and hosted fallback provider.** Groq `openai/gpt-oss-20b` through M5, or a private Qwen3-14B on Kaggle. | Selects the generation route and the fallback. | Groq gpt-oss-20b for both, with Zero Data Retention on, if D3 is yes. Otherwise the Kaggle teacher for drafts and decide the fallback later. | Both |
| D3 | **May public knowledge-base excerpts leave the machine?** The cards are Hacker News, GitHub and DEV.to text with **unconfirmed redistribution terms**. A teacher draft sends 8 excerpts per request. | Privacy and licence. Sending them to a provider is a transmission to a third party. | Read Groq's privacy policy, terms and acceptable-use policy first. If you are not sure, use the Kaggle teacher (data stays in a private kernel). | Both |
| D4 | **Account and money.** Free account only, or a paid Developer plan for a few cents. Who owns the account and the key. | A free plan limit of about 200K tokens/day (unverified until you see `console.groq.com/settings/limits`) means 360 drafts take **4 days or more**. Paying needs a card. | Start free, one person owns the key (typed at their terminal, never in a file or chat), and decide the paid cap in advance (for example USD 5 total). | Owner of the account |
| D5 | **ZDR and logging.** Switch Zero Data Retention on in Data Controls before the first call, and confirm it is available to a free account. | Groq retains requests for up to 30 days for troubleshooting by default. | Switch it on, screenshot the setting for the evidence file, then call. | Account owner |
| D6 | **API compatibility.** M5's route sends `max_tokens`, `temperature 0` and strict `json_schema`. gpt-oss is a **reasoning** model. | Reasoning can use the whole token budget and return nothing; `max_tokens` against `max_completion_tokens` is unverified; the strict-schema keywords (`maxItems`, `minimum`) are undocumented for this model. | Approve a small tested M5 change (`reasoning_effort: low`, larger cap, `max_completion_tokens` if required), then **one** live call with a harmless synthetic request. Every output is still re-validated by `check_judgment`. | You approve; assistant implements |
| D7 | **Quota and caps.** M5's daily cap defaults to 200 requests. A teacher run needs more; the fallback needs very few. | A run that hits the cap stops midway. | Raise the cap for the run only, keep 200 for the deployed fallback. | Both |
| D8 | **Where the training data lives.** Project §6 asks for the data in the repository, but the evidence quotes are third-party text. | Public repository. | Commit only **dehydrated** examples (idea, profile, evidence ids, target, provenance, no quotes), plus a script that rehydrates them from a local knowledge base. | Both |
| D9 | **Who reviews the 60 examples and when.** About 30 each, 1-2 h each, after the drafts exist. | Guide §6.1 requires at least 60 human-checked examples. | Schedule it when the drafts exist; each reviewer writes their own `decision`. | Both |
| D10 | **LoRA or QLoRA.** Qwen3-1.7B in FP16 is about 3.4 GB and fits a T4 for LoRA. 4-bit QLoRA saves memory but trains against quantised weights and then merges into FP16, a small mismatch. The Project asks for "LoRA/QLoRA". | A reproducibility and quality choice. | Plain FP16 LoRA is enough for 1.7B and avoids the merge mismatch; use QLoRA if memory proves tight. Both satisfy the document. Record the choice. | Both |
| D11 | **Fallback deployment.** Compose and the `k8s-scoring` overlay carry no `IDEAXIS_TOOLS_INFERENCE_*` variables and no Secret reference; the overlay sets the fallback to `none`. | The Project requires a **logged** hosted fallback in the deployed system. | Rafay adds the ConfigMap entries and an optional `secretKeyRef`, created by hand with `kubectl --context ideaxis`. Not done. | Rafay |

## 2. The workflow, with gates (nothing runs past a gate without its approval)

| Stage | What happens | Needs first |
| --- | --- | --- |
| 0 | **Golden cases and labels exist and are exported** as an exclusion file ([golden tasks](golden-tasks.md)). Dev ideas are excluded too. | The 24 slots, 48 labels, reconciliation |
| 1 | **Decide D1** and, if the prompt changes, build `m10-prompt@v3` and re-run only the cheap checks. | D1 |
| 2 | **Write at least 75 ideas** with varied profiles (about 360 usable requests after the split), varied scores, weak, conflicting, poisoned and no-evidence cases. Humans write them or AI drafts are labelled as such. `m10t_dataset split --golden ... --exclude eval/m10/dev-ideas.json` removes near-duplicates and protected ideas. | Stage 0 |
| 3 | **Build the requests** with the real M9 agents and the local knowledge base. No external call. | Stage 2 |
| 4 | **Teacher pilot** on the 12 dev ideas only (47 requests), then **measure** it against the dev reference before trusting it. | D2 to D7 approved |
| 5 | **Teacher drafts for the whole set**, through local M5, with per-request validation, one retry, and provenance recorded. | Stage 4 passes |
| 6 | **Balance and gates:** `m10t_dataset coverage --targets` (at least 360 usable, 0 near-duplicates, at least 50 per dimension, 10% abstentions, 30 weak, 15 conflicting, 10 no-evidence, 5 poisoned). | Stage 5 |
| 7 | **Human review of at least 60** (about 30 each): `review-sheet`, then `apply-review`. These are also the evaluation set. | D9, stage 5 |
| 8 | **QLoRA or LoRA on Kaggle** (T4, FP16, no BF16), then merge, convert to GGUF, quantise to Q8_0, record the SHA-256 in `models.json` as `finetuned`. | Stages 6 and 7; a training notebook (not written) |
| 9 | **Guide §6.3 comparison:** base against tuned against hosted on the human-checked set: MAE, within-1, valid JSON, real-id share, latency, cost, and one case where tuning did not help. | Stage 8 |

**Training facts for stage 8 (from this checkpoint):** the training text must be
`prompt (with the empty think block) + answer + <|im_end|>` with the loss only on the answer; send
`enable_thinking=false` everywhere; assert the prefix property at the top of the notebook. The
benchmark input averages about 1,200 tokens and the output about 200, so a maximum length of 2,048
is enough. Install training libraries in the notebook only, never in the application requirements. Keep rank, alpha,
learning rate, epochs, seed and loss curves in the evidence file. Weights stay outside Git.

## 3. What I will not do without you

Create an account, key or paid plan; send any evidence or idea to an external API; start teacher drafts or the full
dataset; change the prompt (D1) or M5 (D6) without your approval; run training; merge the PR.
