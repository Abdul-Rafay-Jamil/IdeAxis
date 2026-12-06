"""The teacher pipeline: validation, resumable generation, budgets and assembly.

The teacher here is a scripted client. No call leaves the machine and no key is involved.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from scripts.m10t_dataset import coverage
from scripts.m10t_teacher import (
    ATTEMPTS,
    PILOT_SHAPES,
    Item,
    M5Client,
    Reply,
    Runner,
    Settings,
    Store,
    TeacherError,
    _with_hint,
    assemble,
    benchmark_rows,
    load_items,
    main,
    plan,
    report,
    synthetic_request,
    teacher_problems,
)
from services.model.prompt import PROMPT_VERSION, PROMPT_VERSION_V3, json_schema, render
from services.tools.inference import HostedConfig, HostedInference
from services.tools.main import ToolSettings
from services.tools.main import create_app as tools_app
from shared.inference_checks import parse_output
from shared.schemas.inference import Extra, ModelJudgment
from tests.conftest import INTERNAL_TOKEN
from tests.test_model_service import GOOD, request

NOW = 1_800_000_000.0
OK = GOOD | {"confidence": 0.5}  # the fixture request has two items: thin evidence


class Clock:
    def __init__(self) -> None:
        self.now = NOW
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def reply(data: dict[str, Any] | str, cost: float = 0.01, tokens: int = 100) -> Reply:
    text = data if isinstance(data, str) else json.dumps(data)
    return Reply(text, tokens, tokens, cost, "openai/gpt-oss-20b", "api.example.com")


class Scripted:
    """Replays replies or errors in order."""

    def __init__(self, *script: Reply | TeacherError) -> None:
        self.script = list(script)
        self.calls: list[list[dict[str, str]]] = []

    async def complete(
        self, messages: list[dict[str, str]], schema: dict[str, Any], max_tokens: int
    ) -> Reply:
        self.calls.append(messages)
        step = self.script.pop(0)
        if isinstance(step, TeacherError):
            raise step
        return step


def item(key: str = "k1", idea: str = "idea_1", **req: Any) -> Item:
    return Item(request_key=key, idea_id=idea, request=request(**req))


def runner(
    tmp_path: Path, client: Scripted, clock: Clock | None = None, **settings: Any
) -> tuple[Runner, Store, Clock]:
    clock = clock or Clock()
    store = Store(tmp_path / "store")
    base = {"requests_per_minute": 6000.0, "backoff_seconds": 1.0} | settings
    return (
        Runner(client, store, Settings(**base), clock=clock.time, sleep=clock.sleep),
        store,
        clock,
    )


def run(r: Runner, items: list[Item]) -> Any:
    return asyncio.run(r.run(items))


# --- validation ---


def test_a_valid_draft_is_accepted_and_recorded_with_its_provenance(tmp_path: Path) -> None:
    r, store, _ = runner(tmp_path, Scripted(reply(OK)))
    summary = run(r, [item()])
    assert (summary.accepted, summary.rejected) == (1, 0)
    record = store.results[0]
    assert record["status"] == "accepted" and record["prompt_version"] == PROMPT_VERSION_V3
    assert record["model"] == "openai/gpt-oss-20b" and record["judgment"]["score"] == 3.5


def test_fabricated_citations_are_rejected_after_one_corrective_retry(tmp_path: Path) -> None:
    fake = GOOD | {"evidence_ids": ["card_zzz#c0"], "reason": "card_zzz#c0 shows it."}
    client = Scripted(reply(fake), reply(fake))
    r, store, _ = runner(tmp_path, client)
    summary = run(r, [item()])
    assert (summary.accepted, summary.rejected) == (0, 1) and len(client.calls) == 2
    assert "rejected" in client.calls[1][-1]["content"] and "not supplied" in str(store.results)
    assert "judgment" not in store.results[0]


def test_the_retry_can_repair_a_draft(tmp_path: Path) -> None:
    client = Scripted(reply("not json at all"), reply(OK))
    r, store, _ = runner(tmp_path, client)
    assert run(r, [item()]).accepted == 1 and len(client.calls) == 2


def test_unsupported_judgments_are_rejected() -> None:
    req = request()
    uncited = ModelJudgment.model_validate(GOOD | {"evidence_ids": [], "reason": "Looks fine."})
    assert any(
        "at least one evidence id" in p for p in teacher_problems(uncited, req, PROMPT_VERSION_V3)
    )
    unmentioned = ModelJudgment.model_validate(GOOD | {"reason": "It shows demand."})
    assert any(
        "does not mention" in p for p in teacher_problems(unmentioned, req, PROMPT_VERSION_V3)
    )
    thin = request(evidence=request().evidence[:1])
    confident = ModelJudgment.model_validate(GOOD | {"confidence": 0.9})
    assert any("not reduced" in p for p in teacher_problems(confident, thin, PROMPT_VERSION_V3))
    unflagged = ModelJudgment.model_validate(
        {"abstain": False, "score": 3.0, "confidence": 0.5, "evidence_ids": [],
         "basis": "profile", "reason": "Fits the hours.", "estimated_build_hours": 50.0}
    )  # fmt: skip
    feas = request(
        agent="feasibility", dimension="feasibility", evidence=[], extras=[Extra.BUILD_HOURS]
    )
    assert any(
        "say in its reason" in p for p in teacher_problems(unflagged, feas, PROMPT_VERSION_V3)
    )
    assert not teacher_problems(
        unflagged.model_copy(update={"reason": "Rests on the profile: 10 h a week."}),
        feas,
        PROMPT_VERSION_V3,
    )
    # Under v2 a profile-based answer is never valid.
    assert teacher_problems(unflagged, feas, PROMPT_VERSION)


# --- resuming, retries, budgets ---


def test_a_resumed_run_skips_finished_requests_and_ignores_a_torn_line(tmp_path: Path) -> None:
    items = [item("k1", "i1"), item("k2", "i2")]
    r, store, _ = runner(tmp_path, Scripted(reply(OK)))
    run(r, items[:1])
    with (store.directory / ATTEMPTS).open("a", encoding="utf-8") as handle:
        handle.write('{"request_key": "k9", "tex')  # the run died mid-write
    client = Scripted(reply(OK))
    again, store2, _ = runner(tmp_path, client)
    summary = run(again, items)
    assert (summary.skipped_done, summary.accepted, len(client.calls)) == (1, 1, 1)
    assert store2.done == {"k1", "k2"}


def test_transport_errors_are_retried_with_backoff_inside_a_budget(tmp_path: Path) -> None:
    client = Scripted(
        TeacherError("unavailable"), TeacherError("rate_limited", retry_after=30), reply(OK)
    )
    r, store, clock = runner(tmp_path, client)
    assert run(r, [item()]).accepted == 1
    assert [s for s in clock.slept if s >= 1][:2] == [1.0, 30]  # backoff, then Retry-After
    spent = Scripted(*[TeacherError("unavailable")] * 4)
    r2, store2, _ = runner(tmp_path / "b", spent, transport_retries=3)
    summary = run(r2, [item()])
    assert summary.transport_failures == 1 and store2.results == []  # not final: tried again later
    assert report(store2)["failed_calls_by_code"] == {"unavailable": 4}  # counted in the run too


def test_a_refusal_stops_the_whole_run_without_looping(tmp_path: Path) -> None:
    client = Scripted(TeacherError("refused_503", fatal=True))
    r, store, _ = runner(tmp_path, client)
    summary = run(r, [item("k1"), item("k2")])
    assert summary.stopped and "refused_503" in summary.stopped and len(client.calls) == 1


def test_repeated_failures_trip_a_circuit_breaker(tmp_path: Path) -> None:
    client = Scripted(*[TeacherError("unavailable")] * 40)
    r, _, _ = runner(tmp_path, client, transport_retries=0, max_consecutive_failures=3)
    summary = run(r, [item(f"k{n}", f"i{n}") for n in range(10)])
    assert summary.stopped == "too_many_consecutive_failures" and len(client.calls) == 3


def test_the_cost_cap_stops_the_run_and_the_next_run_still_honours_it(tmp_path: Path) -> None:
    client = Scripted(reply(OK, cost=0.6), reply(OK, cost=0.6), reply(OK, cost=0.6))
    r, store, _ = runner(tmp_path, client, max_cost_usd=1.0)
    summary = run(r, [item(f"k{n}", f"i{n}") for n in range(3)])
    assert summary.accepted == 2 and summary.stopped == "cost_cap_reached"
    assert store.spent_usd() == pytest.approx(1.2)
    again, _, _ = runner(tmp_path, Scripted(), max_cost_usd=1.0)
    assert run(again, [item("k9", "i9")]).stopped == "cost_cap_reached"


def test_the_daily_token_budget_and_request_cap_are_respected(tmp_path: Path) -> None:
    client = Scripted(reply(OK, tokens=100), reply(OK, tokens=100))
    r, _, _ = runner(tmp_path, client, daily_token_budget=300)
    summary = run(r, [item(f"k{n}", f"i{n}") for n in range(5)])
    assert summary.stopped == "daily_token_budget_reached" and summary.accepted == 2
    capped, _, _ = runner(tmp_path / "c", Scripted(reply(OK)), max_requests=1)
    assert run(capped, [item("a", "ia"), item("b", "ib")]).accepted == 1


def test_calls_are_paced_to_the_requests_per_minute_limit(tmp_path: Path) -> None:
    client = Scripted(*[reply(OK)] * 3)
    r, _, clock = runner(tmp_path, client, requests_per_minute=30.0)
    run(r, [item(f"k{n}", f"i{n}") for n in range(3)])
    assert clock.slept == [2.0, 2.0]  # 60 s / 30 per minute, none before the first call


# --- assembly, reports, plan ---


def test_assembly_produces_teacher_drafts_never_human_labels(tmp_path: Path) -> None:
    items = [item("k1", "i1"), item("k2", "i2")]
    r, store, _ = runner(tmp_path, Scripted(reply(OK), reply("bad"), reply("bad")))
    run(r, items)
    examples = assemble(items, store, "groq")
    assert [e.example_id for e in examples] == ["ex_k1"]
    only = examples[0]
    assert only.origin == "teacher_draft" and only.human_check is None
    assert only.teacher is not None and only.teacher.prompt_version == PROMPT_VERSION_V3
    assert only.prompt_version == PROMPT_VERSION_V3 and coverage(examples)["usable"] == 1


def test_the_report_holds_counts_and_costs_but_no_text(tmp_path: Path) -> None:
    r, store, _ = runner(tmp_path, Scripted(reply(OK, cost=0.02), reply("bad"), reply("bad")))
    run(r, [item("k1", "i1"), item("k2", "i2")])
    rep = report(store)
    assert (rep["accepted"], rep["rejected"], rep["model_calls"]) == (1, 1, 3)
    assert rep["cost_usd"] == pytest.approx(0.04) and rep["tokens_in"] == 300
    assert "bad" not in json.dumps(rep) and "Flashcards" not in json.dumps(rep)


def test_teacher_answers_export_in_the_benchmark_raw_format_with_their_prompt(
    tmp_path: Path,
) -> None:
    items = [item("k1", "i1")]
    r, store, _ = runner(tmp_path, Scripted(reply(OK)))
    run(r, items)
    rows = benchmark_rows(items, store, "teacher-gpt-oss-20b")
    assert (
        rows[0]["candidate"] == "teacher-gpt-oss-20b"
        and rows[0]["prompt_version"] == PROMPT_VERSION_V3
    )
    assert parse_output(rows[0]["text"]).judgment is not None


def test_plan_estimates_without_calling_anything() -> None:
    result = plan([item()], Settings(daily_token_budget=200_000), 0.1, 0.5)
    assert result["requests"] == 1 and result["estimated_cost_usd"] > 0
    assert result["days_at_daily_token_budget"] is not None


def test_a_live_run_is_refused_without_every_confirmation(tmp_path: Path) -> None:
    lines = json.dumps(
        {"idea_id": "i1", "request_key": "k1", "request": request().model_dump(mode="json")}
    )
    requests_file = tmp_path / "requests.jsonl"
    requests_file.write_text(lines + "\n", encoding="utf-8")
    assert load_items(requests_file)[0].request_key == "k1"
    base = ["run", str(requests_file), "--store", str(tmp_path.parent / "m10t-store-test")]
    for flags in ([], ["--live"], ["--live", "--provider-terms-reviewed"]):
        with pytest.raises(SystemExit, match="Refused"):
            main([*base, *flags])
    with pytest.raises(SystemExit, match="inside the repository|outside Git"):
        main(["assemble", str(requests_file), "--store", str(Path.cwd() / "x"), "--out", "x.jsonl"])


# --- through M5 ---


def test_m5_client_reaches_the_hosted_model_with_the_d6_settings_and_never_sees_the_key() -> None:
    seen: list[dict[str, Any]] = []

    def upstream(req: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(req.content))
        body = {"choices": [{"message": {"content": json.dumps(GOOD)}}],
                "usage": {"prompt_tokens": 800, "completion_tokens": 120}}  # fmt: skip
        return httpx2.Response(200, json=body)

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    config = HostedConfig(
        base_url="https://inference.example.com/v1", model="openai/gpt-oss-20b",
        api_key="sk-test-key", price_in_per_mtok=0.1, price_out_per_mtok=0.5, max_tokens=4000,
        reasoning_effort="low", token_param="max_completion_tokens", strict_schema=False,
    )  # fmt: skip
    hosted = HostedInference(
        httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
    )
    app = tools_app(ToolSettings(internal_token=INTERNAL_TOKEN), hosted=hosted)  # type: ignore[arg-type]
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://tools")
    got = asyncio.run(
        M5Client(http, INTERNAL_TOKEN).complete(
            [{"role": "user", "content": "x"}], {"type": "object"}, 2000
        )
    )
    assert got.tokens_in == 800 and got.cost_usd > 0 and "sk-test-key" not in repr(got)
    body = seen[0]
    assert body["reasoning_effort"] == "low" and body["max_completion_tokens"] == 2000
    assert "max_tokens" not in body and body["response_format"]["json_schema"]["strict"] is False
    bad = M5Client(http, "wrong-token-" + "w" * 32)
    with pytest.raises(TeacherError) as excinfo:
        asyncio.run(bad.complete([{"role": "user", "content": "x"}], {}, 2000))
    # fatal, and carries M5's error-envelope code (diagnostic only, never prompt/response text)
    assert excinfo.value.fatal
    assert excinfo.value.code == "refused_401:unauthenticated"


def test_m5_client_surfaces_the_providers_own_status_without_its_body_text() -> None:
    """A Groq-side failure (e.g. bad auth, bad request) must not collapse into one opaque code."""

    def upstream(req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={"error": {"message": "invalid api key: sk-secret-abc"}})

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    config = HostedConfig(
        base_url="https://inference.example.com/v1", model="openai/gpt-oss-20b", api_key="k"
    )
    hosted = HostedInference(
        httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
    )
    app = tools_app(ToolSettings(internal_token=INTERNAL_TOKEN), hosted=hosted)  # type: ignore[arg-type]
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://tools")
    with pytest.raises(TeacherError) as excinfo:
        asyncio.run(
            M5Client(http, INTERNAL_TOKEN).complete([{"role": "user", "content": "x"}], {}, 2000)
        )
    # the real provider status (401) survives the hop through M5, but the provider's own
    # message text (which could hold a key fragment) is never relayed anywhere
    assert excinfo.value.code == "upstream_502:upstream_status_401"
    assert "sk-secret-abc" not in excinfo.value.code


def test_m5_client_surfaces_a_rejected_schema_parameter_but_never_the_message() -> None:
    """A 400 (bad schema/request) should name the offending parameter, not just say 'upstream'."""

    def upstream(req: httpx2.Request) -> httpx2.Response:
        body = json.loads(req.content)
        secret_echo = body["response_format"]["json_schema"]["schema"]["properties"]
        assert secret_echo  # the request really does carry the schema we are guarding
        return httpx2.Response(
            400,
            json={
                "error": {
                    "message": "invalid schema at properties.duplicate_evidence_id: bad enum",
                    "type": "invalid_request_error",
                    "param": "response_format.json_schema.schema.properties.duplicate_evidence_id",
                    "code": "invalid_json_schema",
                }
            },
        )

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    config = HostedConfig(
        base_url="https://inference.example.com/v1", model="openai/gpt-oss-20b", api_key="k"
    )
    hosted = HostedInference(
        httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
    )
    app = tools_app(ToolSettings(internal_token=INTERNAL_TOKEN), hosted=hosted)  # type: ignore[arg-type]
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://tools")
    with pytest.raises(TeacherError) as excinfo:
        asyncio.run(
            M5Client(http, INTERNAL_TOKEN).complete(
                [{"role": "user", "content": "x"}],
                {"type": "object", "properties": {"duplicate_evidence_id": {}}},
                2000,
            )
        )
    code = excinfo.value.code
    assert "type=invalid_request_error" in code
    assert "param=response_format.json_schema.schema.properties.duplicate_evidence_id" in code
    assert "code=invalid_json_schema" in code
    assert "bad enum" not in code and "invalid schema at" not in code  # message text excluded


def test_the_compatibility_check_uses_an_invented_request_and_reports_without_text() -> None:
    from scripts.m10t_teacher import compat_check, synthetic_request

    request_ = synthetic_request()
    assert "synthetic" in request_.idea_text.lower()
    assert all("Synthetic" in e.quote for e in request_.evidence)
    good = {"abstain": False, "score": 3.0, "confidence": 0.5, "basis": "evidence",
            "evidence_ids": ["card_t1#c0"],
            "reason": "card_t1#c0 hints at a small need."}  # fmt: skip
    client = Scripted(reply(good))
    ok = asyncio.run(compat_check(client, Settings()))
    from scripts.m10t_teacher import TEACHER_HINT

    assert TEACHER_HINT in client.calls[0][-1]["content"]  # the check sends the hint too
    assert ok["passes_all_checks"] and ok["valid_json"] and not ok["empty_reply"]
    empty = asyncio.run(compat_check(Scripted(reply("")), Settings()))
    assert (
        empty["empty_reply"] and not empty["passes_all_checks"]
    )  # a reasoning model's failure mode
    bad = asyncio.run(
        compat_check(Scripted(reply(good | {"evidence_ids": ["card_x#c0"]})), Settings())
    )
    assert not bad["passes_all_checks"] and "text" not in bad


def test_compat_is_refused_without_every_confirmation() -> None:
    for flags in ([], ["--live"], ["--live", "--provider-terms-reviewed"]):
        with pytest.raises(SystemExit, match="Refused"):
            main(["compat", *flags])


# --- the provider-facing strict schema (Groq rejected response_format) ---


def _walk(node: Any) -> Any:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def test_strict_provider_schema_uses_only_documented_constructs() -> None:
    from services.model.prompt import json_schema
    from services.tools.inference import _UNDOCUMENTED_KEYWORDS, strict_provider_schema
    from shared.schemas.inference import Extra

    raw = json_schema(
        request(extras=[Extra.BUILD_HOURS, Extra.BLOCKER, Extra.DUPLICATE]), PROMPT_VERSION_V3
    )
    schema = strict_provider_schema(raw)
    assert schema["additionalProperties"] is False
    assert schema["required"] == list(schema["properties"]) == list(raw["properties"])
    for node in (n for n in _walk(schema) if isinstance(n, dict)):
        assert not _UNDOCUMENTED_KEYWORDS & node.keys()
        assert not isinstance(node.get("type"), list)  # nullable fields use anyOf
        assert "enum" not in node or node.get("type") == "string"  # no untyped enum
        assert all(v is not None for v in node.get("enum", []))  # null is its own branch
    dup = schema["properties"]["duplicate_evidence_id"]
    assert dup["anyOf"][1] == {"type": "null"} and dup["anyOf"][0]["enum"] == [
        "card_a#c0",
        "card_b#c0",
    ]
    assert schema["properties"]["score"]["anyOf"][0] == {"type": "number"}
    # the application-side schema and checks are untouched
    assert raw["properties"]["score"]["maximum"] == 5 and raw["properties"]["score"]["minimum"] == 0
    assert raw["properties"]["duplicate_evidence_id"] == {"enum": ["card_a#c0", "card_b#c0", None]}


def test_m5_sends_the_strict_schema_only_in_strict_mode() -> None:
    sent: list[dict[str, Any]] = []

    def upstream(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content)["response_format"]["json_schema"])
        return httpx2.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    raw = {"type": "object", "properties": {"s": {"type": ["number", "null"], "maximum": 5}},
           "required": ["s"], "additionalProperties": False}  # fmt: skip
    from shared.schemas.inference import HostedInferenceRequest

    for strict in (True, False):
        config = HostedConfig(
            base_url="https://inference.example.com/v1", model="m", api_key="k",
            strict_schema=strict,
        )  # fmt: skip
        hosted = HostedInference(
            httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
        )
        body = HostedInferenceRequest.model_validate(
            {"messages": [{"role": "user", "content": "x"}], "max_tokens": 100, "json_schema": raw}
        )
        asyncio.run(hosted.complete(body))
    assert sent[0]["strict"] is True and sent[0]["schema"]["properties"]["s"] == {
        "anyOf": [{"type": "number"}, {"type": "null"}]
    }
    assert sent[1]["strict"] is False and sent[1]["schema"] == raw


# --- merging several teachers' stores ---


def test_merge_keeps_one_draft_per_request_in_priority_order_with_provenance(
    tmp_path: Path,
) -> None:
    from scripts.m10t_merge import merge_stores

    items = [item("k1", "idea_1"), item("k2", "idea_2"), item("k3", "idea_3")]
    first = Store(tmp_path / "first")
    second = Store(tmp_path / "second")
    r1 = Runner(Scripted(reply(OK), reply(OK)), first, Settings(requests_per_minute=6000.0))
    asyncio.run(r1.run(items[:2]))  # first teacher drafts k1 and k2
    r2 = Runner(Scripted(reply(OK), reply(OK)), second, Settings(requests_per_minute=6000.0))
    asyncio.run(r2.run([items[1], items[2]]))  # second drafts k2 again and k3
    examples, summary = merge_stores(
        items + [items[0]], [("teacher-a", first), ("teacher-b", second)]
    )
    assert [e.example_id for e in examples] == ["ex_k1", "ex_k2", "ex_k3"]  # no duplicate request
    assert summary["by_store"] == {"teacher-a": 2, "teacher-b": 1}
    assert summary["later_duplicates_dropped"] == {"teacher-b": 1}
    assert summary["requests"] == 3 and summary["requests_without_a_draft"] == 0
    assert all(e.origin == "teacher_draft" and e.teacher for e in examples)
    assert len({e.idea_id for e in examples}) == 3  # ideas stay whole for the split
    with pytest.raises(SystemExit, match="LABEL=DIR"):
        from scripts.m10t_merge import main as merge_main

        merge_main(["--requests", "x.jsonl", "--store", "nolabel", "--out", "o.jsonl"])


def test_teacher_only_hint_is_sent_but_validation_and_the_stored_prompt_are_unchanged(
    tmp_path: Path,
) -> None:
    from scripts.m10t_teacher import CITE_FIX, TEACHER_HINT
    from services.model.prompt import render

    no_id = OK | {"reason": "The problem looks real to me."}  # cites an id, never names it
    client = Scripted(reply(no_id), reply(OK))
    r, store, _ = runner(tmp_path, client)
    assert run(r, [item()]).accepted == 1
    assert TEACHER_HINT in client.calls[0][-1]["content"]
    assert CITE_FIX in client.calls[1][-1]["content"]  # the retry says exactly what to fix
    assert "mention a cited" in client.calls[1][-1]["content"]
    plain = render(item().request, PROMPT_VERSION_V3)
    assert TEACHER_HINT not in plain[-1]["content"]  # training re-renders without the hint
    r2, store2, _ = runner(tmp_path / "again", Scripted(reply(no_id), reply(no_id)))
    summary = run(r2, [item()])
    assert summary.rejected == 1 and "mention a cited" in str(store2.results)  # still rejected


def _error_through_m5(
    status: int, body: dict[str, Any], headers: dict[str, str] | None = None
) -> TeacherError:
    def upstream(req: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json=body, headers=headers or {})

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    config = HostedConfig(base_url="https://inference.example.com/v1", model="m", api_key="k")
    hosted = HostedInference(
        httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
    )
    app = tools_app(ToolSettings(internal_token=INTERNAL_TOKEN), hosted=hosted)  # type: ignore[arg-type]
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://tools")
    with pytest.raises(TeacherError) as excinfo:
        asyncio.run(
            M5Client(http, INTERNAL_TOKEN).complete([{"role": "user", "content": "x"}], {}, 100)
        )
    return excinfo.value


def _through_m5(status: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> str:
    return _error_through_m5(status, body, headers).code


def test_a_429_reports_the_limit_kind_and_numbers_but_not_the_organisation() -> None:
    message = (
        "Rate limit reached for model `m` in organization `org_SECRET123` service tier "
        "`on_demand` on tokens per minute (TPM): Limit 8000, Used 7312, Requested 2700. Retry."
    )
    code = _through_m5(429, {"error": {"message": message}}, {"retry-after": "17"})
    assert code == "rate_limited:TPM:limit=8000,used=7312,requested=2700"
    assert "org_SECRET123" not in code
    assert _through_m5(429, {"error": {"message": "slow down"}}) == "rate_limited"


def test_a_rejected_generation_reports_its_shape_but_never_its_content() -> None:
    generation = '{"reason": "SECRET EVIDENCE WORDS", "score": 3.5, "surprise": 1, "abstain": false'
    code = _through_m5(
        400,
        {"error": {"type": "invalid_request_error", "code": "json_validate_failed",
                   "failed_generation": generation}},
    )  # fmt: skip
    assert "gen_json=invalid" in code and "gen_chars=" in code and "gen_think=no" in code
    assert "SECRET" not in code
    valid = '{"reason": "SECRET", "score": 3.5, "surprise": 1, "abstain": false}'
    code = _through_m5(400, {"error": {"code": "json_validate_failed", "failed_generation": valid}})
    assert "gen_json=valid" in code and "gen_keys=abstain|reason|score" in code
    assert "gen_other_keys=1" in code and "surprise" not in code and "SECRET" not in code


def test_a_daily_limit_stops_the_run_but_a_per_minute_limit_only_waits() -> None:
    daily = "Rate limit reached on tokens per day (TPD): Limit 200000, Used 199900, Requested 600."
    minute = "Rate limit reached on tokens per minute (TPM): Limit 8000, Used 7000, Requested 2000."
    assert _error_through_m5(429, {"error": {"message": daily}}).fatal is True
    assert _error_through_m5(429, {"error": {"message": minute}}).fatal is False


def test_json_object_mode_sends_no_schema_for_models_without_json_schema_support() -> None:
    sent: list[dict[str, Any]] = []

    def upstream(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content)["response_format"])
        return httpx2.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    async def public(_: str) -> list[str]:
        return ["93.184.215.14"]

    from shared.schemas.inference import HostedInferenceRequest

    config = HostedConfig(
        base_url="https://inference.example.com/v1", model="m", api_key="k",
        response_format="json_object",
    )  # fmt: skip
    hosted = HostedInference(
        httpx2.AsyncClient(transport=httpx2.MockTransport(upstream)), config, public
    )
    body = HostedInferenceRequest.model_validate(
        {"messages": [{"role": "user", "content": "x"}], "max_tokens": 100,
         "json_schema": {"type": "object"}}
    )  # fmt: skip
    asyncio.run(hosted.complete(body))
    assert sent == [{"type": "json_object"}]


def test_the_teacher_example_lists_every_schema_field_and_parses_as_a_judgment() -> None:
    from scripts.m10t_teacher import _example, synthetic_request
    from services.model.prompt import json_schema as build_schema

    schema = build_schema(synthetic_request(), PROMPT_VERSION_V3)
    example = json.loads(_example(schema))
    assert list(example) == list(schema["properties"]) and "abstain" in example
    ModelJudgment.model_validate(example)  # the invented example is itself a well-formed reply


def test_id_hint_names_the_exact_ids_and_only_when_asked() -> None:
    request = synthetic_request("risk", 2)
    schema = json_schema(request, PROMPT_VERSION_V3)
    plain = _with_hint(render(request, PROMPT_VERSION_V3), schema)[-1]["content"]
    named = _with_hint(render(request, PROMPT_VERSION_V3), schema, True)[-1]["content"]
    assert "you may cite" not in plain
    assert "card_t1#c0, card_t2#c0" in named and "with its #c suffix" in named


def test_pilot_shapes_cover_all_dimensions_and_validate() -> None:
    assert len({d for d, _ in PILOT_SHAPES}) == 6
    for dimension, items in PILOT_SHAPES:
        assert len(synthetic_request(dimension, items).evidence) == items


def test_citing_without_the_suffix_is_still_rejected() -> None:
    request = synthetic_request("risk", 2)
    judgment = ModelJudgment.model_validate(
        {"abstain": False, "score": 3, "confidence": 0.4, "evidence_ids": ["card_t1#c0"],
         "basis": "evidence", "reason": "card_t1 shows a complaint; the evidence is thin."}
    )  # fmt: skip
    assert "the reason does not mention a cited evidence id" in teacher_problems(
        judgment, request, PROMPT_VERSION_V3
    )


def test_pilot_is_paced_and_retries_a_temporary_rate_limit() -> None:
    from scripts.m10t_teacher import pilot

    def good(n: int) -> Reply:
        return reply({"abstain": False, "score": 3.0, "confidence": 0.3, "basis": "evidence",
                      "evidence_ids": ["card_t1#c0"],
                      "reason": "card_t1#c0 hints at a need; the evidence is thin."})  # fmt: skip

    limited = TeacherError("rate_limited:TPM:limit=6000,used=5061,requested=1756", retry_after=5)
    client = Scripted(good(0), limited, good(1), *[good(i) for i in range(4)])
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    result = asyncio.run(pilot(client, Settings(), 2.0, sleep))
    assert result["of"] == 6 and len(client.calls) == 7  # one repeated call
    assert waits.count(30.0) == 6  # five paced gaps plus the wait after the limit (>= gap)
    fatal = Scripted(TeacherError("rate_limited:TPD", fatal=True), *[good(i) for i in range(5)])
    out = asyncio.run(pilot(fatal, Settings(), 2.0, sleep))
    assert out["runs"][0]["error"] == "rate_limited:TPD"
