# Hosted fallback and teacher provider: options (research, 2026-12-04)

**Status** · Research only. **No provider is chosen, no account was created, no key exists and no
request was sent.** Facts below come from a web search of provider documentation and community
reports on 2026-12-04. They were **not** checked with a live call, and terms change: re-read the
linked pages before enabling anything. The decision belongs to Momin and Rafay and goes into
[ADR 007 §6](../decisions/007-scoring-agents-and-model-inference.md).

## What IdeAxis needs

| Need | Why |
| --- | --- |
| An OpenAI-compatible `POST /chat/completions` over HTTPS | M5 `/internal/inference` speaks only that (`services/tools/inference.py`). |
| `response_format: {type: json_schema, strict: true}` | M5 sends the M10 schema strictly. The schema uses `enum` (including `null`), type unions with `null`, `minimum`/`maximum`, `maxItems`, `uniqueItems` and `minLength`/`maxLength`. Several strict modes reject some of these keywords, so **one live compatibility call is required** before enabling. A provider that rejects them would need a provider-specific schema adaptation in M5. That is not implemented. |
| Free or very cheap at our volume | Fallback: rare calls (daily cap 200). Teacher drafts: about 360 calls × ~1.4k input + ~250 output tokens ≈ 0.6M tokens in total. |
| Data terms that allow user idea text | The fallback sends a real user's idea, profile and public evidence excerpts. A provider that trains on, or has people review, free-tier inputs is not acceptable for that without consent. |
| Access only through M5 | Already enforced: one configured HTTPS host, key in a Secret, public-IP and redirect checks, quota, cost. No change is needed for any option below. |

## Options

| Provider (free path) | Structured output | Data use on the free path | Notes |
| --- | --- | --- | --- |
| **Groq** (free tier, no card) | `json_schema`. Strict, constrained decoding only on `openai/gpt-oss-20b` and `-120b` per Groq docs. Other models are best effort. Users report occasional `json_validate_failed`, and one reports the schema being ignored. | Docs: no retention of inference data by default. Logs, when kept, are held up to 30 days. Zero Data Retention can be switched on in settings. | Rate limits per organisation and model. Exceeding them returns 429, never a charge. Third-party figures for the limits conflict, so read the console. |
| **Google Gemini API** (unpaid quota) | Native structured output. The OpenAI-compatible endpoint is said to apply it on Gemini 2.5+, but users report schemas ignored and optional fields mishandled. | **Unpaid use may be used to improve Google products.** The logs page mentions human review. Paid use (billing enabled) is excluded. The EEA, UK and Switzerland get paid terms everywhere; Pakistan does not. | Free tier is unsuitable for user idea text. Paid tier is acceptable on its terms, at a small cost. |
| **Mistral La Plateforme** ("Experiment", free) | Has JSON modes. Strict `json_schema` support was **not verified** in this search. | Mistral's help centre: Experiment requests **may be used for training**. An opt-out toggle exists in the admin console; third-party lists disagree. | Usable only with the opt-out confirmed in writing. |
| **OpenRouter** (free models) | Depends on the routed provider. Not verified. | OpenRouter itself does not keep prompts unless you opt in. Downstream providers vary. A third-party analysis (October 2026) says about half of the free models run on providers that may train on prompts. A ZDR-only routing switch exists. | Adds a second party. Make sure ZDR routing is really available on the plan used. |
| **Cerebras** | Strict `json_schema` documented (`additionalProperties: false` on every object, which M10's schema already has). | Retention policy **not found** in this search. | Free tier status conflicts between sources (free key, or trial credits with a card). |
| **GitHub Models** | Not verified. | Not verified. | Free and rate-limited for prototyping. Third-party figures are about 50–150 requests per day per model. Better suited to experiments than to a fallback. |
| **Open-weight teacher on Kaggle** (not a live fallback) | Our own constrained decoding (the same code as the benchmark notebook) | Data stays inside our private Kaggle session; nothing goes to a new party | Teacher only, because Kaggle cannot serve live traffic. Candidates: Qwen3-14B or Qwen2.5-14B-Instruct (Apache-2.0), 4-bit on a T4. GPU time is an **unmeasured** estimate of 2–4 h for 360 drafts. Needs `bitsandbytes`, installed in the notebook only. |

## Recommendation (for the developers to decide)

1. **Hosted fallback:** Groq with **Zero Data Retention switched on** and `openai/gpt-oss-20b`
   (strict structured output). Before enabling: confirm the current terms and limits, then make
   one live call through M5 with the real M10 schema, and record the result. Alternative: a
   paid Gemini key, if a small cost is acceptable. Do **not** use any free tier whose terms
   allow training on, or human review of, inputs for real user ideas.
2. **Teacher for M10t drafts:** the same Groq model, or the open-weight teacher on Kaggle if you
   prefer that no data reaches a new provider. Both get the same prompt (`m10-prompt@v2`), the
   same constrained schema and the same `check_judgment` checks. Draft ideas are written by the
   developers or the AI assistant (not user data), and the evidence is public KB text.
   **Whether public third-party excerpts may be sent to an API provider at all needs your
   approval.**
3. Either choice needs the same paperwork. Update ADR 007 §6 with the provider, the data terms
   (link and date read), where the key lives (`ideaxis-tools-secrets`), the price, and the
   daily cap.

## Sources (read 2026-12-04)

- Gemini: [data logging and sharing](https://ai.google.dev/gemini-api/docs/logs-policy), [additional terms](https://ai.google.dev/terms), [structured outputs announcement](https://blog.google/technology/developers/gemini-api-structured-outputs/), [forum: schema ignored via OpenAI layer](https://discuss.ai.google.dev/t/structured-output-not-working-via-the-openai-compatible-layer/108341)
- Groq: [your data](https://console.groq.com/docs/your-data), [rate limits](https://console.groq.com/docs/rate-limits), [structured outputs](https://console.groq.com/docs/structured-outputs), [community report](https://community.groq.com/t/structured-outputs-ignored-by-openai-gpt-oss-120b/687)
- Mistral: [training on API data](https://help.mistral.ai/en/articles/347617-do-you-use-my-user-data-to-train-your-artificial-intelligence-models), [opt-out](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training), [zero data retention](https://docs.mistral.ai/admin/monitor-comply/zero-data-retention)
- OpenRouter: [privacy and logging](https://openrouter.ai/docs/guides/features/privacy-and-logging), [ZDR](https://openrouter.ai/docs/guides/privacy/zero-data-retention), [third-party free-model analysis](https://www.truefoundry.com/blog/openrouter-free-models-whats-actually-free-and-what-it-costs-you)
- Cerebras: [structured outputs](https://inference-docs.cerebras.ai/capabilities/structured-outputs)
- GitHub Models: [prototyping with AI models](https://docs.github.com/en/github-models/use-github-models/prototyping-with-ai-models)
