# Tasks: Timing events of the pull scenario

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [x] T001 [US1] `scripts/events/tests/argocd_events_test.py`: GitHub mapping (run, jobs, steps, the tag commit found by its message), watch parsing (records, restarts, gaps), the first record that names the revision, the trigger, the selection of the operation, refusals; against a fake `gh`, a fake `kubectl` and canned watch streams; its `--self-test`; run and see it FAIL
- [x] T002 [US1] `argocd/tests/events_checks.py` (hooked into `static_checks.py`): the job and step names read, the Application fields read, the legacy `thesis-chapter6` names, `offset 1d` and boolean durations forbidden, the names of ArgoCD metrics in documents, parity of the shared files, the workflow `argocd-events.yaml`; with deliberate drifts; run and see them FAIL
## Phase 2: Implementation
- [x] T003 [US1] `scripts/events/argocd_events.py` (`github`, `watch`, `events`)
- [x] T004 [US3] `docs/events.md` (pull column made exact; corrected comparability note; the real ArgoCD metrics named as not the instrument) in BOTH repositories; `docs/decisions/009-pull-events.md`; `docs/detection.md` link; parity list
- [x] T005 [US2] `argocd/tests/real-events-run.sh`, `events_tables.py`, `events_evidence.sh` (E1 to E3) with `events_test_tables.py`; `.github/workflows/argocd-events.yaml` (not `quality-gates.yaml`, which is a shared file)
- [ ] T006 FR-008 `scripts/evidence/collect-ci-run.sh` through the API with a test, and the push `grafana_window.py` daemon timer (both repositories)
## Phase 3: Verification and delivery
- [ ] T007 Local: every CI step, parity, the tests with their defects
- [ ] T008 Counterpart PR in the push repository (the shared files, the two fixes); both PRs (not merged); hosted CI; the owner's go-ahead
- [ ] T009 The real run, polling variant (owner's go-ahead for the commits), evidence in this PR
- [ ] T010 The webhook variant's real run, when the name of a quick tunnel resolves (cloudflared#1835, #74); until then the record of why it is blocked (E8)
