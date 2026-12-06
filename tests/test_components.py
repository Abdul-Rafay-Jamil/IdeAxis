"""Unit tests for M2 components: state machine, security, cache and repositories."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import redis
from sqlalchemy import Engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from services.profile.cache import (
    InMemoryCache,
    ObservableCache,
    RateLimiter,
    RedisCache,
)
from services.profile.db import Base, create_db_engine, create_session_factory
from services.profile.repositories import (
    DuplicateEmail,
    SqlIdeaRepository,
    SqlProfileRepository,
    SqlRunRepository,
    SqlUserRepository,
)
from services.profile.security import PasswordHasher, TokenService
from shared.cache_keys import scoring_cache_key
from shared.run_states import (
    LEGAL_TRANSITIONS,
    IllegalTransition,
    is_legal,
    is_terminal,
    require_legal,
    sources_for,
)
from shared.schemas.api import ProfileInput
from shared.schemas.ideas import StudentProfile
from shared.schemas.internal import RunRecord
from shared.schemas.runs import ProgressKind, RunState, TraceKind, TraceRecord
from shared.schemas.verdict import Decision, Verdict, VerdictRequest
from tests.conftest import PROFILE

# --- run state machine -------------------------------------------------------------------------


def test_every_state_is_declared_and_terminal_states_have_no_exits() -> None:
    assert set(LEGAL_TRANSITIONS) == set(RunState)
    for state in (RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED):
        assert is_terminal(state) and LEGAL_TRANSITIONS[state] == frozenset()
    assert not is_terminal(RunState.RUNNING)


@pytest.mark.parametrize(
    ("source", "target"),
    [(RunState.QUEUED, RunState.RUNNING), (RunState.RUNNING, RunState.SUCCEEDED)],
)
def test_legal_transitions(source: RunState, target: RunState) -> None:
    assert is_legal(source, target)
    require_legal(source, target)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (RunState.QUEUED, RunState.SUCCEEDED),  # must run first
        (RunState.SUCCEEDED, RunState.FAILED),  # no contradictory terminal states
        (RunState.FAILED, RunState.SUCCEEDED),
        (RunState.CANCELLED, RunState.RUNNING),
        (RunState.RUNNING, RunState.QUEUED),
        (RunState.RUNNING, RunState.RUNNING),
    ],
)
def test_illegal_transitions(source: RunState, target: RunState) -> None:
    assert not is_legal(source, target)
    with pytest.raises(IllegalTransition):
        require_legal(source, target)


def test_sources_for_matches_the_table() -> None:
    assert sources_for(RunState.RUNNING) == {
        RunState.QUEUED,
        RunState.WAITING_FOR_ANSWER,
        RunState.WAITING_FOR_APPROVAL,
    }
    assert RunState.SUCCEEDED not in sources_for(RunState.FAILED)
    assert sources_for(RunState.QUEUED) == frozenset()


# --- security ----------------------------------------------------------------------------------


def test_password_hashing_round_trip() -> None:
    hasher = PasswordHasher(time_cost=1, memory_cost_kib=1024)
    hashed = hasher.hash("a long passphrase")
    assert hashed.startswith("$argon2id$") and "passphrase" not in hashed
    assert hasher.verify(hashed, "a long passphrase")
    assert not hasher.verify(hashed, "another passphrase")
    assert not hasher.verify("not-a-hash", "a long passphrase")
    assert hasher.hash("a long passphrase") != hashed  # salted
    hasher.verify_missing("anything")


def test_tokens_expire_and_reject_tampering() -> None:
    secret = "s" * 40
    tokens = TokenService(secret, 60)
    token = tokens.issue("u_1")
    assert tokens.verify(token) == "u_1"
    assert tokens.verify(token[:-2] + "xx") is None
    assert TokenService("t" * 40, 60).verify(token) is None
    past = TokenService(secret, 60, clock=lambda: datetime.now(UTC) - timedelta(minutes=5))
    assert tokens.verify(past.issue("u_1")) is None
    with pytest.raises(ValueError):
        TokenService("short", 60)


# --- cache -------------------------------------------------------------------------------------


def test_in_memory_cache_ttl_and_counter() -> None:
    now = [0.0]
    cache = InMemoryCache(clock=lambda: now[0])
    cache.set("k", "v", 10)
    assert cache.get("k") == "v"
    now[0] = 10
    assert cache.get("k") is None
    assert [cache.incr("c", 5) for _ in range(3)] == [1, 2, 3]
    now[0] = 16
    assert cache.incr("c", 5) == 1
    assert cache.ping()


def test_cache_keys_isolate_users_and_versions() -> None:
    base = {
        "user_id": "u_1",
        "idea_id": "idea_1",
        "idea_version": 1,
        "profile_version": 1,
        "rubrics_version": "rubrics@v1",
        "evidence_provider": "mock-fixtures@v1",
    }
    key = scoring_cache_key(**base)  # type: ignore[arg-type]
    assert key == scoring_cache_key(**base)  # type: ignore[arg-type]
    for field, other in [
        ("user_id", "u_2"),
        ("idea_id", "idea_2"),
        ("idea_version", 2),
        ("profile_version", 2),
        ("rubrics_version", "rubrics@v2"),
        ("evidence_provider", "live@v1"),
        ("scorer", "m10-pretrained:qwen@abc"),
    ]:
        assert scoring_cache_key(**{**base, field: other}) != key  # type: ignore[arg-type]
    # Identifiers may contain ":" so naive joining would collide; hashing with a separator does not.
    a = scoring_cache_key(**{**base, "user_id": "a:b", "idea_id": "c"})  # type: ignore[arg-type]
    b = scoring_cache_key(**{**base, "user_id": "a", "idea_id": "b:c"})  # type: ignore[arg-type]
    assert a != b
    assert "u_1" not in key


def test_observable_cache_counts_hits_misses_and_survives_failures() -> None:
    class Broken(InMemoryCache):
        def get(self, key: str) -> str | None:
            raise redis.ConnectionError("down")

        def set(self, key: str, value: str, ttl_seconds: int) -> None:
            raise redis.ConnectionError("down")

    cache = ObservableCache(InMemoryCache())
    assert cache.get("a") is None
    cache.set("a", "1", 10)
    assert cache.get("a") == "1"
    stats = cache.stats
    assert (stats.hits, stats.misses, stats.errors) == (1, 1, 0)
    broken = ObservableCache(Broken())
    assert broken.get("a") is None
    broken.set("a", "1", 10)
    assert broken.stats.errors == 2


class StubPipeline:
    """A transactional pipeline over ``StubRedis``: queued ops, one failure point at execute."""

    def __init__(self, stub: "StubRedis") -> None:
        self._stub = stub
        self._incrs: list[str] = []
        self._expires: list[tuple[str, int, bool]] = []
        self._order: list[str] = []  # "incr" or "expire", in call order, for execute's results

    def __enter__(self) -> "StubPipeline":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def incr(self, key: str) -> "StubPipeline":
        self._incrs.append(key)
        self._order.append("incr")
        return self

    def expire(self, key: str, seconds: int, nx: bool = False) -> "StubPipeline":
        self._expires.append((key, seconds, nx))
        self._order.append("expire")
        return self

    def execute(self) -> list[int]:
        self._stub._check()  # a failed connection fails the whole transaction, nothing applied
        incrs = iter(self._incrs)
        expires = iter(self._expires)
        results: list[int] = []
        for kind in self._order:
            if kind == "incr":
                key = next(incrs)
                self._stub.data[key] = str(int(self._stub.data.get(key, "0")) + 1)
                results.append(int(self._stub.data[key]))
            else:
                key, seconds, nx = next(expires)
                if nx and key in self._stub.ttl:
                    results.append(0)  # NX: a key with a TTL already set keeps its window
                else:
                    self._stub.ttl[key] = seconds
                    results.append(1)
        self._incrs, self._expires, self._order = [], [], []
        return results


class StubRedis:
    """Implements the redis-py calls used by the adapter."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int] = {}
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise redis.ConnectionError("down")

    def get(self, key: str) -> str | None:
        self._check()
        return self.data.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._check()
        self.data[key] = value
        if ex:
            self.ttl[key] = ex

    def incr(self, key: str) -> int:
        self._check()
        self.data[key] = str(int(self.data.get(key, "0")) + 1)
        return int(self.data[key])

    def expire(self, key: str, seconds: int) -> None:
        self.ttl[key] = seconds

    def pipeline(self, transaction: bool = True) -> StubPipeline:
        return StubPipeline(self)

    def ping(self) -> bool:
        self._check()
        return True


