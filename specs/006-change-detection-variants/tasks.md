# Tasks: Change-detection variants

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Checks first
- [x] T001 [US1,3] `argocd/tests/detection_checks.py` (called by `static_checks.py`, with deliberate-drift self-test): pins and the corrected default, relay manifests, gate configuration, script safety, documents; run it and see it FAIL
- [x] T002 [US3] `argocd/tests/detection_stub_test.sh`: the script against stub `kubectl`/`gh`, the secret only on standard input; run it and see it FAIL (no script yet)
- [x] T003 [US1-4] `argocd/tests/detection.sh` (cluster test) and `detection_probe.py` (measurement): negative tests, switch sequence, variant A and B distributions, exposure tests, cleanup; run it and see it FAIL
## Phase 2: Implementation
- [x] T004 [US2] correct the default (versions.env, argocd-cm patch, docs, erratum in spec 004's checklist)
- [x] T005 [US3] relay manifests (`infrastructure/argocd/detection/relay`)
- [x] T006 [US1,3] `argocd/set-detection.sh` (variants, state, status, cleanup)
- [x] T007 [P] [US5] `docs/detection.md`, decision records, README, Makefile
- [x] T008 [P] [US6] `detection_evidence_tables.py` and the figure; workflow `argocd-detection.yaml`
## Phase 3: Verification and delivery
- [x] T009 Local: static checks and self-test, stub test, all CI steps, parity, cluster test without GitHub (synthetic signed push)
- [x] T010 **Owner go-ahead** for the live phase (temporary webhooks and branches on the public repository, a public path-gated tunnel); evidence run from a clean committed tree: variant A and B distributions, three clusters, cleanup
- [ ] T011 CI run collected; `/speckit.analyze`, `/speckit.converge`; PR (not merged)
