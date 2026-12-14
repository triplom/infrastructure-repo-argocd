# Tasks: Promotion by pull request

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Checks first
- [x] T001 [US1] `scripts/promote/tests/test_promote.py` (fixtures: normal, no-op, several images, only the target changes, every refusal); run it and see it FAIL (no script yet)
- [x] T002 [US2,3] `argocd/tests/promotion_checks.py` (called by `static_checks.py`, with deliberate-drift self-test): workflow, scripts' safety, CODEOWNERS, overlays' tags, documents; run it and see it FAIL
- [x] T003 [US4] `argocd/tests/promotion.sh` (live test) and its tables; run it and see it FAIL
## Phase 2: Implementation
- [x] T004 [US1] `scripts/promote/promote.py`
- [x] T005 [US2] (+ `argocd/tests/promotion_stub_test.py`: stub test of `open-pr.sh` with a self-test) `scripts/promote/open-pr.sh`, `.github/workflows/promote.yaml` (the legacy `promote-apps.yaml` removed)
- [x] T006 [US3] `.github/CODEOWNERS`, `scripts/promote/protect.sh`
- [x] T007 [P] `docs/promotion.md`, decision record, README, Makefile, `promotion_evidence_tables.py`, workflow `promotion-checks` in CI
## Phase 3: Verification and delivery
- [x] T008 Local: static checks and self-test, unit tests, all CI steps, parity (shared files go to the push repository as a small pull request)
- [x] T009 Live test on throw-away clusters from a clean committed tree; evidence run
- [x] T010 PR (merged as #56); **after the merge and the owner's go-ahead for the settings**: the real workflow run on a throw-away base branch (review gate), collected as an evidence PR
