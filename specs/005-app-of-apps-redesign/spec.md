# Feature Specification: App-of-Apps redesign (pull scenario)

**Feature Branch**: `005-app-of-apps-redesign`

**Created**: 2026-12-10

**Status**: Implemented on the branch, evidence pending (updated 2026-12-10 after the first live runs)

**Input**: Issue triplom/infrastructure-repo-argocd#7; baseline findings L-07, L-08, L-11; owner agreement of 2026-12-10 to the design (one root with an `environment` value, children on the Kustomize overlays, least-privilege projects, Helm-templated Applications rather than an ApplicationSet); owner rule: every deployment needs evidence (`docs/evidence.md`).

**Milestone**: M1 Artefacts | **Depends on**: 003 (images), 004 (ArgoCD) | **Counterpart**: none (the push scenario has no controller)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each cluster deploys only its own environment (Priority: P1)

As the experimenter, I want ONE root application per cluster that takes the environment as a parameter and creates only that environment's Applications, so that `dev-cluster` never runs `qa` or `prod` workloads (today every cluster declares all three against itself).

**Independent Test**: bootstrap ArgoCD in the three clusters, apply the root with `environment=dev|qa|prod`; each cluster holds exactly its own `<app>-<env>` namespaces.

**Acceptance Scenarios**:
1. **Given** ArgoCD v3.4.16 from spec 004, **When** `argocd/root.sh dev` runs, **Then** the root Application `root` exists and is Synced, and its children are `app1-dev`, `app2-dev`, `php-web-app-dev` only.
2. **Given** the same for `qa` and `prod`, **Then** no namespace of another environment exists in that cluster.
3. **Given** an environment value other than dev, qa or prod, **Then** rendering the chart fails (JSON schema) and `argocd/root.sh` exits 2 before any cluster call.

### User Story 2 - Children follow the Kustomize overlays and a pinned revision (Priority: P1)

As the author, I want every child to use `source.path: apps/<app>/overlays/<env>` (rendered by ArgoCD with Kustomize), namespace `<app>-<env>`, a project that is not `default`, and a `targetRevision` that is a branch or tag, never `HEAD`.

**Acceptance Scenarios**:
1. **Given** the rendered chart, **Then** each child path exists in the repository, the namespace is `<app>-<env>`, `directory.recurse` appears nowhere and no revision is `HEAD`.
2. **Given** `argocd/root.sh --revision HEAD`, **Then** it exits 2.

### User Story 3 - Least-privilege AppProjects (Priority: P1)

As the author, I want projects with this repository as the only source, explicit destinations and explicit resource kinds, and no `'*'`, so that a child can only do what its layer needs.

**Acceptance Scenarios**:
1. **Given** the rendered chart and the live clusters, **Then** no AppProject contains a wildcard source, destination or resource kind, and `default` is not used by any Application.
2. **Given** the `apps` project, **Then** it can create Deployments, Services, ConfigMaps, Ingresses and ServiceMonitors in `<app>-<env>` namespaces, and nothing cluster-scoped except Namespace.

### User Story 4 - Order, healing and drift (Priority: P2)

As the experimenter, I want waves that order platform, then monitoring, then apps, and self-healing that restores what is deleted or changed, so that the cluster converges to Git and the order is a tested property.

**Acceptance Scenarios**:
1. **Given** a platform child that installs a CRD and apps that need it, **When** the root syncs, **Then** the creation order is projects, platform, monitoring, apps and the apps become Healthy.
2. **Given** a deleted Deployment, a drifted replica count and a deleted child Application, **Then** ArgoCD restores each (seconds recorded).

### User Story 5 - The demo page shows its environment; the old roots are gone (Priority: P2)

As the author, I want the PHP page of each cluster to show the environment it runs in, and the competing roots (`root-app` as it was, `infrastructure/argocd/applications/root.yaml`, `app-of-apps` charts of the apps) removed.

### User Story 6 - Evidence for the thesis (Priority: P2)

As the author, I want the decision record, the per-environment deployment table, the projects, the order, the healing times and the negative tests in the evidence format for Chapter 4 §4.2.3, Chapter 5 §5.8.6 and Appendix C.6.

