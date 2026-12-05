# Portable Jenkins images rehearsal

Run this procedure only on an authorized higher-memory Windows machine or a trusted Windows executor. A host with 16 GiB or more is a practical starting point. Measure available RAM, sustained paging and build responsiveness on the selected host. The existing Jenkinsfile uses Windows batch steps and the `ideaxis-windows` label.

## Software and access

- Windows with PowerShell and WSL 2, Docker Desktop using Linux containers, and access to the approved Docker daemon. Keep all Minikube profiles stopped and leave any unrelated workloads alone.
- Git for Windows, the Python launcher with Python 3.12, Java 21 and the existing Jenkins 2.580.3 LTS baseline with Pipeline, Declarative Pipeline, Git and Credentials Binding. The validated tool versions include Git 2.54.0, Python 3.12.10, Java 21.0.11 and Docker CLI 29.7.2.
- Trivy 0.75.0 on the executor PATH. Use a trusted installer or a verified release archive. Allow access to the public repository, the Python package index, the pinned base images and the approved Trivy database source. Keep the Jenkins home and Docker cache on a disk with room for all four images and the scanner database. [Existing setup and verification references](../architecture/delivery.md#windows-controller)
- Use a named Jenkins operator and bind a standalone controller to loopback. The Git repository is public. Images mode needs neither a GHCR PAT nor a Kubernetes credential. Do not load delivery credentials onto the rehearsal job. Registry image names in its artifacts are local Docker tags in this mode.

## Pin the checkout and run

Create a private, short Windows path for the rehearsal. These commands assume a new mirror at `D:/IdeAxis-CI/scm.git` and an existing trusted Jenkins home at `D:/IdeAxis-CI/home`.

```powershell
$root = 'D:/IdeAxis-CI'
$mirror = "$root/scm.git"
$approved = '36392f12b3fc0926c14cad3c53a8daaac1398d29' # reviewed Batch 4A merge
$upstream = 'https://github.com/Abdul-Rafay-Jamil/IdeAxis.git'
git init --bare $mirror
if ($LASTEXITCODE -ne 0) { throw 'Bare mirror initialization failed' }
git --git-dir $mirror fetch --no-tags $upstream refs/heads/main
if ($LASTEXITCODE -ne 0) { throw 'Feature fetch failed' }
git --git-dir $mirror merge-base --is-ancestor $approved FETCH_HEAD
if ($LASTEXITCODE -ne 0) { throw 'Approved SHA is absent from fetched main history' }
git --git-dir $mirror update-ref refs/heads/rehearsal $approved
if ($LASTEXITCODE -ne 0) { throw 'Pinning rehearsal SHA failed' }
git --git-dir $mirror rev-parse refs/heads/rehearsal

docker desktop start
docker info --format 'Docker engine capacity bytes={{.MemTotal}}'
docker ps
py -3.12 --version
trivy --version
```

Measure again once Docker settles. For a standalone controller, set the following and start Jenkins only after confirming there is headroom for both its executor and build tools. Enable local Git checkout only on the isolated validation controller and only for the trusted mirror.

```powershell
$env:JENKINS_HOME = 'D:/IdeAxis-CI/home'
$env:Path = 'D:/IdeAxis-CI/tools;' + $env:Path
$env:IDEAXIS_AUTO_DEVELOPMENT = 'false'
$env:IDEAXIS_ENABLE_REGISTRY_WRITE = 'false'
java -Xms128m -Xmx512m '-Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true' -jar D:/IdeAxis-CI/jenkins-verified.war --httpListenAddress=127.0.0.1 --httpPort=8081
```

In Jenkins, configure one executor labeled `ideaxis-windows`. Create a **Pipeline script from SCM** job with Git URL `file:///D:/IdeAxis-CI/scm.git`, branch `*/rehearsal`, script path `Jenkinsfile` and no SCM credential. Disable lightweight checkout for the local mirror. Run **Build with Parameters → MODE=images**. If a fresh job has no parameters yet, run its safe default verification once to register them. For an existing approved Windows agent, keep its controller and executor on trusted SCM, use the same pinned checkout and label, and ensure no competing job can use the Docker daemon during the rehearsal.

## Evidence and stop conditions

1. Save idle readings before Docker, settled readings after Docker, and samples during Jenkins checkout, Python checks, builds and scans. In PowerShell, repeat the following at five-second intervals from a separate terminal. Record Jenkins process peak working set and Docker/WSL group working sets separately.

   ```powershell
   Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory |
     Select-Object AvailableMBytes,CommittedBytes,CommitLimit,PageReadsPersec,PagesInputPersec,PagesOutputPersec
   Get-Process -Name 'java','vmmem*','*docker*','trivy' -ErrorAction SilentlyContinue |
     Select-Object ProcessName,WorkingSet64,PeakWorkingSet64,StartTime
   ```

   Stop on loss of responsiveness or daemon access, sharply falling headroom with paging, sustained available memory below roughly 256 MiB, or sustained commit headroom below 768 MiB. Cancel the Jenkins build in its UI if it is running. Preserve partial logs and stop only infrastructure started for the rehearsal after confirming there are no other workloads.
2. In **Console Output**, confirm checkout prints the approved full SHA and the first operator-selected build has mode `images`. Quality checks must complete before the sequential **Build and scan** stage. The service order in the approved inventory is Profile, Verdict, Orchestrator, Gateway. Verify both publication and deployment stages are skipped.
3. Save the Jenkins build URL, result, console output and archived `delivery-results/images.json` and `trivy-<service>.json` files. For each service record `build_seconds`, the local tag and the local image ID, and compare that ID against `docker image inspect <tag> --format '{{.Id}}'`. Record the scan result under the existing fixable HIGH/CRITICAL policy. Derive elapsed scan time from timestamped Trivy output or process observations, labeling sampled times as estimates. A failed image or scan ends the stage and leaves partial evidence. An overall pass requires all four build and scan statuses to pass and publication to remain `not_run`.
4. Keep registry and cluster work in a later authorized merged-main `development` run. A future final `release` still requires the mandatory real evaluation baselines. [Credential and release procedure](batch-4a-publication.md#batch-4a1-operator-checklist)
