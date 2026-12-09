# Tasks: ArgoCD bootstrap

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Acceptance checks first
- [x] T001 [US1] `argocd/tests/static-checks.sh` (+ `--self-test`): pins, URL by commit, digests equal in `versions.env` and kustomization, forbidden patterns, every kubectl names a kubeconfig; run it and see it FAIL (nothing exists yet)
- [x] T002 [US1-4] `argocd/tests/bootstrap.sh`: sandbox HOME, negative tests, positive checks, evidence output; run it and see it FAIL (no bootstrap yet)
## Phase 2: Implementation
- [x] T003 [US1] `argocd/versions.env`, `infrastructure/argocd/install/` (namespace, remote manifest by commit, images by digest, patches)
- [x] T004 [US1] `argocd/lib/common.sh`, `argocd/bootstrap.sh`, `argocd/teardown.sh`
- [x] T005 [US3] `argocd/repo-credentials.sh`
- [x] T006 [P] [US4] `infrastructure/argocd/monitoring/` ServiceMonitors
- [x] T007 [US5] remove the legacy base, workflow and token script; Makefile and README; `docs/argocd.md`
- [x] T008 [US5] `argocd/tests/evidence_tables.py`; pull-only workflow `.github/workflows/argocd-bootstrap.yaml`
## Phase 3: Verification and delivery
- [x] T009 Local: static checks, bootstrap test on dev, all CI steps, parity
- [x] T010 Evidence run from a clean tree on dev, qa and prod; screenshots; figure map
- [ ] T011 CI run of the new workflow collected; `/speckit.analyze`, `/speckit.converge`; PR (not merged)
