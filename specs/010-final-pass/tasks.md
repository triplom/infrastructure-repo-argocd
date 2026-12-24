# Tasks: the final pass (010)

Tests are written first and seen failing.

- [ ] T001 Tests of the driver (order, guards, stop on failure, resume, retry only with a named cause, `pass.csv`), with a fake runner and fake `git` and `gh`; its deliberate defects
- [ ] T002 `experiments/final_pass.py`
- [ ] T003 Tests of the generator (results of the pass only, the same two commits in every cell); the change of `experiments/matrix_tables.py`, committed with the results (the matrix cannot be generated before)
- [ ] T004 Draft pull request; hosted CI green
- [ ] T005 The owner's go-ahead for the list of runs (plan.md)
- [ ] T006 The pass: 35 cells
- [ ] T007 Judgements, `validation/matrix.md`, screenshots, `figure-map.md`
- [ ] T008 Tests' evidence (E1) and hosted CI (E5)
- [ ] T009 The owner's go-ahead to merge; `parity-check` on both `main`; close #12; notes for Chapter 6 on #22
