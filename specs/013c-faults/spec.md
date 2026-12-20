# Feature Specification: Scenarios `bad-image`, `invalid-manifest` and `api-outage`; the events they need

**Feature Branch**: `013c-faults-events` (part 1), `013c-scenarios` (part 2)

**Created**: 2026-12-20

**Status**: Draft (adds to the approved design of spec 013: `../013-validation-matrix-and-parity/`; follows 013a and 013b, merged)

**Input**: Issues triplom/infrastructure-repo-argocd#82 (sub-spec c of five of #15) and triplom/infrastructure-repo#56 (counterpart); `docs/validation-matrix.md`; `docs/research-design.md` §3 (RQ1_H2: false success, contained faults) and §4 (FalseSuccess, Contained, ManualActions); the runner of 013a and 013b (`experiments/`); the shared event schema (`scripts/events/events.py`, `docs/events.md`).

**Milestone**: M2 Validation gate | **Depends on**: 013a, 013b | **Counterpart**: yes, the shared files and the push collector change in both repositories (push repository: issue #56, pull request opened with part 1)

## Two pull requests (as in 013b)
- **Part 1, the events**: the vocabulary grows by `fault_reported`, `outage_started`, `outage_ended`; the validator gets the chains of the three scenarios; `argocd_events.py` (pull only) learns `events --allow-failed` and `fault`; `push_events.py` (push only) learns `github --failed`, `--events` and `fault`. Tests, static checks, the documents, and the counterpart pull request in the push repository. No runner change, no real run.
- **Part 2, the scenarios**: `bad-image`, `invalid-manifest`, `api-outage` in the runner, the driver methods and the sampler functions they need, the matrix parameters, the tables, and their nine real runs (after part 1 is merged in both repositories and `parity-check --other` is identical).

## User Scenarios & Testing

### User Story 1 - `bad-image`: a release that builds and passes the pipeline's smoke test but cannot run in the cluster (Priority: P1)
As the experimenter I want a **bad release** pushed to `main` and followed through the real pipeline of each treatment, so that "what does the mechanism report, when, and did the service stay up" has data, and the false-success proportion of RQ1_H2 has a first observation.

**The release**: a source change of `app1` (the same kind of commit as `incremental-change`) that adds four lines to `src/app1/app.py`: when `LOG_LEVEL` is `debug` the process logs the reason and exits at start with gunicorn's worker boot error (3), so that its master stops and the container exits. The pipeline verifies an image twice before it delivers it: the smoke test runs it with `docker run` (`ENVIRONMENT=smoke`, no `LOG_LEVEL`) and `scripts/images/tests/cluster-pull.sh` starts it as a pod in a KIND cluster, with no `LOG_LEVEL`, and waits for Ready. The dev overlay of `app1` sets `LOG_LEVEL=debug` on the Deployment, so the release builds, passes both checks, is published and tagged, and every start of the Deployment's pods fails. (A defect that fails in every pod, such as one keyed on `KUBERNETES_SERVICE_HOST`, would be refused by the cluster pull before anything is delivered: that is the pipeline working, and no scenario of delivery.)

**Independent Test**: the scenario is run with fake commands (a cluster whose new pod never becomes ready; one that never applies); the events are validated; then three real runs.

**Acceptance Scenarios**:
1. **Given** a baseline, **when** the bad release is pushed, **then** the pipeline runs to its end in both treatments (build, smoke test, publish, tag commit): the failure is found only in the cluster.
2. **Given** the delivery, **when** the new pod crash-loops, **then** the Deployment `app1` keeps its old pod available (the default rolling update: for one replica `maxUnavailable` rounds down to 0) and the runner samples it every second for the window (900 s from the delivery moment: the Deployment's `progressDeadlineSeconds` is 600 s, Kubernetes' default, and the report of a stuck rollout by the controller can only come after it).
3. **Given** the window, **then** `fault_reported` is written when the mechanism first said something is wrong (push: the end of the failed step of the run, the rollout wait of 300 s; pull: the first record of the Application that shows a failed or retried operation or a Degraded health) and `result.json` says what was reported, that the desired state was not reached, that the objects changed, and whether the service was kept.
4. **Given** the end of the window, **then** the release is reverted (`git revert`, pushed) and the treatment follows `main` back to the baseline; the revert is the way out of the fault and a manual action of a person (steps to recover: 1), not part of the measurement.

### User Story 2 - `invalid-manifest`: a commit that the API server refuses (Priority: P1)
As the experimenter I want a commit that changes only `apps/app1/base` and that renders to valid YAML which the API server refuses, so that "is a refused change contained, how fast is it reported, what must a person do" has data.

**The commit**: `imagePullPolicy: Sometimes` in the container of the base Deployment of `app1` (one file, one line). `kustomize build` and the client-side dry run accept it (the field is a plain string in the schema); the API server refuses it (`Unsupported value`).

**Acceptance Scenarios**:
1. **Given** push, **when** the commit is pushed, **then** no workflow starts (the trigger of `deploy-apps.yaml` is `src/**`, `scripts/images/**` and the workflows: finding of 013b); the runner waits 60 s, records that no run exists for the commit, and dispatches `deploy-apps` as a person would (`manual_action`); the apply job refuses before anything is applied (the server-side dry run), the run is red, the objects are unchanged.
2. **Given** pull, **when** the commit is pushed, **then** ArgoCD notices it (polling or webhook), the sync fails, with the retries of the Application (`root-app/templates/_helpers.tpl`: 5 attempts, backoff from 5 s to 3 min), and nothing is applied; the runner samples for the window (420 s from the detection).
3. **Given** either, **then** `fault_reported` is written, `result.json` says failure, not reached, **unchanged** (the objects of `app1-dev` equal their state before) and the service kept: the class is `contained`.
4. **Given** the end, **then** the commit is reverted and the treatment is back at the baseline.

### User Story 3 - `api-outage`: the cluster stops answering for a fixed time at the delivery moment (Priority: P1)
As the experimenter I want the node container of the throw-away cluster paused for 60 s at the moment the treatment starts to deliver an `incremental-change`, so that "does the delivery converge by itself, and what does it cost" has data.

**The moment** (decided before, in the design D7 of spec 013): push, when the apply job has started (`change_detected`); pull, when the first record naming the new revision arrives (`change_detected`). An outage that ends before the delivery starts tests nothing.

**Acceptance Scenarios**:
1. **Given** a change of `app1` through the real pipeline, **when** the delivery starts, **then** the runner pauses the node container (`docker pause`, the container named by the kubeconfig of the throw-away cluster, nothing else), records `outage_started`, resumes it after 60 s and records `outage_ended`; a failure of any kind resumes it (the abort phase and a `finally`).
2. **Given** the resumed cluster, **when** the treatment converges without a person, **then** the chain of `incremental-change` is complete with the two outage events and the class is `converged`; **when** it does not (push: the run is red), **then** `fault_reported`, the manual action (a dispatch of `deploy-apps`, which finds nothing to build or tag and applies `origin/main`) and the events of the run that converged are written, and the class is `needs-action`.
3. **Given** the end, **then** the change is reverted as in `incremental-change`.

## Requirements

### Functional Requirements
- **FR-001**: Three events join the vocabulary of `gitops-events/1`: `fault_reported` (the first moment the delivery mechanism said that something is wrong; `detail.signal`), `outage_started` and `outage_ended` (harness: the times the `docker pause` and `docker unpause` commands returned; `detail.seconds` is the requested duration). Each has its meaning, source, clock and resolution in `docs/events.md`, generated from the code.
- **FR-002**: The validator has a chain per scenario (data, as in 013b). `bad-image`: the delivery events, `ready` and `all_ready` not in it, `fault_reported` required. `invalid-manifest`: `change_pushed`, `manual_action` (push only), the delivery events, `fault_reported` required, `apply_finished`, `ready` and `all_ready` not in it. `api-outage`: the chain of a delivery plus `outage_started`, `outage_ended` (required, in this order after `change_detected`, not ordered with `apply_*`), `fault_reported` and `manual_action` optional.
- **FR-003**: `argocd_events.py events` gets `--allow-failed` (an operation that ended Failed or Error writes `change_detected` and `apply_started` and no `apply_finished`; it refuses an operation that is still Running) and the new command `fault` writes `fault_reported` from the first record, after the stimulus, that shows one of three signals: an operation that ended Failed or Error, an operation that was retried (`retryCount` of at least 1), a Degraded health. It exits 3 (a finding, not an error) when the watch shows none. The watch record gets the operation's `message`, truncated.
- **FR-004**: `push_events.py github --failed` reads a run whose conclusion is `failure` (it refuses any other) and writes the events that exist (an apply that was refused before it applied has no `apply_finished`); `--events A,B` writes only those (the run of a manual retry only has the `apply_finished` that the first one lacks); `fault` writes `fault_reported` from the end of the first failed step.
- **FR-005**: The runner gets the three scenarios, the pure functions of the fault sampler (a rollout that never completed; objects unchanged), the driver methods they need (`delivery_moment`, `pause_cluster`, `resume_cluster`, `collect_fault`), and `result.json` for each. The scenario module still names no treatment.
- **FR-006**: The cells are the three scenarios in **push, pull-polling and pull-webhook** (nine runs): all three stimuli are Git pushes, so the webhook is part of the stimulus. The webhook variant creates and removes one temporary webhook per run (as the rollback of 013b).
- **FR-007**: The bad release is checked on a locally built image before any real run: the pipeline's own smoke test passes, a pod without `LOG_LEVEL` becomes Ready in a KIND cluster as the pipeline's cluster pull requires, and a pod with `LOG_LEVEL=debug` (what the dev overlay sets) exits at start and crash-loops (evidence).
- **FR-008**: Evidence per `docs/evidence.md`: the plan of plan.md, from a clean committed tree, the abort phase on any failure (it resumes a paused node first), nothing simulated.

## Success Criteria
- **SC-001**: Each real run ends with 0 failed checks and a sequence that `validate` accepts (`--complete` for the chains whose required events must exist); no cluster, published kubeconfig or webhook is left; `main` of each repository ends with the tree it had; `~/.kube/config` is unchanged.
- **SC-002**: Every deliberate defect of the extended validator, of the two collectors and of the runner is caught; `parity-check --other` is identical after both counterpart pull requests; hosted CI is green.
- **SC-003**: Each cell's class is explained by its fields; where an expectation of `docs/validation-matrix.md` is wrong, the document is corrected in both repositories (a finding, not a failure).

## Out of scope
Scale (013d), promotion and bootstrap (013e), the repetition (010). Faults other than the three of the research design (a failing readiness probe, a quota, a network partition between the runner and the cluster): the thesis states that the three are samples of the classes "the release cannot run", "the change is refused" and "the cluster is unavailable". An outage of the API server alone (the static pod stopped) instead of the whole node: the pause freezes the in-cluster controller as well, which the thesis states (plan.md c9).
