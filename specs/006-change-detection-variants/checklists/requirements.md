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
5. **`gh auth status` exits 0 for an invalid token (gh 2.45).** The pre-flight "is gh logged in" therefore did not protect the webhook variant: a refused run went on to deploy the relay before failing at the GitHub call, and the cluster test caught it ("no refused run left a record or a relay"). The check is a real API call now (`gh api user`), with a static guard, a stub-test case and a self-test drift.
6. **A stub test must not be able to reach a real tool.** `kind/lib/common.sh` puts the repository's own `.tools/bin` first on `PATH`, so fake `kubectl` and `gh` placed on `PATH` were shadowed by the real ones (nothing destructive happened: the script stopped at the node check). The stub test now runs the script from a COPY of the tree whose own `.tools/bin` holds only the stubs.
7. **A first full evidence run saw ten `qa` probe Applications miss a whole webhook round** (not detected within 120 s) although GitHub's record showed every delivery to that cluster answered 200; no diagnostics had been saved, the cause is unknown, and it did not recur in the second run. The run was repeated with diagnostics (state of every undetected Application), per-cluster ArgoCD logs and more webhook rounds, and only the second run is kept. The event is reported in the figure map and in `docs/detection.md` as a failure mode of variant B.
8. **The source settles what the experiment showed**: a refresh that is *requested* (the refresh annotation set by the webhook handler) is compared with `CompareWithLatestForceResolve`, i.e. without the revision cache; a refresh by timer expiry uses it. Hence polling latency reaches beyond the interval and the webhook works with a fallback of an hour.
9. **Both variants are slower in the first round after a switch** (the probe Applications are new, the components just restarted): the harness must discard or report a warm-up round.
10. The ten probe Applications of one cluster share the repository's revision cache and the controller's queue: their samples within a round are not independent; the tables give the per-round rows next to the pooled quantiles.
11. Docker Hub pulls of the two relay images worked on the host and on the hosted runner; the evidence is from one host, one network.

## Analysis (spec, plan, tasks, code, evidence)
| Requirement | Verified by |
|---|---|
| FR-001 the switch (variants, kubeconfig files only, restart and wait, record, idempotent) | static checks (behavioural refusals), stub test, cluster test steps 1, 2, 4, 5 (switches, `--status`, re-runs) |
| FR-002 variant A is ArgoCD as installed | static checks (the patch sets no polling key, defaults recorded from the pinned release), spec 004's acceptance test (key unset), `--status` (variables absent in the running pods) |
| FR-003 variant B (fallback, relay, GitHub webhook, secret, ping) | cluster test step 3 and the settings table |
| FR-004 the relay (path gate, tunnel to the gate only, pinned, non-root, read-only, limits) | static checks with their self-test, exposure tests through the public URL |
| FR-005 the secret only on standard input | static checks, stub test with three deliberate leaks, the evidence scanned for the secret of the run |
| FR-006 `--status` | cluster test: JSON saved per step, consistency checks |
| FR-007 the probe | `detection_probe.py`, both distributions, diagnostics of undetected Applications |
| FR-008 checks, stub test, cluster test, CI job | `argocd/tests/*`, `.github/workflows/argocd-detection.yaml` (run collected after the PR) |
| FR-009 `docs/detection.md` and the decision records | the documents; static checks keep their key statements |
| FR-010 evidence | `evidence/` |
| SC-001, SC-002 | settings and switches tables |
| SC-003 | variant A table (the maximum is reported, including samples beyond the interval) |
| SC-004 | variant B table (all samples detected by the webhook, none by the fallback) |
| SC-005 | exposure table |
| SC-006 | stub test, the scan of the evidence for the run's secret |
| SC-007 | cleanup table |

Gaps found and accepted: the real GitHub path is measured on the host only (CI cannot create webhooks); n is 90 for polling and 240 for the webhook, from one host and one network; a Cloudflare quick tunnel has no uptime guarantee; the cause of the one `qa` miss of the first run is unknown.
