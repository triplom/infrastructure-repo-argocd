# Figure map: 013f (the gate of the validation matrix), evidence to thesis location

Maps every artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). No number is typed here: each claim refers to a table or a file generated from raw data by a command.

This directory (`part1/`) holds the evidence of the tests, the matrix, the register and parity, from `experiments/tests/evidence.sh` (clean tree; both commits in `env-manifest.json`). `../real/` holds the three real runs of `bootstrap`; `ci/` the hosted runs.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md`; `cases.tsv`, `cases-runner.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/` | E2 | Appendix B | The bootstrap scenario, the generator of the matrix and the register check are tested without network or cluster, and the tests fail when the code is defective |
| `screenshots/runner-tests-01.png` | E2 | Appendix B | The terminal view of the suites |
| `../real/bootstrap/tables.md` Tables 1 and 2; `../real/bootstrap/<treatment>/steps.csv`, `state.csv`, `result.json`, `checks.tsv`, `real.log`, `env-manifest.json` | E4 | Ch. 4; Ch. 5 "Deployment process" | Each repository reproduces its `dev` environment from an empty host with its documented commands; what a person does in each |
| `../real/bootstrap/tables.md` Table 3; `../real/bootstrap/<treatment>/baseline.csv` | E4 | Ch. 6 §6.2 | When each condition of the same baseline first held. One run per treatment: not a comparison of speed |
| `../real/bootstrap/tables.md` Table 4; `../real/bootstrap/<treatment>/workloads.csv` | E4 | Ch. 5 | The workloads outside `argocd` are the same in the three |
| `../real/bootstrap/push/ci/`, `one-time.csv`, `settings-before.json`, `settings-after.json` | E4 | Ch. 5; Appendix B | What push ran on the self-hosted runner, its one-time steps, and that no repository setting changed |
| `../../../../validation/matrix.md`, `expected.json`, `findings.json` | E5 | Ch. 6; Ch. 7 (first indications, one run per cell) | Observed against expected before the runs, for every cell |
| `../real/bootstrap/<treatment>/screenshots/real-01.png`, `real-02.png` | E6 | Appendix B | The terminal view of each run's transcript (presentation only) |
| `../real/screenshots/` | E6 | Ch. 5 | The finished state (presentation only) |
| `../../../013-validation-matrix-and-parity/defects.md`; `raw/defects-check.log`, `raw/parity-from-pull.log`, `raw/parity-from-push.log`, `env-manifest.json` | E7 | Ch. 5; Ch. 6 test environment and threats | What "validation green" covers: the fate of every baseline finding, parity, the host |
| `ci/` | E8 | Appendix B | The checks pass on a clean hosted runner |
