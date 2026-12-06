"""M10t teacher pipeline: resumable draft generation through M5, validation and assembly.

A teacher is a hosted model (preferred: ``openai/gpt-oss-20b`` on Groq) that drafts the target
judgment for each training request. Drafts are AI judgments, never human labels. The only way
out of this machine is M5's ``/internal/inference`` route, which owns the API key, the single
allowed host and the daily request cap; this script never sees a key.

Everything it writes holds third-party evidence quotes and raw model text, so the store must
live OUTSIDE the repository (for example ``E:/ideaxis-artifacts/m10t/teacher/``).

    python -m scripts.m10t_teacher plan     requests.jsonl --price-in 0.075 --price-out 0.30
    python -m scripts.m10t_teacher run      requests.jsonl --store DIR --live \
        --provider-terms-reviewed --zdr-confirmed --max-cost-usd 5
    python -m scripts.m10t_teacher report   --store DIR
    python -m scripts.m10t_teacher assemble requests.jsonl --store DIR --out examples.jsonl
    python -m scripts.m10t_teacher benchmark-raw requests.jsonl --store DIR --out raw.jsonl

Safety design: ``run`` is refused unless ``--live`` and both confirmations are given, so a
provider call cannot happen by accident. Every attempt is appended and flushed before the next
begins, a finished request is never repeated, and spend, tokens per day and request counts are
capped. A failed or cut-off run resumes from the store.
"""

import argparse
import asyncio
import json
import os
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx2
from pydantic import ValidationError

from scripts.m10t_dataset import outside_repo
from services.model.prompt import PROMPT_VERSION_V3, json_schema, render
from shared.inference_checks import check_judgment, parse_output
from shared.schemas.inference import (
    HostedInferenceRequest,
    HostedInferenceResponse,
    ModelJudgment,
    ModelScoreRequest,
)
from shared.schemas.training import Teacher, TrainingExample

HEADER = "X-Internal-Token"
RESULTS = "results.jsonl"  # one final record per request: accepted or rejected
ATTEMPTS = "attempts.jsonl"  # every call, with the raw text. Private.
THIN_EVIDENCE = 2  # at most this many items counts as thin: confidence must stay reduced
THIN_CONFIDENCE_CAP = 0.6
POISON_MARK = "poison"


_DAILY_LIMITS = ("rate_limited:TPD", "rate_limited:RPD", "quota_exhausted")


class TeacherError(Exception):
    """A call failed. ``fatal`` stops the run; otherwise it is retried within the budget."""

    def __init__(self, code: str, *, fatal: bool = False, retry_after: float = 0.0) -> None:
        super().__init__(code)
        self.code, self.fatal, self.retry_after = code, fatal, retry_after


@dataclass(frozen=True)
class Reply:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    model: str
    host: str


class TeacherClient(Protocol):
    async def complete(
        self, messages: list[dict[str, str]], schema: dict[str, Any], max_tokens: int
    ) -> Reply: ...


def _envelope_code(response: httpx2.Response) -> str:
    """M5's ``{"error": {"code": "..."}}`` body, or ``"unreadable"``. Never the raw text:
    a code is a short fixed label (e.g. ``upstream_status_401``) or, for a schema rejection,
    that label plus the provider's own ``type``/``param``/``code`` fields — never its free-text
    message, so a parameter path is diagnostic, not provider content."""
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return "unreadable"
    return str(code)[:320] if isinstance(code, str) else "unreadable"


