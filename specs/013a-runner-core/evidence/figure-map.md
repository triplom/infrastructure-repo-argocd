# Figure map (spec 013a, infrastructure-repo-argocd): evidence to thesis location

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). No number is typed here: each claim refers to a table or a file generated from raw data by a committed script (`experiments/tests/evidence.sh` with `experiments/tests/test_tables.py`; `experiments/run.py` with `experiments/cell_tables.py` and the table generators of specs 008 and 009; `experiments/compare_real.sh`).

The top level holds the evidence of the runner (E1 to E3, E8). `real/<treatment>/` holds one REAL run of the scenario `incremental-change` per treatment (E4 to E6), and `real/tables.md` the comparison with the earlier runs.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` Table 1; `catalogue.md` | E1 | Ch. 6 §6.1; Appendix E | Every scenario of the validation matrix is defined before it is run, with the expected result of each treatment and the source of the expectation. The table is generated from `experiments/matrix.json`; a check fails when `docs/validation-matrix.md` differs. |
| `tables.md` Tables 2 to 5; `cases.tsv`, `cases-runner.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/runner-tests.log`, `raw/runner-selftest.log` | E2 | Appendix B | The runner is tested without network, cluster or GitHub: the classification of a result, the guards, the Git stimulus and its revert, the observation, the call sequence of each treatment driver and the whole scenario against a fake world, including every failure path. Each of the deliberate defects of the runner fails a test. |
| `tables.md` Tables 6 and 7; `raw/static-checks.log`, `raw/static-selftest.log`, `raw/matrix-check.log` | E3 | Appendix B | The safety rules of the real runs (explicit kubeconfig, loopback only, no forced push, no CI skip), the contract with the workflows and the scripts the drivers call, no treatment name in the scenarios, and the matrix with its document are checked; each of the deliberate drifts is found. |
| `screenshots/runner-tests-01.png` | E2, E3 | Appendix B | The terminal view of the suites (exit codes and counts). |
