"""Static checks on the Batch 5A deployment files (no cluster, no Docker needed)."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "k8s-scoring"


def documents() -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for path in sorted(OVERLAY.glob("*.yaml")):
        docs.extend(d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d)
    return docs


def deployments() -> dict[str, dict[str, Any]]:
    return {d["metadata"]["name"]: d for d in documents() if d["kind"] == "Deployment"}


@pytest.mark.parametrize("name", ["scorers", "model"])
def test_pods_are_hardened(name: str) -> None:
    spec = deployments()[name]["spec"]["template"]["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert spec["securityContext"]["runAsNonRoot"] is True
    for container in spec.get("initContainers", []) + spec["containers"]:
        context = container["securityContext"]
        assert context["allowPrivilegeEscalation"] is False
        assert context["readOnlyRootFilesystem"] is True
        assert context["capabilities"]["drop"] == ["ALL"]
        assert container["resources"]["limits"]["memory"]
        assert ":latest" not in container["image"]


def test_llama_sidecar_is_pinned_local_and_unprivileged() -> None:
    spec = deployments()["model"]["spec"]["template"]["spec"]
    llama = next(c for c in spec["containers"] if c["name"] == "llama")
    assert "@sha256:" in llama["image"]
    assert llama["securityContext"]["runAsUser"] == 10001
    args = llama["args"]
    assert args[args.index("--host") + 1] == "127.0.0.1"
    manifest = json.loads((ROOT / "services/model/models.json").read_text(encoding="utf-8"))
    config = next(d for d in documents() if d["metadata"]["name"] == "model-config")
    model_id = config["data"]["IDEAXIS_MODEL_MODEL_ID"]
    artifact = manifest["models"][model_id]["artifact"]
    ref = {"name": "model-config", "key": "IDEAXIS_MODEL_ARTIFACT"}
    assert config["data"][ref["key"]] == artifact
    assert args[args.index("--model") + 1] == "/models/$(IDEAXIS_MODEL_ARTIFACT)"
    verifier = spec["initContainers"][0]
    assert verifier["name"] == "verify-weights"
    assert verifier["args"][-2:] == ["--artifact", "$(IDEAXIS_MODEL_ARTIFACT)"]
    for container in (llama, verifier):
        env = next(e for e in container["env"] if e["name"] == ref["key"])
        assert env["valueFrom"]["configMapKeyRef"] == ref
    scorers = next(d for d in documents() if d["metadata"]["name"] == "scorers-config")
    assert (
        scorers["data"]["IDEAXIS_SCORERS_PROMPT_VERSION"]
        == (config["data"]["IDEAXIS_MODEL_PROMPT_VERSION"])
    )
    assert all(m["readOnly"] for c in spec["containers"] for m in c.get("volumeMounts", [])
               if m["name"] == "weights")  # fmt: skip


def test_scoring_workloads_have_no_internet_route() -> None:
    policies = [d for d in documents() if d["kind"] == "NetworkPolicy"]
    for policy in policies:
        for rule in policy["spec"].get("egress", []):
            assert all("ipBlock" not in peer for peer in rule["to"])
    config = next(d for d in documents() if d["metadata"]["name"] == "model-config")
    assert config["data"]["IDEAXIS_MODEL_FALLBACK"] == "none"


def test_overlay_rubric_version_matches_rubric_set() -> None:
    rubric_set = yaml.safe_load((ROOT / "rubrics/rubrics.yaml").read_text(encoding="utf-8"))
    kustomization = (OVERLAY / "kustomization.yaml").read_text(encoding="utf-8")
    assert f'value: "{rubric_set["set_version"]}"' in kustomization


@pytest.mark.parametrize("service", ["scorers", "model"])
def test_images_run_as_non_root(service: str) -> None:
    dockerfile = (ROOT / "services" / service / "Dockerfile").read_text(encoding="utf-8")
    assert "USER 10001:10001" in dockerfile
    assert ".gguf" not in dockerfile  # weights are never baked into an image
