# Checklist: Promotion by pull request (spec 007)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E8)
- [x] Scope bounded: automatic promotion, the push scenario's workflow (spec 005 of the push repository), monitoring (008) and the harness (010) are out of scope
- [x] The facts the design rests on were checked on 2026-12-11 (overlays, GHCR tags, repository settings, the legacy workflow), not remembered

## Findings during the work
1. The overlays are already consistent (spec 003): L-03's divergence is closed; what was missing is the mechanism. The legacy workflow contradicted the constitution in six places (direct commit with `[skip ci]`, `latest` argocd CLI, kubeconfig secret, `use-context`, `|| true`, an automatic trigger).
2. `main` has no branch protection and no CODEOWNERS; the one ruleset has an empty reference filter and applies to nothing.
3. A workflow can open a pull request only if the setting that spec 004 switched off is switched on again, and that setting also lets a workflow approve: the review gate for production must therefore be a code-owner review (a bot is not a code owner), and that is a trade-off to state, not to hide.
