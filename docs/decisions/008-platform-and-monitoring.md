# Decision 008: the platform and the monitoring stack are installed by ArgoCD from pinned charts and the files the push scenario uses

**Status**: proposed (for the owner's review in the pull request) | **Spec**: `specs/008-platform-and-monitoring/` | **Scenario**: pull only (the push scenario installs the same components with `scripts/cd/apply-platform.sh` and `apply-monitoring.sh`)

## Context
Specs 005 to 007 delivered ArgoCD, the root application of each cluster and the promotion. The `platform` and `monitoring` layers of the root were empty. The comparison of the thesis (push against pull) measures the
delivery mechanism only if both scenarios run the same components, in the same versions, with the same values. The push scenario installs cert-manager, Traefik with the Gateway API, kube-prometheus-stack and
metrics-server from charts pinned by version and SHA-256 in `versions.env`, with the values files `infrastructure/{cert-manager,traefik,monitoring}/values.yaml`, `infrastructure/monitoring/metrics-server-values.yaml` and the
manifests of `infrastructure/{cert-manager/issuers,gateway,monitoring/manifests}`. The pull repository still carried the older, competing definitions of the same things (findings L-09 and L-29).

## Decisions
| | Decision | Why | Alternative rejected |
|---|---|---|---|
| D1 | A chart entry of `root-app/values.yaml` renders a **multi-source Application**: the chart at its pinned version from its repository, and `ref: values` on this repository at `targetRevision`; `helm.valueFiles` names the shared files | One definition of the values for both scenarios; a change of a value is one commit that both read | Inline `helm.values` (a second copy; the removed `app-of-apps-monitoring` did that) |
| D2 | The integrity of a chart is **version-pinned at run time and digest-verified in CI**: `argocd/verify-charts.sh` downloads the four charts and compares each SHA-256 with `versions.env`; a static check compares chart, repository, version and release name of each Application with the same pins | ArgoCD fetches a chart by version and cannot verify a digest. The push scenario refuses a different digest at deploy time; here the guarantee is weaker (a registry that served other bytes for the same version would not be noticed at run time). Chapter 6 states this | Vendoring the charts (large binary diffs, not our code); OCI digests (not every pinned chart is published as OCI) |
| D3 | The Gateway API CRD bundle is **vendored** in `infrastructure/gateway-api-crds/standard-install.yaml` (1.2 MB, once) and checked against `GATEWAY_CRDS_SHA256` and its `bundle-version` annotation; synced with `ServerSideApply=true` | ArgoCD has no download-and-verify step and a remote kustomize base would be unverifiable; the push scenario downloads and verifies it at deploy time and does not vendor it | A remote kustomize base |
| D4 | The order inside a layer is the **`wave` offset** of an entry added to the wave of its layer: platform: CRDs 0, cert-manager 1, issuers 2, Traefik 3, Gateway 4; monitoring: stack and metrics-server 0, manifests 1, ArgoCD ServiceMonitors 2 | A child waits for the Healthy children of the previous wave (the health check of Application resources, spec 005) | Retries only (a start order by luck) |
| D5 | The Grafana admin Secret is **bootstrapped** by `argocd/root.sh` with `scripts/platform/grafana-admin-secret.sh` (password generated in the process, standard input only, idempotent, loopback only), not synced | A Secret in Git would be a secret in Git (constitution V); a second run must not change the password of a running Grafana | A sealed or external secret (another component to install, and to compare) |
| D6 | The whitelists of the projects `platform` and `monitoring` are **the kinds that `helm template --include-crds` and `kustomize build` render** for their children, no wildcard; `sourceRepos` add the pinned chart repositories to this repository, per project | Least privilege that a static check can prove both ways | Wildcards (what the removed projects had) |
| D7 | The override of `argocd-cm` that called an HTTPRoute **Healthy once it exists** is removed: the Gateway exists, and the health check that ships with the pinned ArgoCD reads `Accepted` and `ResolvedRefs` | The workaround hid a route that nothing accepts (the control of `platform.sh --control` shows it). The acceptance tests of specs 005 and 007, which run without a Gateway, apply a marked test-only override (`argocd/tests/fixtures`) | Keeping the override |
| D8 | `ServerSideApply=true` for `gateway-api-crds`, `cert-manager` and `kube-prometheus-stack`: their CRDs exceed the 256 KiB limit of client-side apply (cert-manager 318 KB, Prometheus Operator 858 KB, Gateway API 1.2 MB in all). Traefik's largest CRD is 117 KB and needs no option | Measured on the pinned charts, not assumed | `Replace=true` |
| D9 | The duplicates and the retired controller are **removed** (table below) and a static check fails if any returns or if a file names ingress-nginx as installed | One definition of every component (finding L-09); ingress-nginx was retired upstream in March 2026 (L-29, P-26) | Leaving them unreferenced |

The monitoring layer also applies `infrastructure/argocd/monitoring` (the three ServiceMonitors of ArgoCD's own metrics, shipped by spec 004 "for spec 008"): the platform test verifies that Prometheus scrapes them.

## What was removed, and why
| Removed | Reason | Replaced by |
|---|---|---|
| `app-of-apps-infra/`, `app-of-apps-monitoring/` | Helm charts that generated Applications against the retired controller and an inline copy of the monitoring values (L-09); competing roots (L-08, L-11) | the `platform` and `monitoring` lists of `root-app/values.yaml` |
| `apps/prometheus`, `apps/grafana`, `apps/alertmanager` | Hand-written Prometheus, Grafana and Alertmanager manifests that duplicated what the chart installs (L-09); the Prometheus one was not accepted by a real API server (L-17) | kube-prometheus-stack |
| `infrastructure/ingress-nginx`, `infrastructure/ingress-rules` | The community ingress-nginx was retired in March 2026 (L-29, P-26 in the findings of the thesis); the applications use the Gateway API | Traefik and `infrastructure/gateway` |
| `infrastructure/cert-manager/{base,overlays}` | A second definition of cert-manager and its issuer, with an unpinned manifest | `infrastructure/cert-manager/values.yaml` and `issuers/` |
| `infrastructure/monitoring/{base,overlays}` | A second definition of the monitoring stack (inline values, a mutable reference) | `infrastructure/monitoring/values.yaml` and `manifests/` |
| `infrastructure/argocd/{applications,projects}` | Applications and projects with wildcards that recursed the whole `infrastructure/` directory (L-07, L-11); nothing applied them since spec 005 | the root and the projects of `root-app/` |
| `.github/workflows/{deploy-infrastructure,deploy-monitoring}.yaml` | Validated and "bootstrapped" the removed parts (mutable references, a simulation mode without a kubeconfig, a masked failure) | `.github/workflows/argocd-platform.yaml` |
| `bootstrap.sh`, `cleanup.sh`, `setup-multi-cluster.sh`, `argocd-sync-resolver.sh`, `argocd-ops-guide.sh`, `kind/monitoring-stack.sh`, `access.sh` | Scripts that applied or inspected only the removed parts; they changed the current kubectl context (IX) or printed a password (access.sh) | `argocd/bootstrap.sh`, `argocd/root.sh`, `make port-forward-grafana` |
| `docs/chapter-5-argocd-implementation.md` | Notes of the first draft that installed ingress-nginx and cert-manager v1.12.0 from unpinned URLs; the chapter of the thesis is rebuilt from `docs/argocd.md` and `docs/platform-argocd.md` | these documents |

The ratchet baseline of the quality gates fell from 75 to 4 known failures (all in `infrastructure/github-registry`, outside this spec); it never grows.

## Consequences
- The pull scenario installs the same four charts at the same versions with the same values files as the push scenario; the differences that remain are the ones the thesis measures (who applies, and when) and D2 (where the digest is checked).
- A chart bump is a change of `versions.env` (version and digest together, as before) and of the entry in `root-app/values.yaml`; the static check fails when they differ.
- Revisit D2 if ArgoCD gains chart digest verification (or if the charts are published as OCI artifacts with digests), and D3 if the bundle grows or changes often.
