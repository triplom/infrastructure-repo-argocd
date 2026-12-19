# Feature Specification: The experiment runner - core, drivers, and the cell `incremental-change`

**Feature Branch**: `013a-runner-core`

**Created**: 2026-12-19

**Status**: Draft (adds to the approved design of spec 013: `../013-validation-matrix-and-parity/`)

**Input**: Issue triplom/infrastructure-repo-argocd#15 (sub-spec a of five); `docs/validation-matrix.md`; the real-run scripts of push spec 008 (`scripts/cd/tests/real-events-run.sh` in the push repository) and pull spec 009 (`argocd/tests/real-events-run.sh`), which this spec ports.

**Milestone**: M2 Validation gate | **Depends on**: 013 (the design, merged), push 008 and pull 009 (the collectors) | **Counterpart**: none (no shared file changes in this sub-spec)

## Re-slicing of the design (decided here, reported at the pull request)
The design put `first-deploy` in 013a. It needs a new event (`deploy_requested`) and a chain of its own in the shared validator, which is a shared-file change with a counterpart in the push repository. `first-deploy` moves to **013b**, together with the events of drift, so that the shared files change once. 013a then changes no shared file, and its subject is the runner itself and the one cell that already has a known answer: the incremental change of `app1` with its revert, whose result in each treatment is known from push 008 and pull 009 (n = 1). Reproducing that known result with the new runner is the **test of the runner**.

## User Scenarios & Testing

### User Story 1 - One runner, three treatments (Priority: P1)
As the experimenter I want `experiments/run.py --treatment push|pull-polling|pull-webhook --scenario incremental-change --github --evidence DIR` to bring the treatment's throw-away cluster up from the scripts the repository has, run the scenario, write the events and the result in the shared format, restore `main`, tear everything down and leave `~/.kube/config` untouched.

**Independent Test**: the runner's tests (fake commands, a local bare repository as `origin`, canned `kubectl` JSON) cover the context, the Git stimulus and its revert, the observation, the classification (one test per class), the call sequence of each driver and every refusal; each deliberate defect of the runner is caught by them.

**Acceptance Scenarios**:
1. **Given** no `--github`, **when** the runner is started, **then** it refuses with exit 2 and does nothing.
2. **Given** a kubeconfig that is not loopback, or a dirty tracked tree, or a host that is not quiet, **when** the pre-flight runs, **then** nothing is changed and the exit is 1.
3. **Given** a failure after the stimulus, **when** the run ends, **then** the change is reverted, the cluster and the published kubeconfig and any webhook are removed, and `~/.kube/config` is byte-identical.

### User Story 2 - The cell `incremental-change` reproduces what 008 and 009 measured (Priority: P1)
As the experimenter I want the new runner's three real runs to agree with the known results (every check of the earlier scripts, the nine events, the sequence accepted by `events.py validate --complete`, `main` restored with four commits), and to add what they did not have: `result.json` with the outcome class (`converged`), the manual actions (none) and the files and lines of the commit.

**Independent Test**: for each treatment `evidence/real/<treatment>/` holds the raw files and the generated tables; the intervals of the three runs are of the order of those of 008 and 009 (a difference is explained, not hidden).

## Requirements

### Functional Requirements
- **FR-001**: The runner is `experiments/run.py` plus the package `experiments/xp/` (standard library; `gh`, `git`, `kubectl`, `kind`, `jq` are called, not reimplemented); one cluster, `dev`, one scenario per invocation.
- **FR-002**: Every external command goes through one object (`Sh`), so that the tests can substitute a fake that records the calls and returns canned output.
- **FR-003**: The drivers call, in this order, the scripts of their repository that the 008 and 009 real runs call (push: `kind/setup-kind.sh`, the fixtures, `scripts/cd/apply-env.sh`, `runner/publish-kubeconfigs.sh`; pull: `kind/setup-kind.sh`, `argocd/bootstrap.sh`, `argocd/tests/fixtures/no-platform.sh`, `argocd/root.sh`, `argocd/set-detection.sh`).
- **FR-004**: The collectors are the existing ones (`push_events.py`, `argocd_events.py`, the shared `events.py`), called as processes; the files written have the names of the earlier runs, so the table generators of those runs work on them.
- **FR-005**: `result.json` has the fields of design D5, and the class is derived by one function with one test per branch.
- **FR-006**: The safety of the earlier runs is kept: explicit kubeconfig in a directory of the checkout, loopback only, `~/.kube/config` asserted byte-identical, no `use-context`, no `|| true`, `--github` required, a clean tracked tree for evidence, the abort phase, `main` restored by `git revert`, never a force push, no `[skip ci]` in a message of the runner.
- **FR-007**: `experiments/matrix.json` holds the catalogue of `docs/validation-matrix.md`; the table of the document is generated from it and a static check fails on a difference; every expectation cites a document that exists in one of the repositories, or says "hypothesis".
- **FR-008**: Evidence per `docs/evidence.md` (plan.md E1 to E8), from a clean committed tree.

## Success Criteria
- **SC-001**: The three real runs end with 0 failed checks, `validate --complete` accepts each sequence, `main` ends with the tree it had (four net-zero commits per run), no cluster, no webhook and no published kubeconfig is left, `~/.kube/config` is unchanged.
- **SC-002**: Every deliberate defect of the runner and of its static checks is caught; hosted CI is green.
- **SC-003**: The intervals of the runs are consistent with 008 and 009, or the difference is explained.

## Out of scope
`first-deploy` and the drift scenarios (013b), faults (013c), scale (013d), promotion and bootstrap (013e), the repetition (010). The scripts `real-events-run.sh` of both repositories stay as they are: they are the evidence of specs 008 and 009.