def test_redis_adapter_uses_ttls_and_a_window_counter() -> None:
    stub = StubRedis()
    cache = RedisCache(stub)  # type: ignore[arg-type]
    cache.set("k", "v", 30)
    assert cache.get("k") == "v" and stub.ttl["k"] == 30
    assert [cache.incr("c", 60) for _ in range(3)] == [1, 2, 3]
    assert stub.ttl["c"] == 60
    assert cache.ping()


def test_rate_limiter_blocks_then_falls_back_when_the_cache_fails() -> None:
    stub = StubRedis()
    limiter = RateLimiter(RedisCache(stub))  # type: ignore[arg-type]
    assert [limiter.allow("b", "ip", 2, 60) for _ in range(3)] == [True, True, False]
    assert limiter.allow("b", "other", 2, 60)
    stub.fail = True
    assert [limiter.allow("b", "ip2", 1, 60) for _ in range(2)] == [True, False]


# --- repositories ------------------------------------------------------------------------------


@pytest.fixture
def sessions(tmp_path: Path) -> sessionmaker[Session]:
    engine: Engine = create_db_engine(f"sqlite:///{tmp_path / 'repo.sqlite'}")
    Base.metadata.create_all(engine)
    return create_session_factory(engine)


def make_user(sessions: sessionmaker[Session], email: str = "a@example.com") -> str:
    user_id = "u_" + email.split("@")[0]
    SqlUserRepository(sessions).create(user_id, email, "hash")
    return user_id


