# Jenkins delivery

GitHub Actions remains the seven-job PR gate. Jenkins checks out and tests a release candidate, builds the four implemented modules sequentially, applies the same Trivy policy, publishes and verifies digest references, migrates the existing database, then rolls out and tests the application. Only the current upstream `main` SHA may publish or deploy. Jenkins development delivery can be enabled for merges after the prerequisites below. [Jenkins LTS](https://www.jenkins.io/download/) · [Java support](https://www.jenkins.io/doc/book/platform-information/support-policy-java/)

## Windows controller

Use a native Jenkins 2.580.3 LTS WAR and Java 21 on this laptop. This uses the existing Windows Git, Python 3.12, Docker Desktop, kubectl and Trivy commands. A native controller avoids sharing the Docker socket with another container. The account that runs native Docker commands still has Docker-level privilege. Run a single trusted executor, with no public listeners, untrusted jobs or PR agents. Keep the Jenkins home outside Git on a location accessible to the operator only.

Guide §8.2 describes running Jenkins in a container. Batch 4A uses the native controller option for the constrained Windows host. It retains the Declarative pipeline, SCM polling, Docker build interface and scoped kubeconfig credential. Record this hosting decision in the academic report.

1. Download the WAR from the official release page and compare its SHA-256 against the published checksum. Use the latest supported security patch if setting up later. Install only Pipeline, Pipeline Declarative, Git, Credentials Binding and their dependencies. A native Trivy `v0.75.0` executable on PATH matches PR CI. [Jenkins installation](https://www.jenkins.io/doc/book/installing/war-file/) · [Trivy release](https://github.com/aquasecurity/trivy/releases/tag/v0.75.0)
2. In PowerShell set `JENKINS_HOME` to a short private path. The validation home is `D:/IdeAxis-Jenkins-4A/home` with access limited to the Windows operator. A deeply nested home can hit Windows path limits during the Jenkinsfile checkout. Run:

   ```powershell
   $env:JENKINS_HOME = 'D:/IdeAxis-Jenkins-4A/home'
   $env:Path = 'D:/IdeAxis-Jenkins-4A/tools;' + $env:Path
   java -Xms128m -Xmx512m -jar D:/IdeAxis-Jenkins-4A/jenkins-verified.war --httpListenAddress=127.0.0.1 --httpPort=8081
   ```

3. During a fresh setup at `http://127.0.0.1:8081/`, unlock with the initial password from the controller home, create a named administrator, and finish setup. The validation controller already has a local `delivery-admin` account. Its bootstrap password is in `home/local-validation.password`, which the operator can access directly. Rotate it or create your own operator account before regular use. Keep the inbound agent port disabled. Under **Manage Jenkins → Nodes → Built-In Node → Configure**, set one executor and label it `ideaxis-windows`.
4. Create a Pipeline job with **Pipeline script from SCM**, Git origin `https://github.com/Abdul-Rafay-Jamil/IdeAxis.git`, branch `*/main` and script path `Jenkinsfile` after approval and merge. Register a build once to install the triggers. While reviewing a local branch, use a separate credential-free validation job checked out from that local revision. Validate syntax using Jenkins's authenticated `/pipeline-model-converter/validate` endpoint. [Official Declarative linter](https://www.jenkins.io/doc/book/pipeline/development/#command-line-pipeline-linter)

The isolated validation controller used `-Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true` before `-jar` for its local bare repository. The remote-main job does not need that setting. Keep registry and cluster credentials away from the local validation job.

## Stage and gate behavior

| Mode | Path |
| --- | --- |
| `verify` | Clean checkout, full SHA, hash-locked Python 3.12 environment, Ruff, mypy and offline pytest. The protected PR job runs the real PostgreSQL and Redis integration. |
| `images` | Verify, then build and scan local images sequentially. SHA tags are local and publish/deploy stages are skipped. |
| `nightly` | Run deterministic M11 and workflow fixtures, record available evaluation, and emit an explicit unavailable status until mandatory inputs exist. The timer uses a hashed minute within 02:00–02:59 Asia/Karachi. |
| `development` | Verify trusted current main, run available evaluation and then build, scan, publish, migrate, roll out and smoke-test. Accepts the explicit unavailable evaluation state. |
| `release` | Same delivery path with the mandatory evaluation gate enforced. Missing, mismatched or regressed evaluation fails before build and publication. |

SCM polling runs every 15 minutes and uses verify mode by default. Set the controller job/node environment `IDEAXIS_AUTO_DEVELOPMENT=true` only after establishing the registry and deploy credentials and an approved schema-compatibility policy. Set `IDEAXIS_ENABLE_REGISTRY_WRITE=true` only after authorizing the destination. Leave automatic delivery disabled when a migration needs per-release review. Use the manual `SCHEMA_COMPATIBLE` confirmation once the changes have been inspected. Pipeline errors fail the job. `delivery-results/` contains test XML and sanitized build, scan, evaluation and deployment JSON. Build statuses and digests record partial pushes as such. Publishing a candidate digest can precede a rollout failure, and a pushed candidate is not promoted until rollout and smoke pass.

## Registry and deployment credentials

- Registry packages follow `ghcr.io/abdul-rafay-jamil/ideaxis-<service>` for the selected delivery inventory. Confirm it and package visibility before writing. Add a Jenkins **Username with password** credential ID `ideaxis-ghcr-push` scoped to the delivery job or its folder. Use an approved classic token with `write:packages`, without unrelated repository or deletion scope. Docker receives the token over stdin in an isolated temporary config. The pipeline pulls the exact registry digest back and compares it with the scanned local image ID. [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-with-a-personal-access-token-classic)
- Have the cluster operator create `registry-pull` in `ideaxis` using a separate read-only package credential. Supply the Docker config through a protected file prepared outside the clone. Creating the Secret works even with the application's default-deny policy because the node runtime performs the pull. Use `kubectl --context=ideaxis -n ideaxis create secret generic registry-pull --type=kubernetes.io/dockerconfigjson --from-file=.dockerconfigjson=C:/private/registry-pull.json`. Rotate via a reviewed operator step. Keep existing Postgres and application Secrets in place.
- As operator apply `kubectl --context=ideaxis -n ideaxis apply -f k8s/delivery/rbac.yaml` once. Store a **Secret file** Jenkins credential ID `ideaxis-kubeconfig` for the short-lived service-account token described below. Set `IDEAXIS_NAMESPACE_UID` to the UID returned by `kubectl --context=ideaxis -n ideaxis get namespace ideaxis -o jsonpath='{.metadata.uid}'`. The release tool checks it on every run and passes explicit context and namespace to all delivery commands.

The Role can read selected Secrets, read named datastore workloads and PVCs, read pod status and NetworkPolicies, patch only the thirteen named app Deployments, the three scout CronJobs and replay retention, create/get migration and artifact Jobs, and port-forward for smoke. The ClusterRole can get the namespace and node named `ideaxis`. Creating Jobs and patching workloads is sensitive even with scoped RBAC because workloads may reference namespace Secrets. Use a dedicated development namespace and a trusted merged checkout. Jenkins has no delete, PVC mutation, network-policy mutation or cluster-admin grant.

To build the short-lived kubeconfig, use the operator shell and keep output off the console:

```powershell
$deliveryServer = kubectl --context=ideaxis -n ideaxis config view --minify -o 'jsonpath={.clusters[0].cluster.server}'
$deliveryCa = kubectl --context=ideaxis -n ideaxis config view --minify --flatten --raw -o 'jsonpath={.clusters[0].cluster.certificate-authority-data}'
$deliveryBearer = kubectl --context=ideaxis -n ideaxis create token jenkins-delivery --duration=8h
$deliveryConfig = @{
  apiVersion='v1'; kind='Config'; 'current-context'='ideaxis'
  clusters=@(@{name='ideaxis'; cluster=@{server=$deliveryServer; 'certificate-authority-data'=$deliveryCa}})
  contexts=@(@{name='ideaxis'; context=@{cluster='ideaxis'; user='jenkins-delivery'; namespace='ideaxis'}})
  users=@(@{name='jenkins-delivery'; user=@{token=$deliveryBearer}})
}
if (!$deliveryServer -or !$deliveryCa -or !$deliveryBearer) { throw 'Incomplete deployment credential' }
$deliveryConfig | ConvertTo-Json -Depth 8 | Set-Content -Encoding ascii C:/private/ideaxis-delivery.kubeconfig
Remove-Variable deliveryBearer,deliveryConfig
```

Upload the protected file to Jenkins, then remove your temporary provisioning copy when verified. Refresh before expiry or if the local Minikube endpoint changes. Verify the credential can read `deployment/gateway`, cannot delete PVCs and cannot operate outside `ideaxis`. The controller cannot issue a replacement token.

## Rollout and recovery

Select `DELIVERY_PROFILE=base|knowledge|scoring|full` explicitly. The base profile keeps the four-service fixture deployment. Knowledge uses Tools, KB and Scouts for real evidence with labelled mock scoring. Scoring adds Model and Scorers, using local llama.cpp with hosted fallback disabled. The full profile adds M7, M8, M12, the shared AgenticOps resources, a same-origin UI ingress and gateway autoscaling. Jenkins renders and validates all four inventories, their NetworkPolicies, the RBAC and the candidate migration, artifact, Deployment and CronJob templates.

Use the [Batch 4B handoff](../handoff/batch-4b.md) for first activation of a real-service profile. The update script requires that profile's ConfigMaps, NetworkPolicies, healthy workloads, private PVCs and the same namespace identity. It checks linux/amd64 node capacity before writes, validates private snapshot and weights, waits for M2 then M6, and updates the Deployments in dependency order. Scout and replay-retention CronJobs must be suspended and drained and remain suspended while their scanned templates change. The scoring release verifies the scanned platform-specific llama.cpp manifest plus both model and init images. Profile-aware smoke verifies evidence and scoring provenance and anonymous M11 rejection.

On rollout or smoke failure the script reapplies the recorded previous templates, checks rollout completion and runtime image IDs, and reruns smoke. It preserves the failing pipeline result even if recovery succeeds. If a controller or machine interruption prevents recovery, inspect `delivery-results/deployment.json`, run scoped `kubectl rollout history deployment/<name>` and `kubectl rollout undo deployment/<name> --to-revision=<known-good>` for changed workloads, then verify runtime IDs and smoke. Apply all necessary template reversions before waiting on readiness if services depend on one another. Database migrations remain applied. Restore a database only from an approved recovery plan with backups. Take a separate backup before any schema change that can affect rollback.

The primary rollout uses immutable digest references. The prior Batch 3A installation used local tags. If its tag no longer resolves to the recorded image ID, automated verification fails and the operator must restore from the preserved image archive or known digest.

## Evaluation and later modules

`eval/delivery-baseline.json` lists four mandatory suites and starts pending. To activate it, provide a nonempty baseline version and a `suites` mapping with dataset version and named metric thresholds per suite. Each threshold has a `direction` of `min` or `max` and a numeric `threshold`. A candidate report must carry schema version 1, the exact tested revision and baseline version, the same datasets and metric names, and finite observed values. Final release also requires `kind: "final"` on every required suite. A separately checksummed private snapshot can run the retrieval development gate outside the workspace and has its own status. Add trusted runners to produce that artifact before activating final delivery. Keep human labels and private evidence outside Git. Use a Kubernetes evaluation Job once validated retrieval and model endpoints can be assessed on the cluster.

Real-profile runtime and database recovery remain pending the rehearsal in the handoff. Ingress needs an isolated controller, one tested gateway route and trusted proxy settings. HPA needs a working metrics provider, a load test, and evidence that replicas scale and settle within resource limits. Both are deferred until those checks can be run.
