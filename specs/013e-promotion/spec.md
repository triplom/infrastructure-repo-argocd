# Feature Specification: The scenario `promotion` (dev to qa) in push, pull-polling and pull-webhook

**Feature Branch**: `013e-promotion` (pull repository) and `013e-shared-events` (push repository: the shared events rule and the collector of the promotion run); one pull request in each, merged together

**Created**: 2026-12-23

**Status**: Draft (adds to the approved design of spec 013: `../013-validation-matrix-and-parity/`; follows 013a to 013d, merged). The gate of the matrix (`bootstrap`, the whole matrix from an empty host, `defects.md`, the host record) is **not** in this spec: it is sub-spec 013f (decision e0 of `plan.md`).

**Input**: Issues triplom/infrastructure-repo-argocd#89 (sub-spec e of six of #15) and triplom/infrastructure-repo#61 (counterpart); `docs/validation-matrix.md` (the row `promotion`); `docs/promotion.md` (pull), `docs/cd.md` (push), `docs/research-design.md` §5; the runner of 013a to 013d (`experiments/`).

**Milestone**: M2 Validation gate | **Depends on**: 013a, 013b, 013c, 013d, specs 005 (push promotion) and 007 (pull promotion) | **Counterpart**: yes (the shared events rule, and the collector of the run of `promote-apps.yaml`, which is a push file)

## Facts that shape this spec (checked on 2026-12-23)
- **Push** promotes with ONE job (`.github/workflows/promote-apps.yaml`, `scripts/cd/promote-apply.sh`): the Environment of the target is the gate (`qa`: `main` only, no reviewer; `prod`: `main` only and the owner), then the job copies the tags of the source overlays to the target overlays (`scripts/promote/promote.py`, shared), **commits to `main`** (author `github-actions[bot]`), pushes, applies that commit to the target cluster on the self-hosted runner and waits for the rollouts. Its log has the lines `PUSHED <sha>`, `COMMIT <sha>`, `TARGET <env> ...`, `APPLIED <app> ...`, `ROLLOUT ok ...`, `RESULT ok ...`; the API gives the job's start and end, but not the steps inside (all of it is one step).
- **Pull** promotes with a pull request (`.github/workflows/promote.yaml`, `scripts/promote/open-pr.sh`): the workflow (dispatch: source, target, applications, `base_branch`) opens a pull request `promote/<to>-<apps>-<run>` that changes the target overlay only; a person merges it; ArgoCD, which follows the base branch, applies it. A workflow can open a pull request only while the repository setting "workflows may create pull requests" is ON; it is OFF (`gh api repos/.../actions/permissions/workflow`: `can_approve_pull_request_reviews: false`). The pull requests opened by the workflow token get `pull_request` runs that end as failed runs without a job (spec 007, observed).
- **The baseline has nothing to promote**: `dev`, `qa` and `prod` hold the same tags on `main` (checked on 2026-12-23), so `promote.py` says "nothing to promote". A promotion scenario needs a lagging target: spec 007's live test (`argocd/tests/promotion.sh`) starts `qa` on an older immutable tag of `app2` (`sha-9422a87`), on a throw-away base branch, and passes `open-pr.sh`, a merge and ArgoCD's convergence on three clusters.
- **A push to `main` with a changed overlay** starts, in the pull repository, `argocd-root` (a 40-minute acceptance test), `promotion-checks` and `quality-gates`; in the push repository `cd-checks` and `quality-gates` (the stub test of `apply-env.sh` counts applications, not overlays: a changed qa tag does not break it). A push to another branch starts none of them (all push triggers are `branches: [main]`), as in 013d.
- **The runner is `dev` everywhere**: the kubeconfig `dev-cluster.kubeconfig`, `teardown-kind.sh dev`, the namespaces and Applications `<app>-dev`, `--env dev` of the collectors, the push job `Apply to dev`, the overlay in `gitops.py` and the defaults of `observe.py` and `sampler.py` (about sixty places in six modules). `kind/setup-kind.sh`, `argocd/bootstrap.sh`, `argocd/root.sh`, `apply-env.sh` and `publish-kubeconfigs.sh` already take `qa`.
- `scripts/events/push_events.py` is bound to `deploy-apps.yaml` (three jobs: build, tag, apply); a run of `promote-apps.yaml` has one job whose name is built from its inputs, so the collector does not read it today. `events.py` has no chain named `promotion`; an unknown scenario is validated as the default change chain, which a promotion does not have.

