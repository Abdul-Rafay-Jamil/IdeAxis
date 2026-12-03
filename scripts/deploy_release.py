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

import yaml  # type: ignore[import-untyped]

from scripts.delivery import (
    ARTIFACTS,
    DIGEST,
    SERVICES,
    DeliveryError,
    command,
    image_digest,
    image_report,
    revision,
    write_report,
)

TARGET = "ideaxis"
RELEASE_LABEL = "ideaxis.dev/revision"
REPORT = ARTIFACTS / "deployment.json"
KUBE = ("kubectl", f"--context={TARGET}", f"--namespace={TARGET}")


def kubectl(*args: str, capture: bool = False, timeout: int = 30) -> str:
    return command(*KUBE, *args, capture=capture, timeout=timeout)


def read(*args: str) -> Any:
    return json.loads(kubectl(*args, "-o", "json", capture=True))


def preflight() -> None:
    # The context name is fixed, and independently pin the existing namespace identity.
    expected = os.environ.get("IDEAXIS_NAMESPACE_UID", "")
    if not expected or str(UUID(expected)) != expected:
        raise DeliveryError("Set IDEAXIS_NAMESPACE_UID to the authorized namespace UID.")
    uid = kubectl("get", "namespace", TARGET, "-o", "jsonpath={.metadata.uid}", capture=True)
    if uid != expected:
        raise DeliveryError("Namespace UID mismatch. No deployment changes were made.")
    for name in ("profile-secrets", "postgres-credentials", "internal-auth", "registry-pull"):
        kubectl("get", "secret", name, "-o", "name", capture=True)
    if read("get", "pvc", "data-postgres-0")["status"]["phase"] != "Bound":
        raise DeliveryError("The existing PostgreSQL claim must already be bound.")
    kubectl("rollout", "status", "statefulset/postgres", "--timeout=60s", timeout=70)
    kubectl("rollout", "status", "deployment/redis", "--timeout=60s", timeout=70)


def render(source: str, references: dict[str, str], job_name: str) -> dict[str, dict[str, Any]]:
    yaml_text = kubectl("kustomize", "k8s", capture=True)
    result: dict[str, dict[str, Any]] = {}
    for doc in yaml.safe_load_all(yaml_text):
        kind = doc["kind"]
        metadata = doc["metadata"]
        name = metadata["name"]
        if (kind != "Deployment" or name not in SERVICES) and (kind, name) != ("Job", "migrate"):
            continue
        if metadata["namespace"] != TARGET or name in result:
            raise DeliveryError("Unexpected namespace or duplicate workload in base manifests.")
        service = "profile" if name == "migrate" else name
        image_digest(service, references[service])
        template = doc["spec"]["template"]
        template["metadata"].setdefault("annotations", {})[RELEASE_LABEL] = source
        template["spec"]["imagePullSecrets"] = [{"name": "registry-pull"}]
        containers = [c for c in template["spec"]["containers"] if c["name"] == name]
        if len(containers) != 1:
            raise DeliveryError(f"Expected one named application container for {name}.")
        containers[0]["image"] = references[service]
        if name == "migrate":
            metadata["name"] = job_name
            doc["spec"]["activeDeadlineSeconds"] = 240
        result[name] = doc
    if set(result) != {*SERVICES, "migrate"}:
        raise DeliveryError("Rendered workloads do not match the delivery inventory.")
    return result


def manifest_command(action: str, body: dict[str, Any], *flags: str) -> None:
    # Pass data over stdin, with no temporary kubeconfig or secret data in the workspace.
    command(*KUBE, action, "-f", "-", *flags, secret_input=json.dumps(body))


def current_template(name: str) -> dict[str, Any]:
    doc = read("get", f"deployment/{name}")
    template: dict[str, Any] = doc["spec"]["template"]
    return template


def template_image(template: dict[str, Any], name: str) -> str:
    return str(next(c["image"] for c in template["spec"]["containers"] if c["name"] == name))


