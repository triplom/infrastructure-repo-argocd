# Hosted CI of pull request #83 (spec 013c, part 1)

**Part 1 as merged.** This is the hosted CI of pull request #83 at the commit named below; the code of `../` has changed since (`fba6789`), and the hosted CI of the final code is `../../part2/ci/`.

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `5f33db8` (the head with the evidence of `../`; the code and the tests are those of `d876695` and `3cb8f32`; the evidence of `../` was generated from the clean tree of `3cb8f32`, which `../env-manifest.json` names, and the commits after it change only the spec documents and the evidence).

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (the events tests, the collector's tests and the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks/` | Experiment runner checks (the runner is unchanged; its tests run against the extended schema), with the log of the job `job.log` | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel; intermittent, see issue #74 | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the other jobs are not kept.
