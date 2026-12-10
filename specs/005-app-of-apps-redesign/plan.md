# Implementation Plan: App-of-Apps redesign

**Branch**: `005-app-of-apps-redesign` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

## Summary
One Helm chart (`root-app/`) per cluster, parameterised by `environment` and `targetRevision`, renders the AppProjects and one child Application per entry of three layer lists (`platform`, `monitoring`, `apps`), ordered by sync waves. A host command (`argocd/root.sh`) applies the two things that cannot come from the chart itself (the `root` project and the root Application) and waits for convergence. The old roots and the `app-of-apps` chart of the apps are removed. A static check renders the chart for every environment; an acceptance test proves the behaviour on real clusters and produces the evidence.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table per cluster: Applications (name, project, revision, path, namespace, sync, health, seconds to Healthy) | `argocd/tests/root.sh` (`applications.csv`) | Ch. 4 §4.2.3; Ch. 5 §5.8.6; Appendix C.6 | Each cluster runs exactly the children of its own environment |
| E2 | Matrix 3 x 3: namespaces of environment X found in cluster Y (only the diagonal is non-zero) | `namespaces.csv` | Ch. 4 §4.2.3; Ch. 6 §6.1.2 | `dev-cluster` never runs `qa` or `prod` workloads (finding L-11 fixed) |
| E3 | Table: live AppProjects (sources, destinations, cluster and namespace kinds), wildcard count 0, Applications in `default` 0, the lock-down of `default` | `projects.json`, `projects.csv` | Ch. 4 §4.2.3 (security); Appendix C.6 | Least privilege, no `'*'`, no `HEAD` (finding L-07) |
| E4 | Table: order of the layers (project created, platform / monitoring / apps start and finish, seconds apart) **with and without** the health check of `Application` resources in `argocd-cm` (control) | `order.csv` | Ch. 4 §4.2.3; Ch. 5 §5.8.6 | The waves order the layers only because ArgoCD is told to assess the health of child Applications (removed upstream in 1.8) |
| E5 | Table: healing (deleted Deployment, drifted replica count, deleted child Application): seconds until restored | `heal.csv` | Ch. 4 §4.2.3; Ch. 6 §6.1.2 | `selfHeal` and `prune` restore the desired state |
| E6 | Table + log: negative tests (environment outside dev/qa/prod, `HEAD`, revision with a wildcard, non-loopback API server, values file outside the chart, Application in the locked `default` project) and the idempotent re-run | `checks.tsv`, `root.log` | Appendix B; Ch. 6 threats to validity | Fail loudly, before any cluster call when possible |
| E7 | Table: rendered Applications of the three environments side by side (only the environment-dependent fields differ) and the decision record | `rendered/<env>.yaml`, `docs/decisions/005-helm-templated-applications.md` | Ch. 4 §4.2.3 (design rationale) | The three environments differ only where they must |
| E8 | Screenshot: the ArgoCD application tree (root and children) of each cluster, read-only, through a loopback port-forward | headless browser | Ch. 4 Figure of the App-of-Apps; Ch. 5 §5.8.6 | The structure the thesis describes is the structure that runs |
| E9 | Table: static checks and their self-test (drifts detected); CI run collected | `static-checks.sh`, `collect-ci-run.sh` | Appendix B | The structure is protected against drift |

## Technical Context
Bash (`set -euo pipefail`, shellcheck clean), Helm (pinned in `versions.env`), kustomize 5.8.3, kubectl 1.32.13, Python 3 for the checks and tables. ArgoCD v3.4.16 from spec 004. Constraints: loopback clusters only, explicit kubeconfig files, no `latest`, no `HEAD`, no `'*'`.

## Constitution Check
I every revision explicit, no `HEAD`, no `latest`; II chart and overlays are the same in both scenarios where they overlap (the application sources are shared; this chart is pull-only and says so); III the cluster state is the chart plus the overlays in Git, nothing is applied by hand except the two bootstrap objects; IV timeouts explicit, `root.sh` fails loudly with the status of what is not ready; V no secret anywhere (public repository, no credentials); VI static checks with self-test first, then the cluster test; VII n/a; VIII namespaces `<app>-<env>` and application names unchanged; IX kubeconfig files only, loopback only, `~/.kube/config` asserted unchanged. No violations.

