# Implementation Plan: Platform and monitoring through ArgoCD

**Branch**: `008-platform-and-monitoring` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

## Summary
The `platform` and `monitoring` lists of `root-app/values.yaml` get their real entries. A chart entry renders a **multi-source Application**: the chart at its pinned version from the upstream repository, and the values file from this repository at `targetRevision` (the same shared files as the push scenario). Entries carry a `wave` offset so that the platform is ordered inside its layer (Gateway API CRDs, cert-manager, issuers, Traefik, Gateway) and the monitoring after it. `argocd/root.sh` creates the Grafana admin Secret with the shared script before the monitoring wave. The legacy parts are removed. A live test installs one cluster at a time and measures the seconds to Healthy.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table per cluster: platform and monitoring Applications (name, kind of source, chart and version, namespace, sync, health, seconds to Healthy, order) | `argocd/tests/platform.sh` (`applications.csv`) | Ch. 5 §5.7 to §5.10; Appendix C.3 to C.6 | Each cluster installs its platform and monitoring from Git, in order, without a command of mine |
| E2 | Table: the same components, versions and values as push: chart, repository, version and digest of `versions.env` against each Application; parity result; the vendored bundle's digest | static checks, `scripts/platform/verify-charts.sh`, `parity-check.sh --other` | Ch. 4 (same components); Ch. 5 §5.7; Appendix C.5 | The comparison measures the delivery mechanism only |
| E3 | Table + log: the platform works: GatewayClass Accepted, Gateway Programmed, certificate Ready, HTTPS to `app1` and `php-web-app` with the local CA only (status, certificate subject and issuer), HTTP redirect | `platform.sh` | Ch. 5 §5.7; Ch. 6 | The pull platform is the push platform |
| E4 | Table + screenshot: the monitoring works: targets up per cluster, rules, Grafana (200 with the generated Secret, 401 with another), `kubectl top`; the Grafana dashboard through the Gateway (via `grafana_window.py` equivalent: no password on screen) | `platform.sh`, headless browser | Ch. 5 §5.7 | Same observation in both scenarios |
| E5 | Table: the order inside the layers (start and Healthy time of each child, seconds apart) | `order.csv` | Ch. 4 §4.2.3; Ch. 5 | The waves order the platform; nothing starts before its dependency is Healthy |
| E6 | Table: AppProjects (sources, kinds) against the kinds rendered by each chart and path; wildcard count 0; the negative test (a kind outside the whitelist fails visibly) | static checks, `platform.sh` | Ch. 4 (security); Appendix C.6 | Least privilege holds with real charts |
| E7 | Table: the HTTPRoute health customization: with the setting removed, the three application Applications are Healthy because the Gateway reports Accepted (control: a route whose Gateway does not exist is not Healthy) | `platform.sh --control` | Ch. 5 (threats: what ArgoCD health means) | The earlier workaround is gone and replaced by the real signal |
| E8 | Table: the removed parts, the files that referenced them, the baseline of the ratchet before and after | static checks, `git diff --stat` | Ch. 5 (finding L-09) | One definition per component; ingress-nginx is gone |
| E9 | Table: host load while each cluster was installed (one at a time) and the seconds to Healthy of the whole stack per cluster, next to the push numbers of specs 006 and 007 | `host.csv`, `applications.csv`, evidence of push specs | Ch. 6 | The cost of the mechanism on one host |
| E10 | Table: static checks and their self-test (drifts detected); CI run collected | `static-checks.sh`, `collect-ci-run.sh` | Appendix B | The structure is protected against drift |

## Technical Context
Bash, Helm and kustomize (pinned in `versions.env`), kubectl, Python 3 for the checks and tables; ArgoCD v3.4.16 (spec 004), Kubernetes 1.32.2. Constraints: loopback clusters only, explicit kubeconfig files, no `latest`, no `|| true`, no secret in Git, one environment at a time on the host (16 GB).

## Constitution Check
I every revision explicit (chart versions pinned, `targetRevision` a parameter); II components, versions and values are shared files, the root chart is pull-only and says so; III the cluster state is the chart plus the files in Git, nothing applied by hand except the Secret that Git must not hold; IV no mutable tag; V the Grafana password is generated in process and never printed, written or committed; VI checks first (the static checks and the live test are written before the entries and fail without them); VII every table generated from raw files; IX explicit kubeconfig, loopback only.

