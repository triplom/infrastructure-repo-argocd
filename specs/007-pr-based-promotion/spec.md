# Feature Specification: Promotion by pull request (pull scenario)

**Feature Branch**: `007-pr-based-promotion`

**Created**: 2026-12-11

**Status**: Implemented and merged (PR #56); the real-workflow and review-gate evidence is in `evidence/gate/` (branch `007-gate-evidence`) (owner decision 2026-12-11: `main` stays unprotected so that `ci-pipeline.yaml` keeps committing dev tags; the review gate is built and demonstrated on a protected throw-away branch, not enforced on `main`)

**Input**: Issue triplom/infrastructure-repo-argocd#9; baseline findings L-03 and L-04; constitution III (environment promotion is a Git change, commit or pull request, in both scenarios) and the principle that CI never holds cluster credentials; owner rule: every deployment, test and metric needs evidence (`docs/evidence.md`), planned before implementing.

**Milestone**: M1 Artefacts | **Depends on**: 003 (images, immutable tags), 005 (the root that follows a branch), 006 (detection, for the measurement of the live test) | **Counterpart**: the push scenario promotes the same way (spec 005 of the push repository reuses `scripts/promote/promote.py`, a shared file); only what happens after the merge differs (a pipeline applies, instead of ArgoCD pulling)

## Facts that shape this spec (checked on 2026-12-11)
- The overlays of the three environments are already consistent: spec 003 removed the divergence the baseline recorded (`prod` on `main-dcdaf90`); every overlay names an immutable `sha-<7 hex>` tag. What is missing is the **mechanism** that keeps it so.
- `.github/workflows/promote-apps.yaml` is the legacy mechanism: it **commits straight to `main`** with `[skip ci]`, can be triggered by another workflow, uses `secrets.PAT`, downloads the **`latest` argocd CLI**, decodes a **`KUBECONFIG` secret**, calls `kubectl config use-context` and ends most steps with `|| true`. It contradicts the pull premise (CI never holds cluster credentials) and the constitution in six places (baseline L-03, L-04, L-05, L-16).
- `main` has **no branch protection and no CODEOWNERS**; the repository's one ruleset ("one") has an empty reference filter and applies to nothing. The default workflow token is read-only and **workflows may not create or approve pull requests** (set by spec 004's hardening); a workflow can open a pull request only if that setting is switched on, and the same setting also lets a workflow approve one.
- Older images of `app2` (`sha-91379bf`, `sha-9422a87`, built in 2025) still answer `/health` with 200: they are a genuine "previous release" for a promotion test, without building anything.
- A workflow can be dispatched by hand only once its file is on the default branch: the real workflow is exercised after the merge (an evidence PR, as in specs 003b and 004).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Promotion is a pull request that changes only the target overlay (Priority: P1)

As the maintainer, I want to promote `dev` to `qa`, and `qa` to `prod`, by a pull request that copies the source environment's image tags to the target overlay and touches nothing else, so that what runs in an environment is always something that was reviewed in the previous one.

**Independent Test**: on a copy of the repository promote `dev` to `qa`: exactly the `newTag` lines of `apps/<app>/overlays/qa/kustomization.yaml` change, to the tags of `dev`; run again: nothing changes.

**Acceptance Scenarios**:
1. **Given** `dev` has newer tags than `qa`, **When** `scripts/promote/promote.py --from dev --to qa` runs, **Then** each image of each selected application in the `qa` overlay gets the tag it has in the `dev` overlay, no other line of any file changes, and a second run reports nothing to promote.
2. **When** the order is not `dev` to `qa` or `qa` to `prod` (a skip, a step back, the same environment), **Then** it exits 2 before changing anything.
3. **When** a source tag is not an immutable `sha-<7 hex>` tag (`latest`, `main-abc1234`, a branch name), **Then** it exits 2 naming the image and the tag.
4. **When** `--verify-registry` is given and a tag does not exist in GHCR, **Then** it exits 1 naming it.

