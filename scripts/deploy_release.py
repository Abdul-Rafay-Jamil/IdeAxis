"""Roll out scanned images to the existing IdeAxis namespace and verify or restore."""

import argparse
import copy
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import yaml

from scripts.delivery import (
    ARTIFACTS,
    DIGEST,
    DeliveryError,
    command,
    image_digest,
    image_report,
    revision,
    selected_profile,
    sidecar_report,
    write_report,
)
from scripts.delivery_artifacts import SNAPSHOT_PVC, WEIGHTS_PVC, snapshot_job, weights_job
from scripts.delivery_inventory import BASE, LLAMA_INDEX, Profile
from scripts.delivery_preflight import TARGET, check_egress, resource_budget

NODE = "ideaxis"
RELEASE_LABEL = "ideaxis.dev/revision"
REPORT = ARTIFACTS / "deployment.json"
KUBE = ("kubectl", f"--context={TARGET}", f"--namespace={TARGET}")


def kubectl(*args: str, capture: bool = False, timeout: int = 30) -> str:
    return command(*KUBE, *args, capture=capture, timeout=timeout)


def read(*args: str) -> Any:
    return json.loads(kubectl(*args, "-o", "json", capture=True))


def preflight(profile: Profile = BASE) -> None:
    # The context name is fixed, and independently pin the existing namespace identity.
    expected = os.environ.get("IDEAXIS_NAMESPACE_UID", "")
    if not expected or str(UUID(expected)) != expected:
        raise DeliveryError("Set IDEAXIS_NAMESPACE_UID to the authorized namespace UID.")
    uid = kubectl("get", "namespace", TARGET, "-o", "jsonpath={.metadata.uid}", capture=True)
    if uid != expected:
        raise DeliveryError("Namespace UID mismatch. No deployment changes were made.")
    check_datastores(profile)


def check_datastores(profile: Profile = BASE) -> None:
    secrets = ["profile-secrets", "postgres-credentials", "internal-auth", "registry-pull"]
    claims = ["data-postgres-0"]
    if profile.knowledge:
        secrets.append("kb-secrets")
        claims.append(SNAPSHOT_PVC)
    if profile.scoring:
        claims.append(WEIGHTS_PVC)
    if profile.name == "full":
        claims.append("agenticops-reports")
        secrets.append("replay-retention-db")
    for name in secrets:
        kubectl("get", "secret", name, "-o", "name", capture=True)
    for name in claims:
        if read("get", "pvc", name)["status"]["phase"] != "Bound":
            raise DeliveryError(f"Required PVC {name} must already be bound.")
    kubectl("rollout", "status", "statefulset/postgres", "--timeout=60s", timeout=70)
    kubectl("rollout", "status", "deployment/redis", "--timeout=60s", timeout=70)


def overlay(profile: Profile) -> list[dict[str, Any]]:
    return list(yaml.safe_load_all(kubectl("kustomize", profile.overlay, capture=True)))


def pod_template(doc: dict[str, Any]) -> dict[str, Any]:
    spec = doc["spec"]
    template: dict[str, Any] = (
        spec["jobTemplate"]["spec"]["template"] if doc["kind"] == "CronJob" else spec["template"]
    )
    return template


def expectations(profile: Profile) -> dict[str, tuple[str, dict[str, str]]]:
    expected = {name: ("Deployment", {name: name}) for name in profile.services}
    expected["migrate"] = ("Job", {"migrate": "profile"})
    if profile.knowledge:
        expected["kb-migrate"] = ("Job", {"kb-migrate": "kb"})
        expected.update(
            {
                name: ("CronJob", {"scout": "scouts"})
                for name in profile.crons
                if name != "replay-retention"
            }
        )
    if profile.name == "full":
        expected["replay-retention"] = ("CronJob", {"cleanup": "profile"})
    if profile.scoring:
        expected["model"] = (
            "Deployment",
            {"model": "model", "verify-weights": "model", "llama": LLAMA_INDEX},
        )
    return expected