## Edge Cases
- `app1` and `app2` carry an `Ingress` and a `ServiceMonitor`; the Ingress would never be Healthy on KIND (FR-009) and its CRD exists only with the monitoring layer (spec 008), so they are Healthy only after monitoring (the wave order) or the test fixture installs the CRD.
- The ArgoCD repo-server reads this repository on GitHub: a feature branch must be pushed before it can be tested; the root takes the revision as a parameter.
- The root and its children carry the resources finalizer: deleting the root removes the children and their workloads (the teardown of spec 004 handles Applications first).
- Headlamp is mentioned in the thesis (16 times) but is not part of the standard app set and adds load: it leaves the deployed set; whether it returns as an opt-in tool is decided in spec 008.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `root-app/` MUST be a Helm chart with the value `environment` (schema: dev, qa or prod, required), `repoURL`, `targetRevision` (no default `HEAD`) and the lists `platform`, `monitoring` and `apps`; it MUST render AppProjects and one child Application per list entry for that environment only.
- **FR-002**: Each child MUST use `source.path: <path>` of its list entry (apps: `apps/<app>/overlays/<env>`), `destination.server: https://kubernetes.default.svc`, namespace `<name>-<env>` unless the entry says otherwise, `CreateNamespace=true`, automated sync with prune and selfHeal, and a project other than `default`.
- **FR-003**: Waves: AppProjects `-20`, platform `-10`, monitoring `0`, apps `10`. A layer is complete when its children are Healthy; the next layer is created only then. This needs ArgoCD to assess the health of child Applications, which upstream removed in 1.8: the `argocd-cm` patch of spec 004 gains the Lua check recommended upstream (FR-009).
- **FR-004**: AppProjects `root`, `platform`, `monitoring`, `apps` MUST list this repository as the only source, explicit destinations and explicit resource whitelists (no `'*'`).
- **FR-005**: `argocd/root.sh [--revision REV] [dev|qa|prod ...]` MUST refuse `HEAD` and a revision that is not a plain branch or tag name, apply the `root` project and the root Application, wait for the root to be Synced and the children Healthy within an explicit timeout, and fail loudly; it MUST address clusters by kubeconfig file only and refuse non-loopback API servers (as `argocd/bootstrap.sh`).
- **FR-006**: The PHP overlays MUST set `ENVIRONMENT` to their environment; the legacy roots and the `app-of-apps` chart of the apps MUST be removed; `docs/argocd.md` MUST document the root.
- **FR-007**: Static checks (with self-test) MUST cover FR-001 to FR-004 and FR-006 by rendering the chart for every environment; `argocd/tests/root.sh` MUST prove User Stories 1 to 4 on real clusters; a CI job MUST run it for `dev`.
- **FR-009**: `infrastructure/argocd/install/patches/argocd-cm.yaml` MUST define the health of `argoproj.io/Application` (waves between layers) and of `networking.k8s.io/Ingress` (KIND has no load balancer, so an Ingress never gets an address and ArgoCD would keep every Application that has one Progressing for ever: found by the first live run).
- **FR-010**: `argocd/root.sh` MUST consider the root converged only when the status belongs to the spec just applied (`status.sync.comparedTo.source` equals `spec.source`): right after a change the controller still reports the previous comparison, and a revision that does not exist was first reported as success (found by testing the negative case by hand).
- **FR-011**: `--values FILE` passes an extra values file of `root-app/` (it must be in the pushed revision); the acceptance test uses `ci/order-values.yaml`.
- **FR-008**: Evidence per `docs/evidence.md` in `specs/005-app-of-apps-redesign/evidence/`, including the decision record (`docs/decisions/005-helm-templated-applications.md`).

## Success Criteria *(mandatory)*
- **SC-001**: In each of the three clusters only the own environment's namespaces and Applications exist, all Synced and Healthy within the timeout.
- **SC-002**: No wildcard in any live AppProject; no Application in `default`; no `HEAD`.
- **SC-003**: Every child of a layer is created after the previous layer is Healthy (creation time against `status.health.lastTransitionTime`; the sync operation of a child finishes when its resources are applied, not when they are Healthy, so it is not the marker). The control without the Application health check shows the order is lost.
- **SC-004**: A deleted Deployment, a drifted replica count and a deleted child Application are healed (seconds recorded).
- **SC-005**: The PHP deployment of each cluster sets `ENVIRONMENT` to its own environment (checked live in the cluster); that the page shows the variable is proved by the image smoke test of spec 003a. A screenshot of the served page per environment belongs to the harness (spec 010), which regenerates the thesis figures of the PHP demo.
- **SC-006**: The negative tests (environment outside dev/qa/prod, `HEAD`, non-loopback) fail as specified; `~/.kube/config` is unchanged.

## Assumptions
- Platform (ingress-nginx, cert-manager) and monitoring (kube-prometheus-stack) children are spec 008; this spec defines their place (lists and waves) and tests the order with a fixture.
- The charts `app-of-apps-infra` and `app-of-apps-monitoring` stay untouched as inputs of spec 008; the new root does not deploy them.
- Change-detection variants (polling, webhook) are spec 006; promotion by pull request is spec 007.