def profile_input(**changes: object) -> ProfileInput:
    return ProfileInput.model_validate({**PROFILE, **changes})


def test_user_repository_enforces_unique_email(sessions: sessionmaker[Session]) -> None:
    users = SqlUserRepository(sessions)
    created = users.create("u_1", "a@example.com", "hash")
    assert users.get("u_1") == created and users.get_by_email("a@example.com") == created
    with pytest.raises(DuplicateEmail):
        users.create("u_2", "a@example.com", "hash")
    assert users.get("missing") is None and users.get_by_email("none@example.com") is None


def test_profile_repository_versions_only_on_change(sessions: sessionmaker[Session]) -> None:
    uid = make_user(sessions)
    profiles = SqlProfileRepository(sessions)
    assert profiles.get(uid) is None
    first = profiles.upsert(uid, profile_input())
    assert first.version == 1 and first.user_id == uid
    assert profiles.upsert(uid, profile_input()).version == 1
    second = profiles.upsert(uid, profile_input(hours_per_week=11))
    assert second.version == 2 and profiles.get(uid) == second
    other = make_user(sessions, "b@example.com")
    assert profiles.get(other) is None


def test_idea_repository_versions_and_ownership(sessions: sessionmaker[Session]) -> None:
    alice, bob = make_user(sessions), make_user(sessions, "b@example.com")
    ideas = SqlIdeaRepository(sessions)
    idea, v1 = ideas.create(alice, "idea_1", "Title", "text one")
    assert idea.user_id == alice and v1.version == 1
    v2 = ideas.add_version(alice, "idea_1", "text two")
    assert v2 is not None and v2.version == 2
    same = ideas.add_version(alice, "idea_1", "text two")
    assert same is not None and same.version == 2
    assert ideas.add_version(bob, "idea_1", "hijack") is None
    assert ideas.add_version(alice, "missing", "x") is None
    assert ideas.version_text("idea_1", 1) == "text one" and ideas.version_text("idea_1", 9) is None
    assert [i.latest_version for i in ideas.list_for_user(alice)] == [2]
    assert ideas.list_for_user(bob) == [] and ideas.versions(bob, "idea_1") is None
    found = ideas.versions(alice, "idea_1")
    assert found is not None and [v.version.version for v in found[1]] == [1, 2]


