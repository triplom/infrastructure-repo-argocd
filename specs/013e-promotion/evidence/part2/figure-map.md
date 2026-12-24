# Figure map: 013e part 2 (the promotion scenario), evidence to thesis location

No number is typed here that a table does not hold: each claim refers to a table or a file generated from raw data by a committed script (`docs/evidence.md`, rule 6).

The top level (`part2/`) holds the evidence of the tests (E1 and E2, from `experiments/tests/evidence.sh`, clean tree, commit in `env-manifest.json`). `baseline-check/` (E3) is the check made before any real run (`experiments/tests/promotion_check.sh --evidence`).

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` Table 1; `catalogue.md` | E1 | Ch. 6 §6.1; Appendix E | The `promotion` scenario and its parameters are defined before it is run |
| `tables.md` Tables 2 to 5; `cases.tsv`, `cases-runner.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/runner-tests.log`, `raw/runner-selftest.log` | E2 | Appendix B | The environment parameter, the scenario, the drivers, the Git steps and the tables are tested without network or cluster; every deliberate defect is caught |
| `tables.md` Tables 6 and 7; `raw/static-checks.log`, `raw/static-selftest.log`, `raw/matrix-check.log` | E2 | Appendix B | The static rules of the runner and the drifts that prove them |
| `screenshots/runner-tests-01.png` | E2 | Appendix B | The terminal view of the suites |
| `baseline-check/promotion.tsv`, `promotion.log`, `raw/`, `screenshots/` | E3 | Ch. 6 §6.7 | Before any real run: the lagging baseline and the promotion pass every CI step of both repositories on the prepared tree and converge in a throw-away `qa-cluster`. This check found the stub test that assumed `qa` equals `dev` |
| `../real/tables.md` Tables 1 and 2; `../real/promotion/<treatment>/result.json`, `result.md`, `checks.tsv` | E4 | Ch. 6 §6.7 | What each treatment did with the promotion from `dev` to `qa` |
| `../real/tables.md` Tables 3 and 4; `../real/promotion/<treatment>/events.jsonl`, `intervals.csv`, `clock.csv`, `validate.txt`, `watch.jsonl` (pull), `ci/` | E4 | Ch. 6 §6.7 | The time of each stage and what a person has to do (one run per cell, no variance) |
| `../real/screenshots/` | E6 | Ch. 6 §6.7 | What an operator sees |

The hosted CI runs of the pull requests (E8) are in `ci/` (collected with 013f; `ci/README.md` names the commits).
