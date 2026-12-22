# Tasks: Scenarios `scale-3`, `scale-5` and `scale-10` (013d)

**Rule**: acceptance checks are written before what they check (constitution VI), as in 013b and 013c; each task below names its checks first and they are committed before the code they check, and shown failing. Deliberate defects (`--self-test`) come with the code. Thesis-writing is not in this list (issues T1 to T12 of the board).

## Part 1: the shared events rule (this repository and the push repository, issue #59)
### Phase 1: Checks first
- [x] T001 `scripts/events/tests/events_test.py` (shared, identical in both repositories): `scale-3`, `scale-5`, `scale-10` have the chain and the unordered pairs of `first-deploy` (a complete first-deploy sequence validates under each name; a sequence with `change_pushed` is refused as for `first-deploy`; an unknown scenario still gets the default chain); the real watch files and real events of 013a and 013b validate under `scale-3` as under `first-deploy`
- [x] T002 `argocd/tests/events_checks.py` (pull) and `scripts/cd/tests/events_checks.py` (push): `docs/events.md` equals the generated tables, with their deliberate drifts
### Phase 2: Implementation
- [x] T003 `scripts/events/events.py` and `docs/events.md` (shared), tables regenerated
- [ ] T004 Issue #59 and a pull request in the push repository (the shared files only); parity identical after both merges

## Part 2: the scenarios (this repository)
### Phase 3: Checks first
- [x] T005 `experiments/tests/runner_test.py`: the generator (the same input gives the same bytes; no `app1` left except in the image reference; names, namespaces and host names unique; the Service selects the Deployment; `kustomize build` renders every overlay; the files written into a pull and a push clone are identical (E3 and a static check); the entries are appended to the list `apps:` of `root-app/values.yaml` and nothing else of it changes); `commit_synthetic` against a local bare repository (only the synthetic paths, one commit, the numstat); the scenario with fake commands for N = 3, 5, 10 (a cluster that converges; one whose synthetic application never becomes Ready; the stimulus commit and its revert; main as it was; the events; `needs-action`); the drivers take the application list from the scenario
- [x] T006 `argocd/tests/experiments_checks.py`: the scale parameters of the code equal those of `matrix.json`; the scale scenarios commit only the synthetic paths and revert; `pull-webhook` is in the table of the cells that are not run for the three ids; no `app1` literal in `synthetic.py` outside the image reference and the base name; with their deliberate drifts
- [x] T007 `experiments/tests/runner_test.py`: `cell_tables.py scale` (T_total(N), the apply and ready spreads, the files and lines of the stimulus; refusals) and `plot_scale.py` (the layout as data: the points, the panels; the drawing with Pillow)
- [x] T008 `experiments/tests/synthetic_check.sh` and its raw outputs (E3): N = 10 generated into a copy of each repository, equal; `kustomize build`, kubeconform, the pull static checks, the push guards and client dry run; in a throw-away KIND cluster one synthetic application to Ready with the baseline image and the server-side dry run of all ten; nothing pushed. Written first: it fails while the generator does not exist
### Phase 4: Implementation
- [x] T009 `experiments/xp/synthetic.py` (pure functions), `gitops.py` (`commit_synthetic`)
- [x] T010 `experiments/xp/drivers.py` (the application list from the scenario; the pull stimulus edits the list `apps:` of `root-app/values.yaml`), `experiments/xp/scenarios.py` (the scale scenarios and their registry entries), `experiments/run.py`
- [x] T011 `experiments/cell_tables.py scale`, `experiments/plot_scale.py`, `experiments/tests/evidence.sh`, `experiments/README.md`
- [x] T012 `experiments/matrix.json`, `docs/validation-matrix.md` (parameters, the cells that are not run, expectations stay hypotheses until the runs)
- [x] T013 Local: every CI step, parity, the tests with their defects
### Phase 5: Real runs and evidence
- [ ] T014 Pull request (draft) in this repository; hosted CI
- [x] T015 The owner's go-ahead for the list of six real runs (plan.md); the runs; E4 to E6, `figure-map.md`, `screenshots/README.md`
- [ ] T016 The CI runs collected (E8); the PR body; the documents corrected where a result disproves an expectation
- [ ] T017 The owner's go-ahead to merge both pull requests; `parity-check --other` on both mains; #87 and #59 closed; #15 commented
