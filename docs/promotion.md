# Promotion by pull request (spec 007)

Promotion moves a release from one environment to the next: `dev` to `qa`, `qa` to `prod`. In the pull scenario it is **a pull request that changes the target overlay and nothing else**; ArgoCD, which follows the base branch, applies it after the merge. CI never holds a cluster credential and never calls a cluster.

## What a promotion is
`scripts/promote/promote.py` (a file shared with the push repository: the push scenario promotes the same way) copies, for every image of the selected applications, the tag found in `apps/<app>/overlays/<from>/kustomization.yaml` to the same image in `apps/<app>/overlays/<to>/kustomization.yaml`:

```bash
scripts/promote/promote.py --from dev --to qa --all            # or --app app1 --app app2
scripts/promote/promote.py --from qa  --to prod --all --verify-registry --dry-run
```

- Only the `newTag:` values of the target overlay change, quotes and comments kept; a second run changes nothing.
- Only `dev` to `qa` and `qa` to `prod`: no skipping, no going back.
- The source tag must be immutable: `sha-<7 lowercase hex>` (the content-addressed tags of spec 003). `latest`, branch tags and digests are refused.
- `--verify-registry` asks GHCR (anonymously: the images are public) that every promoted tag exists.
- Nothing is written unless every check passed; exit 0 (promoted, or nothing to promote), 1 (a check against the registry failed or could not be made), 2 (usage or refusal).
- Tested by `scripts/promote/tests/test_promote.py` (cases and a self-test that mutates the script); the static checks keep every `newTag` of every overlay promotable.

## The pull request
`.github/workflows/promote.yaml` is started by hand (`workflow_dispatch`: source, target, applications, base branch). It runs on a GitHub-hosted runner with the **workflow token** and calls `scripts/promote/open-pr.sh`, which runs `promote.py`, commits only the promoted overlays on a branch `promote/<to>-<apps>-<run>` (never the base branch), pushes that branch and opens the pull request. Nothing to promote: no branch, no pull request. The workflow has no kubeconfig, no ArgoCD CLI, no secret other than its own token, no `|| true`, no `[skip ci]`, and passes its inputs to the script through the environment, never through the script text (the static checks enforce each).

Limits: a pull request opened with the workflow token does **not** start the pull-request workflows (a rule of GitHub), so the quality gates do not run on it; the checks of `promote.py` and the review are its checks. The base branch is an input (default `main`) so that tests run against a throw-away branch and never touch `main`.

## The review gate for production
- `.github/CODEOWNERS` names the owner of `apps/*/overlays/prod/`. With branch protection that requires code-owner review, a pull request that touches a production overlay **cannot be merged without the owner's approval**; one that only touches `qa` needs none.
- The pull requests of the workflow are authored by `github-actions[bot]`, so the owner can approve them (GitHub does not let an author approve their own pull request). A change to a production overlay authored by the owner needs an administrator override, which the protection leaves possible (`enforce_admins` off).
- **The trade-off of the workflow token.** A workflow can open a pull request only if the repository setting "Allow GitHub Actions to create and approve pull requests" is on, which spec 004's hardening had switched off, and the same setting lets a workflow *approve* a pull request. The gate therefore is not "an approval" but **a code owner's approval**: a bot is not a code owner, so its approval does not satisfy the requirement. Rejected alternatives and the reasoning: [decisions/007-promotion-pull-request.md](decisions/007-promotion-pull-request.md).
- `scripts/promote/protect.sh --repo OWNER/NAME --branch BRANCH --status|--apply --yes|--revert --yes` reads, applies and reverts these settings (branch protection, the workflow permission, the labels) and writes the state before and after. Applying changes the settings of a public repository: it needs `--yes` and the owner's decision.
- **Which branch is protected is the owner's decision, not this spec's.** A protection that requires pull requests also stops the direct commit of new dev tags by `ci-pipeline.yaml` (spec 003: a workflow token cannot push to such a branch), unless that workflow may bypass it. The evidence of the gate therefore uses a protected throw-away branch as the base branch of the promotion workflow (`base_branch` input); whether `main` gets the same protection is decided afterwards, with this limit in view. Without protection on the base branch the workflow still opens the pull request, but nothing forces a review.

## After the merge
ArgoCD notices the change by polling (variant A of [detection.md](detection.md): minutes) or by a webhook (seconds), applies it, and the target cluster runs the promoted image; the other environments do not move. `argocd/tests/promotion.sh` shows it on three throw-away clusters whose roots follow a throw-away base branch.