def render(
    source: str,
    references: dict[str, str],
    job_name: str,
    *,
    profile: Profile = BASE,
    llama: str | None = None,
    documents: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    documents = overlay(profile) if documents is None else documents
    expected = expectations(profile)
    if set(references) != set(profile.services):
        raise DeliveryError("Release image references do not match the selected profile.")
    result: dict[str, dict[str, Any]] = {}
    for raw in documents:
        kind, name = raw["kind"], raw["metadata"]["name"]
        if kind not in {"Deployment", "Job", "CronJob"} or (kind, name) == ("Deployment", "redis"):
            continue
        if name not in expected or kind != expected[name][0]:
            raise DeliveryError(f"Unexpected workload {kind}/{name} in delivery profile.")
        if raw["metadata"]["namespace"] != TARGET or name in result:
            raise DeliveryError("Unexpected namespace or duplicate workload in manifests.")
        doc = copy.deepcopy(raw)
        template = pod_template(doc)
        template["metadata"].setdefault("annotations", {})[RELEASE_LABEL] = source
        template["spec"]["imagePullSecrets"] = [{"name": "registry-pull"}]
        template["spec"].setdefault("nodeSelector", {})["kubernetes.io/hostname"] = NODE
        template["spec"]["nodeSelector"]["kubernetes.io/arch"] = "amd64"
        containers = template["spec"]["containers"] + template["spec"].get("initContainers", [])
        records = expected[name][1]
        if len(containers) != len(records) or {c["name"] for c in containers} != set(records):
            raise DeliveryError(f"Unexpected container inventory for {name}.")
        for container in containers:
            service = records[container["name"]]
            if service == LLAMA_INDEX:
                if not llama or container["image"] != LLAMA_INDEX:
                    raise DeliveryError("Scoring requires the scanned, pinned llama.cpp image.")
                container["image"] = llama
            else:
                if container["image"] != f"ideaxis/{service}:foundation":
                    raise DeliveryError(f"Unexpected base image for {name}/{container['name']}.")
                image_digest(service, references[service])
                container["image"] = references[service]
        if kind == "Job":
            doc["metadata"]["name"] = job_name if name == "migrate" else f"kb-{job_name}"
            doc["spec"]["activeDeadlineSeconds"] = 240
        if kind == "CronJob":
            doc["spec"]["suspend"] = True
        result[name] = doc
    if set(result) != set(expected):
        raise DeliveryError("Rendered workloads do not match the delivery inventory.")
    return result


def check_target(profile: Profile, documents: list[dict[str, Any]]) -> dict[str, int]:
    node = read("get", "node", NODE)
    if node.get("metadata", {}).get("labels", {}).get("kubernetes.io/hostname") != NODE:
        raise DeliveryError("The approved delivery node lacks its expected hostname label.")
    budget = resource_budget(documents, profile, node)
    expected = {doc["metadata"]["name"]: doc for doc in documents if doc["kind"] == "NetworkPolicy"}
    live = read("get", "networkpolicies")["items"]
    check_egress(live, profile)
    if {doc["metadata"]["name"]: doc["spec"] for doc in live} != {
        name: doc["spec"] for name, doc in expected.items()
    }:
        raise DeliveryError("Live NetworkPolicies differ from the selected overlay.")
    autoscaling = {
        doc["spec"]["scaleTargetRef"]["name"]: doc["spec"]
        for doc in documents
        if doc["kind"] == "HorizontalPodAutoscaler"
    }
    for doc in documents:
        name, kind = doc["metadata"]["name"], doc["kind"]
        if kind == "HorizontalPodAutoscaler":
            live_spec = read("get", "hpa", name)["spec"]
            if any(live_spec.get(key) != value for key, value in doc["spec"].items()):
                raise DeliveryError(f"Live autoscaler {name} differs from the selected overlay.")
        if kind == "ConfigMap" and read("get", "configmap", name).get("data") != doc.get("data"):
            raise DeliveryError(f"Bootstrap the selected overlay ConfigMap {name} before delivery.")
        if (kind, name) == ("StatefulSet", "postgres"):
            live_postgres = read("get", "statefulset", "postgres")
            if template_image(pod_template(live_postgres), name) != template_image(
                pod_template(doc), name
            ):
                raise DeliveryError(
                    "PostgreSQL image requires an operator-managed backup and conversion."
                )
        if kind in {"Deployment", "StatefulSet"}:
            deployed = read("get", kind.lower(), name)["spec"]
            strategy = doc["spec"].get("strategy", {})
            active_strategy = deployed.get("strategy", {})
            replicas = deployed.get("replicas", 1)
            scaling = autoscaling.get(name)
            replicas_match = (
                scaling["minReplicas"] <= replicas <= scaling["maxReplicas"]
                if scaling
                else replicas == doc["spec"].get("replicas", 1)
            )
            if (
                not replicas_match
                or active_strategy.get("type", "RollingUpdate")
                != strategy.get("type", "RollingUpdate")
                or (
                    kind == "Deployment"
                    and active_strategy.get("type") != "Recreate"
                    and active_strategy.get("rollingUpdate", {}).get("maxSurge")
                    not in (0, 1, "25%")
                )
            ):
                raise DeliveryError(f"Replica count or rollout strategy has drifted for {name}.")
    for name in profile.crons:
        cron = read("get", "cronjob", name)
        if not cron["spec"].get("suspend") or cron.get("status", {}).get("active"):
            raise DeliveryError(f"Suspend and drain {name} before delivery.")
    return budget


def manifest_command(action: str, body: dict[str, Any], *flags: str) -> None:
    # Pass data over stdin, with no temporary kubeconfig or secret data in the workspace.
    command(*KUBE, action, "-f", "-", *flags, secret_input=json.dumps(body))


def current_template(name: str) -> dict[str, Any]:
    doc = read("get", f"deployment/{name}")
    template: dict[str, Any] = doc["spec"]["template"]
    return template


def template_image(template: dict[str, Any], name: str) -> str:
    return str(next(c["image"] for c in template["spec"]["containers"] if c["name"] == name))


def patch_workload(
    kind: str, name: str, path_key: str, template: dict[str, Any], *flags: str
) -> None:
    # A merge patch would retain fields introduced by the failed candidate.
    patch: list[dict[str, Any]] = []
    if kind == "cronjob":
        patch.append({"op": "test", "path": "/spec/suspend", "value": True})
    patch.append({"op": "replace", "path": f"/spec/{path_key}", "value": template})
    with NamedTemporaryFile("w", encoding="utf-8", delete=False) as file:
        path = Path(file.name)
        json.dump(patch, file)
    try:
        kubectl("patch", f"{kind}/{name}", "--type=json", "--patch-file", str(path), *flags)
    finally:
        path.unlink()


def patch_template(name: str, template: dict[str, Any], *flags: str) -> None:
    patch_workload("deployment", name, "template", template, *flags)


def patch_cron(name: str, template: dict[str, Any], *flags: str) -> None:
    patch_workload("cronjob", name, "jobTemplate", template, *flags)


def matches_runtime(runtime_id: str, manifest_digest: str, scanned_id: str) -> bool:
    identity = runtime_id.rsplit("://", 1)[-1]
    return identity in {manifest_digest, scanned_id} or identity.endswith(f"@{manifest_digest}")


def wait_ready(name: str, image: str, scanned_id: str | None = None) -> list[str]:
    kubectl("rollout", "status", f"deployment/{name}", "--timeout=240s", timeout=250)
    if template_image(current_template(name), name) != image:
        raise DeliveryError(f"Deployment identity changed for {name}.")
    pods = read("get", "pods", "-l", f"app={name}")["items"]
    statuses = [
        status
        for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
        for status in pod["status"].get("containerStatuses", [])
        if status["name"] == name and status["ready"]
    ]
    if scanned_id is not None:
        manifest_digest = image_digest(name, image)
        if not DIGEST.fullmatch(scanned_id):
            raise DeliveryError(f"Invalid scanned image identity for {name}.")
        ids = {status["imageID"] for status in statuses}
        for runtime_id in ids:
            if not matches_runtime(runtime_id, manifest_digest, scanned_id):
                raise DeliveryError(
                    f"Runtime image digest differs from the verified image for {name}."
                )
        if not ids:
            raise DeliveryError(f"No ready pod reported the expected image for {name}.")
        return sorted(ids)

    names = {image, f"docker.io/{image}", f"docker.io/library/{image}"}
    result = sorted(
        {
            status["imageID"]
            for status in statuses
            if status["image"] in names
            or ("@" in image and status["imageID"].endswith("@" + image.split("@")[1]))
        }
    )
    if not result:
        raise DeliveryError(f"No ready pod reported the expected image for {name}.")
    return result


def wait_migration(name: str) -> None:
    deadline = monotonic() + 255
    while monotonic() < deadline:
        state = read("get", f"job/{name}").get("status", {})
        conditions = {c["type"] for c in state.get("conditions", []) if c["status"] == "True"}
        if "Failed" in conditions:
            raise DeliveryError("Migration Job failed. Application templates were not changed.")
        if "Complete" in conditions:
            return
        sleep(3)
    raise DeliveryError("Migration deadline exceeded. Inspect the Job before retrying.")


def port_check(target: str, check: Callable[[str], None]) -> None:
    with TemporaryFile() as output:
        with subprocess.Popen(
            [*KUBE, "port-forward", "--address=127.0.0.1", f"service/{target}", ":8000"],
            stdout=output,
            stderr=subprocess.STDOUT,
        ) as server:
            try:
                deadline = monotonic() + 25
                while monotonic() < deadline and server.poll() is None:
                    output.seek(0)
                    line = output.read().decode("utf-8", errors="replace")
                    prefix = "Forwarding from 127.0.0.1:"
                    if prefix in line:
                        port = int(line.split(prefix, 1)[1].partition(" ")[0])
                        check(f"http://127.0.0.1:{port}")
                        return
                    sleep(0.2)
                raise DeliveryError(f"Loopback forwarding did not start for {target}.")
            finally:
                if server.poll() is None:
                    server.terminate()
                    server.wait(timeout=10)


def gateway_smoke(url: str, profile: Profile = BASE) -> None:
    with urlopen(url + "/ready", timeout=15) as response:
        if response.status != 200:
            raise DeliveryError("Gateway readiness did not pass.")
    command(
        sys.executable,
        "-m",
        "scripts.smoke_validate",
        "--gateway",
        url,
        "--default-only",
        "--delivery-profile",
        profile.name,
        timeout=960 if profile.scoring else 120,
    )


def verdict_auth(url: str) -> None:
    request = Request(
        url + "/verdict", data=b"{}", headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urlopen(request, timeout=15):
            pass
    except HTTPError as error:
        if error.code == 401:
            return
    raise DeliveryError("Verdict did not reject an anonymous internal request with 401.")


def ui_smoke(url: str, profile: Profile) -> None:
    with urlopen(url + "/", timeout=15) as response:
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            raise DeliveryError("UI did not serve the application page.")
    gateway_smoke(url + "/api", profile)


def smoke(profile: Profile = BASE) -> None:
    if profile.name == "full":
        port_check("ui", lambda url: ui_smoke(url, profile))
    else:
        port_check("gateway", lambda url: gateway_smoke(url, profile))
    port_check("verdict", verdict_auth)


def run_job(job: dict[str, Any]) -> None:
    manifest_command("create", job)
    wait_migration(job["metadata"]["name"])


def model_runtime_snapshot() -> dict[str, list[str]]:
    runtime: dict[str, set[str]] = {}
    pods = [
        pod
        for pod in read("get", "pods", "-l", "app=model")["items"]
        if not pod["metadata"].get("deletionTimestamp")
    ]
    for pod in pods:
        for status in pod["status"].get("containerStatuses", []) + pod["status"].get(
            "initContainerStatuses", []
        ):
            runtime.setdefault(status["name"], set()).add(status["imageID"])
    if set(runtime) != {"model", "llama", "verify-weights"} or any(
        not ids or "" in ids for ids in runtime.values()
    ):
        raise DeliveryError("The model Pod did not report all three runtime image IDs.")
    return {name: sorted(ids) for name, ids in runtime.items()}


def model_runtime(images: dict[str, Any], llama: dict[str, Any] | None) -> None:
    if llama is None:
        raise DeliveryError("Missing llama.cpp scan evidence.")
    expected = {
        "llama": (sidecar_report(llama).split("@")[1], llama["local_image_id"], False),
        "verify-weights": (images["reference"].split("@")[1], images["local_image_id"], True),
    }
    pods = [
        pod
        for pod in read("get", "pods", "-l", "app=model")["items"]
        if not pod["metadata"].get("deletionTimestamp")
    ]
    if not pods:
        raise DeliveryError("No model Pod reports verified runtime identities.")
    for pod in pods:
        for name, (digest, config, init) in expected.items():
            statuses = pod["status"].get(
                "initContainerStatuses" if init else "containerStatuses", []
            )
            seen = [status for status in statuses if status["name"] == name]
            if len(seen) != 1 or not matches_runtime(seen[0]["imageID"], digest, config):
                raise DeliveryError(f"Unexpected runtime image for {name}.")
            if init and seen[0].get("state", {}).get("terminated", {}).get("exitCode") != 0:
                raise DeliveryError(
                    "Private model weights were not verified by the init container."
                )


def rollout(
    workloads: dict[str, dict[str, Any]],
    report: dict[str, Any],
    scanned_ids: dict[str, str],
    *,
    profile: Profile = BASE,
    artifact_jobs: tuple[dict[str, Any], ...] = (),
    llama: dict[str, Any] | None = None,
) -> None:
    original = {name: current_template(name) for name in profile.services}
    candidates = {name: pod_template(workloads[name]) for name in profile.services}
    old_jobs = {name: read("get", "cronjob", name)["spec"]["jobTemplate"] for name in profile.crons}
    new_jobs = {name: workloads[name]["spec"]["jobTemplate"] for name in profile.crons}
    report["before"] = {name: template_image(original[name], name) for name in profile.services}
    report["before_runtime"] = {
        name: wait_ready(name, report["before"][name]) for name in profile.services
    }
    original_model = model_runtime_snapshot() if profile.scoring else None
    if original_model is not None:
        report["before_model_runtime"] = original_model
    smoke(profile)
    for name, template in candidates.items():
        patch_template(name, template, "--dry-run=server")
    for name, template in new_jobs.items():
        patch_cron(name, template, "--dry-run=server")
    migrations = tuple(workloads[name] for name in profile.migrations)
    jobs = (*artifact_jobs, *migrations)
    for job in jobs:
        manifest_command("create", job, "--dry-run=server")
    report["jobs"] = {}
    for job in jobs:
        name = job["metadata"]["name"]
        report["jobs"][name] = "pending"
        write_report(REPORT, report)
        run_job(job)
        report["jobs"][name] = "completed"
        write_report(REPORT, report)

    changed: list[str] = []
    changed_crons: list[str] = []
    try:
        report["candidate"] = {}
        for name, template in candidates.items():
            changed.append(name)
            started = monotonic()
            patch_template(name, template)
            image = template_image(template, name)
            ids = wait_ready(name, image, scanned_ids[name])
            if name == "model":
                model_runtime({"reference": image, "local_image_id": scanned_ids[name]}, llama)
                report["candidate_model_runtime"] = model_runtime_snapshot()
            report["candidate"][name] = {
                "image": image,
                "runtime_ids": ids,
                "seconds": round(monotonic() - started, 2),
            }
            write_report(REPORT, report)
        started = monotonic()
        smoke(profile)
        report["smoke_seconds"] = round(monotonic() - started, 2)
        for name, template in new_jobs.items():
            changed_crons.append(name)
            patch_cron(name, template)
            updated = read("get", "cronjob", name)["spec"]
            if (
                not updated["suspend"]
                or updated["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"]
                != template["spec"]["template"]["spec"]["containers"][0]["image"]
            ):
                raise DeliveryError(
                    f"CronJob {name} did not retain its suspended, scanned template."
                )
    except (
        DeliveryError,
        OSError,
        ValueError,
        KeyError,
        subprocess.TimeoutExpired,
        KeyboardInterrupt,
    ):
        report["rollback"] = {"status": "running", "restored": []}
        write_report(REPORT, report)
        failures = []
        for name in reversed(changed_crons):
            try:
                patch_cron(name, old_jobs[name])
                if read("get", "cronjob", name)["spec"]["jobTemplate"] != old_jobs[name]:
                    raise DeliveryError(f"Failed to restore the previous CronJob {name} template.")
            except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                failures.append(name)
        patched = []
        for name in reversed(changed):
            try:
                patch_template(name, original[name])
                patched.append(name)
            except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                failures.append(name)
        for name in reversed(patched):
            try:
                restored = wait_ready(name, template_image(original[name], name))
                if restored != report["before_runtime"][name]:
                    raise DeliveryError(f"Restored runtime identity differs for {name}.")
                if name == "model" and model_runtime_snapshot() != original_model:
                    raise DeliveryError("Restored model sidecar or init image identity differs.")
                report["rollback"]["restored"].append(name)
            except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                failures.append(name)
        try:
            smoke(profile)
        except (DeliveryError, URLError, OSError, ValueError, subprocess.TimeoutExpired):
            failures.append("smoke")
        report["rollback"].update(status="failed" if failures else "verified", failures=failures)
        raise


def validate_overlays() -> None:
    from scripts.delivery import PREFIX
    from scripts.delivery_inventory import LLAMA_REPOSITORY, PROFILES

    for profile in PROFILES.values():
        docs = overlay(profile)
        check_egress((doc for doc in docs if doc["kind"] == "NetworkPolicy"), profile)
        # Synthetic pins are for schema and inventory validation only.
        digest = "sha256:" + "a" * 64
        refs = {name: f"{PREFIX}{name}@{digest}" for name in profile.services}
        workloads = render(
            "a" * 40,
            refs,
            "migrate-static",
            profile=profile,
            llama=f"{LLAMA_REPOSITORY}@{digest}",
            documents=docs,
        )
        candidates = list(workloads.values())
        if profile.knowledge:
            candidates.extend(
                snapshot_job(
                    workloads["kb-migrate"], f"snapshot-{kind}", digest, restore=kind == "restore"
                )
                for kind in ("check", "restore")
            )
        if profile.scoring:
            candidates.append(weights_job(workloads["model"], "weights-check"))
        with NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml", delete=False) as stream:
            path = Path(stream.name)
            yaml.safe_dump_all([*docs, *candidates], stream)
        try:
            command(
                "kubeconform",
                "-strict",
                "-summary",
                "-kubernetes-version",
                "1.36.0",
                "k8s/delivery/rbac.yaml",
                str(path),
            )
        finally:
            path.unlink()
        print(f"Verified static inventory, policy and schema for {profile.overlay}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--render-only", action="store_true", help="Render templates without a cluster"
    )
    parser.add_argument("--validate-overlays", action="store_true")
    parser.add_argument(
        "--snapshot-restore-manifest",
        action="store_true",
        help="With --render-only, add the operator-only private snapshot restore Job",
    )
    args = parser.parse_args()
    report: dict[str, Any] = {"result": "not_promoted"}
    try:
        if args.validate_overlays:
            validate_overlays()
            return
        if args.snapshot_restore_manifest and not args.render_only:
            raise DeliveryError("Snapshot restore is an explicit operator step after migration.")
        source = revision(trusted=not args.render_only)
        profile = selected_profile()
        report.update(revision=source, profile=profile.name)
        if not args.render_only:
            if not os.environ.get("KUBECONFIG"):
                raise DeliveryError("Bind a restricted Jenkins kubeconfig file.")
            if os.environ.get("IDEAXIS_SCHEMA_ROLLBACK_SAFE") != "true":
                raise DeliveryError("Confirm reviewed migration compatibility before deployment.")
            if profile.knowledge and os.environ.get("IDEAXIS_BACKUP_VERIFIED") != "true":
                raise DeliveryError(
                    "Check the PostgreSQL backup and restore rehearsal before deployment."
                )
            preflight(profile)
        artifacts = image_report(source, profile=profile, published=True)
        images = artifacts["services"]
        refs = {name: row["reference"] for name, row in images.items()}
        scanned_ids = {name: row["local_image_id"] for name, row in images.items()}
        if any(not DIGEST.fullmatch(identity) for identity in scanned_ids.values()):
            raise DeliveryError("Image evidence contains an invalid scanned image identity.")
        docs = overlay(profile)
        if not args.render_only:
            report["resources"] = check_target(profile, docs)
        llama = artifacts.get("llama")
        workload_id = f"{source[:12]}-{uuid4().hex[:8]}"
        workloads = render(
            source,
            refs,
            f"migrate-{workload_id}",
            profile=profile,
            llama=sidecar_report(artifacts["llama"]) if profile.scoring else None,
            documents=docs,
        )
        jobs = []
        if profile.knowledge:
            jobs.append(
                snapshot_job(
                    workloads["kb-migrate"],
                    f"snapshot-check-{workload_id}",
                    os.environ.get("IDEAXIS_SNAPSHOT_DIGEST", ""),
                )
            )
        if profile.scoring:
            jobs.append(weights_job(workloads["model"], f"weights-check-{workload_id}"))
        if args.render_only:
            if args.snapshot_restore_manifest:
                if not profile.knowledge:
                    raise DeliveryError(
                        "Snapshot restore is available only for a real knowledge profile."
                    )
                workloads["snapshot-restore"] = snapshot_job(
                    workloads["kb-migrate"],
                    f"snapshot-restore-{workload_id}",
                    os.environ.get("IDEAXIS_SNAPSHOT_DIGEST", ""),
                    restore=True,
                )
            workloads.update({job["metadata"]["name"]: job for job in jobs})
            write_report(ARTIFACTS / "rendered.json", workloads)
        else:
            rollout(
                workloads,
                report,
                scanned_ids,
                profile=profile,
                artifact_jobs=tuple(jobs),
                llama=llama,
            )
            report["result"] = "verified"
    except (
        DeliveryError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.TimeoutExpired,
    ) as error:
        report["error"] = str(error) if isinstance(error, DeliveryError) else type(error).__name__
        raise SystemExit(report["error"]) from None
    finally:
        if not args.validate_overlays and not args.render_only:
            write_report(REPORT, report)


if __name__ == "__main__":
    main()
