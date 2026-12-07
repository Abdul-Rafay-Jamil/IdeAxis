"""Composition root for the M3 service."""

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field

import httpx2

from services.orchestrator.challenge import ChallengeWorkflow
from services.orchestrator.critique import CriticFlow
from services.orchestrator.discovery import (
    DiscoverWorkflow,
    DiscoveryServices,
    DiscoveryStore,
    WorkflowRouter,
)
from services.orchestrator.dispatch import AsyncioDispatcher
from services.orchestrator.fixtures import FixtureEvidenceProvider, fixture_agents
from services.orchestrator.http_store import HttpRunStore, HttpScoringCache
from services.orchestrator.kb_provider import M6EvidenceProvider
from services.orchestrator.ports import (
    ConfiguredApproval,
    EvidenceProvider,
    MaterialClarification,
    RunStore,
    ScorerIdentity,
    ScoringCache,
    StepBudget,
    ValidationAgent,
    VerdictClient,
)
from services.orchestrator.retry import RetryPolicy
from services.orchestrator.scoring_client import M9ScorerIdentity, m9_agents
from services.orchestrator.settings import OrchestratorSettings
from services.orchestrator.verdict_client import HttpVerdictClient
from services.orchestrator.workflow import ValidateWorkflow, WorkflowConfig
from shared.internal import HEADER
from shared.internal_client import InternalClient
from shared.schemas.runs import RunState

logger = logging.getLogger("ideaxis.orchestrator")


@dataclass
class OrchestratorContainer:
    settings: OrchestratorSettings
    store: RunStore
    workflow: ValidateWorkflow
    dispatcher: AsyncioDispatcher
    verdicts: HttpVerdictClient | None = None
    knowledge_base: InternalClient | None = None  # probed for readiness in "m6" mode
    scorers: InternalClient | None = None  # probed for readiness in "m9" mode
    _closers: list[httpx2.Client | httpx2.AsyncClient] = field(default_factory=list)
    _recovery: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await self.dispatcher.start()
        self._recovery = asyncio.create_task(self._recovery_loop())

    async def stop(self) -> None:
        if self._recovery is not None:
            self._recovery.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recovery
        await self.dispatcher.stop()
        for client in self._closers:
            if isinstance(client, httpx2.AsyncClient):
                await client.aclose()
            else:
                client.close()

    async def ready(self) -> bool:
        """Ready when M2, M11, and (when configured) M6 and M9 answer their readiness probes."""
        checks = [asyncio.to_thread(self._profile_ready)]
        if self.verdicts is not None:
            checks.append(self.verdicts.ready())
        if self.knowledge_base is not None:
            checks.append(asyncio.to_thread(self.knowledge_base.ready))
        if self.scorers is not None:
            checks.append(asyncio.to_thread(self.scorers.ready))
        return all(await asyncio.gather(*checks))

    def _profile_ready(self) -> bool:
        ready = getattr(self.store, "ready", None)
        return bool(ready()) if callable(ready) else True

    async def recover_once(self) -> tuple[int, int]:
        """Re-dispatch stale queued runs and fail runs abandoned mid-flight.

        Execution is idempotent, so an extra dispatch is harmless. A running run is considered
        abandoned only after ``stale_running_seconds``, which exceeds the bounded workflow time.
        """
        settings = self.settings
        queued = await asyncio.to_thread(
            self.store.stale, [RunState.QUEUED], settings.stale_queued_seconds
        )
        for run_id in await asyncio.to_thread(self.store.recover_approvals):
            self.dispatcher.submit(run_id)
        for run in queued:
            self.dispatcher.submit(run.id)
        running = await asyncio.to_thread(
            self.store.stale, [RunState.RUNNING], settings.stale_running_seconds
        )
        for run in running:
            await asyncio.to_thread(
                self.store.finish_failed,
                run.id,
                "interrupted",
                "The run stopped making progress and was closed.",
            )
        return len(queued), len(running)

    async def _recovery_loop(self) -> None:
        while True:
            try:
                await self.recover_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "recovery_failed", extra={"fields": {"exception_type": type(exc).__name__}}
                )
            await asyncio.sleep(self.settings.recovery_interval_seconds)


