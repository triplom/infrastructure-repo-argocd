# Implementation Plan: Timing events of the pull scenario

**Branch**: `009-pull-instrumentation` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

## Summary
A collector for the pull scenario, `scripts/events/argocd_events.py`, writes the events of a change in the schema of push spec 008 from what already exists: the records of the GitHub Actions run of `ci-pipeline.yaml` (build, verification, tag commit), the **watch stream of the ArgoCD Application objects** (the first moment anything names the new revision: detection; the operation's own `startedAt` and `finishedAt`: sync) and the pods (`events.py cluster`, shared). The pipeline and ArgoCD are not touched. A real run (`argocd/tests/real-events-run.sh`) proves a complete, ordered sequence for the polling variant; the webhook variant's real run waits for Cloudflare (cloudflared#1835) and is not simulated. `docs/events.md` gets the exact pull meaning of each event and the corrected statement of what is comparable with the push scenario.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | The vocabulary table (events, meaning in push and pull, source, clock, resolution) with the pull column made exact, and the replacement table of the Appendix D queries | `events.py vocabulary` (generated), `docs/events.md` | Ch. 6 metric definitions; Appendix D | What is measured is defined, in one table for both scenarios; no Prometheus metric is an instrument, and the names of ArgoCD's real metrics are not claimed to measure these intervals |
| E2 | Tables: the cases of `argocd_events_test.py` (GitHub mapping, tag-commit search, watch parsing, first event naming the revision, trigger, operation selection, refusals) and the deliberate defects of the code, each caught | `argocd_events_test.py [--report]`, `--self-test` | Appendix B | The collector is tested without network and without cluster, and a defect in it does not go unnoticed |
| E3 | Table: static checks and their deliberate drifts (the job and step names read, the fields of the Application read, the legacy `thesis-chapter6` rules and `offset 1d` forbidden, parity of the shared files, the names of ArgoCD metrics in documents) | `argocd/tests/events_checks.py`, `argocd/tests/static-checks.sh [--self-test]` | Appendix B | The contract between the collector and the pipeline cannot drift silently; the misleading metrics of v13 cannot return |
| E4 | Table: the clock-offset samples of the real run, before and after (round trip, window of each sample, the intersection) | `events.py clock-offset` (`clock.csv`) | Ch. 6 threats to validity | The two clocks are compared with a measured, bounded offset |
| E5 | The real run, polling variant: `watch.jsonl` (the raw stream), `events.jsonl`, `intervals.csv`, the run record and the job logs of `ci-pipeline` and of the revert, snapshots of the Application before and after, the validation output, the table of the sequence with the uncertainty of each interval | `real-events-run.sh`, `events_tables.py` | Ch. 5 §5.9; Ch. 6 | A change in the pull scenario produces a complete, ordered chain of events, from the records of the real systems |
| E6 | Table: what the real watch showed for the change: the order of the records that name the new revision (operation request or status first), the trigger, the number of records per Application, the arrival of the first record against `operationState.startedAt` | `events_tables.py` from `watch.jsonl` | Ch. 6 §6.x (detection) | The definition of `change_detected` rests on what ArgoCD did, not on an assumption about its internals |
| E7 | Screenshots: the run page of `ci-pipeline` (jobs and durations), anonymous, author hidden; the ArgoCD UI showing the sync of `app1-dev` (the commit author is hidden and the page text checked) | Playwright | Ch. 5 | The pipeline and the Application whose phases are timed |
| E8 | The webhook variant: either its real run in the format of E5, or the record of why it is blocked (the hosted job log of the failed resolution, the issue, the date of the last attempt) | `real-events-run.sh --variant webhook` or the evidence of #74 | Ch. 6 threats to validity | What the webhook measurement depends on, and when it was last possible |
| E9 | CI runs | `collect-ci-run.sh` (fixed to use the API, FR-008) | Appendix B | Hosted CI green |

## Technical Context
Python 3.12 standard library, Bash, `gh` (2.45: no `--slurp`), `kubectl` 1.32 (`get -w --output-watch-events`), `jq`; the clusters of spec 002, ArgoCD v3.4.16 (spec 004), the root and applications of spec 005 (the real run needs the applications and the Gateway API CRDs; the platform and the monitoring are not needed for the events and are not installed, so the measurement is not loaded by them: recorded in the manifest), the variants of spec 006. Loopback clusters only, explicit kubeconfig files, `~/.kube/config` never read or written. The watch runs as an ordinary process of the harness.

## Constitution Check
I the sources and tools are pinned; II the schema, the validator and the documents are identical in both repositories (parity), the collectors are scenario-specific; III nothing of the pipeline or of ArgoCD changes; VI the checks and tests exist before the code; VII evidence for everything, planned above; IX local-only blast radius (explicit kubeconfig, loopback, one cluster); Development Workflow 4: the owner decides what reaches `main` (the real run commits a source change and its revert, and the pipeline's bot commits two tags: owner's go-ahead).

## Design decisions (the owner reviews D1 to D6, `docs/decisions/009-pull-events.md`)
- **D1 Observe from outside, with a watch.** ArgoCD keeps no timestamp for the moment it first sees a revision (`reconciledAt` and `managedFields` are overwritten by later work). The only record is the stream of changes of the Application, so the harness starts a **watch** before the change and the collector reads it afterwards. The watch is a client of the API server like `kubectl get`; it changes nothing in the cluster.
- **D2 `change_detected` is the first record of the stream that names the new revision.** It is the earliest moment at which anything outside the controller can see the revision, and it comes AFTER ArgoCD resolved, rendered and compared it. In the push scenario `change_detected` is the runner's pick-up of the job, which has no such stage. `docs/events.md` said the rendering lies between `change_detected` and `apply_started`; it lies before `change_detected`. The text is corrected and the difference is stated as a limit of the comparison (it is small against the detection delay, and measured: E6 shows the gap between the first record and `startedAt`).
- **D3 The revision to follow is the tag commit, found by its message.** `update-dev-overlay.sh` writes `chore: update dev image tags to <C1> sources [skip ci]`, with `C1` the commit that triggered the run. The collector lists the commits of `main` after `change_pushed` and takes the one with that message that descends from `C1`; none or more than one is an error. No guessing from times.
- **D4 `apply_started` and `apply_finished` come from the operation's own times**, `operationState.startedAt` and `finishedAt` of the operation whose revision is `C2`, not from the arrival of watch records: the controller's record is closer to the event than the delivery of a watch record. Resolution one second (`argocd-api`). `apply_finished` is the end of ArgoCD's **sync operation** (resources applied; with a single wave it does not wait for health); the readiness comes from the pods as in the push scenario.
- **D5 No simulation of the webhook variant.** The webhook variant's real run needs GitHub to deliver to the tunnel. While Cloudflare does not publish the name, the run is not made; a harness that signs a payload and posts it would time the gate, not the delivery that the thesis compares. The collector is the same for both variants (`detail.trigger` distinguishes them), so the code is tested for both with canned data, and the real polling run proves the method.
- **D6 The collector is per scenario; the GitHub reading is duplicated, not shared.** Spec 008 decided that what is read from the pipeline is per scenario. The two collectors differ in the workflow, the jobs and the steps; the helper functions are small. The names read are a contract enforced by a static check in each repository, and `events.py` (shared) is the part that must not differ.

## Files
```
scripts/events/events.py  scripts/events/tests/events_test.py  docs/events.md                                    (shared: changed in both repositories)
scripts/evidence/collect-ci-run.sh                                                                                 (shared: FR-008, both repositories)
scripts/events/argocd_events.py  scripts/events/tests/argocd_events_test.py                                       (pull)
argocd/tests/{events_checks.py,real-events-run.sh,events_tables.py}  .github/workflows/argocd-events.yaml          (pull)
docs/decisions/009-pull-events.md  docs/detection.md (link)  scripts/parity-files.txt
specs/009-pull-instrumentation/{spec,plan,tasks}.md checklists/requirements.md evidence/
push repository: scripts/cd/tests/grafana_window.py (daemon timer), the shared files above, docs/events.md
```

## Risks
- The first record that names `C2` may be the operation request or the status: both are accepted; E6 shows which it was. If ArgoCD v3.4.16 behaves differently from the description in the spec, the real run shows it and the definition is corrected before the pull request.
- A watch can lose records (restart, compaction): a gap before the needed record is refused, not guessed.
- The real run commits to `main` of the public repository (a source change, its revert, the bot's two tag commits) and publishes one new public image: it needs the owner's go-ahead, and restores `main`.
- Quick tunnel names (cloudflared#1835): the webhook run is blocked while they do not resolve; recorded, not worked around.
- Host load: the run is made on a quiet host (MemAvailable and load checked as in spec 008) and the load is recorded; the comparison between scenarios belongs to the analysis spec 011.
