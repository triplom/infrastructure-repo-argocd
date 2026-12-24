# Checklist: Validation matrix and parity gate (spec 013)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E8; per-sub-spec lists when each starts)
- [x] Scope bounded: the repetition and the statistics (010, 011), the thesis text, treatments or scenarios outside the research design
- [x] The design decisions D1 to D8 are written for the owner's review before any code
- [x] The facts the design rests on are checked against the repositories (what ran for real, what the documents claim, the triggers of the pipelines, the guards of the push apply, the sync policy of the Applications)
- [ ] Design reviewed by the owner (at this pull request)

## Open questions for the review
- [ ] The expectations of the catalogue are hypotheses: are the scenarios defined as intended (in particular `bad-image` as a bad release, `invalid-manifest` as an API-refused manifest, `api-outage` at the delivery moment)?
- [ ] The order 013a to 013f, and the owner's go-ahead per sub-spec for a list of cells (D8)
- [ ] `main` of the public repositories carries the stimuli and their reverts (about four commits per Git cell): accepted for 013; spec 010 (n of at least 30) will bring the alternative of throw-away copies of the repositories to the owner
