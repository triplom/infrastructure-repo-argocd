# infrastructure-repo-argocd — Pull-Based GitOps (ArgoCD)

> **MSc Thesis companion repository** · *GitOps Efficiency with ArgoCD Automation*
> Marcel Marques Martins · ISCTE – Instituto Universitário de Lisboa · December 2024

This repository implements the **pull-based GitOps** scenario used as the experimental group in the thesis evaluation (Chapters 5 & 6). ArgoCD continuously watches this repository and reconciles the cluster state automatically — the CI pipeline never touches the cluster directly. Compare with [`infrastructure-repo`](https://github.com/triplom/infrastructure-repo) for the push-based control group.

![GitOps CI/CD Flow](KIND_CICD_ArgoCD_flow.png)

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Pull-Based GitOps Flow                        │
│                                                                  │
│  Git push → GitHub Actions CI → Build image → Push to GHCR      │
│                    ↓                                             │
│         Update Kustomize manifest in Git (commit)               │
│                    ↓                                             │
│         ArgoCD detects change → pulls from Git                  │
│                    ↓                                             │
│         Applies desired state to Kubernetes cluster             │
│                                                                  │
│  ArgoCD owns cluster state. Self-heals on drift automatically.  │
└─────────────────────────────────────────────────────────────────┘
```

**Key characteristics vs push-based CD:**
- CI commits manifest changes to Git; it never runs `kubectl apply` against the cluster
- ArgoCD polls Git (default: a refresh every 120 s plus up to 60 s jitter, behind a 180 s cache of the branch resolution; a webhook through a relay is the alternative, see docs/detection.md) and reconciles any detected diff
- Cluster credentials are not required in CI secrets (only needed for the one-time bootstrap)
- Drift is corrected automatically via ArgoCD's self-heal policy

---

## App-of-Apps Pattern

Each cluster runs ONE environment and is started from ONE root (spec 005, [docs/argocd.md](docs/argocd.md), [decision record](docs/decisions/005-helm-templated-applications.md)):

```
root  (Helm chart: root-app/, parameters: environment and targetRevision, applied by argocd/root.sh)
├── AppProjects: platform, monitoring, apps          (wave -20; root and the locked-down default are applied by root.sh)
├── platform layer     (waves -10 to -6)  gateway-api-crds, cert-manager, issuers, traefik, gateway           spec 008, docs/platform-argocd.md
├── monitoring layer   (waves 0 to 2)     kube-prometheus-stack, metrics-server, monitoring-manifests, argocd-metrics
└── apps layer         (wave 10)
    ├── app1-<env>           → apps/app1/overlays/<env>/           namespace app1-<env>
    ├── app2-<env>           → apps/app2/overlays/<env>/           namespace app2-<env>
    └── php-web-app-<env>    → apps/php-web-app/overlays/<env>/    namespace php-web-app-<env>
```

**Bootstrap sequence:** `argocd/bootstrap.sh` installs ArgoCD (spec 004); `argocd/root.sh --revision <branch or tag> <env>` applies the `root` project and the root Application, which renders `root-app/` for that environment and creates the layer projects and the children in wave order. All subsequent reconciliation is automatic. The whole environment from an empty host, with the exact commands the experiment measures: [docs/bootstrap.md](docs/bootstrap.md).

---

## Repository Structure

```
infrastructure-repo-argocd/
├── .github/workflows/
│   ├── argocd-bootstrap.yaml        # ArgoCD bootstrap on a throw-away KIND cluster (spec 004)
│   ├── argocd-root.yaml             # The root application on a throw-away KIND cluster (spec 005)
│   ├── argocd-platform.yaml         # Chart digests, static checks and their self-test for the platform and monitoring layers (spec 008)
│   ├── argocd-detection.yaml        # Change detection, polling and webhook (spec 006)
│   ├── build-images.yaml            # Shared image workflow: build, smoke-test, publish to GHCR (spec 003)
│   ├── ci-pipeline.yaml             # Calls build-images, then commits the new tags to the dev overlays
│   ├── promote.yaml                 # Promotion by pull request: dev → qa → prod, prod needs the owner's review (spec 007)
│   ├── promotion-checks.yaml        # Static checks and unit tests of the promotion
│   └── quality-gates.yaml           # The shared quality gates (spec 001)
├── root-app/                        # Helm chart: the root of one cluster (specs 005 and 008)
│   ├── Chart.yaml  values.yaml  values.schema.json
│   ├── templates/                   # projects.yaml, applications.yaml, _helpers.tpl
│   └── ci/                          # values for the gates and the order-test fixture
├── argocd/                          # bootstrap.sh, root.sh, verify-charts.sh, set-detection.sh, root/, tests/ (static checks, live tests)
├── apps/
│   ├── app1/  app2/                 # Python Flask apps (base + dev/qa/prod overlays)
│   └── php-web-app/                 # PHP + nginx app (base + dev/qa/prod overlays)
├── infrastructure/
│   ├── argocd/                      # install/ (pinned ArgoCD), monitoring/ (its ServiceMonitors), detection/relay/ (webhook relay)
│   ├── gateway-api-crds/            # the vendored Gateway API bundle (pinned by SHA-256)
│   ├── cert-manager/                # values.yaml and issuers/ (local CA)
│   ├── traefik/                     # values.yaml
│   ├── gateway/                     # the Gateway and the HTTP redirect (base + dev/qa/prod overlays)
│   └── monitoring/                  # values.yaml, metrics-server-values.yaml, manifests/ (rules, dashboards, Grafana route)
├── src/                             # app1 and app2 sources + Dockerfiles, the PHP app
├── kind/                            # setup-kind.sh, teardown-kind.sh, clusters/, tests/
├── scripts/                         # ci/ (gates, tools), images/, promote/, platform/, evidence/, events/
├── docs/                            # index in docs/README.md
├── specs/                           # one directory per specification, with its evidence
├── versions.env                     # every pinned version and digest
└── Makefile                         # `make help`
```

---

## CI/CD Workflows

### 1. ArgoCD bootstrap and root application (`argocd-bootstrap.yaml`, `argocd-root.yaml`, specs 004 and 005)

Each installs the pinned ArgoCD on ONE throw-away KIND cluster of a GitHub-hosted runner and runs the acceptance test (no credential, no cluster of the owner). The live tests of the platform and the monitoring (`make platform-test`) need the 4 CPU / 16 GB host and run there.

### 2. ArgoCD platform checks (`argocd-platform.yaml`, spec 008)

No cluster. Downloads the four pinned charts and compares each SHA-256 with `versions.env`, renders every child of the root with them, and checks the whitelists of the projects against the rendered kinds, the vendored Gateway API bundle against its pin, the order of the waves and the removed legacy parts, each with a self-test that makes it fail on a deliberate drift.

### 3. Change detection (`argocd-detection.yaml`, spec 006)

Static checks and the stub test of the two detection variants (polling as installed, webhook through a relay).

### 4. CI Pipeline (`ci-pipeline.yaml`, spec 003)

Calls the shared image workflow (`build-images.yaml`): images for `app1`, `app2` and the PHP app are built from `src/`, smoke-tested and published to GHCR with
content-addressed tags (`sha-<7 hex>`, see [docs/images.md](docs/images.md)). On `main` a second job commits the new tags to `apps/*/overlays/dev/kustomization.yaml`
(and nothing else, one `[skip ci]` commit, serialised). The Git commit triggers ArgoCD to sync; CI never holds cluster credentials and never calls `argocd` or `kubectl`.

**Triggers:** push to `main` affecting `src/**` or `scripts/images/**`; manual dispatch (input `publish`). Pull requests that change `src/**` run `build-images.yaml` directly (build and smoke test, no publish).

```
images (build-images.yaml: plan → build missing → smoke test → publish)
  └── update-dev-overlay (set dev tags → only dev files changed? → one commit → ArgoCD auto-syncs)
```

### 5. Promote (`promote.yaml`, spec 007)

Copies the image tags of the source environment's overlays to the target environment's overlays on a branch and **opens a pull request**; it never commits to the base branch. ArgoCD on the target cluster applies the change after the merge. The workflow runs on a GitHub-hosted runner with its own token (`contents: write`, `pull-requests: write`) and holds no cluster credential, no kubeconfig and no ArgoCD CLI. A pull request that touches `apps/*/overlays/prod/` needs the owner's review (`.github/CODEOWNERS` plus branch protection, `scripts/promote/protect.sh`). Details, limits and the security trade-off: [docs/promotion.md](docs/promotion.md).

**Triggers:** manual dispatch only (source `dev` or `qa`, target `qa` or `prod`, applications, base branch). Nothing promotes automatically.

```
promote.yaml (workflow_dispatch)
  └── scripts/promote/open-pr.sh → promote.py (only dev→qa, qa→prod; only immutable sha-<7 hex> tags; tags checked in GHCR)
        └── branch promote/<to>-<apps>-<run> → pull request to the base branch (prod: code-owner review required)
              └── merge → ArgoCD of the target cluster notices (polling or webhook) and applies
```


## Multi-Environment Strategy

Three environments are supported: **dev**, **qa**, **prod**. Each has:
- A dedicated KIND cluster (`kind-dev-cluster`, `kind-qa-cluster`, `kind-prod-cluster`)
- Kustomize overlays under `apps/<app>/overlays/<env>/`
- Overlays of the Gateway and the monitoring manifests under `infrastructure/{gateway,monitoring/manifests}/overlays/<env>/`

**Promotion flow (pull-based):**

```
dev cluster ──(promote.yaml: pull request, merge)──▶ qa cluster ──(promote.yaml: pull request, review by the owner, merge)──▶ prod cluster
                                                         ↑                                                                       ↑
                                                  ArgoCD on qa                                                            ArgoCD on prod
                                                  notices the merge                                                       notices the merge
                                                  and syncs                                                               and syncs
```

Each promotion step:
1. `scripts/promote/promote.py` reads the `newTag` of every image in the source environment's `kustomization.yaml` and refuses anything but an immutable `sha-<7 hex>` tag
2. It writes those tags into the target environment's `kustomization.yaml` (nothing else changes) on a branch, and a pull request is opened
3. The pull request is merged (production: only with the owner's approval)
4. ArgoCD on the target cluster detects the diff and applies — no CI-to-cluster connection needed

---

## Secrets

No workflow of this repository holds a cluster credential. Image publishing, the dev overlay commit (`build-images.yaml`, `ci-pipeline.yaml`) and the promotion pull requests (`promote.yaml`) use only the built-in `GITHUB_TOKEN`. The only secret that a cluster needs is the Grafana admin password, which `argocd/root.sh` generates in the process and creates in the cluster (never in Git, a log or an argument; [docs/platform-argocd.md](docs/platform-argocd.md)).

---

## Container Images

Images are published to GHCR under `ghcr.io/triplom/` (public, no pull secret) with content-addressed tags `sha-<7 hex>`; see [docs/images.md](docs/images.md):

| Application | Image | Source |
|---|---|---|
| app1 | `ghcr.io/triplom/app1:sha-<7 hex>` | `src/app1` |
| app2 | `ghcr.io/triplom/app2:sha-<7 hex>` | `src/app2` |
| PHP app (two containers) | `ghcr.io/triplom/php-web-app-fpm:sha-<7 hex>`, `ghcr.io/triplom/php-web-app-nginx:sha-<7 hex>` | `src/php-web-app/{fpm,nginx}` |

---

## Monitoring Stack

kube-prometheus-stack (Prometheus, Grafana; no Alertmanager, no node-exporter: the shared values say why) and metrics-server are installed by the `monitoring` layer from pinned charts, with the values files that the push scenario uses; the dashboards and rules are files in Git. Grafana answers through the Gateway and with `make port-forward-grafana ENV=dev` (user `admin`, the password is in the Secret `monitoring/grafana-admin`, see [docs/platform-argocd.md](docs/platform-argocd.md)).

---

## Comparison with Push-Based CD

| Aspect | Push-Based ([infrastructure-repo](https://github.com/triplom/infrastructure-repo)) | Pull-Based (this repo) |
|---|---|---|
| Who applies manifests | CI pipeline (`kubectl apply`) | ArgoCD operator (pull from Git) |
| Cluster credentials in CI | Required (a kubeconfig file per environment on the self-hosted runner) | None: a person runs the bootstrap |
| Drift correction | None — manual re-run needed | Automatic (ArgoCD self-heals) |
| Deployment trigger | Pipeline run | Git commit detected by ArgoCD |
| Promotion mechanism | CI applies to next cluster | CI commits to Git; ArgoCD syncs |
| Audit trail | GitHub Actions logs | Git history + ArgoCD UI |
| Setup complexity | Low (no operator) | Higher (ArgoCD bootstrap) |
| Reconciliation loop | None | Polling (default 120 to 180 s, then the revision cache) or on a webhook |

See Chapter 6 of the thesis for quantitative evaluation metrics.

---

## Related Repositories

| Repository | Purpose |
|---|---|
| [`infrastructure-repo`](https://github.com/triplom/infrastructure-repo) | Push-based CD — thesis control group |
| [`infrastructure-repo-argocd`](https://github.com/triplom/infrastructure-repo-argocd) | This repo — pull-based GitOps with ArgoCD |

---

## License

MIT — see [LICENSE](LICENSE).