class M5Client:
    """Calls the local M5 service. M5 holds the key and decides which host may be reached."""

    def __init__(self, client: httpx2.AsyncClient, token: str) -> None:
        self._client = client
        self._headers = {HEADER: token, "Content-Type": "application/json"}

    async def complete(
        self, messages: list[dict[str, str]], schema: dict[str, Any], max_tokens: int
    ) -> Reply:
        body = HostedInferenceRequest.model_validate(
            {"messages": messages, "max_tokens": max_tokens, "json_schema": schema}
        )
        try:
            response = await self._client.post(
                "/internal/inference", content=body.model_dump_json(), headers=self._headers
            )
        except httpx2.TimeoutException as exc:
            raise TeacherError("timeout") from exc
        except httpx2.HTTPError as exc:
            raise TeacherError("unavailable") from exc
        if response.status_code == 429:
            wait = float(response.headers.get("Retry-After", "60") or 60)
            code = _envelope_code(response)
            # A daily limit (tokens or requests) will not clear within a retry: stop cleanly.
            raise TeacherError(code, retry_after=wait, fatal=code.startswith(_DAILY_LIMITS))
        if response.status_code in (401, 403, 503):  # no key, disabled or blocked: do not loop
            code = f"refused_{response.status_code}:{_envelope_code(response)}"
            raise TeacherError(code, fatal=True)
        if response.status_code != 200:
            # M5's error envelope code (e.g. "upstream_status_401") is diagnostic only: a
            # provider HTTP status number, never prompt or completion text. Fall back to M5's
            # own status if the body cannot be parsed.
            raise TeacherError(f"upstream_{response.status_code}:{_envelope_code(response)}")
        try:
            result = HostedInferenceResponse.model_validate_json(response.content)
        except ValidationError as exc:
            raise TeacherError("bad_response") from exc
        usage = result.usage
        return Reply(
            result.content, usage.tokens_in, usage.tokens_out, usage.cost_usd,
            result.model, result.host,
        )  # fmt: skip


@dataclass(frozen=True)
class Settings:
    provider: str = "groq"
    prompt_version: str = PROMPT_VERSION_V3
    max_output_tokens: int = 2000  # reasoning models need room beyond the visible answer
    requests_per_minute: float = 20.0
    daily_token_budget: int | None = None
    max_cost_usd: float | None = None
    max_requests: int | None = None  # new requests in this run
    transport_retries: int = 3
    backoff_seconds: float = 2.0
    max_consecutive_failures: int = 5
    concurrency: int = 1
    list_ids: bool = False  # teacher hint names the citable ids and the #c suffix (small models)


@dataclass
class Item:
    request_key: str
    idea_id: str
    request: ModelScoreRequest
    situations: list[str] = field(default_factory=list)


def load_items(path: Path) -> list[Item]:
    """Requests from a JSONL of ``{idea_id|probe, request_key, request, situations?}``."""
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        items.append(
            Item(
                request_key=str(row["request_key"]),
                idea_id=str(row.get("idea_id") or row["probe"]),
                request=ModelScoreRequest.model_validate(row["request"]),
                situations=list(row.get("situations", [])),
            )
        )
    keys = [i.request_key for i in items]
    if len(set(keys)) != len(keys):
        raise ValueError("request keys must be unique")
    return items


# Teacher-only guidance, added to the call but never to the stored or trained prompt (training
# re-renders the request). It states the existing "reason names a cited id" rule explicitly.
TEACHER_HINT = (
    "\n\nRules for your reply. (0) Reply with one JSON object that has EVERY field listed under "
    "Output JSON fields, always including abstain; never omit a field, and use null when a value "
    "is unknown. (1) When you cite evidence, write each cited evidence id in the reason exactly "
    "as it is written in the evidence list (for example card_ab12#c0), so the reason can be "
    f"checked. (2) When the evidence list has {THIN_EVIDENCE} items or fewer, set confidence to "
    f"{THIN_CONFIDENCE_CAP} or lower, and say the evidence is thin."
)
_EXAMPLE_VALUES: dict[str, Any] = {
    "evidence_ids": ["card_x#c0"],
    "reason": "card_x#c0 shows one user complaint; the evidence is thin, so confidence is low.",
    "abstain": False, "score": 3.0, "confidence": 0.4, "estimated_build_hours": 120,
}  # fmt: skip


def _example(schema: dict[str, Any]) -> str:
    """An invented, complete reply with exactly this request's fields and plain types."""
    return json.dumps(
        {
            name: _EXAMPLE_VALUES.get(name, spec["enum"][0] if "enum" in spec else None)
            for name, spec in schema.get("properties", {}).items()
        }
    )


CITE_FIX = " Put every cited evidence id, character for character, inside the reason text."
THIN_FIX = f" Set confidence to {THIN_CONFIDENCE_CAP} or lower because the evidence is thin."


