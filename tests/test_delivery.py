import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import (
    delivery,
    delivery_artifacts,
    delivery_evaluation,
    delivery_preflight,
    deploy_release,
)
from scripts.delivery import DeliveryError
from scripts.delivery_inventory import (
    BASE,
    FULL,
    KNOWLEDGE,
    LLAMA_INDEX,
    LLAMA_REPOSITORY,
    SCORING,
    Profile,
)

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
        name: {"kind": "Deployment", "spec": {"template": template(name, "new")}}
        for name in delivery.SERVICES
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
    monkeypatch.setattr(deploy_release, "smoke", lambda *a: None)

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

    def smoke(*args: object) -> None:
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


@pytest.mark.parametrize(
    ("name", "services"),
    [
        ("base", "profile verdict orchestrator gateway"),
        ("knowledge", "profile verdict tools kb scouts orchestrator gateway"),
        ("scoring", "profile verdict tools kb scouts model scorers orchestrator gateway"),
    ],
)
def test_delivery_profile_inventory(
    monkeypatch: pytest.MonkeyPatch, name: str, services: str
) -> None:
    monkeypatch.setenv("IDEAXIS_DELIVERY_PROFILE", name)
    assert delivery.selected_profile().services == tuple(services.split())
    monkeypatch.setenv("IDEAXIS_DELIVERY_PROFILE", "score")
    with pytest.raises(DeliveryError, match="profile"):
        delivery.selected_profile()


def overlay_documents(profile: Profile) -> list[dict[str, Any]]:
    folders = ["k8s"]
    if profile.knowledge:
        folders.append("k8s-knowledge")
    if profile.scoring:
        folders.append("k8s-scoring")
    if profile.name == "full":
        folders.extend(["k8s-full", "k8s-agenticops/runtime"])
    docs = [
        doc
        for folder in folders
        for path in Path(folder).glob("*.yaml")
        if path.name not in {"kustomization.yaml", "kb-reports.yaml", "profile-reports.yaml"}
        for doc in yaml.safe_load_all(path.read_text(encoding="utf-8"))
        if doc
    ]
    for doc in docs:
        doc["metadata"].setdefault("namespace", "ideaxis")
    return docs


def test_full_profile_pins_replay_cleanup_and_scopes_network_and_capacity() -> None:
    docs = overlay_documents(FULL)
    refs = {name: f"{delivery.PREFIX}{name}@{DIGEST}" for name in FULL.services}
    llama = f"{LLAMA_REPOSITORY}@sha256:" + "d" * 64
    candidate = deploy_release.render(
        SOURCE, refs, "migrate-test", profile=FULL, llama=llama, documents=docs
    )
    assert set(candidate) == set(FULL.services + FULL.migrations + FULL.crons)
    cleanup = candidate["replay-retention"]
    assert cleanup["spec"]["suspend"] is True
    assert deploy_release.pod_template(cleanup)["spec"]["containers"][0]["image"] == refs["profile"]
    policies = [doc for doc in docs if doc["kind"] == "NetworkPolicy"]
    delivery_preflight.check_egress(policies, FULL)
    controller = next(
        doc for doc in policies if doc["metadata"]["name"] == "ui-ingress-from-controller"
    )
    del controller["spec"]["ingress"][0]["from"][0]["podSelector"]
    with pytest.raises(DeliveryError, match="cross-namespace ingress"):
        delivery_preflight.check_egress(policies, FULL)
    node = {
        "spec": {},
        "status": {
            "nodeInfo": {"architecture": "amd64", "operatingSystem": "linux"},
            "conditions": [{"type": "Ready", "status": "True"}],
            "allocatable": {"memory": "16Gi", "cpu": "8"},
        },
    }
    capped = delivery_preflight.resource_budget(docs, FULL, node)
    without_hpa = delivery_preflight.resource_budget(
        [doc for doc in docs if doc["kind"] != "HorizontalPodAutoscaler"], FULL, node
    )
    assert capped["required_memory_mib"] == without_hpa["required_memory_mib"] + 384


def test_full_smoke_routes_via_ui_and_keeps_verdict_internal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr(
        deploy_release, "port_check", lambda service, action: action(f"http://{service}")
    )

    from io import BytesIO
    from urllib.response import addinfourl

    def home(url: str, *, timeout: int) -> addinfourl:
        assert url == "http://ui/" and timeout == 15
        from email.message import Message

        headers = Message()
        headers["Content-Type"] = "text/html"
        return addinfourl(BytesIO(b"<html></html>"), headers, url, 200)

    monkeypatch.setattr(deploy_release, "urlopen", home)
    monkeypatch.setattr(
        deploy_release, "gateway_smoke", lambda url, profile: calls.append((url, profile))
    )
    monkeypatch.setattr(deploy_release, "verdict_auth", lambda url: calls.append(url))
    deploy_release.smoke(FULL)
    assert calls == [("http://ui/api", FULL), "http://verdict"]


