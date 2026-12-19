# Checklist: Timing events of the pull scenario (spec 009)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E9)
- [x] Scope bounded: the harness and the scenarios (010), the analysis (011), the thesis text, and the real webhook run while Cloudflare does not publish quick-tunnel names are out of scope; the webhook variant is not simulated (D5; the name of the quick tunnel resolved on 2026-12-18 and the real run was made, see Outcome in spec.md)
- [x] The design decisions D1 to D6 are written for the owner's review before the implementation starts
- [x] Design reviewed by the owner (at the pull request: merged with the owner's go-ahead on 2026-12-19)

## Analysis against the evidence (2026-12-18)
- [x] FR-001: `argocd_events.py` has `github`, `watch`, `events`; standard library, only `gh` and `kubectl`, explicit kubeconfig, loopback only (static check), no `|| true` (static check).
- [x] FR-002: the collector refuses, saying why, a missing time, a gap before the first record that names the revision, a watch that started late, an operation of another revision or one that did not succeed (cases of `argocd_events_test.py`, `evidence/tables.md` Tables 3 to 5).
- [x] FR-003: `docs/events.md` and `events.py` identical in both repositories (`parity-check --other`, push PR #51); the vocabulary table is generated and checked against the document; ArgoCD's metrics named as not the instrument.
- [ ] FR-004 **deviation, accepted**: the tests were written together with the code, not before it and not shown failing first. What replaces that proof: the self-test mutates the code one way at a time (26 defects of the collector, 22 of `events.py`) and requires the tests to fail for each; all are caught (`evidence/tables.md` Tables 4 and 5). They run in hosted CI (`events-checks`, `quality-gates`).
- [x] FR-005: `real-events-run.sh` refuses without `--github`, takes the safety of the earlier real runs (a static check lists the rules) and ran twice without a failed check (`real-polling/`, `real-webhook/`).
- [x] FR-006: legacy names and non-existent ArgoCD metric names fail the static checks (each with a deliberate drift in the self-test).
- [x] FR-007: `argocd-events.yaml` passed on a hosted runner (`evidence/ci/events-checks/`).
- [x] FR-008: `collect-ci-run.sh` through the API with its test and self-test; the push `grafana_window.py` daemon timer (push PR #51).
- [x] SC-001: the polling run validates complete; both clock offset intervals are narrower than one second (`real-polling/tables.md` Table 5); every interval has its uncertainty (Table 4); the pods run the new image (`events.py cluster --expect-image`); the operation is for the tag commit (`named_by`, Table 3).
- [x] SC-002: every deliberate defect caught; hosted CI green, including the detection job that needs a quick tunnel.
- [x] SC-003: `main` holds the tree it had before plus eight net-zero commits; no cluster is left; `~/.kube/config` unchanged (a check of each run).
- [x] SC-004: the webhook variant was run for real (`real-webhook/`); nothing was simulated.
- [x] Decisions D1 to D6 written before the implementation; findings of the real runs added to the decision record, none changes a decision.
- [x] Design reviewed by the owner (at the pull request: merged with the owner's go-ahead on 2026-12-19)
