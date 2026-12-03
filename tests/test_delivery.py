import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

from scripts import delivery, delivery_evaluation, deploy_release
from scripts.delivery import DeliveryError

SOURCE = "a" * 40
DIGEST = "sha256:" + "b" * 64
EXAMPLE_UID = "00000000-0000-4000-8000-000000000001"


def template(name: str, image: str) -> dict[str, Any]:
    return {
        "metadata": {"labels": {"app": name}},
        "spec": {"containers": [{"name": name, "image": image}]},
    }


@pytest.mark.parametrize("source", ["latest", "abcd123", "b" * 41, "../../main", "A" * 40])
def test_image_names_require_full_git_revision(source: str) -> None:
    with pytest.raises(DeliveryError):
        delivery.image_tag("gateway", source)
    assert delivery.image_tag("gateway", SOURCE) == f"{delivery.PREFIX}gateway:{SOURCE}"
    with pytest.raises(DeliveryError):
        delivery.image_tag("fake", SOURCE)


@pytest.mark.parametrize(
    "reference",
    [
        "other.invalid/ideaxis-gateway",
        "ghcr.io/abdul-rafay-jamil/ideaxis-profile",
        "ghcr.io/abdul-rafay-jamil/ideaxis-gateway:latest",
    ],
)
def test_wrong_registry_digest_is_rejected(reference: str) -> None:
    with pytest.raises(DeliveryError):
        delivery.image_digest("gateway", f"{reference}@{DIGEST}")


def test_only_current_upstream_main_is_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = iter([SOURCE, "", f"{'b' * 40}\trefs/heads/main"])
    monkeypatch.setattr(delivery, "command", lambda *a, **kw: next(calls))
    with pytest.raises(DeliveryError, match="current upstream main"):
        delivery.revision(trusted=True)


def test_subprocess_secret_input_is_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    fake = "sensitive-test-marker"
    with pytest.raises(DeliveryError) as failure:
        delivery.command(
            sys.executable,
            "-c",
            "import sys; print(sys.stdin.read(), file=sys.stderr); sys.exit(6)",
            secret_input=fake,
            capture=True,
        )
    assert "exit 6" in str(failure.value)
    assert fake not in str(failure.value) + capsys.readouterr().err


def test_failed_scan_stops_remaining_builds_and_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(delivery, "IMAGES", tmp_path / "images.json")
    monkeypatch.setattr(delivery, "revision", lambda: SOURCE)
    calls = []

    def run(*args: str, **kwargs: Any) -> str:
        calls.append(args)
        if args[0] == "trivy":
            raise DeliveryError("trivy image failed (exit 2).")
        return DIGEST

    monkeypatch.setattr(delivery, "command", run)
    with pytest.raises(DeliveryError):
        delivery.build()
    assert [item[0] for item in calls] == ["docker", "docker", "trivy"]
    report = json.loads(delivery.IMAGES.read_text())
    assert report["services"]["profile"]["scan"] == "fixable_high_or_critical"
    assert report["services"]["profile"]["publication"] == "not_run"
    with pytest.raises(DeliveryError):
        delivery.image_report(SOURCE)


def test_context_uid_mismatch_blocks_before_other_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    args_seen = []
    monkeypatch.setenv("IDEAXIS_NAMESPACE_UID", EXAMPLE_UID)

    def run(*args: str, **kwargs: Any) -> str:
        args_seen.append(args)
        return "00000000-0000-4000-8000-000000000002"

    monkeypatch.setattr(deploy_release, "command", run)
    with pytest.raises(DeliveryError, match="UID mismatch"):
        deploy_release.preflight()
    assert len(args_seen) == 1
    assert args_seen[0][:3] == ("kubectl", "--context=ideaxis", "--namespace=ideaxis")


def test_render_keeps_base_policy_and_scopes_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    resources = []
    for path in (
        Path("k8s") / f"{name}.yaml" for name in (*delivery.SERVICES, "migrate-job", "postgres")
    ):
        for doc in yaml.safe_load_all(path.read_text()):
            doc["metadata"]["namespace"] = "ideaxis"
            resources.append(doc)
    monkeypatch.setattr(deploy_release, "kubectl", lambda *a, **kw: yaml.safe_dump_all(resources))
    image_refs = {name: f"{delivery.PREFIX}{name}@{DIGEST}" for name in delivery.SERVICES}
    workloads = deploy_release.render(SOURCE, image_refs, "migrate-test")
    assert set(workloads) == {*delivery.SERVICES, "migrate"}
    assert workloads["migrate"]["metadata"]["name"] == "migrate-test"
    assert workloads["migrate"]["spec"]["template"]["metadata"]["labels"]["app"] == "migrate"
    for name, doc in workloads.items():
        pod = doc["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"]
        assert pod["imagePullSecrets"] == [{"name": "registry-pull"}]
        service = "profile" if name == "migrate" else name
        assert pod["containers"][0]["image"] == image_refs[service]


def test_smoke_failure_propagates_nonzero() -> None:
    with pytest.raises(DeliveryError, match="exit 7"):
        delivery.command(sys.executable, "-c", "import sys; sys.exit(7)")


