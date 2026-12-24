# Hosted CI of pull request #90 (spec 013e, evidence E8)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the runs on the head of the pull request when it was merged (`adc1cd7`: the head with the evidence and `main` merged in). Collected on 2026-12-24 with `scripts/evidence/collect-ci-run.sh`.

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events, with the log of the job (`job.log`) | success |
| `experiments-checks/` | Experiment runner checks, with `job.log` | success |
| `quality-gates/` | Quality gates | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/`, `argocd-detection/` | the workflows of the earlier specs | success |
| `push-62-quality-gates/`, `push-62-cd-checks/` | push repository, pull request #62 (the shared files and the collector), head `f7b7ee5` | success |
| `push-63-quality-gates/` | push repository, pull request #63 (the evidence of the events tests), head `bab7042` | success |

All were successful at the first attempt. The logs of the other jobs are not kept.
