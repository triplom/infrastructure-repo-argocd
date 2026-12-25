# Tasks: the final pass (010)

Tests are written first and seen failing.

- [x] T001 Tests of the driver (order, guards, stop on failure, resume, retry only with a named cause, `pass.csv`), with a fake machine and, for the commands, real Git and fake `gh` and `kind`; its deliberate defects
- [x] T002 `experiments/final_pass.py`
- [x] T003 Pull request of the driver; hosted CI green
- [x] T004 The owner's go-ahead to merge the driver and for the list of runs (plan.md)
- [x] T005 The pass: 35 cells, from `main`
- [x] T005a The fault found at cell 22: the unordered pair and `--new-code`, tests first; pull requests in both repositories
- [x] T006 Tests of the generator (results of the pass only, each cell at the commits `pass.json` names for it); the change of `experiments/matrix_tables.py`, committed with the results
- [x] T007 Judgements, `validation/matrix.md`, screenshots, `figure-map.md`
- [ ] T008 Tests' evidence (E1) and hosted CI (E5); second pull request
- [ ] T009 The owner's go-ahead to merge; `parity-check` on both `main`; close #12; notes for Chapter 6 on #22
