# Hosted fallback and teacher: Groq gpt-oss-20b and a private Kaggle teacher (research, 2026-12-04)

**Status** · Research only. **No account was created, no key exists, no request was sent, and no
evidence or user data left this machine.** Everything below comes from reading provider
documentation and from reading IdeAxis code. Each fact is marked **[docs]** (read on the provider's
own page on 2026-12-04), **[third party]** (a tracker, forum or blog: weaker), **[code]** (read in
this repository) or **[unverified]** (needs a live check). Terms and prices change: re-read the
pages before enabling. The decision belongs to Momin and Rafay and goes into
[ADR 007 §6](../decisions/007-scoring-agents-and-model-inference.md).

## 1. Groq `openai/gpt-oss-20b` as teacher and hosted fallback

| Question | Finding |
| --- | --- |
| Available now? | Yes. **[docs]** Groq lists it under *Production* models (context 131,072; max output 65,536). It is a **reasoning** model. |
| Licence | **[docs]** The weights are Apache-2.0 (Hugging Face model card). Using Groq's service is governed separately by Groq's terms and acceptable-use policy (`console.groq.com/docs/legal/ai-policy`), **not read yet**. |
| Price | **[third party]** $0.075 per million input and $0.30 per million output tokens (an October 2026 overview citing Groq's model docs; an August 2026 tracker agrees). Groq's launch post said $0.10 and $0.50. Groq's pricing page showed no per-model prices when fetched. **[unverified]** Even at the higher figures, about 400 drafts of roughly 1.5k input and 0.6k output tokens cost well under $1. |
| Rate limits | **[docs]** The rate-limits page says its table shows the *Developer* plan base limits: gpt-oss-20b **30 requests/min, 1K requests/day, 8K tokens/min, 200K tokens/day**. **[third party]** A summary lists the same figures for the free plan on the sibling 120B model. **[unverified]** Read the exact free-plan figures at `console.groq.com/settings/limits` after signing up. Exceeding a limit returns HTTP 429, not a charge. |
| Is a free account enough? | **Fallback: yes** (rare calls, M5 daily cap). **Teacher: workable but slow.** If the 200K tokens/day figure holds and a call costs about 2k tokens, that is about 100 calls a day, so 400 drafts take **4 days or more**, plus retries. That is an estimate. Upgrading needs a payment method **[docs]**, costs cents, and must **not** be done without your approval. A card is not needed to start **[third party]**. |
| Structured output | **[docs]** `openai/gpt-oss-20b` appears in Groq's *strict mode* table (constrained decoding, `strict: true`), although another table on the same page says "Limited (GPT-OSS 20B, 120B)". Strict mode needs every property in `required` and `additionalProperties: false` (our M10 schema already does this) and allows `enum`, `anyOf` and `["string","null"]` type unions. Streaming and tool use are not supported with it. **The page lists no supported keywords:** `minimum`/`maximum`, `maxItems`, `uniqueItems` and `minLength`/`maxLength` are all **[unverified]**. A community post reports the schema being ignored on the 120B model. M10 re-validates every output with `check_judgment`, so an ignored keyword is caught, and a rejected one fails with `upstream_error`. **One live compatibility call is required before enabling.** |
| Zero data retention | **[docs]** "By default, Groq does not retain customer data for inference requests"; inputs and outputs may be logged only for troubleshooting or abuse investigation, for up to 30 days. "All customers may enable Zero Data Retention (ZDR) in Data Controls settings" (`console.groq.com/settings/data-controls`). No plan requirement is stated, so a **free account appears eligible** **[unverified in the console]**. ZDR disables Batch and Fine-tuning only (we use neither). **The page says nothing about model training or human review:** Groq's privacy policy and terms must be read before any evidence is sent. |

### Compatibility gaps found in our own code (to fix before enabling)

M5's route is `services/tools/inference.py`. **[code]**

1. **Reasoning control is missing.** M5 sends `model`, `messages`, `max_tokens`, `temperature: 0` and
   `response_format`. It cannot send Groq's `reasoning_effort`. Groq documents it for the gpt-oss
   models **[docs]**. **[third party]** Several reports describe empty replies when reasoning uses up the token
   budget. M5's `inference_max_tokens` defaults to 600. A small, tested change is needed: an optional
   `reasoning_effort` setting (use `low`) and a larger cap (about 1500).
2. **`max_tokens` against `max_completion_tokens`.** Groq's current parameter name for the cap
   is `max_completion_tokens`. Whether `max_tokens` is still accepted is **[unverified]**.
3. **No deployment wiring.** None of the `IDEAXIS_TOOLS_INFERENCE_*` variables appear in Compose or any
   Kubernetes manifest (only `INTERNAL_TOKEN` and `GITHUB_TOKEN` do). Enabling needs ConfigMap
   entries and an optional `secretKeyRef` for the key.
4. The M10 `k8s-scoring` overlay sets the fallback to `none`. Enabling it is a config change.

### How M5 controls hosted access and keeps the key private **[code]**

- Disabled (`503 hosted_inference_disabled`) until an operator sets a base URL, a model **and** a key.
- Only a plain `https://` URL with a **host name** is accepted (no IP literal, userinfo or query).
  DNS must resolve only to public addresses, redirects are refused, and a response above 200 KB is rejected.
- A daily request cap (default 200, configurable) and cost computed from configured prices.
- The key lives only in M5 as `IDEAXIS_TOOLS_INFERENCE_API_KEY` (a pydantic `SecretStr`). M10
  never sees it and cannot pick the host. Prompts and completions are not logged.
- Only M5 has an internet route (NetworkPolicy), so no other workload can reach Groq even by mistake.
- **Keeping it out of Git:** `.env` and `*.key` are git-ignored. In Kubernetes, create the Secret
  by hand with `kubectl --context ideaxis create secret generic ... --from-literal=...` typed at
  your own terminal, never from a file in the repository. Never paste the key into a chat, an
  issue, a PR, the AI log or a notebook.

### What would leave the machine

M10 sends the rendered prompt: the idea text, the profile (skills, hours, weeks, team size,
compute, goal, interests; **not** the user id or email), computed numbers and the public evidence
quotes. For **teacher drafts** the data would be developer-written or AI-drafted ideas plus public
third-party excerpts, **no user data**. For the **live fallback** it would be a real user's idea.
Sending third-party excerpts to any provider needs your approval and a check of their terms.

### Running the teacher through M5 (recommended design, not built)

Run M5 on a developer machine with the provider settings in environment variables, and have a
teacher script call `POST /internal/inference` on it. The same host, redirect, quota, cost and
logging controls then apply to the offline pipeline, and the key never enters the script. The
script (to build after approval) would add the M10 schema, validate with `check_judgment`, retry
once, and write `teacher_draft` examples with the provider, model and time. It must raise M5's
daily cap above the 200 default for the run.

### Measure the teacher before trusting it

After the 12 dev ideas are human-labelled, a **pilot** can run the candidate teacher on just
those 12 ideas (47 requests) and compute its MAE and within-1 against the human labels, exactly
like the student candidates. That tells you whether its drafts are worth human-checking, before
the 360-example run. The pilot sends dev evidence to the provider, so it needs the same approval.

## 2. Private open-weight teacher on Kaggle (alternative)

| Question | Finding |
| --- | --- |
| Data | Nothing goes to a new party. You already upload the private bundle to a private Kaggle dataset; the same applies here. Kaggle's terms on generating synthetic training data were **not found** **[unverified]**: read them first. |
| Candidate A: `Qwen/Qwen3-14B` (Apache-2.0) | Fits one T4 in 4-bit (bitsandbytes), about 9-10 GB **[unverified, our estimate]**. Same non-thinking chat template as the benchmark. Needs `bitsandbytes`, installed in the notebook only. |
| Candidate B: `gpt-oss-20b` MXFP4 GGUF on llama.cpp | A community MXFP4 GGUF is 12.8 GB **[third party]**, so it is tight on a 15 GB T4 with a context of 8k. How its reasoning format interacts with a JSON grammar is **[unverified]**. Not recommended first. |
| Time | **Unmeasured.** Qwen3-1.7B took a median 10.6 s per request on the T4. A 14B model in 4-bit is several times slower per token, so a rough extrapolation is **4-10 h** for 400 drafts. That fits Kaggle's weekly GPU quota (about 30 h, shown in your account **[third party]**) but needs the resumable notebook design, because one session is limited to about 9-12 h **[sources disagree]**. |
| Quality | Plausibly comparable to a 20B reasoning model on a rubric task, and far better than the 1.7B student. **Unmeasured:** use the same dev-set pilot. |
| Guide wording | Guide §6.1 says to draft with "a hosted model". Record an open-weight teacher as a **deviation** with the reason (privacy, cost) in the report. |

## 3. Other providers (short)

| Provider | Verdict |
| --- | --- |
| Gemini API, unpaid | Not for real user ideas: unpaid use may be used to improve Google products **[docs]**. Paid (billing enabled) is excluded from that. The OpenAI-compatible layer's schema support is reported inconsistent **[third party]**. |
| Mistral, Experiment plan | Requests may be used for training unless an opt-out is set **[docs]**; strict `json_schema` support not verified. |
| OpenRouter free models | Adds a second party, and about half of the free models are reported to run on providers that may train on prompts **[third party]**. |
| Cerebras | Strict `json_schema` is documented **[docs]**. Retention terms were not found, and its free tier status is unclear. |
| GitHub Models | Free and rate-limited for prototyping; data terms and endpoint compatibility not verified. |

## 4. Recommendation (for you to decide)

1. **Hosted fallback:** Groq `openai/gpt-oss-20b` with **ZDR switched on**, after (a) reading Groq's
   privacy policy and terms, (b) the `reasoning_effort` change above, and (c) one live schema call
   through M5, recorded. A free account is enough for the fallback.
2. **Teacher:** start from your **data decision**:
   - If public excerpts may go to Groq: the Groq teacher through local M5, after the pilot on the 12 dev ideas. Accept about 4 days of free-tier quota, or approve a paid Developer plan for a few cents.
   - If they may not: the Kaggle Qwen3-14B teacher, with the same pilot, recorded as a deviation.
3. Whichever you choose, update ADR 007 §6 with the provider, the terms read (link and date), where the key lives, the price and the daily cap.

## Sources (read 2026-12-04)

- Groq (docs): [your data](https://console.groq.com/docs/your-data), [rate limits](https://console.groq.com/docs/rate-limits), [structured outputs](https://console.groq.com/docs/structured-outputs), [gpt-oss-20b](https://console.groq.com/docs/model/openai/gpt-oss-20b), [models](https://console.groq.com/docs/models), [reasoning](https://console.groq.com/docs/reasoning), [billing FAQs](https://console.groq.com/docs/billing-faqs)
- Groq (third party): [community: structured outputs ignored](https://community.groq.com/t/structured-outputs-ignored-by-openai-gpt-oss-120b/687), [price overview](https://www.morphllm.com/groq-pricing), [launch post](https://groq.com/blog/day-zero-support-for-openai-open-models)
- Model: [openai/gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b), [ggml-org GGUF](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF)
- Gemini: [data logging and sharing](https://ai.google.dev/gemini-api/docs/logs-policy), [forum](https://discuss.ai.google.dev/t/structured-output-not-working-via-the-openai-compatible-layer/108341)
- Mistral: [training on API data](https://help.mistral.ai/en/articles/347617-do-you-use-my-user-data-to-train-your-artificial-intelligence-models), [opt-out](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training)
- OpenRouter: [privacy and logging](https://openrouter.ai/docs/guides/features/privacy-and-logging), [free-model analysis](https://www.truefoundry.com/blog/openrouter-free-models-whats-actually-free-and-what-it-costs-you)
- Cerebras: [structured outputs](https://inference-docs.cerebras.ai/capabilities/structured-outputs). GitHub Models: [docs](https://docs.github.com/en/github-models/use-github-models/prototyping-with-ai-models)
