# Hosted CI of spec 013f (evidence E8)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor), collected on 2026-12-24 with `scripts/evidence/collect-ci-run.sh`.

The workflows of pull request #97 ran on `7ce2990`, which holds all the code of 013f (the commits after it add evidence and documents only). The real runs were made at `a321f16`, whose checks were also all green; what changed between the two is the matrix, the findings and the evidence scripts, none of which a run of `bootstrap` executes.

| Directory | Workflow or pull request | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events, with the log of the job (`job.log`) | success |
| `experiments-checks/` | Experiment runner checks, with `job.log` | success |
| `quality-gates/`, `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the other workflows of #97 | success |
| `argocd-detection/` | ArgoCD change detection | success **at the second attempt** (below) |
| `pull-99-*`, `pull-100-quality-gates/` | #99 (leftovers removed) and #100 (`docs/bootstrap.md`) | success |
| `push-65-quality-gates/`, `push-67-*` | push repository, #65 (`docs/bootstrap.md`) and #67 (leftovers removed) | success |

**`argocd-detection` failed at the first attempt** (`attempt-1-job.log`): `argocd/bootstrap.sh installs ArgoCD` failed, 39 of 40 checks passed, and the test does not print the log of that script. 013f changes nothing the job runs under `argocd/` but the static checks. The same was seen once on #90 (013e). The cause is not known: issue #101.
