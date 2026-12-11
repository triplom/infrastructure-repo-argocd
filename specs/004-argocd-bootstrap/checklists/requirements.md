# Specification quality checklist: ArgoCD bootstrap

**Created**: 2026-12-09 | **Spec**: [spec.md](../spec.md) | **Repository**: infrastructure-repo-argocd

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers (the one design question, the ArgoCD version, is decided in Assumptions with its reason)
- [x] All mandatory sections completed
- [~] Technology-agnostic: ArgoCD, kustomize and KIND are the subject of the feature; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (coverage list below)
- [x] Success criteria are measurable (SC-001 to SC-006)
- [x] Edge cases identified (unreachable registry or GitHub, partial previous install, no internet, network policies)
- [x] Scope bounded (applications and app-of-apps: spec 005; change-detection variants: 006; platform and monitoring scrape: 008; runner script: push spec 004)
- [x] Dependencies and assumptions identified (spec 002 clusters, Kubernetes 1.32.2, public repository)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `argocd/tests/static-checks.sh` (+ `--self-test`, 15 drifts), `argocd/tests/bootstrap.sh` (negative tests, install from zero, live checks, idempotence, teardown; dev in CI, all three clusters for the evidence), `scripts/parity-check.sh`
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-09)
Coverage, requirement to executable check:
- FR-001 pins: static checks (versions.env keys and formats, URL by commit, no branch/tag/stable, digests equal in kustomization and versions.env) and the bootstrap itself (checksum, rendered images). FR-002 bootstrap: the acceptance test (install, `READY` lines, re-run `reconciled`, three negative tests plus a non-loopback test, no `RESULT` on failure). FR-003 teardown: the test (namespace and CRDs gone, run twice: after a failed install and at the end).
- FR-004 settings: live checks of `argocd-cm`, `argocd-cmd-params-cm`, Dex replicas and limits. FR-005 credentials: refusal without variables; the path with real variables is **not exercised** (no token is used in tests, by design; it is reviewed by the static rules and shellcheck only).
- FR-006 legacy removal: static check (`legacy ... is removed`). FR-007 the test and the pull-only workflow (`actionlint`, static check of its properties); FR-008 this directory.
- SC-001 to SC-006: `timings.csv`, `components.csv`, `metrics.csv`, `repo-access.csv`, checks of step 1 and 5, `resources.csv`.

Findings that changed the work (all fixed, each with a check):
1. **Version.** The first plan said "ArgoCD v3.x" and 3.6.4 is the latest release; upstream's test matrix lists Kubernetes 1.32 only for 3.4. The pin is v3.4.16, recorded with its reason, and a static check rejects another minor.
2. **Legacy install.** The repository's `install.yaml` was a hand-trimmed v3.3.5 (491 lines against the 33 000 of the official manifest) and a workflow installed from `.../stable/...`. Both are removed.
3. **A forbidden-pattern rule that did nothing.** The pattern file used POSIX classes (`[[:space:]]`, copied from the grep-based spec 002 checker); Python's `re` silently treats them as a different construct, so the rules for `|| true`, `sudo` and `apt` never matched. The self-test reported "masked failure was not detected"; the patterns now use Python syntax and a check rejects any POSIX class.
4. **A self-test mutation that was too weak.** "docs without the version" replaced the first mention only; the check stayed green for the right reason but the self-test said "not detected". The mutation replaces every mention.
5. **First live run (dev): 38 of 41.** (a) `csv.writer` wrote CRLF line endings, so `awk` compared `yes\r`; fixed. (b) The controller and repo-server metrics were unreachable through the API server proxy: the upstream NetworkPolicies admit pods of any namespace (Prometheus) but not the proxy's host-network traffic, while the server's policy allows all. The test now reads the metrics through `kubectl port-forward` (plan D6); the second run on all three clusters passed 85 of 85.
6. **Gate findings on my own test.** constitution-lint flagged a `|| true` and `targetRevision: main`. The first was removed together with a weakness it hid: a "gone" check would have passed if `kubectl` itself failed; the checks now use count helpers that print nothing and fail when the API server cannot be asked. The probe resolves the commit of `main` once and pins it.
7. **Parity.** The first place for the table generator was `scripts/evidence/`, a parity directory; the file only exists here, so `parity-check.sh` failed. It moved to `argocd/tests/`.

8. **A file that was never committed (found by CI, not by me).** `argocd/lib/common.sh` was hidden by the `lib/` rule of `.gitignore` (the trap that hid `kind/lib` in spec 002), so it existed only on disk: every local run and the first evidence run passed, and the first CI run of the new workflow failed with "common.sh is missing". Fixed with a negation, a static check that every script of `argocd/` is visible to git (with a self-test drift), and a **repeat of the evidence run from the corrected commit**, because the first run had not used a fully committed tree.
9. **The same trap, older.** Looking for other hidden files showed that `specs/003*/evidence/build/` (six files per repository, cited by the figure maps and listed in `SHA256SUMS`) had never been committed either (`build/` rule). Separate fix PRs (push #32, pull #47) track the files and add a generic guard to the shared image static checks.

Residual risks, not closable in this spec:
- Metrics are verified at the endpoints, not at Prometheus: whether the upstream NetworkPolicies and the ServiceMonitor label `release: kube-prometheus-stack` let the scrape work is proven in spec 008.
- `kustomize build` (the `kustomize` gate and the bootstrap) fetches the manifest by commit over the network; only the bootstrap verifies the checksum, the gate does not. A moved or removed upstream commit would fail loudly, not silently.
- ArgoCD 3.4 is a supported minor today; its end of support during the thesis period is a threat to state in Chapter 6.
- The throw-away Application depends on GitHub and on the `docs/` path of `main`; a failure names which.
- **The timing of the first cluster is not a cold start.** The negative tests run on it first and the timed-out attempt (5 s) already pulls images into its nodes: in the evidence run dev was Ready in about a third of the time of qa and prod. The table caption says so; a cold-start comparison across clusters needs the experiment harness (spec 010), which resets the host between runs.

## Erratum (2026-12-10, found by spec 006)
Decision D4 and the settings table of the evidence say that `timeout.reconciliation: 180s` is "the upstream default". **It is not.** The pinned release (Argo CD v3.4.16, commit `49548d9`, application controller) has `defaultAppResyncPeriod = 120` and `defaultAppResyncPeriodJitter = 60`: the default interval between two checks of an Application is 120 to 180 s, and with the 180 s configured here it was 180 to 240 s. Spec 006 first set the true default explicitly and then found that this was still not the stock configuration: one key (`timeout.reconciliation`) feeds the controller AND the repo-server's revision cache, so writing it changes the cache too. The patch now sets **no** polling key (ArgoCD as installed: controller 120 s + 0 to 60 s jitter, revision cache 180 s), `argocd/versions.env` records those defaults as facts of the pinned release, the static checks require the keys to be absent, the acceptance test expects them unset, and `docs/argocd.md` is corrected. The evidence tables of this spec (and of spec 005, which shows the same setting) are kept unchanged as the record of what was configured then; nothing measured here depended on the interval.
