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
│  Git push → GitHub Actions CI → Build image → Push to Hub       │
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
├── platform layer     (wave -10)   spec 008: ingress-nginx, cert-manager
├── monitoring layer   (wave 0)     spec 008: kube-prometheus-stack
└── apps layer         (wave 10)
    ├── app1-<env>           → apps/app1/overlays/<env>/           namespace app1-<env>
    ├── app2-<env>           → apps/app2/overlays/<env>/           namespace app2-<env>
    └── php-web-app-<env>    → apps/php-web-app/overlays/<env>/    namespace php-web-app-<env>
```

**Bootstrap sequence:** `argocd/bootstrap.sh` installs ArgoCD (spec 004); `argocd/root.sh --revision <branch or tag> <env>` applies the `root` project and the root Application, which renders `root-app/` for that environment and creates the layer projects and the children in wave order. All subsequent reconciliation is automatic.

---

## Repository Structure

```
infrastructure-repo-argocd/
├── .github/workflows/
│   ├── build-images.yaml            # Shared image workflow: build, smoke-test, publish to GHCR (spec 003)
│   ├── ci-pipeline.yaml             # Calls build-images, then commits the new tags to the dev overlays
│   ├── deploy-argocd.yaml           # One-shot: install ArgoCD + bootstrap root app
│   ├── deploy-infrastructure.yaml   # Validate manifests + bootstrap ArgoCD (KIND)
│   ├── deploy-monitoring.yaml       # Validate + GitOps-commit monitoring changes
│   └── promote-apps.yaml            # Promote image tag dev → qa → prod via Git commit
├── root-app/                        # Helm chart: the root of one cluster (spec 005)
│   ├── Chart.yaml  values.yaml  values.schema.json
│   ├── templates/                   # projects.yaml, applications.yaml, _helpers.tpl
│   └── ci/                          # values for the gates and the order-test fixture
├── argocd/                          # bootstrap.sh, root.sh, set-detection.sh (poll or webhook, spec 006), root/, tests/
│   (infrastructure/argocd/detection/relay: the webhook relay of variant B; docs/detection.md)
├── app-of-apps-infra/               # Helm chart — leaf Application objects for infra (replaced by spec 008)
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/
│       ├── cert-manager.yaml
│       ├── cert-manager-config.yaml
│       └── ingress-nginx.yaml
├── app-of-apps-monitoring/          # Helm chart — leaf Application objects for monitoring (replaced by spec 008)
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/
│       └── monitoring-applications.yaml
├── apps/
│   ├── app1/                        # Python Flask app (base + dev/qa/prod overlays)
│   ├── app2/                        # Python Flask app (base + dev/qa/prod overlays)
│   ├── alertmanager/                # Alertmanager (base + dev overlay)
│   ├── grafana/                     # Grafana + dashboards (base + dev overlay)
│   ├── php-web-app/                 # PHP + nginx app (base + dev/qa/prod overlays)
│   └── prometheus/                  # Prometheus (base + dev overlay)
├── infrastructure/
│   ├── argocd/
│   │   ├── base/                    # ArgoCD install manifests (Kustomize)
│   │   ├── applications/            # ArgoCD Application CRDs (root, infra, monitoring)
│   │   ├── projects/                # ArgoCD Project definitions
│   │   └── repositories/            # Repository secret template + setup script
│   ├── cert-manager/                # cert-manager (base + dev/qa/prod overlays)
│   ├── ingress-nginx/               # NGINX Ingress Controller (base + dev/qa/prod overlays)
│   └── monitoring/                  # Monitoring namespace + base config (base + overlays)
├── src/
│   ├── app1/                        # app1 source code + Dockerfile
│   └── app2/                        # app2 source code + Dockerfile
├── kind/
│   ├── clusters/                    # KIND cluster config files (dev/qa/prod)
│   ├── setup-kind.sh                # Provision local KIND clusters (pinned, idempotent)
│   ├── teardown-kind.sh             # Delete them again
│   ├── lib/common.sh                # Shared helpers
│   ├── tests/                       # static checks and lifecycle test
│   └── monitoring-stack.sh          # Install monitoring on a cluster
├── docs/
│   ├── chapter-5-argocd-implementation.md
│   ├── CONTRIBUTING.md
│   ├── KIND-NETWORK-FIX-REPORT.md
│   └── README.md
├── Makefile                         # Common task shortcuts
├── bootstrap.sh                     # One-shot local bootstrap script
├── access.sh                        # ArgoCD + app port-forward helper
└── .pre-commit-config.yaml
```

---

## CI/CD Workflows

### 1. Deploy Infrastructure (`deploy-infrastructure.yaml`)

Validates all manifests (Kustomize + Helm) and bootstraps ArgoCD on the target cluster — the only point where CI interacts with the cluster.

**Triggers:** push to `main` affecting `kind/**`, `infrastructure/argocd/**`, `infrastructure/cert-manager/**`, `infrastructure/ingress-nginx/**`, or `root-app/**`; manual dispatch.

```
validate (kustomize build + helm lint)
  └── bootstrap (if KUBECONFIG set)
        ├── install cert-manager
        ├── install ingress-nginx
        ├── install ArgoCD
        └── apply root application → ArgoCD takes ownership
```

> After bootstrap, ArgoCD manages all further infrastructure changes. CI is no longer required for cluster updates.

### 2. Deploy ArgoCD (`deploy-argocd.yaml`)

Alternative one-shot workflow: installs ArgoCD, configures the SSH repository secret, and registers the root application. Used for initial setup or full re-bootstrap.

**Triggers:** push to `main` affecting `bootstrap.sh`, `root-app/**`, or `infrastructure/argocd/**`; manual dispatch with `bootstrap | sync-all | validate` action.

```
install ArgoCD → configure repo secret → apply root app → validate
```

### 3. Deploy Monitoring (`deploy-monitoring.yaml`)

Validates and commits monitoring manifest changes to Git. ArgoCD detects the commit and reconciles `app-of-apps-monitoring` automatically. An optional `force_sync` input triggers an immediate ArgoCD sync via CLI.

**Triggers:** push to `main` affecting `infrastructure/monitoring/**` or `app-of-apps-monitoring/**`; manual dispatch.

```
validate (helm lint + kustomize build)
  └── gitops-update (commit manifest changes → ArgoCD auto-syncs)
        └── [optional] argocd-sync (force sync via ArgoCD CLI)
```

### 4. CI Pipeline (`ci-pipeline.yaml`, spec 003)

Calls the shared image workflow (`build-images.yaml`): images for `app1`, `app2` and the PHP app are built from `src/`, smoke-tested and published to GHCR with
content-addressed tags (`sha-<7 hex>`, see [docs/images.md](docs/images.md)). On `main` a second job commits the new tags to `apps/*/overlays/dev/kustomization.yaml`
(and nothing else, one `[skip ci]` commit, serialised). The Git commit triggers ArgoCD to sync; CI never holds cluster credentials and never calls `argocd` or `kubectl`.

**Triggers:** push to `main` affecting `src/**` or `scripts/images/**`; manual dispatch (input `publish`). Pull requests that change `src/**` run `build-images.yaml` directly (build and smoke test, no publish).

```
images (build-images.yaml: plan → build missing → smoke test → publish)
  └── update-dev-overlay (set dev tags → only dev files changed? → one commit → ArgoCD auto-syncs)
```

### 5. Promote Apps (`promote-apps.yaml`)

Copies the image tag from the source environment's `kustomization.yaml` to the target environment and commits. ArgoCD on the target cluster detects and applies the change — no cluster credentials needed in CI for promotion.

**Triggers:** manual dispatch (choose source env, target env, application, and optional tag); the former automatic trigger after the old `Deploy Apps` workflow no longer exists (promotion is redesigned in spec 007).

```
resolve tag (from source env kustomization or git SHA)
  └── update target env kustomizations → git commit
        └── [optional] argocd-sync (force sync on target cluster)
```

---

## Local Setup

### Prerequisites

```bash
# Install required tools
brew install kind kubectl kustomize helm   # macOS
# or apt-get / dnf equivalents on Linux

# Install ArgoCD CLI
curl -sSL -o /usr/local/bin/argocd \
  https://github.com/argoproj/argo-cd/releases/latest/download/argocd-linux-amd64
chmod +x /usr/local/bin/argocd
```

### 1. Provision KIND clusters

```bash
scripts/ci/install-tools.sh smoke   # once: pinned kind and kubectl in .tools/bin (Docker must be installed)
./kind/setup-kind.sh                # idempotent; --verify checks, --force <env> re-creates, kind/teardown-kind.sh deletes
# Creates dev-cluster, qa-cluster, prod-cluster (contexts kind-<env>-cluster) with one kubeconfig each in .kube/;
# ~/.kube/config is never touched. See docs/kind-clusters.md and docs/versions.md.
```

### 2. Bootstrap ArgoCD (one-time)

```bash
export KUBECONFIG="$PWD/.kube/dev-cluster.kubeconfig"   # this shell only

# Install the pinned ArgoCD (v3.4.16, spec 004; see docs/argocd.md): checksum-verified, idempotent, one kubeconfig per cluster
make argocd-up ENVS=dev      # or: ./argocd/bootstrap.sh dev   (no ENVS = all three clusters)

# Register the root application — ArgoCD will do the rest
kubectl apply -f infrastructure/argocd/applications/root.yaml
```

Or use the bootstrap script:

```bash
./bootstrap.sh
```

### 3. Access ArgoCD UI

```bash
kubectl port-forward svc/argocd-server -n argocd 8080:443
# open https://localhost:8080   user: admin

kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d
```

### 4. Access applications and monitoring

```bash
./access.sh   # port-forward helper for all services
# or individually:
kubectl port-forward svc/app1 -n app1-dev 8081:80
kubectl port-forward svc/monitoring-grafana -n monitoring 3000:80
```

### Makefile reference

| Command | Description |
|---|---|
| `make setup-clusters` | Create all KIND clusters |
| `make setup-argocd` | Install ArgoCD on current cluster |
| `make argocd-root` | Start the root application of each cluster (`REVISION=<pushed branch>`) |
| `make get-argocd-password` | Print ArgoCD admin password |
| `make port-forward-argocd` | Forward ArgoCD UI to localhost:8080 |
| `make setup-infra` | Install ingress-nginx + cert-manager + monitoring + ArgoCD |
| `make setup-monitoring` | Install monitoring stack on dev |
| `make port-forward-grafana` | Forward Grafana to localhost:3000 |
| `make port-forward-app` | Forward app1 to localhost:8081 |
| `make clean-clusters` | Delete all KIND clusters |

---

## Multi-Environment Strategy

Three environments are supported: **dev**, **qa**, **prod**. Each has:
- A dedicated KIND cluster (`kind-dev-cluster`, `kind-qa-cluster`, `kind-prod-cluster`)
- Kustomize overlays under `apps/<app>/overlays/<env>/`
- Infrastructure overlays under `infrastructure/<component>/overlays/<env>/`

**Promotion flow (pull-based):**

```
dev cluster ──(promote-apps: git commit)──▶ qa cluster ──(promote-apps: git commit)──▶ prod cluster
                                                ↑                                           ↑
                                         ArgoCD on qa                               ArgoCD on prod
                                         detects commit                             detects commit
                                         and syncs                                  and syncs
```

Each promotion step:
1. Reads the current `newTag` from the source environment's `kustomization.yaml`
2. Writes that tag into the target environment's `kustomization.yaml`
3. Commits and pushes to Git
4. ArgoCD on the target cluster detects the diff and applies — no CI-to-cluster connection needed

---

## Secrets Required

| Secret | Value | Used by |
|---|---|---|
| `PAT` | GitHub PAT (for manifest commits) | `promote-apps.yaml`, `deploy-monitoring.yaml` |
| `KUBECONFIG` | base64-encoded kubeconfig (bootstrap only) | `deploy-infrastructure.yaml`, `deploy-argocd.yaml` |
| `SSH_PRIVATE_KEY` | SSH key for ArgoCD repo access | `deploy-argocd.yaml` |

Image publishing and the dev overlay commit (`build-images.yaml`, `ci-pipeline.yaml`) use only the built-in `GITHUB_TOKEN`: no Docker Hub, no PAT, no cluster credential.

Generate the kubeconfig secret:
```bash
cat ~/.kube/config | base64 -w0 | \
  gh secret set KUBECONFIG --repo triplom/infrastructure-repo-argocd
```

> After the initial bootstrap, ArgoCD manages the cluster without needing `KUBECONFIG` in CI. The secret is only consumed by the bootstrap workflows.

### Local homelab note

For a local Kind cluster on `triplom-linux`, the Kubernetes API is commonly bound to
`127.0.0.1` or a private LAN IP. GitHub-hosted runners cannot reach those endpoints.

Supported options:

1. Use a self-hosted GitHub Actions runner on `triplom-linux`
2. Use a routable/tunneled Kubernetes API endpoint
3. Let pull-based GitOps continue locally and have GitHub-hosted workflows skip direct cluster access

Self-hosted runner bootstrap helper:

```bash
RUNNER_TOKEN=<repo-runner-registration-token> \
  ./scripts/setup-self-hosted-runner.sh
```

For the `girus` Kind cluster, bind the API server on the LAN address if you want it reachable from other machines on your network:

```yaml
networking:
  apiServerAddress: "192.168.1.85"
  apiServerPort: 6443
```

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

Prometheus, Grafana, and Alertmanager are deployed into the `monitoring` namespace and managed by ArgoCD via `app-of-apps-monitoring`. Grafana ships with Kubernetes and ArgoCD dashboards pre-configured.

```bash
kubectl port-forward svc/monitoring-grafana -n monitoring 3000:80
# open http://localhost:3000   user: admin / admin
```

---

## Comparison with Push-Based CD

| Aspect | Push-Based ([infrastructure-repo](https://github.com/triplom/infrastructure-repo)) | Pull-Based (this repo) |
|---|---|---|
| Who applies manifests | CI pipeline (`kubectl apply`) | ArgoCD operator (pull from Git) |
| Cluster credentials in CI | Required (`KUBECONFIG` secret) | Only for one-time bootstrap |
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
