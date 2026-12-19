# Hosted CI of pull request #77 (spec 013a)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `46a39bb` (the last commit with code or test changes; the evidence commit that follows changes only files of this directory).

| Directory | Workflow | Conclusion |
|---|---|---|
| `experiments-checks/` | Experiment runner checks (new in this spec: the runner's tests and self-test, the matrix check, the static checks and their self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks-bb2ba3e/` | the same workflow on the previous commit, `bb2ba3e`, with the log of the job | **failure**: `--self-test` refused to apply a deliberate defect whose pattern named a line that the same commit had changed (`cannot apply the defect 'the known cause is given for a value that is within'`). The code was right; the test of the test was stale. The next commit fixed the pattern (the local self-test had reported the same refusal, and the evidence run that showed it was repeated). |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `events-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel; intermittent, see issue #74 | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the passing jobs are not kept, except that of the new workflow.
