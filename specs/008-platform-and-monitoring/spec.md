# Feature Specification: Platform and monitoring through ArgoCD (pull scenario)

**Feature Branch**: `008-platform-and-monitoring`

**Created**: 2026-12-18

**Status**: Draft (design D1 to D9 in `plan.md` for the owner's review)

**Input**: Issue triplom/infrastructure-repo-argocd#10; baseline findings L-09 (two monitoring definitions), P-26 / L-29 (ingress-nginx retired; the owner chose the Kubernetes Gateway API); constitution II (the two scenarios differ only in the delivery mechanism: same components, versions, values and applications) and III (the cluster state is the repository).

**Milestone**: M2 Platform | **Depends on**: 004 (ArgoCD), 005 (the root chart, layers and waves), push 006 and 007 (the platform and the monitoring in the push repository; their values, manifests and pins are shared files of the parity check) | **Counterpart**: push specs 006 (platform) and 007 (monitoring), which install the same components with `apply-platform.sh` and `apply-monitoring.sh`.

## Facts that shape this spec (checked on 2026-12-18)
- The shared files are already here by parity: `versions.env` (chart versions and SHA-256 digests of cert-manager v1.20.5, Traefik 42.4.3, kube-prometheus-stack 92.22.0, metrics-server 3.14.0; the Gateway API CRD bundle v1.6.3), `infrastructure/{traefik,cert-manager/{values.yaml,issuers,examples},gateway,monitoring/{values.yaml,metrics-server-values.yaml,manifests}}`, `scripts/platform/`. What is missing is the ArgoCD side: the `platform` and `monitoring` lists of `root-app/values.yaml` are empty (`# spec 008`).
- The legacy definitions are still here and wrong for this experiment: `app-of-apps-infra/` (ingress-nginx, retired upstream; cert-manager with a different layout), `app-of-apps-monitoring/` (kube-prometheus-stack with other values and `adminPassword: admin` in Git), `apps/{prometheus,grafana,alertmanager}` (hand-written Deployments that duplicate the chart), `infrastructure/{ingress-nginx,ingress-rules,cert-manager/{base,overlays},monitoring/{base,overlays}}`, and the workflows `deploy-infrastructure.yaml` and `deploy-monitoring.yaml` that drive them.
- `root-app/templates/_helpers.tpl` renders a child from a Git **path** only; a platform component is an upstream **Helm chart** with values from this repository (multi-source Application). The waves exist per layer only; the platform needs an order inside the layer (CRDs, cert-manager, issuers, Traefik, Gateway).
- `infrastructure/argocd/install/patches/argocd-cm.yaml` makes an HTTPRoute Healthy once it exists, because nothing reported a status for it; with Traefik installed that reason is gone and the setting must be revisited (it says so).
- ArgoCD fetches a chart by version; it cannot verify the SHA-256 digest that the push scenario checks at deploy time. This is a real difference between the scenarios and is stated, not hidden (D2).
- One full stack beside three clusters does not fit the 16 GB development host (push spec 007): the live test runs one environment at a time.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The platform of a cluster comes from Git through ArgoCD (Priority: P1)

As the experimenter, I want the root of a cluster to install the Gateway API CRDs, cert-manager, the local CA, Traefik and the Gateway of that environment as child Applications, in that order, so that after `root.sh` the cluster has the same platform as the push scenario without any command of mine.

**Independent Test**: on a throw-away `dev-cluster` with ArgoCD (spec 004) run `argocd/root.sh dev`: the five platform Applications are Synced and Healthy in order, the Gateway is Programmed, its wildcard certificate is Ready, and `app1` answers over HTTPS through the Gateway on the host port of the environment with the local CA as the only trust anchor.

**Acceptance Scenarios**:
1. **Given** a cluster with ArgoCD and no platform, **When** the root runs, **Then** `gateway-api-crds-<env>`, `cert-manager-<env>`, `issuers-<env>`, `traefik-<env>` and `gateway-<env>` become Healthy in that order (each starts after the previous one is Healthy) and the platform layer is complete before the monitoring and the applications start.
2. **Then** the GatewayClass is Accepted, the Gateway Programmed, the HTTPRoutes of `app1`, `app2` and `php-web-app` Accepted, and the certificate of the Gateway Ready.
3. **When** a request goes to `https://app1.gitops.local:<port>` (resolved to loopback, trust anchor: the CA of the cluster), **Then** it is answered by `app1`; plain HTTP is redirected.
4. **When** the root runs a second time, **Then** nothing changes (every Application keeps its revision and its spec).

### User Story 2 - The monitoring comes from Git through ArgoCD (Priority: P1)

As the experimenter, I want kube-prometheus-stack, metrics-server and the monitoring manifests (rules, dashboards, the Grafana route) to be children of the root, with the same values as the push scenario, so that the observation of the clusters is identical in both scenarios.

**Independent Test**: after the root of `dev-cluster` converged, Prometheus has every target up (the applications' ServiceMonitors included), the five rules are healthy, Grafana answers through the Gateway with the generated admin Secret (200 with the Secret's password, 401 with another) and `kubectl top nodes` works.

**Acceptance Scenarios**:
1. **Then** `kube-prometheus-stack-<env>`, `metrics-server-<env>` and `monitoring-manifests-<env>` are Synced and Healthy; the monitoring layer starts after the platform layer is Healthy and before the applications.
2. **Given** the Secret `grafana-admin` was generated by `scripts/platform/grafana-admin-secret.sh` at bootstrap (never in Git), **Then** Grafana uses it and its password is not in any manifest, Application or log.
3. **Then** no Alertmanager, node-exporter or persistent volume is installed (the decisions D1 to D5 of push spec 007 apply unchanged), and the two dashboards and the five rules of the shared manifests are present.

### User Story 3 - Same components, versions and values as the push scenario (Priority: P1)

As the thesis author, I want to prove that the two scenarios install the same things, so that the comparison measures the delivery mechanism only.

**Independent Test**: `scripts/parity-check.sh --other <push>` is green; a static check compares the chart name, repository and version of every chart Application with `versions.env`; a verification downloads each pinned chart and compares its SHA-256 with the pin; the vendored Gateway API bundle has the pinned SHA-256.

**Acceptance Scenarios**:
1. **Given** the root chart, **Then** the chart, repository and version of each chart child equal `versions.env` (a change of one without the other fails the static check, with a deliberate drift in the self-test), and its values files are the shared files of `infrastructure/`.
2. **When** a pinned chart is downloaded, **Then** its SHA-256 equals the pin (the same digests the push scenario enforces at deploy time).
3. **Then** the vendored `infrastructure/gateway-api-crds/standard-install.yaml` has the SHA-256 of `GATEWAY_CRDS_SHA256` and the version of `GATEWAY_CRDS_VERSION`.

### User Story 4 - The duplicates and the retired component are gone (Priority: P2)

As the maintainer, I want one definition of every platform and monitoring component, so that the repository says one thing (finding L-09) and nothing installs the retired ingress controller.

**Acceptance Scenarios**:
1. **Then** `app-of-apps-infra/`, `app-of-apps-monitoring/`, `apps/prometheus`, `apps/grafana`, `apps/alertmanager`, `infrastructure/ingress-nginx`, `infrastructure/ingress-rules`, `infrastructure/cert-manager/{base,overlays}`, `infrastructure/monitoring/{base,overlays}` and the two legacy workflows no longer exist; a static check fails if any returns and if a file names ingress-nginx as something that is installed; each removal is justified in `docs/decisions/008-platform-and-monitoring.md`.
2. **Then** the ratchet baseline of the quality gates shrinks by the legacy files it listed (never grows).
3. **Then** the documents (README, chapter notes, Makefile targets) no longer describe the removed parts.

### User Story 5 - The projects stay least-privilege (Priority: P2)

As the owner, I want the `platform` and `monitoring` projects to list exactly the kinds that their charts render, from the pinned repositories only, so that a compromised chart cannot create anything else.

**Acceptance Scenarios**:
1. **Then** the AppProjects have no wildcard (group, kind, namespace or source); `sourceRepos` are this repository and the pinned chart repositories; the cluster-scoped and namespaced kinds are those rendered by `helm template` of each pinned chart with the shared values and by `kustomize build` of each path (a static check renders and compares; a deliberate drift in the self-test).
2. **When** a chart renders a kind that is not whitelisted, **Then** the child shows `SyncFailed` naming the kind (tested live with a controlled child).

### User Story 6 - The time to a ready platform is measured (Priority: P2)

As the thesis author, I want the seconds that each Application needs to become Healthy in each cluster, so that Chapter 6 can set the pull install against the push install (`apply-platform.sh`, `apply-monitoring.sh`) with the same components on the same host.

**Acceptance Scenarios**:
1. **Then** a table per cluster lists every platform and monitoring Application with its seconds from the start of the root to Healthy; the clusters are installed one at a time and the host's memory and load are recorded.

### Edge cases and decisions to record
- A chart whose CRDs exceed the annotation limit needs server-side apply; the CRD-heavy children set `ServerSideApply=true`.
- A Helm hook job of a chart (cert-manager startupapicheck, kube-prometheus-stack admission jobs if enabled) must not leave the Application Progressing.
- The Grafana Secret is created before the monitoring wave and survives `prune`.
- Nothing reads a Secret's data; the live test refuses a non-loopback cluster and never touches `~/.kube/config` (constitution IX).

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `root-app` MUST support chart entries (`chart: {repo, name, version, releaseName, values}`) rendered as multi-source Applications (the chart at its pinned version, the values from this repository at `targetRevision`), and an optional `wave` offset inside a layer; the schema rejects a chart entry without a version or with a floating one.
- **FR-002**: The `platform` list MUST contain, in this order (wave offsets 0 to 4): `gateway-api-crds` (the vendored bundle), `cert-manager`, `issuers`, `traefik`, `gateway`; the `monitoring` list: `kube-prometheus-stack` and `metrics-server` (offset 0), `monitoring-manifests` (offset 1).
- **FR-003**: The chart versions, repositories and values files MUST equal `versions.env` and the shared files; the digests of the pinned charts MUST be verified by a script that CI runs.
- **FR-004**: The Gateway API bundle MUST be vendored in `infrastructure/gateway-api-crds/` with a static check of its SHA-256 and version, and applied server-side.
- **FR-005**: `argocd/root.sh` MUST create the Secret `grafana-admin` with `scripts/platform/grafana-admin-secret.sh` before the monitoring starts (never a password in Git), and MUST keep its safety rules (loopback only, explicit kubeconfig, no Secret read).
- **FR-006**: The AppProject whitelists MUST list the rendered kinds explicitly and the pinned repositories; no wildcard.
- **FR-007**: The HTTPRoute health setting of `argocd-cm` MUST be revisited with the real Gateway: either removed (the upstream check reports Accepted) or replaced by a check on `status.parents`; the decision and its evidence are recorded.
- **FR-008**: The legacy parts of US4 MUST be removed, with a static check that forbids their return.
- **FR-009**: Static checks with deliberate-drift self-test, a live test on real KIND clusters (one at a time), a CI job, evidence and a decision record (`docs/decisions/008-platform-and-monitoring.md`).
- **FR-010**: The live test MUST measure the seconds to Healthy of every Application and the host's memory and load.

### Key Entities
Platform layer, monitoring layer, chart entry, wave offset, chart digest, vendored CRD bundle, AppProject whitelist, Grafana admin Secret, local CA.

## Success Criteria *(mandatory)*
- **SC-001**: In each of the three clusters (one at a time) every platform and monitoring Application is Synced and Healthy, in order, and the applications that follow are Healthy (US1, US2).
- **SC-002**: `https://app1.gitops.local:<port>` answers through Traefik with the local CA in all three clusters; Grafana answers with the generated Secret; Prometheus has every target up (US1, US2).
- **SC-003**: Parity is green; chart versions and digests equal the push pins; the vendored bundle equals its pin (US3).
- **SC-004**: None of the removed paths exists; no file installs ingress-nginx; the baseline of the ratchet shrank (US4).
- **SC-005**: The whitelists equal the rendered kinds; a non-whitelisted kind fails visibly (US5).
- **SC-006**: A table of seconds to Healthy per Application and cluster exists, from a clean committed tree (US6).
