# Hosted CI of pull request #81 (spec 013b, part 2)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `e4da683` (the head with the evidence of `part2/` and `real/`). The code and the tests are those of `5b6fcdf`, the manifest commit of the evidence of the tests; the eleven real runs are of `e1c6199` (the `env-manifest.json` of each cell); the commits between them change the figure generator, comments and documents (see the pull request).

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (the events tests, the collector's tests and the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks/` | Experiment runner checks (the runner's tests, their self-test and the static checks), with `job.log` | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel; intermittent, see issue #74 | success |

`../ci-push/` holds the two workflows of the counterpart pull request in the push repository (triplom/infrastructure-repo#55, shared event files only) on its head `e8e6f54`: `cd-checks/` (CD checks) and `quality-gates/` (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`), both success.

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the other jobs are not kept.
