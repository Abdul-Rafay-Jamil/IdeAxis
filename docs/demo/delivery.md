# Jenkins delivery demo and viva

Use the [setup and credential runbook](../architecture/delivery.md) and the [observed evidence](../../evidence/batch-4a.md).

1. Start the loopback controller with Java, open `http://127.0.0.1:8081/` and sign in. Confirm the Windows node has one executor. Show a Jenkinsfile checkout and a `verify` build.
2. Run `nightly` manually from **Build with Parameters** to demonstrate the same stage used by the timer. Show the fixture test XML and the mandatory-evaluation state. Use a manual `release` on a credential-free local feature checkout to demonstrate that the revision gate blocks every later stage.
3. After authorizing GHCR and providing both scoped credentials, run `development` on current upstream main with reviewed schema compatibility. Show release digests in the registry UI and the archived image report.
4. In an approved isolated exercise, watch a stateless image roll out. Observe old and new Pods and run the mock smoke. Demonstrate rollback with a labelled failure and verify the previous image IDs and smoke.

```powershell
kubectl --context=ideaxis -n ideaxis get deployment,pod,job,pvc
kubectl --context=ideaxis -n ideaxis rollout status deployment/verdict --timeout=240s
kubectl --context=ideaxis -n ideaxis rollout history deployment/verdict
kubectl --context=ideaxis -n ideaxis get pods -l app=verdict -o 'custom-columns=NAME:.metadata.name,IMAGE:.spec.containers[0].image,IMAGE_ID:.status.containerStatuses[0].imageID,RESTARTS:.status.containerStatuses[0].restartCount'
docker stats --no-stream
Get-Process java | Select-Object Id,WorkingSet64,PeakWorkingSet64
```

If the isolated profile has a working metrics-server, sample CPU and memory with `kubectl --context=ideaxis -n ideaxis top pod`. Otherwise use the scoped kubelet summary as operator, as in the [Batch 3A resource evidence](../../evidence/batch-3a.md). Sample during builds and rollout, and record restarts and OOM state.

Capture screenshots after observing each result. Include the one-executor node, successful stage view, failed build with later stages skipped, nightly fixture and mandatory status, registry SHA tag and digest, old/new Pods with rollout completion, rollback and recovered image ID/smoke, and resource readings. Crop tokens and private data.

## Likely viva questions

- **CI versus CD?** CI checks incoming changes in GitHub Actions. Jenkins delivery takes the checked revision into the test cluster and verifies it there.
- **What are the Jenkinsfile and agent?** The Jenkinsfile defines the stages. The agent is the trusted Windows executor that invokes Python, Docker, Trivy and kubectl.
- **Tag versus digest?** A tag names a build and can move. A digest identifies image content. Kubernetes receives the digest for a release.
- **Why does a bad check stop promotion?** The next stage only runs after its dependencies pass. A failed smoke triggers application recovery and the build stays failed.
- **What happens during rollback?** Jenkins restores the previous workload templates and checks image identity, readiness and smoke. Database migrations require separate recovery planning.
- **What does RBAC limit?** Jenkins performs specific release tasks in the IdeAxis namespace. It cannot administer the cluster or delete its data claims.
- **What does nightly evaluation measure now?** It runs deterministic fixtures. The final gate additionally needs comparable retrieval, model, AgenticOps and human verdict results on approved datasets.
