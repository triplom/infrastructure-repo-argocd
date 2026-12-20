# Tasks: Scenarios `first-deploy`, `rollback` and the three drifts (013b)

**Rule**: acceptance checks are written before what they check (constitution VI). The deviation of 009 and 013a (code and tests written in one session, tests then proven with defects) is **not** repeated: each task below names its checks first and they are committed, and seen failing, before the code.

## Part 1: the events (this repository and the push repository)
### Phase 1: Checks first
- [x] T001 `scripts/events/tests/events_test.py` (shared): the four events in the vocabulary; `chain_of`; the chain of `first-deploy` and of the drifts (order, optional and required events, `ready` refused in a drift, `manual_action` refused in `incremental-change`); `intervals` per chain; the default chain unchanged; each rule with a deliberate defect
- [x] T002 `scripts/events/tests/argocd_events_test.py`: `drift` (OutOfSync; an operation not seen before; gap; late watch; failed operation), `events --created` (ADDED within 2.5 s of `created`; an app that existed before; a late watch), `created` in the watch record; the four real watch files of 009 and 013a give the same events as before (regression, P1-E3); the table generators of both repositories read the chain of the scenario
- [x] T003 `argocd/tests/events_checks.py` and `scripts/events/tests/static_checks.py`: `docs/events.md` equals the generated vocabulary and chain tables; the collector names the fields it reads; with their deliberate drifts
### Phase 2: Implementation
- [x] T004 `scripts/events/events.py` (vocabulary, `SCENARIO_CHAINS`, `chain_of`, `validate`, `intervals`, `chains` subcommand), `docs/events.md`
- [x] T005 `scripts/events/argocd_events.py` (`drift`, `events --created`, `created`), `argocd/tests/events_tables.py` (pull), `scripts/cd/tests/events_tables.py` (push)
- [x] T006 Issue and pull request in the push repository (the shared files, `events_tables.py`); parity identical after both merges
### Phase 3: Evidence and merge
- [ ] T007 P1-E1 to P1-E4 from a clean committed tree in both repositories (done: `evidence/part1/`, hosted CI in `evidence/part1/ci/`); the owner's go-ahead to merge both (pull #80, push #53); `parity-check --other` on both mains

## Part 2: the scenarios (after part 1 is merged in both repositories)
### Phase 4: Checks first
- [x] T008 `experiments/tests/runner_test.py`: `rollback`, `first_deploy` and the three drifts with fake commands (a cluster that heals itself, one that does not, one that never takes the drift, a Deployment deleted and recreated); the driver methods (`first_deploy`, `correct_by_hand`, the dispatch and the run lookup by id); the result fields of each; the sampler; each with a deliberate defect
- [x] T009 `argocd/tests/experiments_checks.py`: the stages are the only place the scenarios get their environment from; no treatment name in the scenario module; the drifts commit nothing (no `git commit` or `git push` in the drift scenario); `matrix.json` and the document agree (window, cells); with deliberate drifts
- [x] T010 `experiments/tests/` for `plot_samples.py` (a figure from a canned `samples.csv`: size, axes, the legend text)
### Phase 5: Implementation
- [x] T011 `experiments/xp/` (stages, sampler, five scenarios, driver methods), `experiments/matrix.json` and `docs/validation-matrix.md` (window, cells, the webhook hypothesis), `experiments/plot_samples.py`, `experiments/tests/evidence.sh`, `experiments/README.md`
- [x] T012 Local: every CI step, parity, the tests with their defects
### Phase 6: Real runs and evidence
- [x] T013 Pull request; hosted CI
- [x] T014 The owner's go-ahead for the list of eleven real runs (plan.md); the runs; E4 to E6, `figure-map.md`, `screenshots/README.md`
- [ ] T015 The CI runs collected (E8); the PR body; the documents corrected where a result disproves an expectation (both repositories)
- [ ] T016 The owner's go-ahead to merge
