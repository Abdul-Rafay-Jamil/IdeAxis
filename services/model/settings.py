"""M10 configuration. Variables use the ``IDEAXIS_MODEL_`` prefix; nothing secret lives here.

The hosted fallback's API key belongs to M5, never to M10: M10 reaches a hosted model only
through M5's ``/internal/inference`` route, so M10 itself needs no internet access.
"""

import json
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import SettingsConfigDict

from shared.http import ServiceSettings

MANIFEST = Path(__file__).with_name("models.json")


class ModelSettings(ServiceSettings):
    model_config = SettingsConfigDict(env_prefix="IDEAXIS_MODEL_", env_ignore_empty=True)

    internal_token: SecretStr
    # "llamacpp": a local GGUF model served by llama.cpp in the same pod (pretrained or
    # fine-tuned, as the manifest says). "hosted": every call goes to the hosted model via M5.
    # "fixture": deterministic TEST output, labelled as such; never use it for real runs.
    provider: Literal["llamacpp", "hosted", "fixture"] = "llamacpp"
    model_id: str = "qwen2.5-1.5b-instruct-q4_k_m"
    manifest_path: Path = MANIFEST
    runtime_url: str = "http://127.0.0.1:8080"
    # v2 is the version benchmarked so far. v3 (decision D1) also needs M9 to be set to v3.
    prompt_version: Literal["m10-prompt@v2", "m10-prompt@v3"] = "m10-prompt@v2"
    # Only "hosted" exists. It is used after the local model fails validation twice, and,
    # when enabled, when the local runtime is unavailable. Every fallback is labelled.
    fallback: Literal["none", "hosted"] = "none"
    fallback_on_unavailable: bool = False
    tools_url: str = "http://tools:8000"
    max_concurrency: int = Field(default=1, ge=1, le=8)
    max_queue: int = Field(default=8, ge=0, le=64)
    queue_timeout_seconds: float = Field(default=300.0, gt=0, le=1800)
    generation_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    hosted_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    max_input_chars: int = Field(default=24_000, ge=2_000, le=100_000)
    max_output_tokens: int = Field(default=400, ge=64, le=2048)

    @field_validator("internal_token")
    @classmethod
    def check_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("the internal token must contain at least 32 characters")
        return value

    @model_validator(mode="after")
    def check_combination(self) -> Self:
        if self.provider != "llamacpp" and self.fallback != "none":
            raise ValueError("a fallback only applies to the local llama.cpp provider")
        if self.provider == "llamacpp":
            load_manifest_entry(self.manifest_path, self.model_id)
        return self


def load_manifest_entry(path: Path, model_id: str) -> dict[str, Any]:
    models: dict[str, dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["models"]
    if model_id not in models:
        raise ValueError(f"model {model_id!r} is not in the pinned manifest")
    entry = models[model_id]
    if entry.get("kind") not in ("pretrained", "finetuned"):
        raise ValueError("a local model must be 'pretrained' or 'finetuned'")
    return entry
