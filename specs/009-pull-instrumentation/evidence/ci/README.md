# Hosted CI of pull request #75 (spec 009)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the seven workflows that ran on the pull request, all on commit `9ccfef9` (the last commit with code or test changes; the evidence commit that follows changes only `specs/**`):

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (new in this spec: the collector's tests and self-test, the static checks and their self-test), with the log of the job `job.log` (read through the API) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`; it runs the new test of `collect-ci-run.sh`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel: it took 17 min 11 s here and 22 min 43 s on the previous commit of this pull request, and it failed in three of four runs of pull request #73 (cloudflare/cloudflared#1835; `../../008-platform-and-monitoring/evidence/ci/argocd-detection/job.log`) | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the passing jobs are not kept.
