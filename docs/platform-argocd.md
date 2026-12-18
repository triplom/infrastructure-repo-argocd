# The platform and the monitoring stack through ArgoCD (spec 008)

Each cluster runs ONE environment. `argocd/root.sh` (spec 005) renders `root-app/` and the root Application creates, in this order, the AppProjects, the **platform**, the **monitoring stack** and the applications. Nothing of the platform is applied by hand:
the only thing `root.sh` creates outside Git is the Grafana admin Secret (below). Design decisions D1 to D10: [decisions/008-platform-and-monitoring.md](decisions/008-platform-and-monitoring.md). The push scenario installs the same components with
`scripts/cd/apply-platform.sh` and `apply-monitoring.sh`; the pins and the values files are shared (`versions.env`, `infrastructure/`), see [parity.md](parity.md).

## What is installed, in which order

| Layer | Wave | Child (`<name>-<env>`) | Source | Namespace |
|---|---|---|---|---|
| platform | -10 | `gateway-api-crds` | `infrastructure/gateway-api-crds` (vendored bundle, `ServerSideApply`) | `traefik` |
| | -9 | `cert-manager` | chart `cert-manager` v1.20.5 + `infrastructure/cert-manager/values.yaml` (`ServerSideApply`) | `cert-manager` |
| | -8 | `issuers` | `infrastructure/cert-manager/issuers` (self-signed bootstrap issuer, local CA, `ClusterIssuer gitops-local-ca`) | `cert-manager` |
| | -7 | `traefik` | chart `traefik` 42.4.3 + `infrastructure/traefik/values.yaml` | `traefik` |
| | -6 | `gateway` | `infrastructure/gateway/overlays/<env>` (`Gateway gitops-gateway`, HTTP redirect) | `traefik` |
| monitoring | 0 | `kube-prometheus-stack` | chart 92.22.0 + `infrastructure/monitoring/values.yaml` (`ServerSideApply`) | `monitoring` |
| | 0 | `metrics-server` | chart 3.14.0 + `infrastructure/monitoring/metrics-server-values.yaml` | `kube-system` |
| | 1 | `monitoring-manifests` | `infrastructure/monitoring/manifests/overlays/<env>` (rules, dashboards, Grafana route) | `monitoring` |
| | 2 | `argocd-metrics` | `infrastructure/argocd/monitoring` (ServiceMonitors of ArgoCD) | `argocd` |
| apps | 10 | `app1`, `app2`, `php-web-app` | `apps/<app>/overlays/<env>` | `<app>-<env>` |

A wave waits for the Healthy children of the one before it (the health check of Application resources, [argocd.md](argocd.md)). A child counts as Healthy for the root only when it is **Synced and no operation of it is running** (decision D10): a chart whose CRDs are Healthy while the rest is still being applied is not ready, and the live run showed the next wave starting early without this. The wave of a child is the wave of its layer plus the `wave` of its entry in `root-app/values.yaml`.

A chart child has **two sources**: the chart at its pinned version from the upstream repository, and this repository at `targetRevision` with `ref: values`, so that `helm.valueFiles` can name `$values/infrastructure/<x>/values.yaml`: the files the push scenario installs with.

## Integrity of the charts

ArgoCD fetches a chart by version and cannot verify its digest. The push scenario refuses a chart whose SHA-256 differs from `versions.env` at deploy time. In the pull scenario the digest is verified **in CI and in the static checks**, not at run time:

```
argocd/verify-charts.sh            # downloads the four charts, compares each SHA-256 with its pin, keeps the verified files in .tools/cache/charts
argocd/tests/static-checks.sh      # chart, repository, version and release name of every Application equal the pins; the whitelists equal the kinds the verified charts render
```

The run-time guarantee is therefore weaker: a repository that served other bytes for the same version would not be noticed by ArgoCD (Chapter 6, threats to validity). The Gateway API bundle is vendored and its SHA-256 is checked by the same static checks.

## The Grafana admin Secret

`argocd/root.sh` creates `monitoring/grafana-admin` before it applies the root (`scripts/platform/grafana-admin-secret.sh`): a generated password, handed to `kubectl` through standard input only, never in an argument, a file, the output or Git; an existing Secret is left as it is, so a repeated `root.sh` never changes the password of a running Grafana. A fixture root without Grafana says `--no-grafana-secret`.