### User Story 2 - The workflow opens the pull request and holds no credential (Priority: P1)

As the maintainer, I want `promote.yaml` to open the pull request from a branch with the promoted tags, so that the promotion is reviewable, and I want it to need neither a kubeconfig nor the ArgoCD CLI nor any secret beyond the workflow's own token.

**Acceptance Scenarios**:
1. **Given** the workflow file, **Then** it runs on a hosted runner, declares `permissions` of `contents: write` and `pull-requests: write` only, never pushes to the base branch, has no `KUBECONFIG`, no `argocd`, no `use-context`, no `|| true`, no `[skip ci]`, pins its actions by commit and never puts an input in a script (inputs reach the script through the environment).
2. **When** dispatched, **Then** it creates a branch `promote/<to>-<apps>-<run>` from the base branch, commits only `apps/*/overlays/<to>/`, opens a pull request to the base branch (labels `promotion`, `env:<to>`) and prints its URL; when there is nothing to promote it opens none and says so.

### User Story 3 - Production needs a review (Priority: P1)

As the owner, I want a promotion that touches a production overlay to be unmergeable without my approval, and a promotion to `qa` to need none, so that the gate is where the risk is.

**Acceptance Scenarios**:
1. **Given** a CODEOWNERS entry for `apps/*/overlays/prod/` and branch protection that requires code-owner review, **When** the workflow's pull request for `prod` is opened, **Then** GitHub reports the review as required and the merge as blocked; after the owner approves it can be merged; a pull request to `qa` is mergeable at once.
2. **Given** the setting that lets workflows create pull requests also lets them approve, **Then** an approval by `github-actions[bot]` does not satisfy the code-owner requirement. *(Not tested: it would need a second workflow that approves; it follows from CODEOWNERS naming a user. Stated as a design property.)*

### User Story 4 - ArgoCD converges after each merge, and the tags stay consistent (Priority: P1)

As the experimenter, I want to see that after the merge of a promotion the cluster of the target environment runs the promoted image, that the others did not move, and that after `dev` to `qa` to `prod` the three overlays and the three running images agree.

**Independent Test**: on throw-away clusters, with the roots following a throw-away base branch: a baseline where `qa` and `prod` run an older release, promote, merge, wait, read the running image.

