# Tasks: Scenarios `bad-image`, `invalid-manifest` and `api-outage` (013c)

**Rule**: acceptance checks are written before what they check (constitution VI), as in 013b; each task below names its checks first and they are committed before the code they check, and shown failing.

## Part 1: the events and the collectors (this repository and the push repository)
### Phase 1: Checks first
- [x] T001 `scripts/events/tests/events_test.py` (shared): the three events in the vocabulary; the chains of `bad-image`, `invalid-manifest`, `api-outage` (order, optional and required events, `ready` refused in the first two, the pairs that are not ordered); the intervals; the default chain and the chains of 013b unchanged
- [x] T002 `scripts/events/tests/argocd_events_test.py`: `events --allow-failed` (Failed and Error write no `apply_finished`; Running refused), `fault` (the three signals and their order in a record; none: exit 3; a gap; a watch that started late), `op_message` in the watch record (truncated), and the regression on the real watch files of 009, 013a and 013b
- [x] T003 `push_events.py` tests (new file in the push repository `scripts/events/tests/push_events_test.py` if there is none, else extended): `github --failed` (a refused apply: no `apply_finished`; a failed rollout: `apply_finished` exists; a run that succeeded or that is not completed is refused), `--events`, `fault` (the first failed step; none: exit 3), and the regression on the real records of 008 and 013a
- [x] T004 `argocd/tests/events_checks.py` (pull) and `scripts/cd/tests/events_checks.py` (push): `docs/events.md` equals the generated tables; the collectors name the fields and the step names they read; with their deliberate drifts
### Phase 2: Implementation
- [x] T005 `scripts/events/events.py` and `docs/events.md` (shared)
- [x] T006 `scripts/events/argocd_events.py` (`events --allow-failed`, `fault`, `op_message`), `argocd/tests/events_tables.py`
- [x] T007 `push_events.py` and `scripts/cd/tests/events_tables.py` (push repository)
- [ ] T008 Issue and pull request in the push repository (shared files, the collector); parity identical after both merges
### Phase 3: Evidence and merge
- [ ] T009 P1-E1 to P1-E4 from a clean committed tree in both repositories; the owner's go-ahead to merge both; `parity-check --other` on both mains

## Part 2: the scenarios (after part 1 is merged in both repositories)
### Phase 4: Checks first
- [x] T010 `experiments/tests/runner_test.py`: the three scenarios with fake commands (a cluster whose new pod never becomes ready; a refused sync; a pause and the resume, also after a failure; a run that is red and a dispatch that converges); `commit_change(defect=...)` and `commit_invalid` against a local bare repository; the driver methods (`delivery_moment`, `pause_cluster`, `resume_cluster`, `collect_fault`), the container name derived from the kubeconfig and refused when it does not match; `rollout_stuck`, `held_baseline`, the `unchanged` comparison; the classes of the table c13
- [x] T011 `argocd/tests/experiments_checks.py`: the parameters of `scenarios.py` equal those of `matrix.json`; `docker pause` appears only where it is paired with a resume in a `finally` and in the abort phase; the container name is never a literal; the fault scenarios commit nothing apart from the stimulus and its revert; no treatment name in the scenario module
- [x] T012 `experiments/tests/` for the figure (the fault panels: the marks, the pause band)
### Phase 5: Implementation
- [x] T013 `experiments/xp/` (the sampler functions, the three scenarios, the driver methods, `gitops.py`), `experiments/matrix.json` and `docs/validation-matrix.md` (the parameters, the expectations), `experiments/plot_samples.py`, `cell_tables.py scenarios`, `experiments/tests/evidence.sh`, `experiments/README.md`
- [ ] T014 `experiments/tests/stimuli_check.sh` and its raw outputs (E3): the smoke test passes on the bad release, a pod without `LOG_LEVEL` is Ready in a kind cluster (the pipeline's cluster pull), a pod with `LOG_LEVEL=debug` crash-loops; the invalid commit renders, passes the client dry run and is refused by the server
- [ ] T014b `experiments/tests/pause_check.sh` and its raw outputs (E3b): the pause of the control-plane container stops the API server and nothing on the workers (found with the first real `api-outage` cell)
- [ ] T015 Local: every CI step, parity, the tests with their defects
### Phase 6: Real runs and evidence
- [ ] T016 Pull request; hosted CI
- [ ] T017 The owner's go-ahead for the list of nine real runs (plan.md); the runs; E4 to E6, `figure-map.md`, `screenshots/README.md`
- [ ] T018 The CI runs collected (E8); the PR body; the documents corrected where a result disproves an expectation (both repositories)
- [ ] T019 The owner's go-ahead to merge
