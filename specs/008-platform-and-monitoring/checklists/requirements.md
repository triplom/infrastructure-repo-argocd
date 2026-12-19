# Checklist: Platform and monitoring through ArgoCD (spec 008)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E10)
- [x] Scope bounded: promotion (007), change detection (006), the ArgoCD events (009) and the experiments (010 to 013) are out of scope
- [x] The design decisions D1 to D9 are written for the owner's review before the implementation is far (D10 was added by the live runs and is in the decision record)
- [x] Design reviewed by the owner (D1 to D10 were listed for review in the pull request; the owner merged it on 2026-12-18)

## Analysis (filled at the end, 2026-12-18)
Evidence: `../evidence/` (run at `75cd304`, 90 checks, 0 failed); `tables.md` numbers refer to it.

| Requirement | Verified by |
|---|---|
| FR-001 chart entries, wave offsets, schema | `root-app/values.schema.json`, `root_checks.py` (rendered children), `platform_checks.py`; live: tables 1 and 3 (12 children per cluster, four multi-source chart children, no inline values) |
| FR-002 order of the platform and the monitoring | table 1 (waves -10 to -6, 0 to 2, 10), table 4 (no child created before a lower wave was Synced and Healthy), decision D4 and D10 |
| FR-003 versions, repositories and values equal `versions.env`; digests verified in CI | table 3, table 16 (`argocd/verify-charts.sh`, four digests match), the static check against `versions.env`; the run-time guarantee is weaker (D2) |
| FR-004 vendored Gateway API bundle, SHA-256 and version checked, server-side apply | static check of the bundle (mutation: altered bundle detected), table 1 (`gateway-api-crds` Synced and Healthy) |
| FR-005 Grafana Secret by `root.sh`, never in Git | table 8 (login 200 with the Secret, 401 with another), table 14 (the repeat does not regenerate it), the run asserts the password is in no file or log |
| FR-006 explicit whitelists, pinned repositories, no wildcard | table 13 (wildcards 0), table 12 (refusals), static check equal to the rendered kinds (both ways) |
| FR-007 HTTPRoute health revisited | decision D7; tables 10 and 11 (the upstream check reports the Gateway's answer; the control shows the old override hid a route nothing accepts) |
| FR-008 legacy parts removed, a static check forbids their return | table 18 (74 files removed), table 19 (ratchet 77 to 4), static checks and mutations (ingress-nginx, app-of-apps-*, apps/prometheus return) |
| FR-009 static checks with self-test, live test, CI job, evidence, decision record | table 15 (263 checks, 137 drifts detected), `platform.sh`, `.github/workflows/argocd-platform.yaml`, `docs/decisions/008-platform-and-monitoring.md` |
| FR-010 seconds to Healthy per Application, host memory and load | tables 1, 2, 5 and `host.csv` |
| SC-001 | tables 1, 2 and 4 in dev, qa and prod |
| SC-002 | table 7 (HTTPS 200, certificate verified by the local CA, redirect 301), table 8 (Grafana, targets up) |
| SC-003 | table 17 (parity), table 3 and 16 (pins, digests); the bundle check |
| SC-004 | table 18 and 19; static check forbids a file that installs ingress-nginx |
| SC-005 | table 13 and 12 |
| SC-006 | table 5 and table 1 from a clean committed tree (`env-manifest.json`: `tracked_files_modified: false`) |
| Regression of the older live tests | `argocd/tests/root.sh --control` (43 checks) and `argocd/tests/promotion.sh --github` (58 checks) against the branch: no evidence regenerated, they are the records of specs 005 and 007 |

Open at the pull request: the owner's design review (D1 to D10), and the hosted CI run.
