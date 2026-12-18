# Tasks: Platform and monitoring through ArgoCD

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Checks first
- [x] T001 [US3] `argocd/tests/verify_charts_test.py` (a fake `helm`: a matching digest passes; a different one, a missing pin, a chart that cannot be downloaded each fail with the right exit code and the others are still checked) and its self-test; seen FAILING before the script existed
- [x] T002 [US1-5] `argocd/tests/platform_checks.py` (called by `static_checks.py`, with deliberate-drift self-test): chart entries against `versions.env`, values files shared, waves, whitelists against the rendered kinds, the vendored bundle's digest, the removed paths, the Secret step of `root.sh`, the HTTPRoute setting; run and see it FAIL
- [x] T003 [US1,2,6] `argocd/tests/platform.sh` (live test, one cluster at a time), `platform_probe.py` and `platform_evidence_tables.py`
## Phase 2: Implementation
- [x] T004 [US1,2] `root-app` (chart entries as multi-source Applications, wave offsets, schema, projects, the `platform` and `monitoring` lists)
- [x] T005 [US1] `infrastructure/gateway-api-crds/` (vendored bundle, byte-identical to the verified download)
- [x] T006 [US2] `argocd/root.sh`: the Grafana Secret before the root
- [x] T007 [US1] `infrastructure/argocd/install/patches/argocd-cm.yaml` (HTTPRoute health, D7)
- [x] T008 [US3] `argocd/verify-charts.sh` (not in `scripts/platform/`: that directory is shared with the push repository by the parity check, and this script is pull only)
- [x] T009 [US4] removal of the legacy parts, `docs/decisions/008-platform-and-monitoring.md`, README, Makefile, the ratchet baseline
- [x] T010 [P] `.github/workflows/argocd-platform.yaml` (static checks, chart digests), `docs/platform-argocd.md`, `platform_evidence_tables.py`
## Phase 3: Verification and delivery
- [x] T011 Local: static checks and self-test, stub tests, quality gates, parity (shared files unchanged or counterpart PR)
- [x] T012 Live test from a clean committed tree: dev, then qa, then prod (one at a time); control for the HTTPRoute health; evidence
- [x] T013 PR (#73, squash c2cc25c); hosted CI (all green but the detection job, see the PR: upstream fault); the owner's go-ahead; sync both clones and run parity
