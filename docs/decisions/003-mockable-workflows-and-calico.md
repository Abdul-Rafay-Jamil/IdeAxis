# ADR 003 · Develop workflows with local fixtures and integrate on Calico

**Status** · Accepted for the foundation, pending developer review.

**Context** · Only one laptop can run containers, Kubernetes and local inference. The brief requires explicit workflow control and a demonstrable egress policy.

**Options** · Build entirely in Compose; adopt a framework-managed agent graph; implement small state machines behind typed ports and integrate independently.

**Decision** · Use explicit Python transitions, injected clients and recorded responses in routine tests. Compose runs integration dependencies when they exist. The separate ideaxis Minikube profile uses Docker and Calico. Begin with default deny and add service, DNS and M5-only external access as each path is introduced.

**Consequences** · Both developers can work on application behavior without Docker or API credentials. State transitions, replay, persistence and deployment checks need explicit tests. Initial pod budgets are starting proposals and will be replaced with measurements.

**AI use** · Codex drafted the record. Developer review is pending.