def test_scoring_render_pins_init_sidecar_and_scheduled_images() -> None:
    refs = {name: f"{delivery.PREFIX}{name}@{DIGEST}" for name in SCORING.services}
    llama = f"{LLAMA_REPOSITORY}@sha256:" + "d" * 64
    docs = overlay_documents(SCORING)
    candidate = deploy_release.render(
        SOURCE, refs, "migrate-test", profile=SCORING, llama=llama, documents=docs
    )
    assert set(candidate) == set(SCORING.services + SCORING.migrations + SCORING.crons)
    model = deploy_release.pod_template(candidate["model"])["spec"]
    assert model["initContainers"][0]["image"] == refs["model"]
    assert {item["name"]: item["image"] for item in model["containers"]} == {
        "model": refs["model"],
        "llama": llama,
    }
    for name in SCORING.crons:
        cron = candidate[name]
        assert cron["spec"]["suspend"]
        assert deploy_release.pod_template(cron)["spec"]["containers"][0]["image"] == refs["scouts"]
    missing = dict(refs)
    del missing["scorers"]
    with pytest.raises(DeliveryError, match="selected profile"):
        deploy_release.render(
            SOURCE, missing, "migrate-test", profile=SCORING, llama=llama, documents=docs
        )
    with pytest.raises(DeliveryError, match="llama"):
        deploy_release.render(SOURCE, refs, "migrate-test", profile=SCORING, documents=docs)


def test_snapshot_artifacts_fail_closed_and_mount_read_only(tmp_path: Path) -> None:
    migration = next(
        doc
        for doc in overlay_documents(KNOWLEDGE)
        if doc["kind"] == "Job" and doc["metadata"]["name"] == "kb-migrate"
    )
    with pytest.raises(DeliveryError, match="IDEAXIS_SNAPSHOT_DIGEST"):
        delivery_artifacts.snapshot_job(migration, "check", "")
    job = delivery_artifacts.snapshot_job(migration, "check", DIGEST)
    pod = deploy_release.pod_template(job)["spec"]
    container = pod["containers"][0]
    assert "env" not in container
    assert container["volumeMounts"][0]["readOnly"]
    assert pod["volumes"][0]["persistentVolumeClaim"]["readOnly"]
    assert pod["securityContext"]["runAsNonRoot"]
    script = container["command"][2].replace("Path('/snapshot')", f"Path({str(tmp_path)!r})")
    with pytest.raises(DeliveryError, match="exit 1"):
        delivery.command(sys.executable, "-c", script, DIGEST.removeprefix("sha256:"))
    restore = delivery_artifacts.snapshot_job(migration, "restore", DIGEST, restore=True)
    assert deploy_release.pod_template(restore)["metadata"]["labels"] == {"app": "kb-migrate"}
    assert deploy_release.pod_template(restore)["spec"]["containers"][0]["env"]


@pytest.mark.parametrize(
    "failure", ["snapshot", "migrate-test", "kb-migrate-test", "candidate-smoke", None]
)
def test_knowledge_rollout_orders_artifacts_and_migrations_before_app_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str | None
) -> None:
    writes = fake_rollout(monkeypatch, tmp_path)
    candidate = {
        name: {"kind": "Deployment", "spec": {"template": template(name, "new")}}
        for name in KNOWLEDGE.services
    }
    for name in KNOWLEDGE.migrations:
        candidate[name] = {"metadata": {"name": f"{name}-test"}}
    job_template = {"spec": {"template": template("scouts", "new")}}
    for name in KNOWLEDGE.crons:
        candidate[name] = {"spec": {"jobTemplate": job_template}}
    monkeypatch.setattr(deploy_release, "patch_cron", lambda *a: None)
    monkeypatch.setattr(
        deploy_release, "read", lambda *a: {"spec": {"suspend": True, "jobTemplate": job_template}}
    )
    order: list[str] = []

    def run_job(job: dict[str, Any]) -> None:
        assert not writes
        name = job["metadata"]["name"]
        order.append(name)
        if name == failure:
            raise DeliveryError("controlled prerequisite failure")

    monkeypatch.setattr(deploy_release, "run_job", run_job)
    if failure == "candidate-smoke":
        phases = iter([False, True, False])

        def smoke(_profile: Profile) -> None:
            if next(phases):
                raise DeliveryError("candidate smoke failed")

        monkeypatch.setattr(deploy_release, "smoke", smoke)
    report: dict[str, Any] = {}
    args = (candidate, report, {name: DIGEST for name in KNOWLEDGE.services})
    artifacts = ({"metadata": {"name": "snapshot"}},)
    expected = ["snapshot", "migrate-test", "kb-migrate-test"]
    if failure is None:
        deploy_release.rollout(*args, profile=KNOWLEDGE, artifact_jobs=artifacts)
        assert writes == [(name, "new") for name in KNOWLEDGE.services]
        assert order == expected
    elif failure == "candidate-smoke":
        with pytest.raises(DeliveryError, match="candidate smoke failed"):
            deploy_release.rollout(*args, profile=KNOWLEDGE, artifact_jobs=artifacts)
        assert order == expected
        assert writes == [(name, "new") for name in KNOWLEDGE.services] + [
            (name, "old") for name in reversed(KNOWLEDGE.services)
        ]
        assert report["rollback"]["status"] == "verified"
    else:
        with pytest.raises(DeliveryError, match="prerequisite failure"):
            deploy_release.rollout(*args, profile=KNOWLEDGE, artifact_jobs=artifacts)
        assert not writes
        assert order == expected[: expected.index(failure) + 1]


