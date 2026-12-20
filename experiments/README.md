# The experiment runner (spec 013)

One scenario of the validation matrix (`docs/validation-matrix.md`) against one treatment (`push`, `pull-polling`, `pull-webhook`), on a throw-away dev cluster, with evidence.

```bash
export PATH=$PWD/.tools/bin:$PATH
experiments/run.py --treatment pull-polling --scenario incremental-change --github --evidence DIR/pull-polling
experiments/run.py --treatment push        --scenario incremental-change --github --evidence DIR/push --push-repo ../../push-based/infrastructure-repo
experiments/run.py --treatment pull-polling --scenario incremental-change --github --evidence DIR --phase abort   # after a crash: revert and clean up
experiments/run.py --treatment pull-polling --scenario drift-scale --github --evidence DIR/drift-scale/pull-polling   # also: rollback, first-deploy, drift-edit, drift-delete
```

The scenarios the runner implements are `incremental-change` (013a) and `rollback`, `first-deploy`, `drift-scale`, `drift-edit` and `drift-delete` (013b). The drifts and the first deploy commit nothing; in `push` they dispatch `deploy-apps` on `main` once, the manual action of a person; `pull-webhook` is not run for them (`docs/validation-matrix.md`, "Cells that are not run").

Every real run commits to a public repository (a source change and its revert, and the tag commits of the pipeline's bot), runs its real workflow and creates one cluster: it refuses without `--github` and needs the owner's go-ahead. It refuses to write evidence from a dirty tracked tree.

| Part | What it is |
|---|---|
| `run.py` | the command line; the parent writes the evidence (manifest, transcript, tables, screenshots, leak scan, checksums), the child runs the scenario |
| `xp/core.py` | `Sh` (every external command goes through it), the clock, the context with its checks, the guards (quiet host, loopback kubeconfig, `~/.kube/config` unchanged) |
| `xp/gitops.py` | the work clone (a source change, `git revert`, never a force push) and `gh` with its retries |
| `xp/observe.py` | what is read from the cluster, the same in every treatment |
| `xp/sampler.py` | the one-second sampler of a Deployment (rows in `samples.csv`) and the pure functions that judge them: took hold, corrected, service kept |
| `xp/results.py` | `result.json` and the outcome class (D5 of the design) |
| `xp/drivers.py` | what differs between the treatments: the environment from the scripts of the repository, the treatment's records, the teardown |
| `xp/scenarios.py` | the scenarios, built from stages (preflight, start, record the state, observe, finish); they never name a treatment |
| `matrix.json`, `matrix_tables.py` | the catalogue; the table of the document is generated from it |
| `cell_tables.py`, `compare_real.sh` | the table of a run (`result.json`, checks), the comparison of the runs with the earlier runs of specs 008 and 009, and the cells of `real/<scenario>/<treatment>/` side by side |
| `plot_samples.py` | the figure of the samples of a drift: replicas, ready and available against the seconds after the injection, one panel per run (Pillow) |
| `tests/runner_test.py` | the tests with fakes, `--self-test` mutates the code and requires the tests to fail |
| `tests/evidence.sh` | the evidence of the tests (cases, defects, static checks) from a clean tree |

The static checks of the runner are `argocd/tests/experiments_checks.py` (run by `argocd/tests/static-checks.sh`, with deliberate drifts in its `--self-test`).

Safety (constitution principle IX): explicit kubeconfig files in `.tools/experiments/<treatment>/kube/`, loopback API servers only, no `use-context`, `~/.kube/config` compared before and after, `main` restored by `git revert`.

For the scenario `incremental-change`, `service_kept` means that the applications outside the change were not restarted (their pods are the same); for the scenarios of drift and faults it will mean that the pods of the baseline stayed Ready during the whole observation.
