# ADR 008 · Niche and trend analyst (M7) and idea debate (M8)

**Status** · Proposed for Batch 6A (2026-12-05). It adds two deployables and two contract files and
needs Rafay's review. Nothing here depends on the fine-tuned M10 model.

**Context** · Project §4 requires M7 to cluster cards into named niches with monthly time series,
rising/flat/saturated trends and gaps, and M8 to run an Ideator, Gap Analyst and Skeptic for a
limited number of rounds, with every idea citing its gap evidence and defeated ideas dropped.
Fine-tuning is paused, Docker is unavailable on one laptop, and only M5 may reach the internet.

**Decisions**

1. **Two deployables** · M7 `services/analyst` and M8 `services/ideation`, each with its own image,
   token, settings prefix and compose entry (`discovery` profile). Neither has an internet route.
2. **M7 is deterministic and reads cards, not a model** · TF-IDF vectors, deterministic k-means
   (seeds chosen by farthest-first, at most 40 niches), cue-word gaps. The same snapshot gives the
   same niches. The provisional M6 niche tags only help name a cluster.
3. **Trend is a change in share, and abstains** · Growth compares the niche's share of all dated
   records in the last three complete months with the three before. Share (not raw counts) stops
   a collection burst from looking like a rising niche. With fewer than 100 dated records overall
   in either window the answer is `insufficient_data`, never a guess. The current snapshot has most
   dated records in two months, so every niche reports `insufficient_data` and the response carries a
   note saying why. This is a data limit, recorded as a gap, not hidden.
4. **Gaps cite real chunks** · Each gap carries 1–10 evidence ids (`<card>#c0`) that M6 can
   resolve, a support count and the method (`lexical-cues@v1`). Cue-word matching is crude; it
   finds candidates, and M9/M12 judge them.
5. **M8 is stateless** · The caller (M3) passes gaps (from M7), evidence items (from M6) and the
   student profile. M8 makes no calls to M6 or M7, so it can be tested and run natively.
6. **Roles are a port** · `RoleModel` has `propose`, `annotate`, `object`, `revise`.
   `RuleRoles` (default) uses rules and no model and reports `mode: deterministic`.
   `HostedRoles` uses a chat model through M5 `/internal/inference` and reports
   `mode: hosted_model`. Swapping the fine-tuned or any other model changes only the completer.
7. **The debate rules live outside the roles** · At most 3 rounds. Every idea, note, objection and
   rebuttal must cite supplied evidence ids; an idea must cite evidence of each gap it claims;
   anything untraceable is discarded and counted. A rebuttal resolves an objection only with new
   valid evidence. An idea with an unresolved fatal objection after the Ideator's answer is dropped
   (kept in the response with its objections). Open serious or minor objections travel with the
   survivor for M12 review; M11 applies only accepted ones.
8. **Budget** · `max_model_calls` per run (default 12) in addition to M5's daily quota. A spent
   budget stops the debate and flags the response (`stopped: budget`).
9. **Model output is untrusted** · Ids are assigned by M8, never taken from the model; evidence
   quotes are wrapped as data in the prompt; output is parsed as JSON and validated field by field.

**Consequences** · M3 can wire Discover as M7 → M6 → M8 → M9–M11 without changing M10. The
deterministic roles are a fixture, not a creative system. A real hosted-model run is unverified
and needs an owner-approved provider call. M7 trends need months of ingestion before they show.

**Rejected** · Embedding-based clustering inside M7 (adds a model dependency for a laptop-bound
service; revisit when niches are judged too coarse). Letting M8 fetch evidence itself (breaks
statelessness and the single egress). Using M10's scoring route for debate roles (a different
contract and prompt). Auto-correcting model output (hides failures).
