# Checklist: Scenarios `bad-image`, `invalid-manifest` and `api-outage` (013c)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, P1-E1 to P1-E4, E1 to E8)
- [x] Scope bounded: scale (013d), promotion and bootstrap (013e), the repetition (010); the faults of the research design only
- [x] The decisions c1 to c14 are written for the owner's review before the implementation
- [x] Tests before code (tasks.md names the checks first)
- [ ] Design reviewed by the owner (at the pull request of part 1)

## Part 1
- [ ] The three events and the chains are in the shared files, identical in both repositories (`parity-check --other`)
- [ ] The real watch files and the real run records of 008, 009, 013a and 013b give what they gave (P1-E3)
- [ ] `docs/events.md` equals the generated tables
- [ ] Every new rule has a deliberate defect that its test catches
- [ ] Hosted CI green in both repositories
- [ ] The owner approved both merges

## Part 2
- [ ] The stimuli are what the matrix says they are (E3: smoke passes and the start fails in Kubernetes mode; the server refuses the invalid commit)
- [ ] Nine real runs, each with 0 failed checks and a sequence that `validate` accepts
- [ ] Each cell's class is explained by its fields; every expectation that a run disproves is corrected in the document that made it (both repositories)
- [ ] No cluster (paused or not), published kubeconfig or webhook left; `main` of both repositories as before; `~/.kube/config` unchanged
- [ ] Evidence from a clean committed tree and the final code; nothing of the host or the user in it; superseded evidence deleted
- [ ] The owner approved the merge