def patch_template(name: str, template: dict[str, Any], *flags: str) -> None:
    # A merge patch would retain fields introduced by the failed candidate.
    patch = [{"op": "replace", "path": "/spec/template", "value": template}]
    with NamedTemporaryFile("w", encoding="utf-8", delete=False) as file:
        path = Path(file.name)
        json.dump(patch, file)
    try:
        kubectl("patch", f"deployment/{name}", "--type=json", "--patch-file", str(path), *flags)
    finally:
        path.unlink()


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
            identity = runtime_id.rsplit("://", 1)[-1]
            if identity not in {manifest_digest, scanned_id} and not identity.endswith(
                f"@{manifest_digest}"
            ):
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


def gateway_smoke(url: str) -> None:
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
        timeout=120,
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


def smoke() -> None:
    port_check("gateway", gateway_smoke)
    port_check("verdict", verdict_auth)


def rollout(
    workloads: dict[str, dict[str, Any]], report: dict[str, Any], scanned_ids: dict[str, str]
) -> None:
    original = {name: current_template(name) for name in SERVICES}
    candidates = {name: copy.deepcopy(workloads[name]["spec"]["template"]) for name in SERVICES}
    report["before"] = {name: template_image(original[name], name) for name in SERVICES}
    report["before_runtime"] = {name: wait_ready(name, report["before"][name]) for name in SERVICES}
    smoke()
    for name, template in candidates.items():
        patch_template(name, template, "--dry-run=server")
    migration = workloads["migrate"]
    job_name = migration["metadata"]["name"]
    report.update(migration={"name": job_name, "status": "pending"})
    write_report(REPORT, report)
    manifest_command("create", migration, "--dry-run=server")
    manifest_command("create", migration)
    wait_migration(job_name)
    report["migration"]["status"] = "completed"
    changed: list[str] = []
    try:
        report["candidate"] = {}
        for name, template in candidates.items():
            changed.append(name)
            started = monotonic()
            patch_template(name, template)
            image = template_image(template, name)
            ids = wait_ready(name, image, scanned_ids[name])
            report["candidate"][name] = {
                "image": image,
                "runtime_ids": ids,
                "seconds": round(monotonic() - started, 2),
            }
            write_report(REPORT, report)
        started = monotonic()
        smoke()
        report["smoke_seconds"] = round(monotonic() - started, 2)
    except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        report["rollback"] = {"status": "running", "restored": []}
        write_report(REPORT, report)
        failures = []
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
                report["rollback"]["restored"].append(name)
            except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired):
                failures.append(name)
        try:
            smoke()
        except (DeliveryError, URLError, OSError, ValueError, subprocess.TimeoutExpired):
            failures.append("smoke")
        report["rollback"].update(status="failed" if failures else "verified", failures=failures)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--render-only", action="store_true", help="Render templates without a cluster"
    )
    args = parser.parse_args()
    report: dict[str, Any] = {"result": "not_promoted"}
    try:
        source = revision(trusted=not args.render_only)
        report["revision"] = source
        if not args.render_only:
            if not os.environ.get("KUBECONFIG"):
                raise DeliveryError("Bind a restricted Jenkins kubeconfig file.")
            if os.environ.get("IDEAXIS_SCHEMA_ROLLBACK_SAFE") != "true":
                raise DeliveryError("Confirm reviewed migration compatibility before deployment.")
            preflight()
        images = image_report(source, published=True)["services"]
        refs = {name: row["reference"] for name, row in images.items()}
        scanned_ids = {name: row["local_image_id"] for name, row in images.items()}
        if any(not DIGEST.fullmatch(identity) for identity in scanned_ids.values()):
            raise DeliveryError("Image evidence contains an invalid scanned image identity.")
        workloads = render(source, refs, f"migrate-{source[:12]}-{uuid4().hex[:8]}")
        if args.render_only:
            write_report(ARTIFACTS / "rendered.json", workloads)
        else:
            rollout(workloads, report, scanned_ids)
            report["result"] = "verified"
    except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        report["error"] = str(error) if isinstance(error, DeliveryError) else type(error).__name__
        raise SystemExit(report["error"]) from None
    finally:
        write_report(REPORT, report)


if __name__ == "__main__":
    main()