**Acceptance Scenarios**:
1. **When** the promotion `dev` to `qa` is merged into the branch the roots follow, **Then** `app2-qa` becomes Synced and Healthy and its Deployment runs the promoted tag; `dev` and `prod` still run theirs; the seconds from the merge to Healthy are recorded (they include ArgoCD's detection by polling).
2. **When** `qa` to `prod` is merged, **Then** the same holds for `prod`; at the end the three overlays and the three running images carry the same tag.
3. **Given** the promoted pull request, **Then** its diff contains exactly the lines of the target overlay and CI of that pull request used no cluster credential.

### User Story 5 - Evidence for the thesis (Priority: P2)

The decision, the semantics, the live sequence, the review gate and the negative tests in the evidence format (`docs/evidence.md`), for Chapter 5 §5.8.7 and §5.9.4 and Appendix B.10.

## Edge Cases
- An application with several images (`php-web-app`: `-fpm`, `-nginx`) is promoted image by image; an image missing in the target overlay is an error, not a silent skip.
- A pull request for `prod` authored by the owner cannot be approved by the owner (GitHub does not allow it): the gate is meant for pull requests authored by the workflow; the owner's own change to a production overlay needs an administrator override, which the protection leaves possible (`enforce_admins` off).
- Promoting twice concurrently creates two branches; the second finds nothing to promote after the first is merged.
- The base branch is an input (default `main`): it is validated against a strict pattern, and exists so that the live test never touches `main`.
- ArgoCD finds the merge by polling (variant A of spec 006): up to several minutes; the live test waits for it on purpose.
- Nothing is merged by any script of this spec without being told to: opening a pull request and merging it are separate steps.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `scripts/promote/promote.py` (a shared file) MUST implement the promotion: `--from`/`--to` only `dev` to `qa` or `qa` to `prod`; applications by name or `--all`; each image of the target overlay gets the source's tag; only `newTag` lines of `apps/<app>/overlays/<to>/kustomization.yaml` change, formatting preserved; tags must match `sha-[0-9a-f]{7}`; an image absent in the target is an error; `--verify-registry` checks GHCR anonymously; `--dry-run`; idempotent; machine-readable `CHANGE` and `RESULT` lines; exit 0 (changed or nothing to do), 1 (a check against the outside failed), 2 (usage or refusal, nothing changed).
- **FR-002**: `scripts/promote/open-pr.sh` MUST create the branch from the base branch, run the promotion, commit only the target overlays with a message that names source, target, applications and tags (never `[skip ci]`), push the branch (never the base), open the pull request with labels (`promotion`, `env:<to>`, created when missing, before anything else is created) and a body that lists the changes and states the review rule, and print its URL; no change means no branch, no pull request and no label; when the pull request cannot be created the pushed branch is removed again and the exit code is 1.
- **FR-003**: `.github/workflows/promote.yaml` MUST replace `promote-apps.yaml` (removed) and satisfy User Story 2.
- **FR-004**: `.github/CODEOWNERS` MUST name the owner for `apps/*/overlays/prod/`; `scripts/promote/protect.sh` MUST read, apply and revert the repository settings the gate needs (branch protection with code-owner review on a named branch; "workflows may create pull requests"), capturing the settings before and after, and MUST refuse to apply without `--yes`.
- **FR-005**: Static checks (with self-test) MUST cover the workflow, the scripts' safety, CODEOWNERS, the overlays' tags and the documents; unit tests (fixtures) MUST cover FR-001 including every refusal; a stub test (a local bare repository as origin, a fake `gh` and a fake registry) MUST cover FR-002 including every failure and refusal; `argocd/tests/promotion.sh` MUST prove User Story 4 on real clusters; a CI job MUST run the static checks and the unit tests.
- **FR-006**: `docs/promotion.md` and the decision records `docs/decisions/007-*.md` (pull request by workflow token with a code-owner gate, rather than a stored token or a direct commit) MUST state the limits and the security trade-off of letting a workflow create pull requests.
- **FR-007**: Evidence per `docs/evidence.md` in `specs/007-pr-based-promotion/evidence/`.

## Success Criteria *(mandatory)*
- **SC-001**: A promotion changes exactly the target overlay's tags to the source's; a repeat changes nothing; every refusal exits 2 with nothing changed (unit tests, tables).
- **SC-002**: The live sequence dev to qa to prod: each target cluster runs the promoted image after the merge, the others did not move, the three overlays and the three running images end equal; seconds from merge to Healthy recorded.
- **SC-003**: The workflow file has none of the forbidden elements (static checks); the real workflow run (after the merge) produces the pull request and nothing else.
- **SC-004**: On a protected throw-away base branch, a production promotion by the workflow is blocked until the owner approves; a `qa` promotion is not (real run, after the merge). On `main` no review is enforced (owner's decision): stated as a limit.
- **SC-005**: Nothing is merged by the tests into `main`; the throw-away base branch and the promotion branches are gone at the end; `~/.kube/config` unchanged.

## Assumptions
- The settings change (workflows may create pull requests; branch protection with code-owner review) needs the owner's go-ahead; it is applied with `protect.sh --yes` and recorded.
- The push scenario's counterpart (the same `promote.py`, then a pipeline that applies) is spec 005 of the push repository; the shared files are copied there by a small pull request, as for the gate runner.
- Automatic promotion on a schedule or after a build is out of scope: promotion is a deliberate act.
