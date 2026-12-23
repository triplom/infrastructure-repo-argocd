# Hosted CI of pull request #88 (spec 013d)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the eight workflows that ran on the pull request, all on commit `8e1f05a` (the head with the evidence of `part1/`, `part2/` and `real/` and the documents of the finding about `CD checks` of the push repository). The code and the tests are those of `64c26bf`, the manifest commit of the evidence; the commits after it are documents only.

| Directory | Workflow | Conclusion |
|---|---|---|
| `events-checks/` | ArgoCD timing events (the events tests, the collector's tests and the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `experiments-checks/` | Experiment runner checks (the runner's tests, their self-test and the static checks), with `job.log` | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |
| `platform-checks/`, `promotion-checks/`, `argocd-bootstrap/`, `argocd-root/` | the workflows of the earlier specs | success |
| `argocd-detection/` | ArgoCD change detection (spec 006) | success, **at the second attempt of the job** |

**`argocd-detection` failed once on each of two heads and passed when the failed job was run again**, which `run.json` records as the final state of the run. On `67a2d65` the Cloudflare quick tunnel did not resolve within 720 s (`Could not resolve host`: the known delay of free quick tunnels, issue #74). On `8e1f05a` one check of the stub test `argocd/tests/detection_stub_test.sh` failed (`webhook: the polling interval is set to the fallback and the jitter kept at the default (applied through standard input)`); neither the script nor the thing it tests is changed by this pull request, the same test passed on the earlier head and on `main`, and it passed five times out of five on the host; the cause is not found and is said here, not explained away.

The counterpart pull request in the push repository (triplom/infrastructure-repo#60, branch `013d-shared-events`) ran `CD checks` and `Quality gates` on its head `a729361` (the head with the evidence), both success; its evidence is in `specs/013d-shared-events/evidence/ci/` of that repository.

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`). The logs of the other jobs are not kept.
