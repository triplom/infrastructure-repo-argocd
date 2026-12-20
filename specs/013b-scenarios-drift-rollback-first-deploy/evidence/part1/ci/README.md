# Hosted CI of pull request #80 (spec 013b, part 1)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `8712b13` (the head with the evidence of `part1/`; the code and the tests are those of `bc437e1`, the manifest commit of the evidence).

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (the events tests, the collector's tests and the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks/` | Experiment runner checks (the runner is unchanged; its tests run against the extended schema) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel; intermittent, see issue #74 | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the other jobs are not kept.
