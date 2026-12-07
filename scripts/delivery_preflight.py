"""Offline and read-only checks for the Kubernetes delivery overlays."""

import re
from collections.abc import Iterable
from typing import Any

from scripts.delivery import DeliveryError
from scripts.delivery_inventory import Profile

TARGET = "ideaxis"
MIB = 1024**2
_SELECTOR_DNS = {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}}
_PEER_DNS = {
    "namespaceSelector": _SELECTOR_DNS,
    "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
}
_INGRESS_CONTROLLER = {
    "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "ideaxis-ingress"}},
    "podSelector": {"matchLabels": {"app.kubernetes.io/name": "ideaxis-ingress"}},
}
_EXTERNAL_EXCLUSIONS = {
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "100.64.0.0/10",
    "127.0.0.0/8",
}


def check_egress(policies: Iterable[dict[str, Any]], profile: Profile) -> None:
    specs = {policy["metadata"]["name"]: policy["spec"] for policy in policies}
    deny = specs.get("default-deny", {})
    if (
        deny.get("podSelector") != {}
        or set(deny.get("policyTypes", [])) != {"Ingress", "Egress"}
        or deny.get("egress")
        or deny.get("ingress")
    ):
        raise DeliveryError("Expected namespace-wide default-deny ingress and egress.")
    internet = 0
    for spec in specs.values():
        for rule in spec.get("egress", []):
            if not rule.get("to"):
                raise DeliveryError("Unrestricted NetworkPolicy egress.")
            for peer in rule["to"]:
                if "ipBlock" in peer:
                    block = peer["ipBlock"]
                    if (
                        spec["podSelector"] != {"matchLabels": {"app": "tools"}}
                        or set(peer) != {"ipBlock"}
                        or block["cidr"] != "0.0.0.0/0"
                        or set(block.get("except", [])) != _EXTERNAL_EXCLUSIONS
                        or rule.get("ports") != [{"protocol": "TCP", "port": 443}]
                    ):
                        raise DeliveryError("External egress must be M5 public HTTPS only.")
                    internet += 1
                elif "namespaceSelector" in peer:
                    if (
                        peer != _PEER_DNS
                        or not rule.get("ports")
                        or any(
                            port
                            not in (
                                {"protocol": "UDP", "port": 53},
                                {"protocol": "TCP", "port": 53},
                            )
                            for port in rule["ports"]
                        )
                    ):
                        raise DeliveryError("Cross-namespace egress must be scoped DNS.")
                elif set(peer) != {"podSelector"} or not peer["podSelector"]:
                    raise DeliveryError("Expected a scoped internal egress peer.")
    check_internal(specs, profile)
    if internet != int(profile.knowledge):
        raise DeliveryError("Expected a single M5 egress rule in real-service profiles.")


def quantity(value: str, units: dict[str, int]) -> int:
    parsed = re.fullmatch(r"(\d+)([A-Za-z]*)", value)
    if parsed is None or parsed[2] not in units:
        raise DeliveryError("Unsupported Kubernetes resource quantity.")
    return int(parsed[1]) * units[parsed[2]]


def resource_budget(
    documents: list[dict[str, Any]], profile: Profile, node: dict[str, Any]
) -> dict[str, int]:
    memory_units = {"": 1, "Ki": 1024, "Mi": MIB, "Gi": 1024 * MIB}
    cpu_units = {"": 1000, "m": 1}
    status = node["status"]
    if (
        status["nodeInfo"]["architecture"] != "amd64"
        or status["nodeInfo"]["operatingSystem"] != "linux"
    ):
        raise DeliveryError("The verified release requires a linux/amd64 node.")
    if node["spec"].get("unschedulable") or not any(
        condition["type"] == "Ready" and condition["status"] == "True"
        for condition in status["conditions"]
    ):
        raise DeliveryError("The IdeAxis delivery node is not schedulable and ready.")

    def pod_cost(spec: dict[str, Any]) -> tuple[int, int]:
        def container_cost(container: dict[str, Any]) -> tuple[int, int]:
            resources = container["resources"]
            return (
                quantity(str(resources["limits"]["memory"]), memory_units),
                quantity(str(resources["requests"]["cpu"]), cpu_units),
            )

        app = [container_cost(item) for item in spec["containers"]]
        init = [container_cost(item) for item in spec.get("initContainers", [])]
        return (
            max(sum(mem for mem, _ in app), max((mem for mem, _ in init), default=0)),
            max(sum(cpu for _, cpu in app), max((cpu for _, cpu in init), default=0)),
        )

    autoscaling = {
        doc["spec"]["scaleTargetRef"]["name"]: doc["spec"]["maxReplicas"]
        for doc in documents
        if doc["kind"] == "HorizontalPodAutoscaler"
    }
    memory, cpu = 512 * MIB, 250
    surplus: list[tuple[int, int]] = [(0, 0)]
    for doc in documents:
        kind, spec = doc["kind"], doc.get("spec", {})
        if kind == "CronJob":
            continue  # Delivery requires all scout schedules suspended and drained.
        if kind not in {"Deployment", "StatefulSet", "Job"}:
            continue
        mem, request = pod_cost(spec["template"]["spec"])
        if kind == "Job":
            surplus.append((mem, request))
            continue
        replicas = max(spec.get("replicas", 1), autoscaling.get(doc["metadata"]["name"], 1))
        memory += mem * replicas
        cpu += request * replicas
        if kind == "Deployment" and spec.get("strategy", {}).get("type") != "Recreate":
            surplus.append((mem, request))  # At most one surge for the sequential rollout.
    memory += max(mem for mem, _ in surplus)
    cpu += max(request for _, request in surplus)
    if profile.knowledge:
        # Reserve the largest private artifact job when running it alongside a healthy stack.
        memory += 256 * MIB
        cpu += 100
    memory = max(memory, 6 * 1024 * MIB if profile.scoring else 0)
    actual = status["allocatable"]
    report = {
        "required_memory_mib": (memory + MIB - 1) // MIB,
        "allocatable_memory_mib": quantity(actual["memory"], memory_units) // MIB,
        "required_cpu_millis": cpu,
        "allocatable_cpu_millis": quantity(actual["cpu"], cpu_units),
    }
    if (
        report["allocatable_memory_mib"] < report["required_memory_mib"]
        or report["allocatable_cpu_millis"] < cpu
    ):
        raise DeliveryError(f"Insufficient allocatable resources for {profile.name}: {report}.")
    return report


