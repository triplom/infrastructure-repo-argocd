# Tasks: the gate of the matrix (013f)

**Rule**: acceptance checks are written before what they check and shown failing (constitution VI).

## Part 1: the scenario `bootstrap`
- [x] T001 Tests with fakes and deliberate defects: the steps of each treatment in order, `steps.csv`, a failing step, the baseline conditions one by one, the clean end, the empty-host pre-flight, the password search
- [x] T002 `bootstrap` in `experiments/`, its tables, its static checks; `docs` updated (also the stale items of the two READMEs that the steps run into)

## Part 2: the matrix and the register
- [x] T003 Tests of the generator of `validation/matrix.md` (missing, duplicate, no judgement, stale file)
- [x] T004 `matrix_tables.py --results`, `validation/findings.json`, `validation/matrix.md`
- [x] T005 Tests of the register check, then `defects.md` for `L-01` to `L-29` and `P-01` to `P-26`, each verified against the code on `main`

## Part 3: real runs, evidence, gate
- [ ] T006 Hosted CI green on the draft pull request
- [x] T007 Three real runs (the owner's go-ahead for the list); screenshots
- [ ] T008 Evidence E2, E4 to E8 from a clean committed tree; the E8 of 013e collected and its T005, T020, T021 ticked
- [x] T009 Umbrella `spec.md`, `plan.md`, `tasks.md` of 013 updated (013f as decided; six sub-specs)
- [ ] T010 The owner's go-ahead to merge; `parity-check` on both `main`; close #96 and #15; thesis-impact comments on #20, #21, #22, #24
