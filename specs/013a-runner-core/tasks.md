# Tasks: The experiment runner (013a)

**Rule**: acceptance checks are written before what they check (constitution VI); a deviation is written down.

**Deviation (recorded, as for 009):** the runner's code and its tests were written in the same session, the code first; the tests were then made to fail on deliberate defects (`--self-test`, 60+ defects, each caught), which is the check that they test the code rather than echo it. The static checks live in `argocd/tests/experiments_checks.py` (where the static checks of the other specs live) and not in `experiments/tests/`.

## Phase 1: Checks first
- [x] T001 `experiments/tests/runner_test.py`: the context and checks file, the clock/host guards, the Git stimulus and its revert against a local bare repository, the observation (canned `kubectl` JSON), the classification (one test per class and per edge), the call sequence of each driver against `FakeSh`, the refusals; `--self-test` with the deliberate defects
- [x] T002 `argocd/tests/experiments_checks.py` (hooked into `argocd/tests/static-checks.sh`): safety rules, the names read from the workflows and scripts, no treatment name in the scenario module, `matrix.json` and the document in agreement; with its deliberate drifts
## Phase 2: Implementation
- [x] T003 `experiments/xp/` (`core`, `gitops`, `observe`, `results`, `drivers`, `scenarios`), `experiments/run.py`, `experiments/matrix.json`, `matrix_tables.py`, `cell_tables.py`, `compare_real.sh`, `tests/evidence.sh`, `tests/test_tables.py`, `experiments/README.md`
- [x] T004 `docs/validation-matrix.md`: the table generated from `matrix.json`; `.github/workflows/experiments-checks.yaml` (pull-only; `quality-gates.yaml` is a shared file)
- [x] T005 Local: every CI step, parity, the tests with their defects
## Phase 3: Real runs and evidence
- [x] T006 Pull request (not merged); hosted CI
- [x] T007 The owner's go-ahead for the list of the three real runs (plan.md); push, pull-polling and pull-webhook; the evidence E1 to E6, `figure-map.md`, `screenshots/README.md`
- [x] T008a The CI runs collected (E8); the PR body
- [ ] T008b The owner's go-ahead to merge
