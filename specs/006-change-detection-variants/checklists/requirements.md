# Checklist: Change-detection variants (spec 006)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E9)
- [x] Scope bounded: promotion by pull request (007), platform and monitoring (008), the experiment harness and its protocol (010) are named as out of scope
- [x] The facts the design rests on were checked against the pinned release (defaults, restart requirement, webhook handler), not remembered

## Findings during the work
1. **Spec 004 configured a polling interval of 180 s and called it the upstream default.** The pinned release (commit `49548d9`) has `defaultAppResyncPeriod = 120` and jitter 60. With 180 s + 60 s the interval is 180 to 240 s. Found while reading the source for this spec; corrected here (FR-002) with an erratum in spec 004's checklist; the evidence of 004 stays as the record of what was configured. Any thesis sentence that says "ArgoCD polls every 3 minutes" must say 120 to 180 s.
2. `timeout.reconciliation` is read at start by the controller and the repo-server (and sets the repo-server's revision cache expiry); changing it needs a restart of both.
3. The webhook handler triggers a **normal** refresh of every Application whose repository and branch match and answers before processing (queue); `ping` is accepted and ignored. It logs "refreshing app '...' from webhook", which gives a server-side timestamp (one-second resolution).
4. Pushes to branches other than `main` trigger no workflow of this repository (checked), so probe branches cost no CI runs.
