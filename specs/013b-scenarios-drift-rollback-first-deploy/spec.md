# Feature Specification: Scenarios `first-deploy`, `rollback` and the three drifts; the events they need

**Feature Branch**: `013b-drift-rollback-first-deploy`

**Created**: 2026-12-19

**Status**: Draft (adds to the approved design of spec 013: `../013-validation-matrix-and-parity/`; follows 013a, merged)

**Input**: Issues triplom/infrastructure-repo-argocd#79 (sub-spec b of five of #15) and triplom/infrastructure-repo#52 (counterpart); `docs/validation-matrix.md`; the runner of 013a (`experiments/`); the shared event schema (`scripts/events/events.py`, `docs/events.md`).

**Milestone**: M2 Validation gate | **Depends on**: 013a | **Counterpart**: yes, the shared files (`events.py`, its tests, `docs/events.md`) change in both repositories (push repository: issue #52, pull request opened with part 1)

## Two pull requests (decided here)
- **Part 1, the shared events**: the vocabulary grows by `manual_action`, `drift_injected`, `drift_detected`, `drift_corrected`; the validator learns a chain per scenario (the existing chain is unchanged for `incremental-change`); `argocd_events.py` (pull only) learns to read a drift and the creation of the Applications. Tests, static checks, the documents, and the counterpart pull request in the push repository. No runner change, no real run.
- **Part 2, the scenarios**: `first-deploy`, `rollback`, `drift-scale`, `drift-edit`, `drift-delete` in the runner, the driver methods they need, and their real runs (after part 1 is merged in both repositories and `parity-check --other` is identical).

## User Scenarios & Testing

### User Story 1 - `rollback`: the chain of a revert (Priority: P1)
As the experimenter I want the second half of `incremental-change`, the `git revert` that goes back to the old image, to be a scenario of its own with its events, so that "how long does a rollback take, and what must a person do" has data in the three treatments.

**Independent Test**: the scenario is run with fake commands (the change is delivered, unmeasured; the revert is the stimulus; its chain is validated `--complete`); then for real, three times.

**Acceptance Scenarios**:
1. **Given** a change delivered and Ready, **when** its `git revert` is pushed, **then** the events of the revert (`change_pushed` to `all_ready`, nothing is built because the old image exists) are written and `validate --complete` accepts them.
2. **Given** the revert, **when** the treatment has delivered it, **then** `result.json` says `converged`, `manual_actions` is empty and the steps to roll back are counted: one (the revert).

### User Story 2 - The three drifts: what each treatment does about a change nobody committed (Priority: P1)
As the experimenter I want a Deployment of dev changed by hand (`kubectl scale` to 5 replicas; `kubectl set image` to another existing immutable tag; `kubectl delete`) and the treatment observed for a fixed window, so that the documented difference ("push: stays until the next apply; pull: detected and corrected") is measured, with its times and with what a person must do.

**Independent Test**: fake commands (a cluster that heals itself, one that does not) and the events validated; then six real runs (push and pull-polling for each drift).

**Acceptance Scenarios**:
1. **Given** a baseline, **when** the drift is injected, **then** `drift_injected` is written with the time the command returned, and the cluster is sampled every second until the window (240 s) ends or the drift is gone. The window covers one timer-driven refresh of ArgoCD (120 s plus up to 60 s of jitter, `docs/detection.md`) and a sync after it, so that a mechanism that learns of a drift only by its timer is not declared blind.
2. **Given** a treatment that corrects the drift itself (pull), **then** `drift_detected` (the first watch record that says `OutOfSync`) and `drift_corrected` (the first sample that shows the baseline again) are written, `manual_actions` is empty and the class is `converged`.
3. **Given** a treatment that does not (push), **then** at the end of the window the drift is still there (no `drift_detected` exists, by definition), the runner dispatches `deploy-apps` as a person would (`manual_action`), the apply corrects it, `drift_corrected` is written and the class is `needs-action`.
4. **Given** `drift-delete`, **then** the service is lost until the Deployment is back (`service_kept` is false and the duration is the interval `drift_injected` to `drift_corrected`).

### User Story 3 - `first-deploy`: from an empty cluster to the applications (Priority: P1)
As the experimenter I want the time from the first action of a person to Ready pods of every application, from an empty dev cluster with the delivery mechanism installed (push: the cluster, the runner's kubeconfig; pull: ArgoCD), and the action itself recorded.

**Acceptance Scenarios**:
1. **Given** pull: ArgoCD installed, no root application, **when** a person runs `argocd/root.sh`, **then** the three Applications are created, synced and Ready; the events (`manual_action`, `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready`) validate `--complete`; the watch saw the creation of every Application (the first record of each is of type `ADDED` and arrived within 2.5 s of the object's `creationTimestamp`: a watch that connected late cannot satisfy that), otherwise the run fails.
2. **Given** push: an empty cluster, its kubeconfig published, **when** a person dispatches `deploy-apps`, **then** the run builds nothing new, commits no tag, applies every application, and its events validate `--complete`.

## Requirements

### Functional Requirements
- **FR-001**: Four events join the vocabulary of `gitops-events/1`: `manual_action` (harness: the time the harness starts what a person has to do after the stimulus; `detail.action`), `drift_injected` (harness: the time the command that changes the live objects returned), `drift_detected` (pull only: the first record of the Application's watch after the injection that reports `OutOfSync`; in push the event does not exist and its absence is the finding), `drift_corrected` (the first sample, one per second, at which the live objects equal the committed desired state and are Ready). Each has its meaning, source, clock and resolution in `docs/events.md`, generated from the code.
- **FR-002**: The validator has a chain per scenario. `incremental-change`, `rollback` and every scenario that has none keep today's chain. `first-deploy`: `manual_action`, then the events of a delivery (the build events are optional: only a dispatch of push has them), `change_detected` to `all_ready`, the last required. Drift: `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished` (all optional: they exist when something applies), `drift_corrected`; `drift_injected` and `drift_corrected` are required, and `ready` and `all_ready` are not in this chain (the pod that survives a drift keeps its old `Ready` time, so the pods' transition says nothing about the correction; `drift_corrected` is sampled instead). An event that is not in the chain of the scenario is an error. The intervals of each chain are defined with it.
- **FR-003**: `argocd_events.py` gets `drift` (writes `drift_detected`, the first record of the Application after `--since` that reports `OutOfSync` or a sync operation that started after it, and the `apply_started` and `apply_finished` of that operation; refuses on a gap, on a watch that started after the injection, on an operation that did not succeed) and `events --created` (the Applications did not exist before the stimulus: the first record of each must be of type `ADDED` and arrive within 2.5 s of the object's `creationTimestamp`, which the watch now records as `created`; this replaces the rule "the watch started before the change", which a first deploy cannot satisfy because no record exists before it).
- **FR-004**: The runner gets the scenarios, the driver methods (`bring_up` split from `deploy_baseline`; `trigger`: the action a person takes in this treatment; `await_delivered`), the one-second sampler of the Deployment, and `result.json` for each. The scenario module still names no treatment.
- **FR-005**: The drifts change no Git. The push correction is a `workflow_dispatch` of `deploy-apps` on `main`: no commit is made (the dispatch builds nothing new and the tag job commits nothing new).
- **FR-006**: The cells of this sub-spec are `first-deploy` and the three drifts in **push and pull-polling**, and `rollback` in the three treatments (eleven runs). `pull-webhook` is not run for a stimulus that involves no Git event (ArgoCD's detection of a drift and its first deploy do not use the webhook): the matrix says so, as a hypothesis the thesis states.
- **FR-007**: Evidence per `docs/evidence.md`: the plan of plan.md, from a clean committed tree, the abort phase on any failure, nothing simulated.

## Success Criteria
- **SC-001**: Each real run ends with 0 failed checks and a sequence that `validate --complete` accepts; no cluster, published kubeconfig or webhook is left; `main` of each repository ends with the tree it had; `~/.kube/config` is unchanged.
- **SC-002**: Every deliberate defect of the extended validator, of `argocd_events.py` and of the runner is caught; `parity-check --other` is identical after both counterpart pull requests; hosted CI is green.
- **SC-003**: Each cell's class is explained by its fields; where an expectation of `docs/validation-matrix.md` is wrong, the document is corrected in both repositories (a finding, not a failure).

## Out of scope
Faults (013c), scale (013d), promotion and bootstrap (013e), the repetition (010). The webhook variant of `first-deploy` and of the drifts.
