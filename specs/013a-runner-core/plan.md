# Implementation Plan: The experiment runner (013a)

**Branch**: `013a-runner-core` | **Date**: 2026-12-19 | **Spec**: [spec.md](spec.md) | **Design**: [../013-validation-matrix-and-parity/plan.md](../013-validation-matrix-and-parity/plan.md)

## Summary
`experiments/run.py` and the package `experiments/xp/` port the two real-run scripts (push 008, pull 009) into one runner whose scenario code does not know the treatment: a driver per treatment (push; pull with the variants polling and webhook) brings the environment up, supplies the treatment's records and tears it down. The first scenario is `incremental-change`, whose answer is known, so that the runner is tested against a real result before it is trusted with new scenarios.

## Evidence plan (written first)
| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | The catalogue table (generated from `experiments/matrix.json`, identical to `docs/validation-matrix.md`) | `experiments/matrix_tables.py --print` (by `experiments/tests/evidence.sh`) | Ch. 6 §6.1; Appendix E | Every scenario is defined before it is run |
| E2 | Tables: the cases of the runner's tests by class and its deliberate defects, each caught | `experiments/tests/runner_test.py [--report]`, `--self-test`; tables by `experiments/tests/test_tables.py` | Appendix B | The runner is tested without network or cluster |
| E3 | Table: the static checks of the runner (safety rules, contract with the workflows and scripts it calls, matrix and document in agreement) and their deliberate drifts | `argocd/tests/experiments_checks.py` (run by `argocd/tests/static-checks.sh`, `--self-test`) | Appendix B | The safety rules of the real runs are checked |
| E4 | Three real runs, one per treatment: `evidence/real/<treatment>/` with `events.jsonl`, `result.json`, `checks.tsv`, `real.log`, `clock.csv`, `host.csv`, `state.csv`, `watch.jsonl` (pull), `ci/`, the tables of the generators of 008 and 009 plus `result.md` (`cell_tables.py run`) | `experiments/run.py`, the table generators | Ch. 6 §6.2 | The incremental change of the three treatments, from one runner |
| E5 | A table of the three runs' intervals next to those of 008 and 009 (the same quantity, an earlier run) | `experiments/compare_real.sh` (copies the earlier `intervals.csv` with their commits; `cell_tables.py compare`) | Ch. 6 §6.2 | The runner reproduces the known results (or the difference is explained) |
| E6 | Screenshots: the terminal of each run (`term_shot.py`); the ArgoCD UI of the polling run after it (as in 009) | `term_shot.py`, Playwright on a loopback window | Appendix B | Presentation of the runs |
| E8 | Hosted CI | `collect-ci-run.sh` | Appendix B | Green on a clean runner |

## Technical Context
Python 3.12 standard library. The runner calls `gh` 2.45, `git`, `kubectl`, `kind`, `jq` and the scripts named in FR-003. Work directory `.tools/experiments/<treatment>/` (gitignored: the fresh clone of the repository under test, the kubeconfig directory, the logs, the state file). The push repository is given as `--push-repo DIR`; its commit and cleanliness are recorded in `env-manifest.json` (`--other`).

## Design decisions (additions to D1 to D8 of spec 013; the owner reviews them at the pull request)
- **a1 Everything external goes through `Sh`.** `Sh.run(args, cwd, env, timeout)` returns exit code, stdout and stderr. The tests inject `FakeSh`, which matches a call by its leading arguments and returns canned output, and records every call; the drivers are tested by the sequence of calls they make. Time and sleep are injected the same way (`Clock`), so no test waits.
- **a2 One scenario function, no treatment names in it.** `incremental_change(ctx, driver)` calls only `driver.preflight`, `driver.up`, `driver.begin_observation`, `driver.collect`, `driver.end_observation`, `driver.settle`, `driver.down`, `driver.abort`; a static check fails when the scenario module contains the strings `push`, `pull`, `argocd` or `deploy-apps`.
- **a3 The files keep the names of the earlier runs** (`checks.tsv`, `events.jsonl`, `intervals.csv`, `validate.txt`, `state.csv`, `host.csv`, `clock.csv`, `watch.jsonl`, `applications-*.json`, `detection-status.json`, `ci/`), so that `argocd/tests/events_tables.py` (pull) and `scripts/cd/tests/events_tables.py` (push) generate their tables from them; the table of `result.json` is new.
- **a4 The run is a parent that writes the evidence and a child that runs** (as before), so that the transcript, the screenshots, the leak scan (user name, host name) and `SHA256SUMS` are made by code that cannot be skipped; the child runs the abort phase on any failure.
- **a5 `result.json` for `incremental-change`**: `reported` = the conclusion of the workflow run (push) or the operation phase and health of `app1-dev` (pull); `reached` = the pods of app1 run the new image and the rollout is complete; `unchanged` = false (a change was made); `service_kept` = the pods of the applications that did not change are the same (their UIDs), as in the earlier runs; `manual_actions` = []; files and lines of the change commit from `git diff --numstat`.
- **a6 The webhook treatment** keeps the conditions of 009: a quick tunnel that resolves, one temporary webhook created and removed by the run.

## Go-ahead list for the real runs (design D8), asked when the code is green
Three runs (push, pull-polling, pull-webhook), one after the other: each pushes one source change of `app1` to `main` and reverts it (four commits on `main` per run: the change, the pipeline's tag commit, the revert, the pipeline's tag commit), publishes one new public image of `app1` in GHCR (three in all; immutable tags), runs the real workflow twice (hosted jobs, and for push the self-hosted runner), and creates one cluster; the webhook run creates and removes one GitHub webhook. `main` ends with the tree it had.

## Risks
- A port can differ from the original in a detail that the original's real run had learned: the port is checked against the original by the static checks that tie the names (job, step, commit message) and by the three real runs against 008 and 009.
- The runner is large for one pull request. If review shows it is too large, the drivers and the scenario are split before the real runs.
