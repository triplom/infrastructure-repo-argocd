# Baseline analysis — pull-based repository (as-is at `thesis-v14-pre-remediation`)

Commit analysed: `0cad017` (main, 2026-11-06). Tag `thesis-v13-baseline` points to `ad37116`
(last commit before the v13 document date, 2026-04-23). Every statement below was verified against
the files at the analysed commit.

## What exists
- 3 KIND cluster configs, `kind/setup-kind.sh`, `kind/monitoring-stack.sh`, plus an unrelated
  `girus-cluster-config.yaml` (a `girus` KIND cluster is currently running on the host)
- 6 workflows: `ci-pipeline`, `deploy-apps`, `deploy-argocd`, `deploy-infrastructure`,
  `deploy-monitoring`, `promote-apps`
- ArgoCD installed from a vendored `infrastructure/argocd/base/install.yaml` via kustomize; projects
  in `infrastructure/argocd/projects/`; repo credentials in `infrastructure/argocd/repositories/`
- App-of-Apps as three Helm charts: `root-app` -> `app-of-apps`, `app-of-apps-infra`,
  `app-of-apps-monitoring`; applications as Kustomize base/overlays in `apps/`
- Application sources in `src/app1`, `src/app2`
- Root-level helper scripts: `bootstrap.sh`, `setup-multi-cluster.sh`, `access.sh`,
  `argocd-ops-guide.sh`, `argocd-sync-resolver.sh`, `cleanup.sh`, `update-image.sh`,
  `scripts/setup-self-hosted-runner.sh`

## Must not change (principle VIII)
Repository URL; cluster names and contexts; namespaces `<app>-<env>`; app names `app1`, `app2`;
the App-of-Apps concept (root application -> child applications) and one ArgoCD per cluster
(the thesis security argument depends on credentials staying inside each cluster).

## Findings (each is addressed by a spec)

| ID | Finding (evidence) | Principle | Addressed by |
|---|---|---|---|
| L-01 | **Two CI pipelines trigger on `src/**` push to main**: `ci-pipeline.yaml` (GHCR, `GHCR_TOKEN`) and `deploy-apps.yaml` (Docker Hub, `DOCKERHUB_*`) -> double builds, concurrent commits to `main`, two registries | I, II | 002 |
| L-02 | `ci-pipeline.yaml` publishes and deploys tag **`latest`** (L104, L192, L207 `newTag = "latest"`): mutable, ArgoCD sees no diff | I | 002 |
| L-03 | Overlays are out of step: `app1` dev/qa `newTag: sha-ead41b0`, **prod `main-dcdaf90`**; image match key is the placeholder `ghcr.io/triplom/app1:pipeline-test` | I, III | 002, 006 |
| L-04 | **CI touches the cluster**: `deploy-apps` (self-hosted + `KUBECONFIG` + `argocd` CLI), `promote-apps` (`KUBECONFIG`), `deploy-monitoring` (`argocd app sync ... \|\| true`). Contradicts the pull-based premise "CI never holds cluster credentials" | II, V | 002, 006 |
| L-05 | "simulation mode" `exit 0` on missing kubeconfig (`deploy-infrastructure` L122); `\|\| true` after waits/sync in `deploy-apps` L206,208, `deploy-argocd` L291, `deploy-infrastructure` L161,222-223, `deploy-monitoring` L112,119,177-185, `promote-apps` L176,179 | IV | 003, 006 |
| L-06 | Unpinned tooling: `argocd-linux-amd64` from `releases/latest` (5 workflows), `yq` from `releases/latest`; no recorded ArgoCD version; kind/node image not pinned | I | 001, 003 |
| L-07 | AppProject `applications`: `sourceRepos` contains `'*'` and `https://github.com/triplom/*`; destinations are glob namespaces (`app*`, `demo-app*`, `finance`, `automation`, ...) | V | 004 |
| L-08 | `app-of-apps/values.yaml`: the `app1`/`app2` **ApplicationSets are `enabled: false`** ("ApplicationSet CRD is not installed in this cluster"); enabled are `shinyStockApp` and `headlamp`. The effective path that deploys `app1`/`app2` must be established and documented; `root-app` and `infrastructure/argocd/applications/root.yaml` are two competing roots | III, VI | 004 |
| L-09 | **Two monitoring definitions**: hand-written Deployments in `apps/prometheus`, `apps/grafana` vs kube-prometheus-stack in `infrastructure/monitoring` + `app-of-apps-monitoring`; push repo uses only the chart -> parity broken | II | 007 |
| L-10 | Application source lives in `src/<app>` here but `apps/<app>` in the push repo; different Dockerfile paths -> not the same image build | II | 002 |
| L-11 | `root-app`/child apps use `targetRevision: HEAD` and `project: default`; all three environments are declared against `https://kubernetes.default.svc` in each cluster (per-cluster ArgoCD must select only its own environment) | III | 004 |
| L-12 | No automated verification of the root-level helper scripts or of rendered manifests; overlap between scripts and workflows | VI | all |
| L-13 | No instrumentation that measures deployment/detection/recovery time. The only recording rules in history (`aae8854`, removed in `d386068`) compare ArgoCD *today vs yesterday* (`offset 1d`) rather than push vs pull | VII | 008 |
| L-14 | `actions-runner`-style self-hosted runner is referenced by label `[self-hosted, linux, x64, triplom-linux]`; the registration script is `scripts/setup-self-hosted-runner.sh` (not pinned, no teardown) | I, V | 003 |

## Verification baseline (to be re-run as the first task of each spec)
- `kustomize build` for every overlay; `helm template`/`helm lint` for the three Helm charts;
  `actionlint`; `shellcheck`; `yamllint` with the repo config; `kubeconform` on rendered output
- Record the results in the spec's `plan.md` ("Baseline results") before changing anything.
