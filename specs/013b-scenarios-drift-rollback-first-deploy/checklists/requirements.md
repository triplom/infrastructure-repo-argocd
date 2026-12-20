# Checklist: Scenarios `first-deploy`, `rollback` and the three drifts (013b)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, P1-E1 to P1-E4, E1 to E8)
- [x] Scope bounded: faults (013c), scale (013d), promotion and bootstrap (013e), the repetition (010); the webhook variant of `first-deploy` and the drifts is not run and says why
- [x] The decisions b1 to b16 are written for the owner's review before the implementation
- [x] Tests before code (tasks.md names the checks first)
- [x] Design reviewed by the owner (at the pull request of part 1)

## Part 1
- [x] The four events and the chain per scenario are in the shared files, identical in both repositories (`parity-check --other`)
- [x] The four real watch files and the real event sequences of 008, 009 and 013a give what they gave (P1-E3)
- [x] `docs/events.md` equals the generated tables
- [x] Every new rule has a deliberate defect that its test catches
- [x] Hosted CI green in both repositories (`evidence/part1/ci/`, push `evidence/ci/`)
- [x] The owner approved both merges

## Part 2
- [x] Eleven real runs, each with 0 failed checks and a sequence that `validate` accepts (`--complete` for the chains that have required events)
- [x] Each cell's class is explained by its fields; every expectation that a run disproves is corrected in the document that made it (both repositories)
- [x] No cluster, published kubeconfig or webhook left; `main` of both repositories as before (net-zero for rollback; untouched for the others); `~/.kube/config` unchanged
- [x] Evidence from a clean committed tree and the final code; nothing of the host or the user in it; superseded evidence deleted