def test_scoring_preflight_budget_and_least_privilege() -> None:
    node: dict[str, Any] = {
        "spec": {},
        "status": {
            "nodeInfo": {"architecture": "amd64", "operatingSystem": "linux"},
            "conditions": [{"type": "Ready", "status": "True"}],
            "allocatable": {"memory": "3840Mi", "cpu": "4"},
        },
    }
    docs = overlay_documents(SCORING)
    with pytest.raises(DeliveryError, match="Insufficient allocatable resources"):
        delivery_preflight.resource_budget(docs, SCORING, node)
    node["status"]["allocatable"]["memory"] = "16Gi"
    assert delivery_preflight.resource_budget(docs, SCORING, node)["required_memory_mib"] >= 6144
    rbac = list(yaml.safe_load_all(Path("k8s/delivery/rbac.yaml").read_text(encoding="utf-8")))
    role = next(doc for doc in rbac if doc["kind"] == "Role")
    deploy = next(
        rule
        for rule in role["rules"]
        if "patch" in rule["verbs"] and "deployments" in rule["resources"]
    )
    assert set(deploy["resourceNames"]) == set(FULL.services)
    cluster_role = next(doc for doc in rbac if doc["kind"] == "ClusterRole")
    assert cluster_role["rules"] == [
        {
            "apiGroups": [""],
            "resources": ["namespaces", "nodes"],
            "resourceNames": ["ideaxis"],
            "verbs": ["get"],
        }
    ]
    for rule in role["rules"]:
        assert not {"*", "delete", "deletecollection"} & set(rule["verbs"])
        assert not {"*", "pods/exec"} & set(rule["resources"])
        if {"secrets", "persistentvolumeclaims", "networkpolicies"} & set(rule["resources"]):
            assert set(rule["verbs"]) <= {"get", "list"}


@pytest.mark.parametrize("profile", [BASE, KNOWLEDGE, SCORING])
def test_network_policy_rejects_missing_route_and_extra_egress(profile: Profile) -> None:
    policies = [doc for doc in overlay_documents(profile) if doc["kind"] == "NetworkPolicy"]
    delivery_preflight.check_egress(policies, profile)
    gateway = next(doc for doc in policies if doc["metadata"]["name"] == "gateway-egress")
    gateway["spec"]["egress"][0]["ports"] = []
    with pytest.raises(DeliveryError, match="explicit TCP ports"):
        delivery_preflight.check_egress(policies, profile)
    with pytest.raises(DeliveryError, match="Missing"):
        delivery_preflight.check_egress([doc for doc in policies if doc is not gateway], profile)


def test_release_rejects_an_active_provisional_baseline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("IDEAXIS_SNAPSHOT_DIR", raising=False)
    monkeypatch.setattr(delivery_evaluation, "command", lambda *a: "")
    monkeypatch.setattr(delivery_evaluation, "revision", lambda: SOURCE)
    monkeypatch.setattr(delivery_evaluation, "REPORT", tmp_path / "report.json")
    policy = tmp_path / "baseline.json"
    candidate = tmp_path / "candidate.json"
    policy.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "state": "active",
                "required_suites": list(delivery_evaluation.REQUIRED),
                "suites": {name: {"kind": "development"} for name in delivery_evaluation.REQUIRED},
            }
        )
    )
    candidate.write_text("{}")
    monkeypatch.setattr(delivery_evaluation, "POLICY", policy)
    with pytest.raises(DeliveryError, match="Provisional baselines"):
        delivery_evaluation.evaluate("release", candidate)


@pytest.mark.parametrize("scan", ["not_passed", "passed"])
def test_scoring_evidence_requires_passing_sidecar_scan(scan: str) -> None:
    llama = {
        "index": LLAMA_INDEX,
        "platform": "linux/amd64",
        "reference": f"{LLAMA_REPOSITORY}@{DIGEST}",
        "scan": scan,
        "local_image_id": DIGEST,
    }
    if scan == "passed":
        assert delivery.sidecar_report(llama) == llama["reference"]
    else:
        with pytest.raises(DeliveryError, match="no passing scan evidence"):
            delivery.sidecar_report(llama)


def test_patched_llama_image_builds_from_the_pinned_upstream_digest() -> None:
    path = Path(__file__).resolve().parents[1] / "services" / "llama" / "Dockerfile"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert f"FROM {LLAMA_INDEX}" in lines
