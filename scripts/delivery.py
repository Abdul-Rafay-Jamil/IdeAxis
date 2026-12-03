"""Trusted Jenkins agent entry points for the IdeAxis delivery pipeline."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Any

ORIGIN = "https://github.com/Abdul-Rafay-Jamil/IdeAxis.git"
REGISTRY = "ghcr.io"
PREFIX = f"{REGISTRY}/abdul-rafay-jamil/ideaxis-"
SERVICES = ("profile", "verdict", "orchestrator", "gateway")
REVISION = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
ARTIFACTS = Path("delivery-results")
IMAGES = ARTIFACTS / "images.json"


class DeliveryError(RuntimeError):
    """A failed delivery gate with a safe console message."""


def command(
    *args: str,
    capture: bool = False,
    env: dict[str, str] | None = None,
    secret_input: str | None = None,
    timeout: int = 600,
) -> str:
    result = subprocess.run(
        args,
        check=False,
        text=True,
        encoding="utf-8",
        input=secret_input,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture or secret_input is not None else None,
        env=env,
        timeout=timeout,
    )
    if result.returncode:
        raise DeliveryError(f"{args[0]} {args[1]} failed (exit {result.returncode}).")
    return result.stdout.strip() if capture else ""


def write_report(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def revision(*, trusted: bool = False) -> str:
    head = command("git", "rev-parse", "HEAD", capture=True)
    if not REVISION.fullmatch(head) or command(
        "git", "status", "--porcelain", "--untracked-files=no", capture=True
    ):
        raise DeliveryError("Check out a clean, full Git revision.")
    if trusted:
        remote = command("git", "ls-remote", ORIGIN, "refs/heads/main", capture=True).split()
        if remote != [head, "refs/heads/main"]:
            raise DeliveryError("Publication and deployment require the current upstream main SHA.")
    return head


def image_tag(service: str, source: str) -> str:
    if service not in SERVICES or not REVISION.fullmatch(source):
        raise DeliveryError("Unknown application service or invalid commit SHA.")
    return f"{PREFIX}{service}:{source}"


def image_digest(service: str, reference: str) -> str:
    name, separator, digest = reference.partition("@")
    if service not in SERVICES or name != PREFIX + service or not separator:
        raise DeliveryError("Image repository is outside the authorized service inventory.")
    if not DIGEST.fullmatch(digest):
        raise DeliveryError("Deployment requires an immutable SHA-256 image digest.")
    return digest


def build() -> None:
    source = revision()
    report: dict[str, Any] = {"revision": source, "services": {}}
    for service in SERVICES:
        tag = image_tag(service, source)
        item: dict[str, str | float] = {
            "tag": tag,
            "build": "not_passed",
            "scan": "not_run",
            "publication": "not_run",
        }
        report["services"][service] = item
        write_report(IMAGES, report)
        started = monotonic()
        command(
            "docker",
            "build",
            "--file",
            f"services/{service}/Dockerfile",
            "--tag",
            tag,
            "--label",
            f"org.opencontainers.image.revision={source}",
            "--label",
            f"org.opencontainers.image.source={ORIGIN.removesuffix('.git')}",
            ".",
        )
        item.update(build="passed", build_seconds=round(monotonic() - started, 2))
        item["local_image_id"] = command(
            "docker", "image", "inspect", tag, "--format", "{{.Id}}", capture=True
        )
        item["scan"] = "not_passed"
        write_report(IMAGES, report)
        # Exit 2 means a policy finding. Operational scanner errors use exit 1.
        try:
            command(
                "trivy",
                "image",
                "--scanners",
                "vuln",
                "--severity",
                "HIGH,CRITICAL",
                "--ignore-unfixed",
                "--hide-progress",
                "--timeout",
                "10m",
                "--format",
                "json",
                "--output",
                str(ARTIFACTS / f"trivy-{service}.json"),
                "--exit-code",
                "2",
                tag,
                timeout=640,
            )
        except DeliveryError as error:
            item["scan"] = "fixable_high_or_critical" if "(exit 2)" in str(error) else "tool_error"
            write_report(IMAGES, report)
            raise
        item["scan"] = "passed"
        write_report(IMAGES, report)


def image_report(source: str, *, published: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(IMAGES.read_text(encoding="utf-8"))
    if data["revision"] != source or set(data["services"]) != set(SERVICES):
        raise DeliveryError("Image evidence does not match this checkout and inventory.")
    for service, item in data["services"].items():
        if (item["tag"], item["build"], item["scan"]) != (
            image_tag(service, source),
            "passed",
            "passed",
        ):
            raise DeliveryError(f"Build or scan gate missing for {service}.")
        if published:
            if item["publication"] != "pull_verified":
                raise DeliveryError(f"Registry pull verification missing for {service}.")
            image_digest(service, item["reference"])
    return data


def publish() -> None:
    source = revision(trusted=True)
    report = image_report(source)
    username = os.environ.get("IDEAXIS_REGISTRY_USER")
    token = os.environ.get("IDEAXIS_REGISTRY_TOKEN")
    if not username or not token:
        raise DeliveryError("Bind the approved Jenkins registry credential.")
    # Keep the login out of the user's normal Docker config and OS credential store.
    docker_host = command(
        "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", capture=True
    )
    with TemporaryDirectory(prefix="ideaxis-docker-") as config:
        write_report(Path(config) / "config.json", {"auths": {REGISTRY: {}}})
        env = os.environ.copy()
        for key in ("DOCKER_CONTEXT", "IDEAXIS_REGISTRY_USER", "IDEAXIS_REGISTRY_TOKEN"):
            env.pop(key, None)
        env.update(DOCKER_CONFIG=config, DOCKER_HOST=docker_host)
        command(
            "docker",
            "login",
            REGISTRY,
            "--username",
            username,
            "--password-stdin",
            capture=True,
            secret_input=token + "\n",
            env=env,
        )
        for service, item in report["services"].items():
            tag = item["tag"]
            item["publication"] = "not_passed"
            write_report(IMAGES, report)
            expected_id = command(
                "docker", "image", "inspect", tag, "--format", "{{.Id}}", capture=True, env=env
            )
            label = command(
                "docker",
                "image",
                "inspect",
                tag,
                "--format",
                '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                capture=True,
                env=env,
            )
            if label != source or expected_id != item["local_image_id"]:
                raise DeliveryError(
                    f"Image source label or scanned identity mismatch for {service}."
                )
            output = command("docker", "push", tag, capture=True, env=env)
            found = re.findall(r"digest: (sha256:[0-9a-f]{64})\s+size:", output)
            if len(found) != 1:
                raise DeliveryError(f"Registry did not return one push digest for {service}.")
            reference = f"{PREFIX}{service}@{found[0]}"
            image_digest(service, reference)
            item.update(publication="pushed", reference=reference)
            write_report(IMAGES, report)
            command("docker", "pull", reference, env=env)
            fetched_id = command(
                "docker",
                "image",
                "inspect",
                reference,
                "--format",
                "{{.Id}}",
                capture=True,
                env=env,
            )
            if fetched_id != expected_id:
                raise DeliveryError(f"Pulled image differs from the scanned build for {service}.")
            item["publication"] = "pull_verified"
            write_report(IMAGES, report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify", "trust", "build", "publish"))
    operation = parser.parse_args().operation
    try:
        if operation in ("verify", "trust"):
            print(revision(trusted=operation == "trust"))
        elif operation == "build":
            build()
        else:
            publish()
    except (DeliveryError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        # Never print subprocess command lines or environment values.
        raise SystemExit(
            str(exc) if isinstance(exc, DeliveryError) else type(exc).__name__
        ) from None


if __name__ == "__main__":
    main()
