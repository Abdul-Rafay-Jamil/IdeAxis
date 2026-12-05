"""Approved delivery profiles and workload image provenance."""

from dataclasses import dataclass
from typing import Literal

ProfileName = Literal["base", "knowledge", "scoring"]
BASE_SERVICES = ("profile", "verdict", "orchestrator", "gateway")
KNOWLEDGE_SERVICES = ("profile", "verdict", "tools", "kb", "scouts", "orchestrator", "gateway")
SCORING_SERVICES = (*KNOWLEDGE_SERVICES[:-2], "model", "scorers", *KNOWLEDGE_SERVICES[-2:])
SCOUT_CRONS = ("scout-hackernews", "scout-github", "scout-devto")
LLAMA_REPOSITORY = "ghcr.io/ggml-org/llama.cpp"
LLAMA_INDEX = (
    LLAMA_REPOSITORY + "@sha256:e386dd5d4767f6494e321f8c8091264c38521ba8f13077c701b3e1c9623a5e60"
)


@dataclass(frozen=True)
class Profile:
    name: ProfileName
    overlay: str
    services: tuple[str, ...]
    migrations: tuple[str, ...]
    crons: tuple[str, ...] = ()

    @property
    def knowledge(self) -> bool:
        return "kb" in self.services

    @property
    def scoring(self) -> bool:
        return "model" in self.services


BASE = Profile("base", "k8s", BASE_SERVICES, ("migrate",))
KNOWLEDGE = Profile(
    "knowledge", "k8s-knowledge", KNOWLEDGE_SERVICES, ("migrate", "kb-migrate"), SCOUT_CRONS
)
SCORING = Profile("scoring", "k8s-scoring", SCORING_SERVICES, KNOWLEDGE.migrations, SCOUT_CRONS)
PROFILES: dict[str, Profile] = {item.name: item for item in (BASE, KNOWLEDGE, SCORING)}
ALL_SERVICES = SCORING.services