## User Scenarios & Testing

### User Story 1 - The runner can work on another environment than `dev` (Priority: P1)
A scenario can name the environment it runs against; `dev` stays the default and nothing of the earlier scenarios changes.

**Independent Test**: the whole runner suite passes unchanged (default `dev`); a scenario run with fakes against `qa` names `qa` in every command, kubeconfig, namespace, Application and event it produces, and not once `dev`; a static check fails when a module of the runner names `dev` outside the one constant.

**Acceptance Scenarios**:
1. **Given** a driver and a context for `qa`, **when** the environment is brought up, observed, collected and removed, **then** every call names `qa-cluster`, `<app>-qa`, `--env qa` and the published kubeconfig of `qa`.
2. **Given** the scenarios of 013a to 013d, **when** they run with the default, **then** their commands, checks and results are byte-identical to before (the existing tests).

### User Story 2 - `promotion`: dev to qa through the real mechanism of each treatment (Priority: P1)
**The scenario**: the target environment is brought up with the delivery mechanism and its `app2` one release behind (the preparation: a commit that sets the `qa` tag of `app2` to an older immutable tag, not measured); the stimulus is the promotion of `dev` to `qa` (all applications) by what each treatment offers: push dispatches `promote-apps.yaml` (one manual action); pull dispatches `promote.yaml` on a throw-away base branch, and the runner merges the pull request that the workflow opens as soon as it appears (two manual actions); the cell ends when `app2` runs the `dev` tag in `qa`, ready, and the other applications did not move.

**Independent Test**: the scenario is run with fake commands (a cluster that converges; one in which the promotion changes nothing; one in which the pull request is never opened); the promotion commit changes exactly one file and two lines; the preparation commit is not part of the measured interval; `main` (push) or the base branch (pull) holds, at the end, the tree it held before the preparation.

**Acceptance Scenarios**:
1. **Given** the lagging baseline, **when** the promotion is done, **then** `promote.py` finds exactly one change, the target overlay of `app2`, and nothing else changes in Git.
2. **Given** the end of the run, **then** the tree equals the tree before the preparation (the promotion undid it: nothing to revert), no cluster, published kubeconfig, webhook or branch of ours is left, the repository setting is as before, and `~/.kube/config` is unchanged.

### User Story 3 - The events and the cells (Priority: P1)
The chain of `promotion` is validated in both repositories; the push collector reads a run of `promote-apps.yaml`; three cells are run for real once and read as a comparison of the promotion in the two mechanisms.

**Acceptance Scenarios**:
1. **Given** the real events of a push promotion and a pull promotion, **then** `events.py validate --complete --scenario promotion` accepts them, and rejects a sequence in which `all_ready` precedes `apply_finished`.
2. **Given** the three cells, **then** a table shows, per treatment, the intervals (request to merge or commit, to detection, to apply, to Ready), the manual actions, and the files and lines of the promotion commit.

## Requirements

