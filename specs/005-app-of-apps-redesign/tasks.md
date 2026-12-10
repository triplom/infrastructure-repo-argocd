# Tasks: App-of-Apps redesign

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Checks first
- [x] T001 [US3] Gate runner: Helm charts are linted and rendered with their `ci/*-values.yaml` (shared; fixtures and self-test; same change in the push repository)
- [x] T002 [US1-3,5] `argocd/tests/root_checks.py` (called by `static_checks.py`, with deliberate-drift self-test): render the chart for dev, qa, prod; schema refusals; no `HEAD`, no `'*'`; paths exist; overlays' kinds inside the project whitelist; legacy removed; docs. Run it and see it FAIL
- [x] T003 [US1-4] `argocd/tests/root.sh`: negative tests, per-cluster convergence, projects, order (with and without the Application health check), healing, evidence output. Run it and see it FAIL (no `root.sh` yet)
## Phase 2: Implementation
- [x] T004 [US1-3] `root-app/` chart (values, schema, templates, ci values and fixtures); remove the old chart templates, `app-of-apps/`, legacy roots and projects
- [x] T005 [US1,2,4] `argocd/root.sh`, `argocd/root/*`; Application health in the `argocd-cm` patch
- [x] T006 [P] [US5] PHP overlays: `ENVIRONMENT`, `patches`
- [x] T007 [P] [US6] `docs/argocd.md` (root section), decision record, README, Makefile, `argocd/tests/root_evidence_tables.py`
- [x] T008 [US1-4] workflow `argocd-root.yaml`
## Phase 3: Verification and delivery
- [x] T009 Local: static checks and self-test, all CI steps, parity, root test on dev
- [x] T010 Evidence run from a clean committed tree on dev, qa and prod; control without the Application health check; screenshots; figure map
- [ ] T011 CI run collected; `/speckit.analyze`, `/speckit.converge`; PR (not merged)