@pytest.mark.parametrize("status_kind", ["manifest", "config", "mismatch", "mixed"])
def test_candidate_requires_correct_runtime_identity(
    monkeypatch: pytest.MonkeyPatch, status_kind: str
) -> None:
    name = "gateway"
    ref = f"{delivery.PREFIX}{name}@{DIGEST}"
    scanned_id = "sha256:" + "c" * 64
    wrong_id = "sha256:" + "d" * 64
    runtime_ids = {
        "manifest": [f"docker-pullable://{ref}"],
        "config": [f"containerd://{scanned_id}"],
        "mismatch": [wrong_id],
        "mixed": [f"docker-pullable://{ref}", wrong_id],
    }[status_kind]
    pods = {
        "items": [
            {
                "metadata": {},
                "status": {
                    "containerStatuses": [
                        {"name": name, "ready": True, "image": ref, "imageID": identity}
                    ]
                },
            }
            for identity in runtime_ids
        ]
    }
    monkeypatch.setattr(deploy_release, "kubectl", lambda *a, **kw: "")
    monkeypatch.setattr(deploy_release, "current_template", lambda name: template(name, ref))
    monkeypatch.setattr(deploy_release, "read", lambda *a: pods)
    if status_kind in {"mismatch", "mixed"}:
        with pytest.raises(DeliveryError, match="Runtime image digest differs"):
            deploy_release.wait_ready(name, ref, scanned_id)
    else:
        assert deploy_release.wait_ready(name, ref, scanned_id) == runtime_ids


def test_failed_migration_never_mutates_deployments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    writes = fake_rollout(monkeypatch, tmp_path)

    def failed(*args: str) -> None:
        raise DeliveryError("migration failed")

    monkeypatch.setattr(deploy_release, "wait_migration", failed)
    with pytest.raises(DeliveryError, match="migration failed"):
        deploy_release.rollout(workloads(), {}, {name: DIGEST for name in delivery.SERVICES})
    assert writes == []


def workloads() -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {
        name: {"spec": {"template": template(name, "new")}} for name in delivery.SERVICES
    }
    entries["migrate"] = {"metadata": {"name": "migrate-test"}}
    return entries


def fake_rollout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, str]]:
    writes = []
    monkeypatch.setattr(deploy_release, "REPORT", tmp_path / "report.json")
    monkeypatch.setattr(deploy_release, "current_template", lambda name: template(name, "old"))
    monkeypatch.setattr(deploy_release, "wait_ready", lambda name, image, scanned_id=None: [image])
    monkeypatch.setattr(deploy_release, "manifest_command", lambda *a: None)
    monkeypatch.setattr(deploy_release, "wait_migration", lambda *a: None)
    monkeypatch.setattr(deploy_release, "smoke", lambda: None)

    def patch(name: str, value: dict[str, Any], *flags: str) -> None:
        if not flags:
            writes.append((name, deploy_release.template_image(value, name)))

    monkeypatch.setattr(deploy_release, "patch_template", patch)
    return writes


def test_failed_candidate_smoke_restores_and_verifies_originals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    writes = fake_rollout(monkeypatch, tmp_path)
    sequence = iter([False, True, False])

    def smoke() -> None:
        if next(sequence):
            raise DeliveryError("controlled smoke failure")

    monkeypatch.setattr(deploy_release, "smoke", smoke)
    report: dict[str, Any] = {}
    with pytest.raises(DeliveryError, match="controlled smoke failure"):
        deploy_release.rollout(workloads(), report, {name: DIGEST for name in delivery.SERVICES})
    assert writes == [(name, "new") for name in delivery.SERVICES] + [
        (name, "old") for name in reversed(delivery.SERVICES)
    ]
    assert report["rollback"]["status"] == "verified"


def test_real_release_blocks_missing_mandatory_evaluation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "evaluation.json"
    monkeypatch.setattr(delivery_evaluation, "command", lambda *a: "")
    monkeypatch.setattr(delivery_evaluation, "revision", lambda: SOURCE)
    monkeypatch.setattr(delivery_evaluation, "REPORT", path)
    delivery_evaluation.evaluate("nightly", None)
    assert json.loads(path.read_text())["mandatory"] == "unavailable"
    with pytest.raises(DeliveryError, match="Release is blocked"):
        delivery_evaluation.evaluate("release", None)
    assert json.loads(path.read_text())["fixtures"] == "passed"


def test_evaluation_rejects_regressions_and_wrong_identity() -> None:
    baseline: dict[str, Any] = {
        "schema_version": 1,
        "baseline_version": "v1",
        "suites": {
            name: {
                "dataset_version": "fixture-v1",
                "metrics": {"accuracy": {"direction": "min", "threshold": 0.8}},
            }
            for name in delivery_evaluation.REQUIRED
        },
    }
    actual: dict[str, Any] = {
        "schema_version": 1,
        "baseline_version": "v1",
        "revision": SOURCE,
        "suites": {
            name: {"dataset_version": "fixture-v1", "metrics": {"accuracy": 0.8}}
            for name in delivery_evaluation.REQUIRED
        },
    }
    assert delivery_evaluation.compare(baseline, actual, SOURCE) == []
    actual["suites"]["agenticops"]["metrics"]["accuracy"] = 0.7999
    assert delivery_evaluation.compare(baseline, actual, SOURCE) == ["agenticops.accuracy"]
    with pytest.raises(DeliveryError, match="Incompatible baseline"):
        delivery_evaluation.compare(baseline, actual, "c" * 40)
    actual["suites"]["agenticops"]["metrics"]["accuracy"] = float("nan")
    with pytest.raises(DeliveryError, match="Invalid evaluation"):
        delivery_evaluation.compare(baseline, actual, SOURCE)
