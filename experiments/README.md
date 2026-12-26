# The experiment runner (spec 013)

One scenario of the validation matrix (`docs/validation-matrix.md`) against one treatment (`push`, `pull-polling`, `pull-webhook`), on a throw-away dev cluster, with evidence.

```bash
export PATH=$PWD/.tools/bin:$PATH
experiments/run.py --treatment pull-polling --scenario incremental-change --github --evidence DIR/pull-polling
experiments/run.py --treatment push        --scenario incremental-change --github --evidence DIR/push --push-repo ../../push-based/infrastructure-repo
experiments/run.py --treatment pull-polling --scenario incremental-change --github --evidence DIR --phase abort   # after a crash: revert and clean up
experiments/run.py --treatment pull-polling --scenario bootstrap --github --evidence DIR/bootstrap/pull-polling   # also: push (with --push-repo), pull-webhook
experiments/run.py --treatment pull-polling --scenario drift-scale --github --evidence DIR/drift-scale/pull-polling   # also: rollback, first-deploy, drift-edit, drift-delete
experiments/run.py --treatment pull-polling --scenario bad-image --github --evidence DIR/bad-image/pull-polling       # also: invalid-manifest, api-outage
experiments/run.py --treatment push --scenario scale-10 --github --evidence DIR/scale-10/push --push-repo ../../push-based/infrastructure-repo   # also: scale-3, scale-5
experiments/run.py --treatment push --scenario promotion --github --evidence DIR/promotion/push --push-repo ../../push-based/infrastructure-repo   # also: pull-polling, pull-webhook (on qa)
experiments/tests/promotion_check.sh --push-repo ../../push-based/infrastructure-repo --evidence DIR   # the preparation, the plan, every CI step of both repositories and the push promotion in a throw-away qa-cluster, before any real run
experiments/tests/synthetic_check.sh --push-repo ../../push-based/infrastructure-repo --evidence DIR   # the ten applications of scale-10, rendered, checked and deployed in a throw-away cluster, before any real run
experiments/tests/stimuli_check.sh --evidence DIR   # the two stimuli of 013c against docker and a throw-away cluster, before any real run
experiments/tests/pause_check.sh --evidence DIR     # what the pause of the control plane does (the API stops, a pod on a worker goes on), before any real run of api-outage
```

The scenarios the runner implements are `incremental-change` (013a), `rollback`, `first-deploy`, `drift-scale`, `drift-edit` and `drift-delete` (013b) and `bad-image`, `invalid-manifest` and `api-outage` (013c) and `scale-3`, `scale-5` and `scale-10` (013d) and `promotion` (013e). The drifts and the first deploy commit nothing; in `push` they dispatch `deploy-apps` on `main` once, the manual action of a person; `pull-webhook` is not run for them (`docs/validation-matrix.md`, "Cells that are not run").

