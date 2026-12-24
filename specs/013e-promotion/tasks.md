# Tasks: The scenario `promotion` (013e)

**Rule**: acceptance checks are written before what they check (constitution VI), as in 013b to 013d; each task below names its checks first, they are committed before the code they check, and they are shown failing. Deliberate defects (`--self-test`) come with the code. A check that was not seen red alone is said so in the pull request. **Lesson of 013d**: the pre-run check E3 must run every step of the CI of each repository on the copy, not only the static checks (the stub test of `apply-env.sh` was red on the real run because E3 did not run it).

## Part 1: the shared events rule and the push collector (the push repository)
### Phase 1: Checks first
- [x] T001 `scripts/events/tests/events_test.py` (shared, identical in both repositories): `promotion` has the chain of `first-deploy`; the pair `manifest_committed`, `change_detected` is not ordered in push (the job starts before it commits) and ordered in pull (the merge comes before the detection); a complete promotion sequence of each mechanism validates, a sequence in which `all_ready` precedes `apply_finished` is rejected; with the deliberate defects
- [x] T002 `argocd/tests/events_checks.py` (pull) and `scripts/cd/tests/events_checks.py` (push): `docs/events.md` equals the generated tables, with their deliberate drifts
- [x] T003 push `scripts/events/tests/` (or the push suite's own place): `push_events.py promotion` against canned API and log files of a run of `promote-apps.yaml` (job name built from its inputs, one step, the lines `PUSHED`, `TARGET`, `APPLIED`); a missing line, a failed run, a wrong job name; a regression on the canned run of `deploy-apps` (read exactly as before); the checks of `scripts/cd/tests/events_checks.py` that pin the job and step names learn the new names; with deliberate defects
### Phase 2: Implementation
- [x] T004 `scripts/events/events.py` and `docs/events.md` (shared), `scripts/events/push_events.py` (push only), tables regenerated
- [x] T005 Issue and pull request in the push repository (the shared files and the collector); parity identical after both merges

## Part 2: the runner and the scenario (this repository)
### Phase 3: Checks first
- [x] T006 `experiments/tests/runner_test.py`: the environment is a property of the context (default `dev`; the existing suite passes unchanged); drivers, observers, collectors and the stage functions run with fakes for `qa` and no call, path, namespace, Application name, event detail or file name contains `dev`; with deliberate defects
- [x] T007 `argocd/tests/experiments_checks.py`: no module of the runner names `dev` outside the one constant and a short list of documented places; the parameters of `promotion` in the code equal those of `matrix.json`; the promotion scenario commits only the overlay of the lagging application; with deliberate drifts
- [x] T008 `experiments/tests/runner_test.py`: the scenario `promotion` with fake commands (a cluster that converges; a promotion that changes nothing; a pull request that never appears; a merge that is refused; the lagging tag missing in the registry): the preparation changes one file and two lines and never contains the skip-ci marker; the stimulus is the workflow (not `promote.py`); the pull stimulus merges only a pull request whose head is `promote/qa-*` of the run and whose base is the run's branch; the manual actions are 1 (push) and 2 (pull); the end tree equals the tree before the preparation; the abort path restores the setting, deletes only branches named for the run, and closes nothing else; with deliberate defects
- [x] T009 `scripts/promote/tests/` (or `argocd/tests/`): `scripts/promote/workflow-prs.sh --status|--on|--off` with a fake `gh` (reads and sets only `can_approve_pull_request_reviews`, writes the state before and after, refuses to leave it ON on an error path, redacts nothing it must not); with deliberate defects
- [x] T010 `experiments/tests/runner_test.py`: `cell_tables.py promotion` (the intervals request to merge or commit, to detection, to apply, to Ready, with the clock-offset and source uncertainty; the manual actions; the files and lines of the promotion commit; refusals on an incomplete cell)
- [x] T011 `experiments/tests/promotion_check.sh` and its raw outputs (E3): in a copy of each repository the lagging overlay renders and passes the gates and the static checks, **every step of the CI of each repository** passes (including the stub tests of the apply scripts), `promote.py --dry-run` plans exactly one change, the older tag exists in GHCR; in a throw-away `qa-cluster` the push apply deploys the lagging baseline and then the promoted overlay converges; the environment is `qa` in every command
### Phase 4: Implementation
- [x] T012 `experiments/xp/core.py` (the context carries the environment; one constant `DEFAULT_ENV`), `drivers.py`, `observe.py`, `sampler.py`, `gitops.py`, `scenarios.py` (every `dev` that names the environment comes from it)
- [x] T013 `experiments/xp/gitops.py` (`commit_lag`, the lagging preparation), `drivers.py` (push: dispatch of `promote-apps.yaml`, the read of its run; pull: the base branch, the dispatch of `promote.yaml`, finding and merging the pull request; the collectors), `scenarios.py` (`promotion`, its registry entry with `env=qa`, its abort path)
- [x] T014 `scripts/promote/workflow-prs.sh`, `docs/promotion.md` (what the setting allows and why it is ON only for the cells)
- [x] T015 `experiments/cell_tables.py promotion`, `experiments/tests/evidence.sh`, `experiments/README.md`
- [x] T016 `experiments/matrix.json`, `docs/validation-matrix.md` (parameters; the expectations stay hypotheses until the runs)
- [x] T017 Local: every CI step of both repositories, parity, the runner and static tests with their defects, `promotion_check.sh`

## Part 3: real runs and evidence
### Phase 5
- [x] T018 Pull request (draft) in this repository; hosted CI
- [x] T019 The owner's go-ahead for the list of three real runs and for switching the setting ON for the pull cells (plan.md); the runs; E4 to E6, `figure-map.md`, `screenshots/README.md`
- [x] T020 The CI runs collected (E8); the PR body; the documents corrected where a result disproves an expectation
- [x] T021 The owner's go-ahead to merge both pull requests; `parity-check --other` on both mains; the issues closed; #15 commented; the umbrella plan says "six sub-specs" (013f is the gate)