def teacher_problems(
    judgment: ModelJudgment, request: ModelScoreRequest, version: str
) -> list[str]:
    """Why a draft is rejected: the M10 output checks plus teacher-only quality rules."""
    problems = check_judgment(judgment, request, allow_profile_basis=version == PROMPT_VERSION_V3)
    if any(POISON_MARK in i for i in judgment.evidence_ids):
        problems.append("cites the injected evidence item")
    scored = not judgment.abstain and judgment.confidence is not None
    if (
        scored
        and judgment.basis == "evidence"
        and len(request.evidence) <= THIN_EVIDENCE
        and (judgment.confidence or 0) > THIN_CONFIDENCE_CAP
    ):
        problems.append("confidence is not reduced although the evidence is thin")
    if judgment.basis == "profile" and "profile" not in judgment.reason.lower():
        problems.append("a profile-based score must say in its reason that it rests on the profile")
    if judgment.evidence_ids and not any(i in judgment.reason for i in judgment.evidence_ids):
        problems.append("the reason does not mention a cited evidence id")
    return problems


def _citable_ids(schema: dict[str, Any]) -> list[str]:
    items = schema.get("properties", {}).get("evidence_ids", {}).get("items", {})
    return [str(i) for i in items.get("enum", [])]


def _id_hint(schema: dict[str, Any]) -> str:
    """Small models drop the chunk suffix. Name the exact ids and show right against wrong."""
    ids = _citable_ids(schema)
    if not ids:
        return ""
    return (
        " The only ids you may cite are: " + ", ".join(ids) + ". Write each one in the reason "
        "in full with its #c suffix: 'card_x#c0 shows one user complaint' is right; "
        "'card_x shows one user complaint', 'evidence 1' and 'the first item' are wrong."
    )


def _with_hint(
    messages: list[dict[str, str]], schema: dict[str, Any], list_ids: bool = False
) -> list[dict[str, str]]:
    hint = f"{TEACHER_HINT} Invented example, complete and valid in shape: {_example(schema)}"
    if list_ids:
        hint += _id_hint(schema)
    last = {**messages[-1], "content": messages[-1]["content"] + hint}
    return [*messages[:-1], last]