The faults (013c) commit one stimulus and revert it (`restore()`): `bad-image` a release that the pipeline verifies and that ends when `LOG_LEVEL` is `debug`, the level of the dev overlay (the Deployment is sampled for `bad_image_window_seconds` from the delivery moment); `invalid-manifest` an `imagePullPolicy` that the API server refuses (nothing may change; in `push` nothing starts by itself, so a person dispatches after `quiet_seconds`); `api-outage` an ordinary change during which the control plane of the cluster is paused for `outage_seconds` at the delivery moment (`docker pause` of the control-plane node container named by the kubeconfig of the run, resumed in a `finally`, by the abort and by the driver's abort; the two worker nodes, and what runs on them, go on).

The scales (013d) are the first deploy of 3, 5 and 10 applications: the three real ones and, for 5 and 10, two and seven synthetic copies of `app1` (`synth-01`...). The stimulus commits the copies before the request, in push to `main` (the workflow runs for `main` only) and the same run reverts them, in pull to a throw-away branch `<run id>-scale` that the root application follows (with their entries in the list `apps:` of `root-app/values.yaml`) and that the run deletes, so `main` of the pull repository is never touched; `scale-3` commits nothing.

The promotion (013e) is the one scenario that runs on `qa` (`ENVIRONMENTS` in `xp/scenarios.py`: the environment is a property of the context, dev for every other scenario). `main` holds `dev`, `qa` and `prod` on the same tags, so a promotion would have nothing to promote: the run prepares a lagging baseline with ONE commit of the runner that sets the `qa` tag of `app2` to an older immutable tag (`commit_lag`: one file, two lines, refused unless the tag is `sha-<7 hex>`, the message does not skip CI and the clone is clean), checks it (the plan of `promote.py --dry-run` is exactly one change, the old tag exists in the registry), publishes it and only then builds the environment from it. The stimulus is the promotion workflow of the treatment, never the script it runs: in `push` `promote-apps` after the Environment gate (one job commits and applies; one manual action) and the preparation is a commit to `main`; in `pull-*` `promote.yaml` dispatched on a throw-away base branch `promo-<run id>` that carries the preparation and that the root application follows (`main` is never touched), then the merge of the pull request it opens, by the runner, once, at the commit it looked at (two manual actions). The promotion undoes the preparation, so every run ends with the tree it started with (a check, and the abort reverts the preparation on `main` if it does not). The pull cells need the repository setting "workflows may create pull requests", which is off: `scripts/promote/workflow-prs.sh` switches it on just before the dispatch and back as soon as the pull request exists, records the state before and after and restores it in the abort (`docs/promotion.md`). `qa` to `prod` is not a cell: its gate is the approval of the owner.

The bootstrap (013f) is the empty host to the baseline: the documented commands of the treatment (`docs/bootstrap.md` of its repository) run from a fresh clone with an empty `HOME` and a `PATH` that holds only the system's tools, each one timed (`steps.csv`); meanwhile the cluster is looked at every 10 s (`baseline.csv`: nodes, workloads, gateway, routes, HTTPS, metrics, `kubectl top`). It commits nothing; `cell_tables.py bootstrap DIR` puts the three treatments side by side.

`matrix_tables.py --results --write` makes `validation/matrix.md` from the results of the final pass only (`specs/010-final-pass/evidence/real/`): every cell of the matrix with what was observed, where its evidence is, the commits it ran at, the expectation of before the runs (`validation/expected.json`) and the author's judgement (`validation/findings.json`, written by hand, one per cell). It refuses a cell without a result, with two or without a judgement, and a result from a tree with modified files, from commits that `pass.json` does not name, or that `pass.csv` does not record as done. The evidence of the sub-specs of 013 stays as their acceptance evidence and no longer counts.

`defects_check.py` checks the defects register (`specs/013-validation-matrix-and-parity/defects.md`): every finding of both baselines once, closed with evidence that is there, accepted with a threat to the thesis, or carried to a spec or an issue.

Every real run commits to a public repository (a source change and its revert, and the tag commits of the pipeline's bot), runs its real workflow and creates one cluster: it refuses without `--github` and needs the owner's go-ahead. It refuses to write evidence from a dirty tracked tree.

| Part | What it is |
|---|---|
| `run.py` | the command line; the parent writes the evidence (manifest, transcript, tables, screenshots, leak scan, checksums), the child runs the scenario |
| `xp/core.py` | `Sh` (every external command goes through it), the clock, the context with its checks, the guards (quiet host, loopback kubeconfig, `~/.kube/config` unchanged) |
| `xp/gitops.py` | the work clone (a source change, the bad release, the invalid commit, the synthetic applications, the lagging baseline of the promotion, `git revert`, never a force push) and `gh` with its retries |
| `xp/observe.py` | what is read from the cluster, the same in every treatment (and the snapshot of the objects of an application, to say that nothing changed) |
| `xp/sampler.py` | the one-second sampler of a Deployment (rows in `samples.csv`) and the pure functions that judge them: took hold, corrected, service kept, rollout stuck, baseline held; the window loop of the faults |
| `xp/results.py` | `result.json` and the outcome class (D5 of the design) |
| `xp/drivers.py` | what differs between the treatments: the environment from the scripts of the repository, the delivery moment, the pause of the control plane, the treatment's records and their reports, the teardown |
| `xp/synthetic.py` | the synthetic applications of the scales: deterministic copies of `apps/app1`, the entries of the list `apps:` of the root chart, the paths a stimulus may touch (pure functions) |
| `xp/bootstrap.py` | the bootstrap: the documented commands and their environment, the baseline check that is the same for every treatment and its sampler, the workload list, the search for the Grafana password |
| `xp/scenarios.py` | the scenarios, built from stages (preflight, start, record the state, observe, finish); they never name a treatment |
| `matrix.json`, `matrix_tables.py` | the catalogue; the table of the document is generated from it |
| `cell_tables.py`, `compare_real.sh` | the table of a run (`result.json`, checks), the comparison of the runs with the earlier runs of specs 008 and 009, and the cells of `real/<scenario>/<treatment>/` side by side, (`scale`) the cells of `real/scale-N/<treatment>/` and (`promotion`) the cells of `real/promotion/<treatment>/`: the stages from the request to Ready, the manual actions, the files and lines |
| `plot_scale.py` | the figure of the scales: the time from the request to the last `all_ready` against the number of applications for each treatment, and one panel per cell with the moment each application finished its apply and became Ready (Pillow); `cell_tables.py scale` is its table |
| `plot_samples.py` | the figure of the samples of a drift or a fault: replicas, ready and available against the seconds after the injection (from the first sample for a fault), the marks of the events and the pause of the node, one panel per run (Pillow) |
| `tests/runner_test.py` | the tests with fakes, `--self-test` mutates the code and requires the tests to fail |
| `tests/evidence.sh` | the evidence of the tests (cases, defects, static checks) from a clean tree |
| `tests/pause_check.sh` | what `docker pause` of the control-plane container does in a throw-away cluster of one control plane and two workers: the API server does not answer, a ticking pod on a worker goes on without a gap, the API answers again after the unpause |
| `tests/synthetic_check.sh` | the ten applications of the largest scale generated into copies of both repositories: equal files, every overlay rendered, the gates and the static checks of both repositories, and in a throw-away cluster the push apply of one synthetic application and then of all ten (nothing is pushed to GitHub) |
| `tests/stimuli_check.sh` | the two stimuli of the faults against docker and a throw-away cluster: the smoke test and a pod without `LOG_LEVEL` pass, a pod with `LOG_LEVEL=debug` crash-loops; the invalid commit renders, passes the client dry run and is refused by the server |

The static checks of the runner are `argocd/tests/experiments_checks.py` (run by `argocd/tests/static-checks.sh`, with deliberate drifts in its `--self-test`).

Safety (constitution principle IX): explicit kubeconfig files in `.tools/experiments/<treatment>/kube/`, loopback API servers only, no `use-context`, `~/.kube/config` compared before and after, `main` restored by `git revert`.

For the scenario `incremental-change`, `service_kept` means that the applications outside the change were not restarted (their pods are the same); for the scenarios of drift and faults it will mean that the pods of the baseline stayed Ready during the whole observation.

## The final pass (spec 010)

`final_pass.py` runs every cell of the matrix once, in the order of `matrix.json`, and stops at the first that fails. Before each cell it asks that both checkouts and both `main` still hold what
they held at the start, that no cluster is left, that no workflow run is queued or in progress and that the host is quiet.

```
experiments/final_pass.py --evidence DIR --push-repo DIR [--keep-last]
experiments/final_pass.py --evidence DIR --list
experiments/final_pass.py --evidence DIR --push-repo DIR --retry SCENARIO/TREATMENT --reason "host|network|github|instrument: what happened"
experiments/final_pass.py --evidence DIR --push-repo DIR --accept SCENARIO/TREATMENT --reason "result: what the treatment did"
experiments/final_pass.py --evidence DIR --push-repo DIR --new-code --reason "instrument: what was wrong"
```

Every run has side effects on GitHub and needs the owner's go-ahead. `--new-code` records in `pass.json` that both checkouts and both `main` moved on because a fault of the instrument was fixed; the cells that have a result keep it, so the pull request of the fix must say why it cannot change them. `pass.csv` has one row per attempt; the data of a failed attempt goes to `DIR/../failed/`.


## The analysis (spec 011)

The tables and figures of Chapter 6, from the committed data: the final pass, the repeated change detection of spec 006, the resource measurements of specs 004 and 008 and the author's judgements of the hypotheses (`validation/hypotheses.json`). No cluster and no run. The figures need Pillow.

```bash
python3 experiments/analysis.py --write   # specs/011-analysis-and-figures/evidence/results/: CSV, tables.md, figures/
python3 experiments/analysis.py --check   # fails when a committed table differs from what the data gives
python3 experiments/tests/analysis_test.py && python3 experiments/tests/analysis_test.py --self-test
```