## Design decisions (for the owner's review)
- **D1 Multi-source Applications for charts.** Source 1: the chart (`repoURL` of the chart repository, `chart`, `targetRevision` = the pinned version, `helm.releaseName`, `helm.valueFiles: [$values/infrastructure/<x>/values.yaml]`); source 2: this repository at `targetRevision` with `ref: values`. The values are the files the push scenario uses, so a change of a value is one commit that both scenarios read. Alternative rejected: inline `helm.values` in the Application (a second copy of the values, parity lost; the legacy `app-of-apps-monitoring` did that).
- **D2 Integrity of charts: version-pinned at run time, digest-verified in CI.** ArgoCD cannot verify a chart digest. The push scenario refuses a chart whose SHA-256 differs from the pin at deploy time; here `scripts/platform/verify-charts.sh` downloads each pinned chart and compares the digest with `versions.env` in a CI job, and a static check compares the Application's chart, repository and version with the pins. The runtime guarantee is weaker (the registry could serve other bytes for the same version) and Chapter 6 says so. Alternatives rejected: vendoring the charts (a large binary diff for every bump, and the charts are not ours), OCI digests (not every pinned chart is published as OCI; the pins would change).
- **D3 The Gateway API bundle is vendored here** (`infrastructure/gateway-api-crds/standard-install.yaml`, 1.2 MB, once) with a static check of its SHA-256 and version, and synced with `ServerSideApply=true`. The push scenario downloads and verifies it at deploy time and does not vendor it (twice 1.2 MB); ArgoCD has no download-and-verify step, and a remote kustomize base would be unverifiable. The file is byte-identical to the verified download (the check proves it).
- **D4 Order inside a layer by a `wave` offset.** The wave of a child is the layer's wave plus the entry's `wave` (default 0). Platform: CRDs 0, cert-manager 1, issuers 2, Traefik 3, Gateway 4. Monitoring: kube-prometheus-stack and metrics-server 0, manifests 1. The health assessment of child Applications (spec 005) makes a wave wait for the previous one.
- **D5 The Grafana Secret is bootstrapped, not synced.** `argocd/root.sh` runs `scripts/platform/grafana-admin-secret.sh` (stdin only, idempotent, loopback only) before it applies the root; the namespace `monitoring` is created by the script's `kubectl create namespace` equivalent or by the first sync (`CreateNamespace=true`), whichever the script already does. The Secret is not a Git object, so `prune` never sees it.
- **D6 Whitelists from the rendered kinds.** The project `platform` lists the kinds of cert-manager, Traefik, the issuers, the Gateway and the CRD bundle; `monitoring` those of kube-prometheus-stack (without Alertmanager, node-exporter, admission webhooks: the shared values), metrics-server and the manifests. A static check renders each chart (from the digest-verified cache) and each path and compares the sets with the whitelists, both directions. `sourceRepos` adds the four chart repositories to this repository, per project.
- **D7 HTTPRoute health.** Remove the override of `argocd-cm`; ArgoCD 3.4 ships health checks for the Gateway API kinds. If the control shows that the upstream check does not report the three application routes Healthy, replace the override with a check on `status.parents[].conditions[Accepted]`. Evidence E7 decides; the decision is recorded either way.
- **D8 ServerSideApply and CRDs.** `ServerSideApply=true` on `gateway-api-crds`, `cert-manager` (CRDs through the chart value) and `kube-prometheus-stack` (CRDs of the Prometheus Operator exceed the client-side annotation limit); `Replace` is not used. The chart hooks are kept as the charts define them.
- **D9 Removal.** The parts of US4 go in this spec, with a decision record that gives the reason for each (the baseline finding, the file that replaces it) and a static check that forbids their return. `apps/{prometheus,grafana,alertmanager}` are the hand-written duplicates of finding L-09; `app-of-apps-*` and `infrastructure/{ingress-nginx,...}` are the retired controller and the layouts the new entries replace; the two workflows drove the removed layouts. The ArgoCD ServiceMonitors (`infrastructure/argocd/monitoring`) stay and become part of the monitoring layer if the live test shows ArgoCD's metrics are wanted (decided during implementation, recorded).

## Files
```
root-app/{values.yaml (platform, monitoring entries, projects), values.schema.json (chart entry), templates/{_helpers.tpl,applications.yaml,projects.yaml}, ci/*}
infrastructure/gateway-api-crds/{standard-install.yaml,kustomization.yaml}
infrastructure/argocd/install/patches/argocd-cm.yaml   (HTTPRoute health, D7)
argocd/root.sh   (Secret, D5)   argocd/tests/{platform.sh,platform_checks.py,platform_evidence_tables.py,static_checks.py (calls platform_checks)}
scripts/platform/verify-charts.sh (+ stub test)   .github/workflows/argocd-platform.yaml
docs/{platform-argocd.md,decisions/008-platform-and-monitoring.md}   README.md   Makefile
removed: app-of-apps-infra/ app-of-apps-monitoring/ apps/{prometheus,grafana,alertmanager}/ infrastructure/{ingress-nginx,ingress-rules,cert-manager/{base,overlays},monitoring/{base,overlays}}/ .github/workflows/{deploy-infrastructure,deploy-monitoring}.yaml (and the scripts and documents that only served them)
specs/008-platform-and-monitoring/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- **Helm hooks and ArgoCD health**: cert-manager's startup check and webhook CA injection can leave a child Progressing for a minute; the retry policy and the timeouts of the test are measured, not guessed.
- **CRD ordering inside kube-prometheus-stack**: the chart's ServiceMonitor/PrometheusRule objects need its own CRDs; ArgoCD applies CRDs first within one Application (sync phases), and the manifests child is a wave later.
- **The host**: one cluster at a time; the monitoring install took 197 to 647 s with Helm and may take longer through ArgoCD.
- **The size of the vendored bundle** (1.2 MB) in a Git repository that is cloned by ArgoCD at every refresh: acceptable, measured by the repo-server's cache (no extra cost per refresh once cached).
- **Branch for the test**: ArgoCD reads GitHub, so the live test needs the feature branch pushed (as in spec 005); the root follows that branch.