```
make port-forward-grafana ENV=dev     # http://127.0.0.1:3000, user admin
# the password: kubectl --kubeconfig .kube/dev-cluster.kubeconfig -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d   (do not paste it into a screenshot, a log or an issue)
```

Through the Gateway (host ports dev 8443, qa 9443, prod 10443; the name resolves to loopback and the certificate is signed by the local CA of the cluster):
`https://app1-dev.gitops.local:8443/` and `https://grafana-dev.gitops.local:8443/` (the production names have no environment suffix). Trust the CA from `kubectl -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 -d`.

## What to expect

On the 4 CPU, 16 GB host, one cluster at a time, `root.sh` returned after 513 s (dev), 334 s (qa) and 327 s (prod) in the evidence run; the same code took between 307 s and 542 s on dev in other runs. The time includes the pulls of every image and is CPU bound: the one-minute load reached 7 to 9 while the monitoring stack installed (`evidence/tables.md`, table 5). `kube-prometheus-stack` is the slowest child (295 s from created to Synced and Healthy on dev, 101 s on qa and 105 s on prod; table 1: the difference explains most of the difference between the clusters, and the cause is not established); the applications follow it by design and are ready 12 to 44 s after they are created. The default `--timeout` of `root.sh` is 1200 s.

## HTTPRoute health

There is no override of the HTTPRoute health in `argocd-cm` any more. The health check that ships with ArgoCD v3.4.16 reads the Gateway's answer: a route is Progressing until a parent reports conditions for its current generation, Degraded when `Accepted` or `ResolvedRefs` is False, Healthy otherwise.
`argocd/tests/platform.sh --control` shows the three states on a real cluster. The acceptance tests of specs 005 and 007 run without a Gateway and apply a marked test-only override (`argocd/tests/fixtures/no-platform.sh`).

## Least privilege

The projects `platform` and `monitoring` list exactly the kinds that their children render (`helm template --include-crds`, `kustomize build`), from this repository and the pinned chart repositories only; the static checks compare both ways and the live test shows that a kind, a repository and a namespace that a project does not list are refused.
To add a component: add the entry to `root-app/values.yaml` (chart: name, repository, version, release name and values files must equal the pins of `versions.env`), pin the chart in `versions.env`, and run the static checks; they say which kind the project must now list.

## Tests

```
make platform-checks                  # static checks + self-test, the verification of the chart digests and its stub test with self-test (no cluster)
make platform-test REVISION=<pushed branch>            # live, ONE throw-away dev-cluster; ALL=1 for dev, qa and prod one after the other (each is removed before the next is created)
make platform-evidence REVISION=<pushed branch> OTHER=<push repository checkout>   # all three, with the control, writing specs/008-platform-and-monitoring/evidence/ (clean committed tree)
```

`argocd/tests/platform.sh` creates the cluster, installs ArgoCD, runs `root.sh` with the real values and checks: every child Synced and Healthy from the pinned charts and in the order of the waves; GatewayClass Accepted, Gateway Programmed, certificate Ready; HTTPS with the local CA and the redirect for each application;
Prometheus targets (applications and ArgoCD), the rules, Grafana (the generated Secret accepted, another refused), `kubectl top`; the three refusals of the projects; a second `root.sh` that changes nothing; with `--control` the HTTPRoute health.
`argocd/tests/ui_window.py` opens a loopback window to the ArgoCD UI or to Grafana (through the Gateway) with the login added inside its own process, so that a screenshot never shows a password; it is how the images of the evidence were made.
It refuses to run on a busy host (less than 5.5 GB available or a load of 4 or more; `PLATFORM_ALLOW_BUSY_HOST=1` overrides it) and never touches `~/.kube/config`.

## Evidence

`specs/008-platform-and-monitoring/evidence/` (see its `figure-map.md`): seconds to Healthy of every Application per cluster, the chart pins against the live Applications, the order of the waves, the platform and monitoring checks, the refusals, the HTTPRoute control, the host during each install, the checks and their self-test.
