# 006a Gateway API routes for the applications (pull counterpart)

The specification, the plan and the tasks are in the push repository: `triplom/infrastructure-repo`, `specs/006a-gateway-api-routes/` (issue #41, finding P-26 / L-29).
This repository carries the **identical shared files** (pinned Gateway API CRD bundle in `versions.env`, `scripts/platform/`, the nine `httproute.yaml` of the
applications, `docs/app-contract.md`, the platform step of `quality-gates.yaml`), checked by `scripts/parity-check.sh --other <push repository>`.

## What is specific to the pull scenario
| File | Change |
|---|---|
| `root-app/values.yaml` | the AppProject `apps` allows `gateway.networking.k8s.io/HTTPRoute` instead of `networking.k8s.io/Ingress` (no wildcard) |
| `infrastructure/argocd/install/patches/argocd-cm.yaml` | an `HTTPRoute` counts as Healthy until a Gateway controller reports a status (spec 008 provides the Gateway and revisits this) |
| `argocd/tests/root.sh` | installs the pinned CRDs on every cluster (`scripts/platform/gateway-api-crds.sh --apply`) before the root Application |
| `argocd/tests/{root_checks,root_evidence_tables,static_checks}.py` | the checks, the evidence table and the deliberate drifts follow |

## Evidence (E6 of the push plan)
`evidence/`: the root test of spec 005 on three real KIND clusters with the HTTPRoute applications (every application Synced and Healthy through ArgoCD).
