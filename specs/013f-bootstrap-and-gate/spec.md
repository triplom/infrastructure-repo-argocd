# Feature Specification: The gate of the matrix: `bootstrap` from an empty host, the matrix, the defects register

**Feature Branch**: `013f-bootstrap-gate` (this repository only)

**Created**: 2026-12-24

**Status**: Draft, waiting for the owner's approval before any code (adds to the approved design of spec 013: `../013-validation-matrix-and-parity/`; follows 013a to 013e, merged)

**Input**: Issue triplom/infrastructure-repo-argocd#96 (sub-spec f of six of #15); `docs/validation-matrix.md` (the row `bootstrap`); `docs/kind-clusters.md`, `docs/argocd.md` (pull), `docs/runner.md`, `docs/cd.md` (push); the baselines of both repositories (`specs/000-sdd-bootstrap/baseline.md`).

**Milestone**: M2 Validation gate | **Counterpart**: none expected (a defect found in a push file gets its own issue and pull request there)

## What changes from the design of spec 013
The design says "the whole matrix from an empty host" (User Story 4). **Decided by the owner on 2026-12-24: only `bootstrap` is run from an empty host.** `validation/matrix.md` is generated from the results already committed by 013a to 013e plus the three new ones. Spec 010 repeats the runs (n of at least 30).

**Consequence, to be stated in the thesis**: the other cells ran on the code of their own sub-spec, and later sub-specs changed the runner and some scripts. 013f alone does **not** show that every scenario still works on the final code. The matrix therefore names the commits of every cell.

## User Scenarios & Testing

### User Story 1 - `bootstrap`: from an empty host to the same baseline in the three treatments (Priority: P1)
As the experimenter I want the whole environment (cluster, delivery mechanism, platform, monitoring, applications) built from nothing with the documented commands, so that the thesis can state what each approach needs a person to do and how long it takes, and that the repositories really reproduce it.

**Independent Test**: with fake commands, the scenario records one row per step with its command, start, end and exit code; a step that fails stops the run and is recorded; the baseline is reported reached only when every condition holds.

**Acceptance Scenarios**:
1. **Given** an empty host (see below), **when** the steps of a treatment are run in order, **then** every condition of the baseline holds and the time at which each first held is recorded.
2. **Given** the three finished runs, **then** the workloads outside the namespace `argocd` are the same (name, kind, images) in push and pull, or each difference is listed as a finding.
3. **Given** the end of a run, **then** no cluster, published kubeconfig or webhook of ours is left, `main` has no new commit, and `~/.kube/config` is unchanged.

**"Empty host"** means: a fresh clone of the repository made by the run; a sandbox `HOME`; a `PATH` with no repository tools (the pinned tools are the ones the clone installs); no experiment cluster; `girus` not running. **Kept and stated**: Linux, Docker, git, Python, curl (and for push a logged-in `gh`, to dispatch); Docker's cached copy of the kind node image (every other image is pulled into the new cluster); and for push the registered self-hosted runner and the GitHub Environments and settings, which are done once per host or repository (registering needs `sudo`).

**The baseline** (one check, the same code for the three treatments): every Deployment, StatefulSet and DaemonSet has all replicas ready; the GatewayClass is Accepted, the Gateway Programmed, the certificate and issuers Ready, every HTTPRoute Accepted; each application answers `/health` over HTTPS with the local CA; Prometheus scrapes the applications; `kubectl top` works.

### User Story 2 - The matrix, generated from committed results (Priority: P1)
`validation/matrix.md` shows for every cell: the expectation and its source, the observed outcome class, the manual actions, the false-success flag, whether expected and observed agree (with a reason where they do not), the evidence directory and the commits the cell ran at.

**Independent Test**: the generator fails when a cell has no result, two results, or no judgement; and when the committed file differs from what it generates.

### User Story 3 - The defects register (Priority: P2)
`specs/013-validation-matrix-and-parity/defects.md` lists every finding of both baselines (`L-01` to `L-29`, `P-01` to `P-26`) once, as **closed** (with the evidence), **accepted** (with the reason and the thesis threat it becomes) or **carried** (to a named spec or issue).

**Independent Test**: a check fails on a missing or duplicate finding, an unknown status, a closed finding whose evidence path does not exist, an accepted one without a threat, a carried one without a spec or issue.

## Requirements
- **FR-001**: The steps of a treatment MUST be the documented commands of its repository, run as they are; a step that needs a change is a defect, fixed in a pull request, after which the cell is run again from `main`.
- **FR-002**: `steps.csv` MUST hold one row per step (number, actor, command, start, end, seconds, exit code). One-time steps that are not executed again MUST be listed apart and never added to the measured time.
- **FR-003**: No password, host name, user name or home path MUST be in the evidence; the Grafana password MUST be searched for in every evidence file at the end of each run.
- **FR-004**: The safety rules of FR-002 and FR-007 of spec 013 apply unchanged.
- **FR-005**: Evidence as planned in `plan.md`, from a clean committed tree.

## Success Criteria
- **SC-001**: The three `bootstrap` runs reach the baseline, or the reason they do not is recorded as a finding.
- **SC-002**: Every cell of the matrix has a committed result and a judgement (SC-001 of spec 013).
- **SC-003**: The register has no baseline finding without a status; `parity-check` is green in both directions; #15 can be closed.

## Out of scope
- Running the other cells again; repetitions, randomised order, resource overhead (spec 010); statistics and figures (011); thesis text.
- `qa` and `prod` in `bootstrap` (one environment fits the host; their bootstrap was tested per layer in specs 002 to 008).
- A run with an empty Docker image cache (it would delete the owner's images); stated as a limitation.
