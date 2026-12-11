# Implementation Plan: Promotion by pull request

**Branch**: `007-pr-based-promotion` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

## Summary
A small shared script (`scripts/promote/promote.py`) defines a promotion: copy the image tags of the source overlay to the target overlay and nothing else. A second script (`open-pr.sh`) turns it into a pull request; a hosted-runner workflow (`promote.yaml`) calls that script with the workflow token and no other credential. CODEOWNERS plus branch protection make a production promotion need the owner's review. A live test on throw-away clusters, whose roots follow a throw-away base branch, shows ArgoCD converging after each merge. The legacy `promote-apps.yaml` is removed.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: the semantics of `promote.py` case by case (normal, no-op, several images, only the target overlay changes, every refusal with its exit code) | `scripts/promote/tests/test_promote.py` (JSON result) | Ch. 5 §5.8.7; Appendix B.10 | A promotion is a defined, idempotent, minimal Git change; the refusals protect the order and the tag rule |
| E2 | Table: the live sequence: tags in the three overlays and the image each cluster runs (digest) at the baseline, after `dev` to `qa` and after `qa` to `prod`; seconds from the merge until ArgoCD compared the merge commit (polling) and until Healthy (apply) | `promotion.sh` (`sequence.csv`, `running.csv`) | Ch. 5 §5.9.4; Ch. 6 §6.1.2 | After each merge only the target cluster moves; at the end overlays and running images agree (L-03 closed by a mechanism, not by a one-off fix) |
| E3 | Table: the exact diff of each promotion pull request (files, lines) and who opened it | `gh pr diff`, `prs.json` | Ch. 5 §5.8.7 | Only the target overlay's `newTag` lines change; the pull request is the reviewable artefact |
| E4 | Table: properties of the workflow (permissions, runner, absence of kubeconfig, argocd CLI, use-context, `|| true`, `[skip ci]`, pinned actions, inputs through the environment) | static checks (`checks.tsv`) | Ch. 5 §5.8.7; Ch. 6 threats to validity | CI holds no cluster credential |
| E5 | Table and screenshots (after the merge, on a protected THROW-AWAY base branch; `main` stays unprotected by the owner's decision): the settings before and after (`protect.sh`), a workflow run that fails loudly while the setting is off and leaves nothing behind, and the timeline of a production promotion opened by the real workflow: review required, blocked, approved, merged; a `qa` promotion not blocked | `settings-before/after.json`, `reviews.json`, screenshots | Ch. 5 §5.9.4; Ch. 6 threats to validity | The gate works where it is applied; on `main` it is not applied (stated limit) |
| E6 | Tables: negative tests of the scripts and of the live path (order, tag rule, unknown application, missing image, registry check, no change); stub test of `open-pr.sh` with its self-test (16 cases, 8 defects: nothing left behind when a step fails, every pre-flight refusal) | `checks.tsv`, `raw/stub-test.log`, `raw/stub-selftest.log` | Appendix B.10 | Fail loudly, change nothing |
| E7 | Documents: `docs/promotion.md`, decision records | written | Ch. 5; Ch. 6 threats to validity | Why a pull request by the workflow token with a code-owner gate; the security trade-off |
| E8 | Terminal screenshots of the tests; CI runs | `term_shot.py`, `collect-ci-run.sh` | Appendix B | The tests passing |

## Technical Context
Python 3 (stdlib only: `unittest`, `urllib`, `re`) for `promote.py`; Bash for `open-pr.sh`, `protect.sh` and the live test; `gh` (host and workflow); kubectl 1.32.13; kustomize 5.8.3; ArgoCD v3.4.16. Constraints: loopback clusters only, explicit kubeconfig files, no secret beyond the workflow token, no `latest`, no `|| true`, no `[skip ci]`.

## Constitution Check
I every tag immutable and checked against the registry; II `promote.py` and its tests are shared files (the push scenario promotes the same way), identical in both repositories; III promotion is a pull request, the cluster state follows Git; IV every failure loud, the exit codes explicit; V the workflow has its own token only, no stored secret, nothing secret in Git; VI static checks and unit tests with deliberate drifts first, then the live test; VII every number in the evidence from raw files; VIII overlay names and application names unchanged; IX kubeconfig files only, loopback only, `~/.kube/config` asserted unchanged; the GitHub settings change is bounded, captured and reversible (`protect.sh`). No violations; the one trade-off (a workflow allowed to create pull requests may also approve one) is written in the decision record with its mitigation.

## Design decisions
- **D1 A promotion copies tags, nothing else.** `promote.py` edits only `newTag` lines of the target overlay's `images` entries that match an image of the source overlay; text edit, formatting preserved. Only `dev` to `qa` and `qa` to `prod`. The source tag must be `sha-<7 hex>`; `--verify-registry` asks GHCR (anonymous, the images are public).
- **D2 The pull request is opened by the workflow token** (`pull-requests: write`, `contents: write`, hosted runner), not by a stored personal token and not by a direct commit. This needs the repository setting "workflows may create pull requests", which also lets a workflow approve one: the gate for production is therefore **code-owner review** (CODEOWNERS names the owner for `apps/*/overlays/prod/`; the bot is not a code owner), recorded in `docs/decisions/007-promotion-pull-request.md`. Rejected: a fine-grained personal token as a secret (a long-lived credential to rotate, against principle V); a GitHub App (heavier than the thesis needs); a direct commit (no review, the legacy behaviour).
- **D3 The base branch is a parameter** (default `main`, validated). It lets the live test and the real-workflow evidence run against a throw-away branch with its own protection, so `main` is never touched by a test.
- **D4 The review gate is a repository setting, not code**: `protect.sh` reads, applies (`--yes`) and reverts it, writing the state before and after; the owner's go-ahead is needed to apply it. Without it the workflow still opens the pull request, but nothing forces a review: the static checks cannot see that, the evidence E5 does. **Owner's decision (2026-12-11): `main` is not protected**, because protection would stop `ci-pipeline.yaml` from committing the dev tags; the gate is demonstrated on a throw-away branch.
- **D5 The live test waits for ArgoCD's own detection** (variant A, polling as installed, spec 006): the merge-to-Healthy time includes up to several minutes of detection, on purpose; nothing in the cluster is nudged.
- **D6 The baseline of the live test is a real older release** (`app2:sha-9422a87`, built in 2025, healthy) in `qa` and `prod`, with the current tag in `dev`; no image is built, no tag is invented.
- **D7 Legacy removed**: `promote-apps.yaml` (direct commit, `latest` argocd CLI, kubeconfig secret, `use-context`, `|| true`, `[skip ci]`) is deleted; nothing triggers a promotion automatically.

## Files
```
scripts/promote/{promote.py,open-pr.sh,protect.sh,tests/test_promote.py}   (promote.py and its tests: shared, parity)
.github/workflows/promote.yaml   .github/CODEOWNERS
argocd/tests/{promotion_checks.py (called by static_checks.py),promotion.sh,promotion_evidence_tables.py}
docs/{promotion.md,decisions/007-promotion-pull-request.md}   Makefile   README.md
removed: .github/workflows/promote-apps.yaml
specs/007-pr-based-promotion/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- Switching on "workflows may create pull requests" widens what a workflow may do: bounded by the declared permissions, the code-owner gate and the fact that the workflow runs only when dispatched by someone with write access.
- Branch protection on `main` changes how every pull request is merged (the owner's own pull requests cannot be approved by the owner): `protect.sh` applies it to a named branch, and the owner decides whether `main` gets it.
- The live test takes the time of ArgoCD's polling twice (up to about seven minutes each).
- The real workflow cannot be dispatched before it is on `main`: its evidence follows the merge (an evidence PR).
