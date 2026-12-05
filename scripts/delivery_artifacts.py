"""Generate disposable, read-only-volume artifact Jobs for approved private inputs."""

import copy
from typing import Any

from scripts.delivery import DIGEST, DeliveryError

SNAPSHOT_PVC = "kb-snapshot"
WEIGHTS_PVC = "model-weights"
VERIFY_SNAPSHOT = """
import hashlib, json, sys
from pathlib import Path
from services.kb.model import MANIFEST
from services.kb.snapshot import CARDS_FILE

root = Path('/snapshot')
manifest = json.loads((root / 'manifest.json').read_text())
with (root / CARDS_FILE).open('rb') as stream:
    actual = hashlib.file_digest(stream, 'sha256').hexdigest()
if (actual != sys.argv[1] or actual != manifest['snapshot_sha256']
        or manifest['embedding_model'] != MANIFEST.version
        or manifest['embedding_dimension'] != MANIFEST.dimension
        or manifest['cards'] < 1):
    raise SystemExit('Private snapshot checksum or model does not match')
"""
# This extension is used only in the explicit operator restore Job, after M6 migration.
RESTORE_SNAPSHOT = """
import os
from services.kb.pg_store import PgKnowledgeStore
from services.kb.snapshot import load_into

store = PgKnowledgeStore.from_url(os.environ['IDEAXIS_KB_DATABASE_URL'])
try:
    load_into(store, root, expected_model=MANIFEST.version)
finally:
    store.dispose()
"""


def secret_job(name: str, pod: dict[str, Any]) -> dict[str, Any]:
    pod["restartPolicy"] = "Never"
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": "ideaxis"},
        "spec": {
            "activeDeadlineSeconds": 240,
            "backoffLimit": 0,
            "ttlSecondsAfterFinished": 3600,
            "template": {"metadata": {"labels": {"app": "delivery-artifact-check"}}, "spec": pod},
        },
    }


def snapshot_job(
    migration: dict[str, Any], name: str, expected: str, *, restore: bool = False
) -> dict[str, Any]:
    if not DIGEST.fullmatch(expected):
        raise DeliveryError("Set IDEAXIS_SNAPSHOT_DIGEST to the approved private snapshot SHA-256.")
    template = migration["spec"]["template"]
    pod = copy.deepcopy(template["spec"])
    container = pod["containers"][0]
    container["command"] = [
        "python",
        "-c",
        VERIFY_SNAPSHOT + (RESTORE_SNAPSHOT if restore else ""),
        expected.removeprefix("sha256:"),
    ]
    container["resources"]["limits"]["memory"] = "256Mi"
    container["volumeMounts"] = [{"name": "snapshot", "mountPath": "/snapshot", "readOnly": True}]
    pod["volumes"] = [
        {"name": "snapshot", "persistentVolumeClaim": {"claimName": SNAPSHOT_PVC, "readOnly": True}}
    ]
    if not restore:
        container.pop("env", None)
    job = secret_job(name, pod)
    if restore:
        # Existing Calico policy permits only this migration label to reach the KB database.
        job["spec"]["template"]["metadata"] = copy.deepcopy(template["metadata"])
    return job


def weights_job(model: dict[str, Any], name: str) -> dict[str, Any]:
    pod = copy.deepcopy(model["spec"]["template"]["spec"])
    (verifier,) = pod.pop("initContainers")
    if verifier["name"] != "verify-weights":
        raise DeliveryError("Expected the model's pinned weights verifier.")
    pod["containers"] = [verifier]
    return secret_job(name, pod)
