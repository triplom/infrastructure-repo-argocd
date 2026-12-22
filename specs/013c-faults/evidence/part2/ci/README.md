# Hosted CI of pull request #84 (spec 013c, part 2)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `dd95969` (the head with the evidence of `part1/`, `part2/` and `real/`). The code and the tests are those of `f4c8600`, the manifest commit of the evidence of `part1/` and `part2/`; the cells of `real/` ran at `fa211d3` (`part2/figure-map.md`). Everything after `f4c8600` is documentation.

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (the events tests, the collector's tests and the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks/` | Experiment runner checks (the runner's tests, their self-test and the static checks), with `job.log` | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006), which needs a Cloudflare quick tunnel; intermittent, see issue #74 | success |

The counterpart pull request in the push repository (triplom/infrastructure-repo#58, branch `013c-part2-control-plane`) ran `CD checks` and `Quality gates` on its head `777c44e`, both success (`gh run list --repo triplom/infrastructure-repo --branch 013c-part2-control-plane`); its own evidence is in its `specs/013c-faults/evidence/part2/`.

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the other jobs are not kept.