### Functional Requirements
- **FR-001**: The runner MUST take the environment from the context (`dev` by default; `promotion` runs on `qa`): every name derived from it (cluster, kubeconfig, namespace, Application, overlay, job, `--env`) comes from one place; a static check fails on a `dev` literal elsewhere in the modules that name it; the existing tests pass unchanged.
- **FR-002**: `promotion` MUST be in `experiments/matrix.json` (the parameters: the lagging application and its older tag, the limit for the promotion to be Ready), `docs/validation-matrix.md` (generated) and the registry; the baseline MUST be checked before the stimulus (the older tag exists in GHCR, differs from the `dev` tag, and `promote.py --dry-run` plans exactly one change).
- **FR-003**: The preparation commit MUST change only the `qa` overlay of the lagging application, go to `main` (push) or to a throw-away base branch `promo-<run id>` (pull: `main` is never touched), and never contain the skip-ci marker; the stimulus MUST be the real workflow of the treatment (`promote-apps.yaml`, `promote.yaml`), not the script run by hand.
- **FR-004**: The pull stimulus MUST merge the pull request of the workflow as the person's second action (recorded in `manual_actions`), only a pull request whose head is a branch `promote/qa-*` of the run and whose base is the base branch of the run; nothing else is merged, closed or deleted except the base branch and the promotion branch of the run.
- **FR-005**: The repository setting "workflows may create pull requests" MUST be switched ON only for the pull cells, by one small script with `--status`, `--on` and `--off`, its state recorded before and after (`settings-before.json`, `settings-after.json`) and restored by the abort path; it needs the owner's go-ahead (decision e4).
- **FR-006**: `scripts/events/events.py` and `docs/events.md` MUST give `promotion` a chain (the chain of `first-deploy` with the pair that only push does not respect, `manifest_committed`, `change_detected`, exempt in push only), identically in both repositories; `push_events.py` MUST read a run of `promote-apps.yaml` (`change_detected` = the job starts, `manifest_committed` = the `PUSHED` line, `apply_started` = the `TARGET` line, `apply_finished` per application = the last `APPLIED` line), the pull collector the merge (`manifest_committed` = the pull request's `merged_at`) and the Application of `qa`; all with tests and deliberate defects.
- **FR-007**: `cell_tables.py` MUST tabulate the promotion cells (intervals with the uncertainty of the clock offset and of the sources, manual actions, files and lines) from the raw files, with tests written first.
- **FR-008**: The baseline of the cells MUST be checked before any real run (E3) in a copy of each repository and a throw-away `qa-cluster`: the lagging overlay renders and passes the gates and static checks, the push apply deploys it, `promote.py --dry-run` plans exactly one change, and the push apply of the promoted overlay converges.
- **FR-009**: Everything of the earlier sub-specs holds: `--github` required, explicit kubeconfig files, loopback API servers, no `use-context`, a quiet host, one cluster at a time, evidence per `docs/evidence.md` planned first, the owner's go-ahead for the list of real runs.

### Key Entities
Promotion (source, target, applications), the lagging baseline (the `qa` tag of `app2` one release behind), the preparation commit, the promotion commit (`promote(all): dev -> qa (...)`), the base branch of the run (`promo-<run id>`, pull), the promotion pull request, the environment of a context.

## Success Criteria
- **SC-001**: Three cells (`promotion` in `push`, `pull-polling`, `pull-webhook`) have been run for real with every check passing; the class of each (`needs-action`: a person acts) is explained by its fields.
- **SC-002**: A table gives, per treatment, the intervals of the promotion from the raw data; the expectations of the matrix for the row are observed or corrected.
- **SC-003**: After every run the tree is the one before the preparation, no cluster, kubeconfig, webhook, branch or open pull request of ours is left, the repository setting is as before, and the user's kubeconfig is unchanged.
- **SC-004**: Every new rule has a test with a deliberate defect that it catches, in hosted CI before any real run; `parity-check --other` is identical after both merges.

## Out of scope
- **The promotion to `prod`** (the owner's approval of the Environment or the code-owner review is a human act: the time of the cell would be the time of a person). The gates are demonstrated by the evidence of specs 005 and 007; a re-demonstration needs the owner and is decided in plan.md (e7).
- `bootstrap`, the whole matrix from an empty host, `validation/matrix.md`, `defects.md`, the host record (013f); the repetition and the statistics (specs 010, 011); the CPU and memory overhead (spec 010).
- A promotion of several releases at once, a promotion that fails (a missing tag is refused by `promote.py`: its tests exist), and `promotion` on `dev`'s own cluster.
