# Decision 007: promotion is a pull request opened by the workflow token, with a code-owner gate for production

**Status**: accepted (2026-12-11, proposed in spec 007; the owner reviews it with the PR) | **Spec**: `specs/007-pr-based-promotion/`

## Context
Promotion has to be reviewable, must not need a cluster credential in CI, and must put a review where the risk is (production). The legacy workflow committed straight to `main` with `[skip ci]`, used a personal token, downloaded the `latest` ArgoCD CLI, decoded a kubeconfig secret and masked its failures with `|| true`.

## Options
| | Option | For | Against |
|---|---|---|---|
| A | **A direct commit to `main`** (the legacy behaviour) | Simplest | No review, no record of intent, nothing stops a bad tag; `[skip ci]` hides it from CI |
| B | **A pull request opened by a stored personal token** | CI runs on the pull request; the author is a person | A long-lived credential to store and rotate (principle V); it can do anything the person can |
| C | **A pull request opened by the workflow token + a code-owner review for `apps/*/overlays/prod/`** (chosen) | No stored secret; the token is short-lived and limited to `contents: write` and `pull-requests: write`; the pull request is authored by the bot, so the owner can approve it; the gate is in the repository, not in a script | Needs the setting "workflows may create pull requests", which also lets a workflow approve one (mitigated: only a *code owner's* approval counts, a bot is not one); the pull_request workflow runs of a pull request that the workflow token opened end as failures without a single job (observed on the real runs), so no CI result is attached to it and it shows red checks; a person can start them again |
| D | **A GitHub App** | Fine-grained, can trigger CI | More machinery (an app, its key as a secret) than the thesis needs |

## Decision
Option C: `promote.yaml` (workflow token only) opens the pull request, `scripts/promote/promote.py` does the checks (order, immutable tags, registry), `.github/CODEOWNERS` plus branch protection (`scripts/promote/protect.sh`) make production need the owner's approval. The settings are applied only with the owner's decision and are recorded before and after.

## Consequences
- The pull requests of the workflow are not tested by the pull-request workflows: GitHub creates their runs but they end as failures without running a job, unless a person starts them again (observed: attempt 2, started by the owner, ran normally). No rule here requires those checks, so the merge is not blocked, but the pull request shows red checks and the merge state UNSTABLE. The checks of `promote.py` run inside the workflow, and the static checks keep the overlays promotable; this is a limit, stated in `docs/promotion.md` and Chapter 6.
- An owner-authored change to a production overlay cannot be approved by its author: it needs an administrator override (`enforce_admins` is off on purpose).
- With the setting on, any workflow with `pull-requests: write` could approve a pull request that does not touch a code-owned path; the repository has no such requirement elsewhere, and the permissions of every workflow are declared and minimal (constitution V).
- Protecting `main` (a pull request required for every change) would also stop the direct commit of new dev tags by `ci-pipeline.yaml`. **The owner decided (2026-12-11) that `main` stays unprotected**, so that automation keeps working. The gate is therefore built and demonstrated on a protected throw-away base branch, but not enforced on `main`: a production promotion pull request is reviewed there by convention only. This is a stated limit (Chapter 6, threats to validity). The alternative that would enforce it, a bypass for the dev-tag commit, would weaken the gate for every workflow that may push.
- Revisit if the experiment needs CI on promotion pull requests (then option D or B).
