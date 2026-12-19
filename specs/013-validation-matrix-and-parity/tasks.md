# Tasks: Validation matrix and parity gate

**Rule**: acceptance checks are written before what they check (constitution VI); a deviation is written down (as in spec 009, FR-004).

## Phase 0: the design (this pull request; no code)
- [x] T001 `spec.md`, `plan.md` (evidence plan E1 to E8, decisions D1 to D8), `docs/validation-matrix.md` (the catalogue, the outcome classes)
- [ ] T002 The owner reviews D1 to D8 and the catalogue (the expectations are hypotheses, the sub-spec split, the order)
- [ ] T003 Each sub-spec opens with its own `spec.md`, `plan.md` and `tasks.md` (a short one: what it adds to this design, its cells, its evidence, its go-ahead list)

## Phase 1: 013a runner core, drivers, `first-deploy`, `incremental-change` (own branch and pull request, with a counterpart in the push repository for the shared files)
- [ ] T010 Checks first: the cases of the runner (context, observation, classification D5, Git stimuli against a local bare repository, restore, the refusals) with the deliberate defects; the chain per scenario in `events.py` with its tests (shared files)
- [ ] T011 `experiments/run.py` and the library; the three drivers over the existing scripts; `experiments/matrix.json`, `matrix_tables.py`; the static checks
- [ ] T012 Real runs of the two cells in the three treatments (the owner's go-ahead for the list); evidence E1 to E4 and E6; hosted CI; both pull requests; the owner's go-ahead to merge

## Phase 2: 013b drift and rollback; 013c faults; 013d scale (one pull request each, the same steps as Phase 1)
- [ ] T020 013b `drift-scale`, `drift-edit`, `drift-delete`, `rollback`, and the events of drift
- [ ] T030 013c `bad-image`, `invalid-manifest`, `api-outage`, and the event of a fault's report
- [ ] T040 013d the synthetic applications (parity), `scale-3`, `scale-5`, `scale-10`

## Phase 3: 013e the gate
- [ ] T050 `promotion` and `bootstrap`; the whole matrix from an empty host; `validation/matrix.md`
- [ ] T051 `defects.md`: every finding of the two baselines closed, accepted or carried; the host record (`girus` not running, resources)
- [ ] T052 `parity-check` green in both directions; issue #15 closed; the thesis impact comments (#20, #21, #22, #24)
