# Figure map: 013b part 2 (the scenarios), evidence to thesis location

Maps every artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). No number is typed here: each claim refers to a table or a file generated from raw data by a committed script.

The top level (`part2/`) holds the evidence of the tests (E1 to E3, from `experiments/tests/evidence.sh`, clean tree, commit in `env-manifest.json`). `../real/<scenario>/<treatment>/` holds the eleven REAL runs (E4), `../real/tables.md` puts the treatments of one scenario side by side, `../real/figures/` draws the samples of the drifts (E5), `../real/screenshots/` is the ArgoCD UI after a self-heal (E6). The hosted CI of the final code is in `ci/` (E8).

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` Table 1; `catalogue.md` | E1 | Ch. 6 §6.1; Appendix E | The scenarios, the window and the limit of the drifts, and the cells that are not run (`pull-webhook` for the first deploy and the drifts, a hypothesis that no run tests) are defined before they are run; generated from `experiments/matrix.json`. |
| `tables.md` Tables 2 to 5; `cases.tsv`, `cases-runner.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/runner-tests.log`, `raw/runner-selftest.log` | E2 | Appendix B | The five scenarios, the sampler, the dispatch, the figure and the tables are tested without network, cluster or GitHub, and every deliberate defect is caught. |
| `tables.md` Tables 6 and 7; `raw/static-checks.log`, `raw/static-selftest.log`, `raw/matrix-check.log` | E3 | Appendix B | The static rules of the new code (stages are the only source of the environment, no treatment name in the scenarios, a drift commits nothing, one window and limit in the runner, the matrix and its document). |
| `screenshots/runner-tests-01.png` | E2, E3 | Appendix B | The terminal view of the suites. |
| `../real/tables.md` Tables 1 and 2; `../real/<scenario>/<treatment>/result.json`, `result.md`, `checks.tsv` | E4 | Ch. 6 §6.2 to §6.5 | What each treatment does with a rollback, a first deploy and a drift, classified by the fields of `result.json` (`needs-action` where a person had to act), every check of every cell passed. |
| `../real/tables.md` Tables 3 to 6; `../real/<scenario>/<treatment>/events.jsonl`, `intervals.csv`, `clock.csv`, `validate.txt`, `watch.jsonl` (pull), `ci/` | E4 | Ch. 6 §6.2 to §6.5 | The intervals of each chain with the uncertainty of the clock offset (one run of each cell: not the variance from run to run, which spec 010 measures). |
| `../real/tables.md` Table 7; `../real/<drift>/<treatment>/samples.csv` | E4, E5 | Ch. 6 §6.3 | One row a second of the Deployment `app1` after the injection: what "stays" and "corrected" mean in the raw data, including the gaps in availability. |
| `../real/figures/drift-scale.png`, `drift-edit.png`, `drift-delete.png` | E5 | Ch. 6 §6.3 | Replicas wanted, ready and available against the seconds after the injection, push above and pull-polling below, drawn from `samples.csv` and `events.jsonl` by `experiments/plot_samples.py`. |
| `../real/<scenario>/<treatment>/screenshots/real-01.png`, `real-02.png` | E6 | Appendix B | The terminal view of each run's transcript. |
| `../real/screenshots/argocd-app1-dev-tree-01.png`, `argocd-app1-dev-history-01.png` | E6 | Ch. 6 §6.3 | The ArgoCD UI (v3.4.16) after a self-heal of a scale drift: `app1-dev` Synced and Healthy, the last sync later than the only entry of the history. An extra run of the same cell, see `../real/screenshots/README.md`. |
| Failed attempts | none kept | PR body; plan.md b25 | A first set of eight real runs was deleted: the sampler was idle while the manual action ran. The code was changed and all eleven cells were run again. |
| `ci/*/run.json`, `ci/*/job.log` | E8 | Appendix B | The hosted runs of the workflows of this pull request, on the commit named in `ci/README.md`. |