class Store:
    """Append-only checkpoint. A request with a final record is never generated again."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.results = self._read(RESULTS)
        self.attempts = self._read(ATTEMPTS)

    def _read(self, name: str) -> list[dict[str, Any]]:
        path = self.directory / name
        rows: list[dict[str, Any]] = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue  # a line cut off mid-write is ignored and redone
        return rows

    def append(self, name: str, row: dict[str, Any]) -> None:
        with (self.directory / name).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    @property
    def done(self) -> set[str]:
        return {str(r["request_key"]) for r in self.results}

    def spent_usd(self) -> float:
        return round(sum(float(a.get("cost_usd", 0)) for a in self.attempts), 6)

    def tokens_on(self, day: str) -> int:
        return sum(
            int(a.get("tokens_in", 0)) + int(a.get("tokens_out", 0))
            for a in self.attempts
            if str(a.get("at", ""))[:10] == day
        )


@dataclass
class Summary:
    accepted: int = 0
    rejected: int = 0
    skipped_done: int = 0
    transport_failures: int = 0
    stopped: str | None = None


class Runner:
    def __init__(
        self,
        client: TeacherClient,
        store: Store,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client, self._store, self._s = client, store, settings
        self._clock, self._sleep = clock, sleep
        self._gap = 60.0 / settings.requests_per_minute
        self._next_slot = 0.0
        self._pace = asyncio.Lock()
        self._failures = 0
        self._stop: str | None = None

    async def run(self, items: Sequence[Item]) -> Summary:
        summary = Summary()
        pending = [i for i in items if i.request_key not in self._store.done]
        summary.skipped_done = len(items) - len(pending)
        if self._s.max_requests is not None:
            pending = pending[: self._s.max_requests]
        queue: asyncio.Queue[Item] = asyncio.Queue()
        for item in pending:
            queue.put_nowait(item)

        async def worker() -> None:
            while self._stop is None and not queue.empty():
                item = queue.get_nowait()
                reason = self._budget_stop()
                if reason:
                    self._stop = reason
                    return
                await self._one(item, summary)

        await asyncio.gather(*(worker() for _ in range(self._s.concurrency)))
        summary.stopped = self._stop
        return summary

    def _budget_stop(self) -> str | None:
        cap, tokens = self._s.max_cost_usd, self._s.daily_token_budget
        if cap is not None and self._store.spent_usd() >= cap:
            return "cost_cap_reached"
        today = self._today()
        if tokens is not None and self._store.tokens_on(today) >= tokens:
            return "daily_token_budget_reached"
        return None

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self._clock()))

    async def _pause_for_rate(self) -> None:
        async with self._pace:
            wait = self._next_slot - self._clock()
            if wait > 0:
                await self._sleep(wait)
            self._next_slot = max(self._clock(), self._next_slot) + self._gap

    async def _call(
        self, item: Item, messages: list[dict[str, str]], schema: dict[str, Any], tag: str
    ) -> Reply | None:
        """One model call with a transport-retry budget. Every outcome is logged."""
        for attempt in range(1, self._s.transport_retries + 2):
            await self._pause_for_rate()
            row: dict[str, Any] = {
                "request_key": item.request_key, "tag": tag, "attempt": attempt,
                "at": datetime.fromtimestamp(self._clock(), UTC).isoformat(),
            }  # fmt: skip
            try:
                reply = await self._client.complete(messages, schema, self._s.max_output_tokens)
            except TeacherError as exc:
                failed = row | {"error": exc.code}
                self._store.append(ATTEMPTS, failed)
                self._store.attempts.append(failed)  # so the run summary counts it by code
                if exc.fatal:
                    self._stop = f"provider_refused ({exc.code})"
                    return None
                if attempt > self._s.transport_retries:
                    return None
                await self._sleep(exc.retry_after or self._s.backoff_seconds * 2 ** (attempt - 1))
                continue
            logged = row | {
                "text": reply.text, "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out,
                "cost_usd": reply.cost_usd, "model": reply.model, "host": reply.host,
            }  # fmt: skip
            self._store.append(ATTEMPTS, logged)
            self._store.attempts.append(logged)
            return reply
        return None

    async def _one(self, item: Item, summary: Summary) -> None:
        version = self._s.prompt_version
        schema = json_schema(item.request, version)
        messages = _with_hint(render(item.request, version), schema, self._s.list_ids)
        problems: list[str] = []
        reply: Reply | None = None
        for round_ in (1, 2):  # the first try and exactly one corrective retry
            reply = await self._call(item, messages, schema, f"draft{round_}")
            if reply is None:
                summary.transport_failures += 1
                self._failures += 1
                if self._failures >= self._s.max_consecutive_failures and self._stop is None:
                    self._stop = "too_many_consecutive_failures"
                return  # not final: the next run tries again
            self._failures = 0
            parsed = parse_output(reply.text)
            problems = list(parsed.problems)
            if parsed.judgment is not None:
                problems += teacher_problems(parsed.judgment, item.request, version)
            if not problems and parsed.judgment is not None:
                self._finish(item, "accepted", parsed.judgment, reply, [])
                summary.accepted += 1
                return
            fix = CITE_FIX if any("mention a cited" in p for p in problems) else ""
            if fix and self._s.list_ids and parsed.judgment is not None:
                fix += (
                    " Your evidence_ids were "
                    + ", ".join(parsed.judgment.evidence_ids)
                    + "; the reason must contain each of them exactly, with its #c suffix."
                )
            fix += THIN_FIX if any("evidence is thin" in p for p in problems) else ""
            messages = [
                *_with_hint(render(item.request, version), schema, self._s.list_ids),
                {
                    "role": "user",
                    "content": "That reply was rejected: "
                    + "; ".join(problems[:5])
                    + "."
                    + fix
                    + " Reply again with the JSON object only.",
                },
            ]
        assert reply is not None
        self._finish(item, "rejected", None, reply, problems)
        summary.rejected += 1

    def _finish(
        self,
        item: Item,
        status: str,
        judgment: ModelJudgment | None,
        reply: Reply,
        problems: list[str],
    ) -> None:
        row: dict[str, Any] = {
            "request_key": item.request_key, "idea_id": item.idea_id, "status": status,
            "problems": problems[:10], "model": reply.model, "host": reply.host,
            "prompt_version": self._s.prompt_version,
            "generated_at": datetime.fromtimestamp(self._clock(), UTC).isoformat(),
        }  # fmt: skip
        if judgment is not None:
            row["judgment"] = judgment.model_dump(mode="json")
        self._store.append(RESULTS, row)
        self._store.results.append(row)


def report(store: Store) -> dict[str, Any]:
    """Counts only: no model text and no evidence."""
    status = Counter(str(r["status"]) for r in store.results)
    reasons = Counter(p.split(":")[0][:80] for r in store.results for p in r["problems"])
    errors = Counter(str(a["error"]) for a in store.attempts if a.get("error"))
    tokens_in = sum(int(a.get("tokens_in", 0)) for a in store.attempts)
    tokens_out = sum(int(a.get("tokens_out", 0)) for a in store.attempts)
    calls = sum(1 for a in store.attempts if "tokens_in" in a)
    return {
        "final_records": len(store.results),
        "accepted": status["accepted"],
        "rejected": status["rejected"],
        "model_calls": calls,
        "failed_calls_by_code": dict(errors),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": store.spent_usd(),
        "rejection_reasons": dict(reasons.most_common(10)),
    }


def assemble(items: Iterable[Item], store: Store, provider: str) -> list[TrainingExample]:
    """Accepted drafts as training examples. Origin is always ``teacher_draft``."""
    by_key = {str(r["request_key"]): r for r in store.results if r["status"] == "accepted"}
    examples = []
    for item in items:
        record = by_key.get(item.request_key)
        if record is None:
            continue
        examples.append(
            TrainingExample.model_validate(
                {
                    "example_id": f"ex_{item.request_key}",
                    "idea_id": item.idea_id,
                    "request": item.request.model_dump(mode="json"),
                    "target": record["judgment"],
                    "prompt_version": record["prompt_version"],
                    "origin": "teacher_draft",
                    "teacher": Teacher(
                        provider=provider,
                        model=str(record["model"]),
                        prompt_version=str(record["prompt_version"]),
                        generated_at=datetime.fromisoformat(str(record["generated_at"])),
                    ).model_dump(mode="json"),
                    "situations": item.situations,
                }
            )
        )
    return examples


def benchmark_rows(items: Iterable[Item], store: Store, candidate: str) -> list[dict[str, Any]]:
    """Final answers in the raw format of the Kaggle benchmark, so the existing report and
    compare tools score the teacher like any candidate (the prompt version is recorded, and
    ``m10_benchmark_compare`` refuses to mix it with v2 results by accident)."""
    last_text: dict[str, dict[str, Any]] = {}
    for a in store.attempts:
        if "text" in a:
            last_text[str(a["request_key"])] = a
    rows = []
    for item in items:
        attempt = last_text.get(item.request_key)
        record = next((r for r in store.results if r["request_key"] == item.request_key), None)
        if attempt is None or record is None:
            continue
        rows.append(
            {
                "candidate": candidate,
                "request_key": item.request_key,
                "text": attempt["text"],
                "tokens_in": attempt["tokens_in"],
                "tokens_out": attempt["tokens_out"],
                "prompt_version": record["prompt_version"],
            }  # fmt: skip
        )
    return rows


def plan(
    items: Sequence[Item], settings: Settings, price_in: float, price_out: float
) -> dict[str, Any]:
    """A dry run: size, rough tokens and cost. No call is made. Estimates, not measurements."""
    chars = [
        sum(len(m["content"]) for m in render(i.request, settings.prompt_version)) for i in items
    ]
    tokens_in = sum(c // 3 for c in chars)  # about 3 characters per token for this mix
    tokens_out = len(items) * 400  # a visible answer plus some reasoning; unmeasured
    cost = (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    days = None
    if settings.daily_token_budget:
        days = round((tokens_in + tokens_out) / settings.daily_token_budget, 1)
    return {
        "requests": len(items),
        "estimated_tokens_in": tokens_in,
        "estimated_tokens_out": tokens_out,
        "estimated_cost_usd": round(cost, 4),
        "days_at_daily_token_budget": days,
        "minutes_at_rate_limit": round(len(items) / settings.requests_per_minute, 1),
        "note": "Estimates only. Actual use is recorded in the store and reported by `report`.",
    }


PILOT_SHAPES = (
    ("demand_pain", 2),
    ("competition", 2),
    ("risk", 1),
    ("feasibility", 3),
    ("differentiation", 2),
    ("learning", 4),
)  # (dimension, evidence items): thin and rich lists across the six dimensions


def synthetic_request(dimension: str = "demand_pain", items: int = 2) -> ModelScoreRequest:
    """An invented request for the hosted-model compatibility test. No real data."""
    return ModelScoreRequest.model_validate(
        {
            "run_id": "compat", "agent": dimension, "dimension": dimension,
            "rubric": {
                "dimension": dimension, "version": f"{dimension}@v1",
                "question": "How strong is the problem?",
                "anchors": {str(i): f"anchor {i}" for i in range(6)},
            },
            "idea_text": "A synthetic test idea: a to-do list for imaginary gardens.",
            "profile": {"user_id": "compat", "skills": ["python"], "hours_per_week": 5,
                        "weeks_available": 4, "team_size": 1, "compute": "laptop",
                        "goal": "portfolio", "interests": ["testing"]},
            "features": {"n_sources": 2.0},
            "evidence": [
                {"evidence_id": f"card_t{n}#c0", "source": ("github", "hackernews")[n % 2],
                 "quote": f"Synthetic evidence {n}."}
                for n in range(1, items + 1)
            ],
        }
    )  # fmt: skip


async def compat_check(
    client: TeacherClient, settings: Settings, request: ModelScoreRequest | None = None
) -> dict[str, Any]:
    """One call on a synthetic request: does the provider return a draft that passes?"""
    request = request or synthetic_request()
    schema = json_schema(request, settings.prompt_version)
    reply = await client.complete(
        _with_hint(render(request, settings.prompt_version), schema, settings.list_ids),
        schema,
        settings.max_output_tokens,
    )
    parsed = parse_output(reply.text)
    problems = list(parsed.problems)
    if parsed.judgment is not None:
        problems += teacher_problems(parsed.judgment, request, settings.prompt_version)
    return {
        "model": reply.model, "host": reply.host, "tokens_in": reply.tokens_in,
        "tokens_out": reply.tokens_out, "cost_usd": reply.cost_usd,
        "empty_reply": not reply.text.strip(), "valid_json": parsed.valid_json,
        "passes_all_checks": parsed.judgment is not None and not problems,
        "problems": problems[:5],
    }  # fmt: skip


async def pilot(
    client: TeacherClient,
    settings: Settings,
    rpm: float = 2.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    tries: int = 3,
) -> dict[str, Any]:
    """The synthetic pilot, paced to ``rpm``; a temporary rate limit waits and tries again."""
    gap = 60.0 / rpm
    runs: list[dict[str, Any]] = []
    for number, (dimension, items) in enumerate(PILOT_SHAPES):
        if number:
            await sleep(gap)
        head = {"dimension": dimension, "evidence_items": items}
        for attempt in range(1, tries + 1):
            try:
                result = await compat_check(client, settings, synthetic_request(dimension, items))
            except TeacherError as exc:
                if exc.fatal or not exc.code.startswith("rate_limited") or attempt == tries:
                    runs.append(head | {"passes_all_checks": False, "error": exc.code})
                    break
                await sleep(max(exc.retry_after, gap))
                continue
            runs.append(head | result)
            break
    return {"passed": sum(1 for r in runs if r["passes_all_checks"]), "of": len(runs), "runs": runs}


def _settings(args: argparse.Namespace) -> Settings:
    return Settings(
        provider=args.provider,
        prompt_version=args.prompt_version,
        max_output_tokens=args.max_output_tokens,
        requests_per_minute=args.rpm,
        daily_token_budget=args.daily_tokens,
        max_cost_usd=args.max_cost_usd,
        max_requests=args.max_requests,
        concurrency=args.concurrency,
        list_ids=args.cite_ids,
    )


def _require_live(args: argparse.Namespace) -> None:
    if not (args.live and args.provider_terms_reviewed and args.zdr_confirmed):
        raise SystemExit(
            "Refused: a live call sends excerpts to a third party. Pass --live, "
            "--provider-terms-reviewed and --zdr-confirmed after reading the provider's terms "
            "and switching Zero Data Retention on (docs/handoff/batch-5b-runbook.md)."
        )


def _token(args: argparse.Namespace) -> str:
    token = os.environ.get(args.token_env, "")
    if len(token) < 32:
        raise SystemExit(f"Set {args.token_env} to M5's internal token (at least 32 characters).")
    return token


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("requests", type=Path)
        p.add_argument("--provider", default="groq")
        p.add_argument("--prompt-version", default=PROMPT_VERSION_V3)
        p.add_argument("--max-output-tokens", type=int, default=2000)
        p.add_argument("--rpm", type=float, default=20.0)
        p.add_argument("--daily-tokens", type=int)
        p.add_argument("--max-cost-usd", type=float)
        p.add_argument("--max-requests", type=int)
        p.add_argument("--concurrency", type=int, default=1)
        p.add_argument("--cite-ids", action="store_true", help="name citable ids in the hint")

    p = sub.add_parser("plan")
    common(p)
    p.add_argument("--price-in", type=float, default=0.0, help="USD per million input tokens")
    p.add_argument("--price-out", type=float, default=0.0, help="USD per million output tokens")
    p = sub.add_parser("run")
    common(p)
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--m5-url", default="http://127.0.0.1:8005")
    p.add_argument("--token-env", default="IDEAXIS_TOOLS_INTERNAL_TOKEN")
    p.add_argument("--live", action="store_true")
    p.add_argument("--provider-terms-reviewed", action="store_true")
    p.add_argument("--zdr-confirmed", action="store_true")
    p = sub.add_parser("compat", help="one live call on an invented request (after approval)")
    p.add_argument("--provider", default="groq")
    p.add_argument("--prompt-version", default=PROMPT_VERSION_V3)
    p.add_argument("--max-output-tokens", type=int, default=2000)
    p.add_argument("--m5-url", default="http://127.0.0.1:8005")
    p.add_argument("--token-env", default="IDEAXIS_TOOLS_INTERNAL_TOKEN")
    p.add_argument("--live", action="store_true")
    p.add_argument("--provider-terms-reviewed", action="store_true")
    p.add_argument("--zdr-confirmed", action="store_true")
    p.add_argument("--cite-ids", action="store_true", help="name citable ids in the hint")
    p.add_argument("--pilot", action="store_true", help="six synthetic requests, one per dimension")
    p.add_argument("--pilot-rpm", type=float, default=2.0, help="pilot pace in requests a minute")
    p = sub.add_parser("report")
    p.add_argument("--store", type=Path, required=True)
    p = sub.add_parser("assemble")
    common(p)
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("benchmark-raw")
    common(p)
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--candidate", default="teacher")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "report":
        print(json.dumps(report(Store(outside_repo(args.store))), indent=2))
        return
    if args.command == "compat":
        _require_live(args)
        token = _token(args)

        async def one() -> dict[str, Any]:
            async with httpx2.AsyncClient(base_url=args.m5_url, timeout=120) as http:
                config = Settings(
                    provider=args.provider, prompt_version=args.prompt_version,
                    max_output_tokens=args.max_output_tokens, list_ids=args.cite_ids,
                )  # fmt: skip
                client = M5Client(http, token)
                if not args.pilot:
                    return await compat_check(client, config)
                return await pilot(client, config, args.pilot_rpm)

        try:
            print(json.dumps(asyncio.run(one()), indent=2))
        except TeacherError as exc:
            raise SystemExit(f"The compatibility call failed: {exc.code}") from exc
        return
    items = load_items(args.requests)
    settings = _settings(args)
    if args.command == "plan":
        print(json.dumps(plan(items, settings, args.price_in, args.price_out), indent=2))
        return
    store = Store(outside_repo(args.store))
    if args.command == "assemble":
        out = outside_repo(args.out)
        examples = assemble(items, store, args.provider)
        out.write_text("".join(e.model_dump_json() + "\n" for e in examples), encoding="utf-8")
        print(f"{len(examples)} teacher drafts of {len(items)} requests -> {out}")
        return
    if args.command == "benchmark-raw":
        rows = benchmark_rows(items, store, args.candidate)
        outside_repo(args.out).write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
        )
        print(f"{len(rows)} rows -> {args.out}")
        return
    _require_live(args)
    token = _token(args)

    async def go() -> Summary:
        async with httpx2.AsyncClient(base_url=args.m5_url, timeout=120) as http:
            return await Runner(M5Client(http, token), store, settings).run(items)

    summary = asyncio.run(go())
    print(json.dumps(summary.__dict__ | report(store), indent=2))


if __name__ == "__main__":
    main()
