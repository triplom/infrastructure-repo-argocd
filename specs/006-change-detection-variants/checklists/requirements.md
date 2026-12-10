# Checklist: Change-detection variants (spec 006)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E9)
- [x] Scope bounded: promotion by pull request (007), platform and monitoring (008), the experiment harness and its protocol (010) are named as out of scope
- [x] The facts the design rests on were checked against the pinned release (defaults, restart requirement, webhook handler), not remembered

## Findings during the work
1. **Spec 004 configured a polling interval of 180 s and called it the upstream default.** The pinned release (commit `49548d9`) has `defaultAppResyncPeriod = 120` and jitter 60. With 180 s + 60 s the interval is 180 to 240 s. Found while reading the source for this spec; corrected here (FR-002) with an erratum in spec 004's checklist; the evidence of 004 and 005 stays as the record of what was configured.
1b. **The first correction was itself not enough: one key feeds two components.** `timeout.reconciliation` is read by the controller (refresh interval) AND by the repo-server (expiry of its cache of branch-to-commit resolutions, 3 minutes when the key is unset). Writing `120s` explicitly therefore changed the cache from 180 s to 120 s, i.e. it was not the stock default either. Variant A is now ArgoCD as installed: the keys are unset, the defaults are recorded as facts in `argocd/versions.env`, and `--status` proves from the running pods that the variables are absent.
1c. **Polling latency is not bounded by the interval.** A timer-based refresh uses the repo-server's per-repository cache, a webhook-triggered refresh bypasses it. The rehearsal (3 probe Applications) saw a sample at **244 s** under polling, beyond 180 s, and webhook detections at 3.8 to 4.1 s even with a 3600 s fallback (so the cache is bypassed). Any thesis sentence that says "ArgoCD detects a change within about three minutes" is wrong for the default; the evidence has the distribution.
2. `timeout.reconciliation` is read at start by the controller and the repo-server (and sets the repo-server's revision cache expiry); changing it needs a restart of both.
3. The webhook handler triggers a **normal** refresh of every Application whose repository and branch match and answers before processing (queue); `ping` is accepted and ignored. It logs "refreshing app '...' from webhook", which gives a server-side timestamp (one-second resolution).
4. Pushes to branches other than `main` trigger no workflow of this repository (checked), so probe branches cost no CI runs.
