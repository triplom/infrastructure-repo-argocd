# Feature Specification: Validation matrix and parity gate (functional acceptance of both scenarios)

**Feature Branch**: `013-validation-matrix-and-parity` (sub-specs `013a` to `013f`, one branch and one pull request each; 013e and 013f are the split of the former 013e, decision e0 of `../013e-promotion/plan.md`)

**Created**: 2026-12-19

**Status**: Draft (design D1 to D8 in `plan.md` for the owner's review; nothing is built before the review)

**Input**: Issue triplom/infrastructure-repo-argocd#15; `docs/research-design.md` §5 (scenarios) and §4 (metrics); `docs/events.md` (the schema); the real runs of specs 004 to 009 of both repositories.

**Milestone**: M2 Validation gate | **Depends on**: push 001 to 008 and pull 001 to 009 (all merged) | **Blocks**: 010 (the harness repeats what this spec validates once), 011, the thesis chapters 5 and 6.

## Facts that shape this spec (checked on 2026-12-19)
- Both scenarios have **real, evidenced runs of the same two cells only**: bootstrap from zero (specs 002 to 008, three clusters, both repositories) and the incremental change of `app1` with its revert (push spec 008, pull spec 009 with polling and with webhook, n = 1). Promotion dev to qa to prod was run for real in push spec 005 and pull spec 007.
- **Nothing else of the research design has been run on a real cluster in either scenario**: drift (scale, edit, delete), rollback as a scenario of its own, a bad image, an invalid manifest, a transient API fault, 3/5/10 applications. The documents *claim* the outcomes (`docs/cd.md` of the push repository: "no continuous reconciliation", "a failure before the apply leaves the cluster unchanged", "a rollout that does not finish fails the job after the timeout"; the Applications of this repository sync automatically with `prune`, `selfHeal` and a retry of 5 attempts with a backoff from 5 s to 3 min, `root-app/templates/_helpers.tpl`; `argocd/tests/root.sh` heals a deleted Deployment, a drifted replica count and a deleted child Application on KIND clusters with the CI fixtures, which is a test of ArgoCD's reaction, not a measurement of it). The matrix turns each claim into an observation on a real cluster, in each of the three treatments.
- The repositories hold **three applications** (`app1`, `app2`, `php-web-app`); the root application of this repository also renders a fourth, `order-platform`, from the CI fixture `root-app/ci/order-values.yaml`. 5 and 10 applications need synthetic ones.
- The push apply refuses anything that is not committed **and** contained in `origin/main` (`apply-env.sh`), and the workflows trigger on `main`: a scenario of either scenario that changes Git changes `main` of a public repository (as the real runs of 005, 008 and 009 did, with the owner's go-ahead and a revert).
- **The two pipelines do not start on the same commits.** `deploy-apps.yaml` (push) starts on a change of `src/**`, `scripts/images/**` or the workflows, and by hand; a commit that changes only `apps/**` starts nothing, and a dispatch runs the build and the tag commit before the apply (`docs/cd.md`). ArgoCD (pull) applies a change of `apps/**` by itself. A scenario's stimulus is therefore the same Git commit in every treatment, and *what a person has to do afterwards* (for the push treatment: dispatch `deploy-apps`) is a **result** of the scenario (the manual actions), scripted and counted, not part of the stimulus.
- The push apply has guards that ArgoCD has not (the immutable-image guard, the registry check, the client and the server-side dry run before anything is applied); ArgoCD has what the push apply has not (a controller that reconciles, prunes and retries). The matrix does not compare intentions: it records what each does with the same fault.
- The timing events (`gitops-events/1`) cover the change chain only (`change_pushed` to `all_ready`). The scenarios of drift and of faults have other starts and ends (a drift is not a commit; a refused change has no `ready`). The vocabulary and the validator are **shared files** (`scripts/events/events.py`, `docs/events.md`): extending them needs a counterpart pull request in the push repository.
- The measurement environment of the earlier real runs was minimal (a dev cluster, the Gateway API CRDs, the applications; no platform, no monitoring) so that the measurement is not loaded by components that are not under test. The full environment (platform and monitoring) is proven by its own specs.

## User Scenarios & Testing

### User Story 1 - The matrix is written down before it is run (Priority: P1)
As the experimenter I want every scenario defined once, with its stimulus, its baseline, what each treatment is expected to do (quoting the document that makes the claim), what is recorded, and how the cluster and `main` are restored, so that the runs validate a stated expectation and a surprise is a finding, not an excuse.

**Independent Test**: `docs/validation-matrix.md` and `experiments/matrix.json` agree (the table is generated from the JSON, and a static check fails on a difference); every scenario of `docs/research-design.md` §5 is in the matrix; every expectation cites the document of one of the repositories that states it, or is marked a hypothesis.

**Acceptance Scenarios**:
1. **Given** the research design, **when** the matrix is checked, **then** each of first deploy, incremental change, promotion, drift (scale, edit, delete), rollback, bad image, invalid manifest, the transient API fault and N = 3, 5 and 10 is a row with an expectation for push, pull-polling and pull-webhook.
2. **Given** an expectation that cites no document and is not marked a hypothesis, **when** the static checks run, **then** they fail.

### User Story 2 - One runner for the three treatments (Priority: P1)
As the experimenter I want one runner that brings a treatment's environment up, executes a scenario, observes the cluster the same way in every treatment, writes the events and the outcome in the shared format, restores the baseline and tears everything down, so that the scenarios are the same code for push and pull and the harness of spec 010 only has to repeat them.

**Independent Test**: the runner's tests (fake `gh`, a local bare repository as `origin`, canned cluster and watch data) cover every scenario and every refusal, and each deliberate defect of the runner is caught (as for `events.py` and `argocd_events.py`).

**Acceptance Scenarios**:
1. **Given** a treatment and a scenario, **when** the runner runs without `--github`, **then** it refuses (every real run changes a public repository and needs the owner's go-ahead).
2. **Given** any failure after a stimulus, **when** the run ends, **then** `main` holds the tree it held before (by a revert, never a force push), the throw-away cluster and everything the run created on the host are removed, and `~/.kube/config` is byte-identical.

### User Story 3 - Each cell is run on a real cluster (Priority: P1)
As the experimenter I want each cell of the matrix run once, for real, in each treatment, with the outcome classified and evidenced, so that the thesis states what each scenario *does* and the harness has a baseline that works.

**Independent Test**: for every cell a directory below the evidence of its sub-spec (`specs/013*/evidence/real/`) holds the raw events, the outcome, the checks, the transcript and the tables generated from them; `validation/matrix.md` (generated) shows expected against observed and links to it (changed in 013f: the design said `validation/<treatment>/<scenario>/`).

**Acceptance Scenarios**:
1. **Given** a drift injected into the dev cluster (scale, edit, delete), **when** each treatment is observed, **then** the record shows whether the drift was detected, whether and when it was corrected, and what a person had to do (push: a re-run of `deploy-apps`; pull: nothing, if the expectation holds).
2. **Given** a change that cannot work (a tag that is not in the registry; a manifest the API refuses), **when** it reaches `main`, **then** the record classifies the outcome (refused before the apply and the cluster unchanged; applied and degraded; applied and the pipeline reported success while the desired state was not reached) and what a person had to do.
3. **Given** a transient fault of the API server during a change, **when** the API is back, **then** the record shows whether the change converged by itself or needed a person.
4. **Given** 3, 5 and 10 applications, **when** each treatment first-deploys them, **then** the time to all Ready and the work of the delivery mechanism are recorded.

### User Story 4 - `bootstrap` from an empty host, and the gate (Priority: P2)
*Changed on 2026-12-24 (decision of the owner, `../013f-bootstrap-and-gate/`): only `bootstrap` is run from an empty host. The other cells keep the results of their sub-specs and the matrix names the commits each one ran at, so 013f alone does not show that every scenario still works on the final code; spec 010 repeats the runs.*

As the experimenter I want the environment of each treatment built from a host with nothing running, with the parity check green, the baseline defects closed or accepted in writing, and the host prepared, so that "validation green" (the precondition of spec 010) means something.

**Independent Test**: the evidence of 013f holds the logs of those runs; `scripts/parity-check.sh` is green in both directions; `specs/013-validation-matrix-and-parity/defects.md` lists every baseline finding (L-xx and P-xx) as closed, accepted (with the reason) or carried to a named spec; the `girus` cluster is not running and the host's resources are recorded.

## Requirements

### Functional Requirements
- **FR-001**: `docs/validation-matrix.md` (and its machine-readable twin `experiments/matrix.json`) MUST define every scenario: id, stimulus, baseline, expectation per treatment with the document that states it (or the mark "hypothesis"), what is recorded, how it is restored, the sub-spec that implements it. The table of the document MUST be generated from the JSON.
- **FR-002**: The runner (`experiments/`) MUST use the Python standard library for the logic, call `gh`, `git`, `kubectl`, `kind` and the existing scripts of the repositories, use explicit kubeconfig files in a directory of the checkout, accept loopback API servers only, never call `use-context`, contain no `|| true` and no simulation path on a measured flow, and refuse without `--github`.
- **FR-003**: Every scenario MUST observe the cluster through the same code for the three treatments (the Deployments' image and replicas, the pods' readiness, the objects that exist) and MUST add what only a treatment has (ArgoCD's Application status and conditions; the workflow runs of the push pipeline).
- **FR-004**: Every run MUST write `events.jsonl` in the shared schema (extended, FR-005), `result.json` (the outcome class, the manual actions with their count, the files and lines of the commits, the false-success flag, the notes), `checks.tsv`, `real.log` and the CI evidence of the workflow runs it caused.
- **FR-005**: The shared vocabulary MUST be extended with the events of drift and of faults, and a **chain per scenario** MUST replace the single chain in the validator, in BOTH repositories (shared files, parity), with the tests and deliberate defects that the existing vocabulary has.
- **FR-006**: The environment of a treatment MUST be brought up and torn down by driver functions that wrap the existing scripts of the repository of that treatment (push: `kind/setup-kind.sh`, `scripts/cd/apply-env.sh`, `runner/publish-kubeconfigs.sh`; pull: `kind/setup-kind.sh`, `argocd/bootstrap.sh`, `argocd/root.sh`, `argocd/set-detection.sh`); a change to those scripts is a counterpart pull request in that repository, not a copy.
- **FR-007**: One cluster at a time, one scenario at a time; the host MUST be quiet before a real run (MemAvailable of at least 5500 MiB, load below 4), the clock MUST be checked against GitHub's, and the load MUST be recorded at each phase.
- **FR-008**: Evidence per `docs/evidence.md`, planned in `plan.md` before the code: raw data, transcripts, tables generated by committed scripts from the raw data, screenshots (the ArgoCD UI for the states that matter: OutOfSync, Degraded, ComparisonError; no host name, user name, avatar or commit author), a figure map and `SHA256SUMS`, from a clean committed tree, regenerated after any code fix.
- **FR-009**: `defects.md` MUST reconcile the baseline findings (`specs/000-sdd-bootstrap/baseline.md` of both repositories) with the code on `main`: closed by a spec (with its evidence), accepted (with the reason and the thesis threat it becomes), or carried to a later spec.

### Key Entities
Scenario, treatment (`push`, `pull-polling`, `pull-webhook`), cell (scenario x treatment), stimulus, baseline, restore, outcome class (`converged`, `contained`, `degraded`, `false-success`, `needs-action`), manual action, event chain, run, result.

## Success Criteria
- **SC-001**: Every cell of the matrix has been run for real, and its outcome and events are in the repository; the expected and the observed outcome agree, or the difference is recorded as a finding with a reason.
- **SC-002**: Every scenario's code has tests with deliberate defects, each caught, in hosted CI before any real run.
- **SC-003**: After every real run `main` holds the tree it held before, no cluster is left, no webhook is left, `~/.kube/config` is unchanged.
- **SC-004**: `parity-check` is green in both directions; the defects register has no open baseline finding without an owner.

## Out of scope
- The repetition (n of at least 30), the randomised blocks, the resets between blocks, the resource-overhead metrics and the data release (spec 010); the statistics and the figures (spec 011); the thesis text.
- Treatments or scenarios not in `docs/research-design.md` §5.

## Sub-specs (one branch and one pull request each, in this order)
| Sub-spec | Content | Counterpart in the push repository |
|---|---|---|
| 013 (this document) | the design: spec, plan, tasks, `docs/validation-matrix.md`; no code | none |
| 013a | the runner core and the three treatment drivers; the cells `first-deploy` and `incremental-change` (the second one replaces the bespoke `real-events-run.sh` flows as the way to run it) | the shared-file extension of the schema (the chain per scenario), driver entry points if a script needs a flag |
| 013b | `drift-scale`, `drift-edit`, `drift-delete`, `rollback` | the same shared files, if the vocabulary grows |
| 013c | `bad-image`, `invalid-manifest`, `api-outage` | none expected |
| 013d | `scale-3`, `scale-5`, `scale-10` with the synthetic applications | the chain of `scale-N` in the shared events files (the synthetic applications are generated by the runner and committed for the duration of a run: `specs/013d-scale/plan.md` d1) |
| 013e | `promotion` (dev to qa) in the three treatments; the runner learns an environment other than `dev` (`specs/013e-promotion/`) | the chain of `promotion` in the shared events files and the collector of the run of `promote-apps.yaml` (`push_events.py`) |
| 013f | `bootstrap` from an empty host, `validation/matrix.md`, `defects.md`, parity, host record | `docs/bootstrap.md` (the commands the runner checks) |