def test_concurrent_version_creation_yields_distinct_versions(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'race.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    uid = make_user(sessions)
    ideas = SqlIdeaRepository(sessions)
    ideas.create(uid, "idea_1", "T", "seed")
    results: list[int] = []

    def add(n: int) -> None:
        version = ideas.add_version(uid, "idea_1", f"text {n}")
        assert version is not None
        results.append(version.version)

    threads = [threading.Thread(target=add, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [2, 3, 4, 5]


def _run_fixture(sessions: sessionmaker[Session]) -> tuple[SqlRunRepository, str, StudentProfile]:
    uid = make_user(sessions)
    profile = SqlProfileRepository(sessions).upsert(uid, profile_input())
    SqlIdeaRepository(sessions).create(uid, "idea_1", "T", "text")
    return SqlRunRepository(sessions), uid, profile


def _create(
    runs: SqlRunRepository, uid: str, profile: StudentProfile, run_id: str, key: str | None = None
) -> tuple[RunRecord, bool]:
    return runs.create(run_id, uid, "idea_1", 1, profile, "mock", key, "f" * 64, "queued")


def test_run_repository_is_idempotent_and_owner_scoped(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    first, created = _create(runs, uid, profile, "run_1", "key")
    again, created_again = _create(runs, uid, profile, "run_2", "key")
    assert created and not created_again and again.id == first.id == "run_1"
    assert first.status == RunState.QUEUED and first.profile == profile
    assert runs.get("run_1", uid) is not None
    assert runs.get("run_1", "u_other") is None
    assert runs.find_by_key(uid, "key") is not None and runs.find_by_key("u_other", "key") is None


def test_run_transitions_follow_the_state_machine(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    _create(runs, uid, profile, "run_1")
    assert not runs.transition("run_1", RunState.SUCCEEDED, "skip")  # queued -> succeeded illegal
    assert runs.transition("run_1", RunState.RUNNING, "go")
    assert not runs.transition("run_1", RunState.RUNNING, "again")
    assert runs.finish_failed("run_1", "boom", "failed")
    assert not runs.finish_failed("run_1", "later", "x")
    assert not runs.transition("run_1", RunState.RUNNING, "revive")
    record = runs.get("run_1")
    assert record is not None and record.status == RunState.FAILED and record.error == "boom"


def test_terminal_states_never_contradict(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    _create(runs, uid, profile, "run_1")
    runs.transition("run_1", RunState.RUNNING, "go")
    verdict = Verdict.model_validate(_verdict("run_1"))
    assert runs.finish_succeeded("run_1", verdict, "done")
    assert not runs.finish_succeeded("run_1", verdict, "done again")
    assert not runs.finish_failed("run_1", "late", "late")
    record = runs.get("run_1")
    assert record is not None and record.status == RunState.SUCCEEDED and record.error is None
    assert runs.verdict("run_1") == verdict


def test_failed_completion_rolls_back_the_verdict(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    _create(runs, uid, profile, "run_1")  # still queued: SUCCEEDED is illegal
    assert not runs.finish_succeeded("run_1", Verdict.model_validate(_verdict("run_1")), "x")
    assert runs.verdict("run_1") is None


def test_events_and_traces_have_gapless_sequences(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    _create(runs, uid, profile, "run_1")
    runs.transition("run_1", RunState.RUNNING, "go")

    def emit(n: int) -> None:
        runs.append_event("run_1", ProgressKind.AGENT, f"e{n}", agent="market")
        runs.append_trace(_trace(f"market{n}"))

    threads = [threading.Thread(target=emit, args=(n,)) for n in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    events = runs.events_after("run_1", 0)
    assert [e.sequence for e in events] == list(range(1, 8))
    assert runs.events_after("run_1", 4)[0].sequence == 5
    assert events[2].status == RunState.RUNNING
    assert [t.step_id for t in runs.traces("run_1")] == [1, 2, 3, 4, 5]
    assert runs.append_event("nope", ProgressKind.STATUS, "x") is None
    assert runs.append_trace(_trace("x").model_copy(update={"run_id": "nope"})) is None


def test_decision_listing_uses_the_latest_verdict(sessions: sessionmaker[Session]) -> None:
    runs, uid, profile = _run_fixture(sessions)
    _create(runs, uid, profile, "run_1")
    runs.transition("run_1", RunState.RUNNING, "go")
    runs.finish_succeeded("run_1", Verdict.model_validate(_verdict("run_1")), "done")
    listing = SqlIdeaRepository(sessions).list_for_user(uid)
    assert listing[0].latest_decision == Decision.INSUFFICIENT_EVIDENCE


def _trace(agent: str) -> TraceRecord:
    return TraceRecord(
        run_id="run_1",
        step_id=1,
        agent=agent,
        kind=TraceKind.TOOL_CALL,
        latency_ms=1,
        ts=datetime.now(UTC),
    )


def _verdict(run_id: str) -> dict[str, object]:
    return {
        "idea_id": "idea_1",
        "version": 1,
        "run_id": run_id,
        "verdict": "INSUFFICIENT_EVIDENCE",
        "gates": {},
        "weights": {},
        "thresholds": {},
        "scores": [],
        "reason": "Insufficient evidence to reach a decision.",
        "versions": {"engine": "m11@v1", "rubrics": "r", "profile_weights": "w1"},
    }


def test_timestamps_round_trip_as_utc(sessions: sessionmaker[Session]) -> None:
    uid = make_user(sessions)
    _, version = SqlIdeaRepository(sessions).create(uid, "idea_1", "T", "text")
    assert version.created_at.tzinfo is not None
    assert version.created_at.utcoffset() == timedelta(0)
    stored = SqlIdeaRepository(sessions).versions(uid, "idea_1")
    assert stored is not None and stored[1][0].version.created_at.tzinfo is not None


def test_verdict_request_type_is_importable_for_contract_checks() -> None:
    assert VerdictRequest.model_fields["scores"].annotation is not None


def test_schema_has_the_expected_tables(sessions: sessionmaker[Session]) -> None:
    engine = sessions.kw["bind"]
    assert set(inspect(engine).get_table_names()) == {
        "users",
        "revoked_tokens",
        "profiles",
        "ideas",
        "idea_versions",
        "runs",
        "run_events",
        "run_controls",
        "trace_records",
        "replay_records",
        "verdicts",
    }