def check_internal(specs: dict[str, Any], profile: Profile) -> None:
    routes = {
        ("gateway", "profile", 8000),
        ("gateway", "orchestrator", 8000),
        ("orchestrator", "profile", 8000),
        ("orchestrator", "verdict", 8000),
        ("profile", "postgres", 5432),
        ("profile", "redis", 6379),
        ("migrate", "postgres", 5432),
    }
    if profile.knowledge:
        routes.update(
            {
                ("orchestrator", "kb", 8000),
                ("orchestrator", "scouts", 8000),
                ("scouts", "tools", 8000),
                ("scouts", "kb", 8000),
                ("kb", "postgres", 5432),
                ("kb-migrate", "postgres", 5432),
            }
        )
    if profile.scoring:
        routes.update(
            {
                ("orchestrator", "scorers", 8000),
                ("scorers", "model", 8000),
                ("model", "tools", 8000),
            }
        )
    if profile.name == "full":
        routes.update(
            {
                ("orchestrator", "analyst", 8000),
                ("orchestrator", "ideation", 8000),
                ("orchestrator", "critic", 8000),
                ("analyst", "kb", 8000),
                ("critic", "kb", 8000),
                ("agenticops-job", "postgres", 5432),
                ("ui", "gateway", 8000),
            }
        )
    apps = {app for source, dest, _ in routes for app in (source, dest)}

    def selects(selector: dict[str, Any], app: str) -> bool:
        labels = {"app": app}
        return all(
            labels.get(key) == value for key, value in selector.get("matchLabels", {}).items()
        ) and all(
            expr["operator"] == "In" and labels.get(expr["key"]) in expr["values"]
            for expr in selector.get("matchExpressions", [])
        )

    ingress_controller_routes = 0

    def edges(direction: str, peers: str) -> set[tuple[str, str, int]]:
        nonlocal ingress_controller_routes
        allowed = set()
        for spec in specs.values():
            for rule in spec.get(direction, []):
                if not rule.get(peers):
                    raise DeliveryError(f"Unrestricted NetworkPolicy {direction}.")
                for peer in rule[peers]:
                    if set(peer) != {"podSelector"}:
                        if direction == "ingress":
                            if (
                                profile.name != "full"
                                or peer != _INGRESS_CONTROLLER
                                or spec["podSelector"] != {"matchLabels": {"app": "ui"}}
                                or rule.get("ports") != [{"protocol": "TCP", "port": 8000}]
                            ):
                                raise DeliveryError("Unexpected cross-namespace ingress.")
                            ingress_controller_routes += 1
                        continue
                    if not rule.get("ports") or any(
                        port.get("protocol", "TCP") != "TCP"
                        or not isinstance(port.get("port"), int)
                        or "endPort" in port
                        for port in rule["ports"]
                    ):
                        raise DeliveryError("Internal routes require explicit TCP ports.")
                    for app in apps:
                        for other in apps:
                            if not selects(spec["podSelector"], app) or not selects(
                                peer["podSelector"], other
                            ):
                                continue
                            start, end = (app, other) if direction == "egress" else (other, app)
                            for port in rule["ports"]:
                                allowed.add((start, end, port["port"]))
        return allowed

    inbound = edges("ingress", "from")
    outbound = edges("egress", "to")
    if ingress_controller_routes != int(profile.name == "full"):
        raise DeliveryError("Expected exactly one scoped UI ingress rule in the full profile.")
    if outbound != routes or inbound != routes:
        missing = sorted(routes - (inbound & outbound))
        extra = sorted((inbound | outbound) - routes)
        raise DeliveryError(f"Unexpected internal permissions. Missing: {missing}; extra: {extra}.")