## Design decisions
- **D1 Helm-templated Applications, not an ApplicationSet.** One environment per cluster: a generator would iterate over one element. A list in `values.yaml` renders to plain YAML that `helm template` shows in CI and that the thesis can print. The ApplicationSet controller stays installed (unmodified upstream manifest) and unused. Recorded in `docs/decisions/005-helm-templated-applications.md`.
- **D2 The root Application and the `root` project are applied by `argocd/root.sh`**: a root cannot create the project it lives in. Both are static files in `argocd/root/` with placeholders for environment and revision, filled by `root.sh` after validating the values against strict patterns. The `default` project is locked down (no sources, no destinations) by the same script.
- **D3 Destinations of a project are derived from the list entries**, so a new child cannot deploy into a namespace nobody declared. Whitelists of kinds are explicit in `values.yaml`; a static check renders every overlay and compares its kinds with the whitelist of the `apps` project.
- **D4 Order by sync waves needs the health of child Applications.** Upstream removed the health assessment of `argoproj.io/Application` in 1.8; without it a wave does not wait for the previous one. The Lua check recommended by upstream is added to `argocd-cm` (spec 004's patch) and E4 measures with and without it.
- **D5 `targetRevision` is a parameter without default**; the schema rejects `HEAD` and anything that is not a plain branch or tag name; `root.sh` defaults to `main`. The experiment branch of a feature is tested by pushing it and passing `--revision`.
- **D6 Chart values for CI.** A chart with required values cannot be linted without them, so the shared gate runner learns the Helm convention of `<chart>/ci/*-values.yaml` (a small change made identically in both repositories; self-test fixtures added). The same `ci/` directory holds the order-test fixture (`order-values.yaml` and manifests): a CRD stub for `ServiceMonitor` in the `monitoring` layer and a ConfigMap in the `platform` layer.
- **D7 Retry.** Children retry with backoff (5 attempts), so an app whose CRD arrives a moment later converges; the waves still order the layers.
- **D8 PHP demo**: `ENVIRONMENT` set per overlay (the page shows it); `patchesStrategicMerge` (deprecated, warning in every render) replaced by `patches`.
- **D9 Removed**: `app-of-apps/` (apps chart), the three old `root-app` templates, `infrastructure/argocd/applications/root.yaml`, `infrastructure/argocd/projects/{applications,default}.yaml` (wildcards). Kept for spec 008: `app-of-apps-infra/`, `app-of-apps-monitoring/`, `infrastructure/argocd/applications/{infrastructure,monitoring}.yaml`, `projects/{infrastructure,monitoring}.yaml`.

## Files
```
root-app/{Chart.yaml,values.yaml,values.schema.json,templates/{_helpers.tpl,projects.yaml,applications.yaml},ci/{default-values.yaml,order-values.yaml,fixtures/{platform,monitoring}/*}}
argocd/{root.sh,root/{project.yaml,application.yaml,default-project.yaml},tests/{root.sh,root_checks.py,root_evidence_tables.py}}   (static_checks.py: calls root_checks)
infrastructure/argocd/install/patches/argocd-cm.yaml   (Application health)   apps/php-web-app/overlays/*   docs/{argocd.md,decisions/005-helm-templated-applications.md}
scripts/ci/quality_gates.py (+ fixtures, docs/ci-gates.md): chart ci values, same change in the push repository
.github/workflows/argocd-root.yaml   Makefile   README.md
removed: app-of-apps/  root-app/templates/app-of-apps*.yaml  infrastructure/argocd/{applications/root.yaml,projects/applications.yaml,projects/default.yaml}
specs/005-app-of-apps-redesign/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- ArgoCD reads this repository from GitHub: the test needs the branch pushed and refuses a local HEAD that differs from it.
- The images of the apps are pulled from GHCR (public) inside KIND; a pull failure shows as a Degraded child, reported with its message.
- Without the Application health check the waves do not order anything: covered by D4 and measured in E4.
- Three ArgoCD instances plus the apps on the 16 GB host: the full run is sequenced per cluster; memory sampled as in spec 004.
