# Figure map: 013d part 2 (the scale scenarios), evidence to thesis location

Maps every artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). No number is typed here: each claim refers to a table or a file generated from raw data by a committed script.

The top level (`part2/`) holds the evidence of the tests (E1 and E2, from `experiments/tests/evidence.sh`, clean tree, commit in `env-manifest.json`). `synthetic/` (E3) is the check that was made before the real runs.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` Table 1; `catalogue.md` | E1 | Ch. 6 §6.1; Appendix E | The scale scenarios, their parameters (synthetic applications per N, the limit for all Ready) and the cell that is not run (`pull-webhook`, with the reason) are defined before they are run, with what each treatment is expected to do and what the real runs showed; generated from `experiments/matrix.json` |
| `tables.md` Tables 2 to 5; `cases.tsv`, `cases-runner.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/runner-tests.log`, `raw/runner-selftest.log` | E2 | Appendix B | The generator of the synthetic applications, the stimulus commit and the branch, the scale scenarios, the table and the figure are tested without network or cluster: 391 cases (60 of them new: `SyntheticTests`, `ScaleGitTests`, `ScaleScenarioTests`, `ScaleDriverTests`, `ScaleNumbersTests`, `ScaleTableTests`, `ScaleFigureTests`), 349 deliberate defects caught |
| `tables.md` Tables 6 and 7; `raw/static-checks.log`, `raw/static-selftest.log`, `raw/matrix-check.log` | E2 | Appendix B | The static rules (one stimulus through one method that refuses any path that is not synthetic; only a branch named `<run id>-scale` can be deleted, never `main`; pull follows such a branch and push stays on `main`; the scale parameters of the code equal those of the matrix) each fail on a deliberate drift (273 drifts caught) |
| `screenshots/runner-tests-01.png` | E2 | Appendix B | The terminal view of the suites |
| `synthetic/synthetic.tsv`, `synthetic/synthetic.log`, `synthetic/raw/`, `synthetic/screenshots/synthetic-01.png` | E3 | Ch. 6 §6.7 | The ten applications of `scale-10` generated into copies of both repositories are equal, render, pass the gates and the static checks (the pull static checks report only that the synthetic applications have no qa and prod overlay: why the stimulus of pull goes to a branch), and the push apply deploys one and then all ten to Ready in a throw-away cluster (23 checks) |
| `../real/tables.md` Tables 1 and 2; `../real/scale-N/<treatment>/result.json`, `result.md`, `checks.tsv` | E4 | Ch. 6 §6.7 | What each treatment did with the first deploy of 3, 5 and 10 applications (all `needs-action` by construction), every check passed |
| `../real/tables.md` Tables 3 to 5; `../real/scale-N/<treatment>/events.jsonl`, `intervals.csv`, `clock.csv`, `validate.txt`, `watch.jsonl` (pull), `ci/` (push) | E4 | Ch. 6 §6.7 | T_total(N), the apply and Ready spread of the applications, the files and lines of the stimulus, each with the uncertainty of the clock and of the sources (one run a cell: not the variance, spec 010) |
| `../real/figures/scale.png` | E5 | Ch. 6 §6.7 | The request to the last `all_ready` against N for each treatment, and per cell when each application finished its apply and became Ready |
| `../real/scale-N/<treatment>/screenshots/real-01.png`, `real-02.png` | E6 | Appendix B | The terminal view of each run's transcript |
| `../real/screenshots/argocd-scale-10-applications-01.png`, `argocd-scale-10-root-tree-02.png` | E6 | Ch. 6 §6.7 | The ArgoCD UI (v3.4.16) of an extra run of `scale-10`: thirteen Applications, all Synced and Healthy (`../real/screenshots/README.md`) |
| `../real/screenshots/github-scale-10-push-run-01.png` | E6 | Ch. 6 §6.7 | The page of the dispatched run of push for `scale-10`: four jobs, 3 min 14 s, success. Anonymous view, avatar hidden |
| `ci/*/run.json`, `ci/*/job.log` | E8 | Appendix B | The hosted runs of the workflows of this pull request, on the commit named in `ci/README.md` |
| `../part1/` | P1-E1 to P1-E4 | Ch. 4 §4.3; Appendix B, D | The chain of the scale scenarios and the tests of the events and the collectors from the final shared code (`../part1/figure-map.md`) |

## At which commit each piece ran
| Piece | Commit | Why this is enough |
|---|---|---|
| The six cells (`../real/*/*/env-manifest.json`) | `67a2d65` (all six; clean tree) | The six cells were run in one session. Since then only the text of the expectations in `experiments/matrix.json` (the parameters that the runner reads are unchanged), `docs/validation-matrix.md`, the README and the copy list of the static self-test changed: code and data a cell never executes |
| `synthetic/` | `6008b47` (pull) and `ba87c56` (push, the head of `triplom/infrastructure-repo#60`) | The generator, the script and the scripts it applies are unchanged since. Changed afterwards, and not executed by the check: the message of the stimulus commit (`67a2d65`), the text of the matrix and the copy list of the static self-test |
| the tests (this directory's top level) and `../part1/` | `64c26bf` (clean tree; the last change to code or tests) | Generated after the last change to code or tests, by the committed generators; the evidence generator refuses a file that holds the home path, the user name or the host name; `events_evidence.sh` has no such guard and its evidence was scanned by hand |
| `../real/figures/`, `../real/tables.md` | generators at `67a2d65`, data of the cells above | Generated from the raw data of the six cells by `cell_tables.py scale` and `plot_scale.py` |

## Failed and replaced attempts (not kept; the pull request body describes them)
- **Part 1 and part 2 evidence, first two sets** (at `e6fae39` and `735885e`): the first was generated before the catalogue text of the scale row was corrected (it still said that the synthetic applications are committed to `main`); the second exited 1 in the static self-test, because the copy of the repository that the self-test makes lacked the tables of the real runs that the matrix names. Both were deleted and replaced by the set at `64c26bf`.
- **Hosted CI, first run of `ArgoCD change detection`** on `67a2d65`: failed because the Cloudflare quick tunnel did not resolve within 720 s (`Could not resolve host`, the known delay of free quick tunnels); the failed job was run again and passed (`ci/README.md`).
