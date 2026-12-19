# Checklist: The experiment runner (013a)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E8)
- [x] Scope bounded: `first-deploy` moved to 013b (the shared-file change happens once), drift, faults, scale, promotion, bootstrap and the repetition are later sub-specs
- [x] The decisions a1 to a6 are written for the owner's review before the implementation
- [ ] Design reviewed by the owner (at the pull request)

## Evidence
- [x] E1 to E3 from a clean committed tree (`evidence/`, manifest `tracked_files_modified: false`)
- [x] E4 to E6: three real runs, one per treatment, all `converged`, every check passed (`evidence/real/`)
- [x] E5: the comparison with the earlier runs of 008 and 009, from the raw files
- [x] E8: hosted CI (`evidence/ci/`)
- [x] No cluster, no published kubeconfig, no webhook left; `main` of both repositories restored by `git revert`; the user's kubeconfig unchanged