def build_orchestrator_container(
    settings: OrchestratorSettings,
    *,
    store: RunStore | None = None,
    cache: ScoringCache | None = None,
    verdict_client: VerdictClient | None = None,
    evidence: EvidenceProvider | None = None,
    agents: list[ValidationAgent] | None = None,
    scorer_identity: ScorerIdentity | None = None,
    discovery_store: DiscoveryStore | None = None,
    discovery_http: httpx2.AsyncClient | None = None,
    critic_http: httpx2.AsyncClient | None = None,
) -> OrchestratorContainer:
    closers: list[httpx2.Client | httpx2.AsyncClient] = []
    token = settings.internal_token.get_secret_value()
    if store is None or cache is None:
        http = httpx2.Client(
            base_url=settings.profile_url,
            timeout=settings.profile_timeout_seconds,
            headers={HEADER: token},
        )
        closers.append(http)
        internal = InternalClient(http, token)
        store = store or HttpRunStore(internal)
        cache = cache or HttpScoringCache(internal)
    verdicts: HttpVerdictClient | None = None
    if verdict_client is None:
        verdict_http = httpx2.AsyncClient(
            base_url=settings.verdict_url,
            timeout=settings.verdict_timeout_seconds,
            headers={HEADER: token},
        )
        closers.append(verdict_http)
        verdicts = HttpVerdictClient(verdict_http)
        verdict_client = verdicts
    elif isinstance(verdict_client, HttpVerdictClient):
        verdicts = verdict_client
    provider: EvidenceProvider
    kb_ready: InternalClient | None = None
    if evidence is not None:
        provider = evidence
    elif settings.evidence_provider == "m6":
        kb_http = httpx2.AsyncClient(base_url=settings.kb_url, timeout=settings.kb_timeout_seconds)
        scouts_http = None
        if settings.scouts_url:
            scouts_http = httpx2.AsyncClient(
                base_url=settings.scouts_url, timeout=settings.scouts_timeout_seconds
            )
            closers.append(scouts_http)
        closers.append(kb_http)
        provider = M6EvidenceProvider(
            kb_http, token, scouts=scouts_http, min_items=settings.evidence_min_items
        )
        kb_probe = httpx2.Client(base_url=settings.kb_url, timeout=5)
        closers.append(kb_probe)
        kb_ready = InternalClient(kb_probe, token)
    else:
        provider = FixtureEvidenceProvider(
            settings.mock_default_scenario, settings.mock_markers_enabled
        )
    scorers_ready: InternalClient | None = None
    scorers: list[ValidationAgent]
    if agents is not None:
        scorers = agents
    elif settings.scorer_provider == "m9":
        scorers_http = httpx2.AsyncClient(
            base_url=settings.scorers_url, timeout=settings.scorer_timeout_seconds
        )
        closers.append(scorers_http)
        scorers = list(m9_agents(scorers_http, token))
        scorer_identity = scorer_identity or M9ScorerIdentity(scorers_http, token)
        scorers_probe = httpx2.Client(base_url=settings.scorers_url, timeout=5)
        closers.append(scorers_probe)
        scorers_ready = InternalClient(scorers_probe, token)
    else:
        scorers = list(
            fixture_agents(settings.mock_default_scenario, settings.mock_markers_enabled)
        )
    critic = None
    if verdicts is not None and (settings.critic_url or critic_http is not None):
        if critic_http is None:
            assert settings.critic_url is not None
            critic_http = httpx2.AsyncClient(
                base_url=settings.critic_url,
                timeout=settings.critic_timeout_seconds,
                trust_env=False,
            )
            closers.append(critic_http)
        critic = CriticFlow(
            critic_http,
            token,
            verdicts,
            RetryPolicy(
                settings.retry_attempts,
                settings.critic_timeout_seconds,
                settings.retry_backoff_seconds,
            ),
        )
    workflow = ValidateWorkflow(
        store,
        provider,
        scorers,
        verdict_client,
        cache,
        WorkflowConfig(
            rubrics_version=settings.rubrics_version,
            retry=RetryPolicy(
                attempts=settings.retry_attempts,
                timeout_seconds=settings.scorer_timeout_seconds,
                backoff_seconds=settings.retry_backoff_seconds,
            ),
            cache_ttl_seconds=settings.cache_ttl_seconds,
            completion_tokens_per_attempt=settings.completion_tokens_per_attempt,
            input_tokens_per_attempt=settings.input_tokens_per_attempt,
            approval_max_extra_pages=settings.approval_max_extra_pages,
            approval_ttl_seconds=settings.approval_ttl_seconds,
        ),
        clarification=MaterialClarification(),
        approvals=ConfiguredApproval(settings.approval_actions),
        budget=StepBudget(
            max_steps=settings.max_run_steps,
            max_calls=settings.max_run_calls,
            max_pages=settings.max_run_pages,
            max_tokens=settings.max_run_completion_tokens,
            max_input_tokens=settings.max_run_input_tokens,
            max_model_calls=settings.max_run_model_calls,
            max_cost_usd=settings.max_run_cost_usd,
        ),
        scorer_identity=scorer_identity,
        critic=critic,
    )
    discover = None
    challenge = None
    discovery_store = discovery_store or (store if isinstance(store, HttpRunStore) else None)
    if settings.scorer_provider == "m9" and discovery_store is not None:
        if discovery_http is None:
            discovery_http = httpx2.AsyncClient(
                timeout=settings.discover_stage_timeout_seconds,
                trust_env=False,
            )
            closers.append(discovery_http)
        candidate_validation = ValidateWorkflow(
            store,
            M6EvidenceProvider(discovery_http, token, base_url=settings.kb_url),
            scorers,
            verdict_client,
            cache,
            WorkflowConfig(
                rubrics_version=settings.rubrics_version,
                retry=RetryPolicy(
                    settings.retry_attempts,
                    settings.scorer_timeout_seconds,
                    settings.retry_backoff_seconds,
                ),
            ),
            budget=StepBudget(
                max_steps=40,
                max_calls=settings.max_run_calls * 4,
                max_pages=0,
                max_tokens=settings.max_run_completion_tokens * 4,
                max_input_tokens=settings.max_run_input_tokens * 4,
                max_model_calls=settings.max_run_model_calls * 4,
                max_cost_usd=0,
            ),
            critic=critic,
        )
        discover = DiscoverWorkflow(
            discovery_store,
            DiscoveryServices(
                discovery_http,
                token,
                settings.analyst_url,
                settings.kb_url,
                settings.ideation_url,
            ),
            candidate_validation,
            RetryPolicy(
                settings.retry_attempts,
                settings.discover_stage_timeout_seconds,
                settings.retry_backoff_seconds,
            ),
            min(settings.discover_timeout_seconds, settings.stale_running_seconds - 1),
        )
        if critic is not None and isinstance(store, HttpRunStore):
            challenge = ChallengeWorkflow(
                store,
                critic,
                candidate_validation,
                min(settings.challenge_timeout_seconds, settings.stale_running_seconds - 1),
            )
    return OrchestratorContainer(
        settings=settings,
        store=store,
        workflow=workflow,
        dispatcher=AsyncioDispatcher(
            WorkflowRouter(store, workflow, discover, challenge),
            settings.max_concurrent_runs,
        ),
        verdicts=verdicts,
        knowledge_base=kb_ready,
        scorers=scorers_ready,
        _closers=closers,
    )
