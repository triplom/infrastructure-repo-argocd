# Implementation Plan: Change-detection variants

**Branch**: `006-change-detection-variants` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

## Summary
A switch (`argocd/set-detection.sh`) puts a cluster into variant A (the real ArgoCD default polling, 120 s + up to 60 s jitter) or variant B (GitHub `push` webhook through a path-gating relay, polling only as a long fallback). A probe measures the latency from `git push` to "the Application has seen the new commit" the same way under both variants. Static checks, a stub test of the secret handling, a cluster test and a CI job protect it; the evidence is the distribution, the settings read from the pods and the negative tests of the relay.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: settings in effect per cluster and variant, read from the running pods (interval, jitter: absent under A; webhook secret present yes/no, relay Ready, webhook on GitHub), `--status` JSON | `detection.sh` (`status-<env>-<variant>.json`) | Ch. 3 / Ch. 6 §6.1.2 (variants A and B); Appendix B | The variant a run used can be proved; A is ArgoCD as installed, B is webhook plus a 3600 s fallback |
| E2 | Table: the sequence poll, webhook, poll, webhook in all three clusters: seconds per switch, state after each, idempotent re-run | `switch.csv`, `checks.tsv` | Appendix B; Ch. 6 methodology | The switch is reproducible and verifiable |
| E3 | Table and figure: `T_detect` under variant A (n >= 30): min, quartiles, median, p90, max, mean, against what the defaults imply; ECDF | `detect-poll.csv`, figure | Ch. 6 §6.x (explains pull-based deployment time); Ch. 5 | The detection latency of default polling is a distribution that reaches beyond the 180 s interval (revision cache), not "three minutes" |
| E4 | Table and figure: `T_detect` under variant B (n >= 30), the same quantiles, decomposition (push to GitHub delivery, delivery to refresh), share by webhook vs fallback; ECDF next to A | `detect-webhook.csv`, `deliveries.json`, argocd-server log excerpts | Ch. 6; RQ1_H1 background | The webhook replaces the wait by seconds; what the relay adds |
| E5 | Table: exposure tests through the PUBLIC URL (paths, methods, signature right / wrong / missing) and GitHub's own delivery status for ping and push | `exposure.csv`, `deliveries.json` | Ch. 6 threats to validity; Appendix B | Only the signed `POST /api/webhook` reaches ArgoCD; GitHub's deliveries answer 200 |
| E6 | Table: secret handling (stub test: argv and files of the generated secret; repository and evidence scan; Secret key present, value never read) | `stub-test.log`, `checks.tsv` | Ch. 6 threats to validity (security of the relay) | The secret never leaves standard input |
| E7 | Documents: `docs/detection.md`, decision records `006-*.md` | written | Ch. 6 threats to validity; Ch. 3 | What the relay is, exposes and risks; why cloudflared and a gate, why the fallback is 3600 s |
| E8 | Screenshots: terminal rendering of the acceptance test; CI run | `term_shot.py`, `collect-ci-run.sh` | Appendix B | The test passing |
| E9 | Table: after the run, no webhook of the repository and no `detect/*` branch remain; the footprint of the relay (node memory before and after) | `cleanup.json`, `resources.csv` | Ch. 6 (cost of variant B) | The experiment leaves nothing behind; the relay's cost |

## Technical Context
Bash (`set -euo pipefail`, shellcheck clean), kubectl 1.32.13, kustomize 5.8.3, Python 3 (stdlib; Pillow for the figure, already used by the terminal screenshots), `gh` for GitHub (host only), `curl`, `openssl`. ArgoCD v3.4.16. Images: `cloudflare/cloudflared` 2026.12.0 and `nginxinc/nginx-unprivileged` stable-alpine-slim (the digest the php demo already pins), by digest. Constraints: loopback clusters only, explicit kubeconfig files, no secret in argv or files, no `latest`.

## Constitution Check
I every version and digest recorded and checked, the polling default corrected to the verified one; II pull-only files (the push scenario has no controller), shared files untouched; III the relay is a Git-defined overlay, the variant is a recorded state; IV timeouts explicit, every failure loud, nothing masked; V no secret in Git: the secret is generated at switch time and travels on standard input, the tunnel has no credential; VI static checks with self-test, the stub test and the cluster test are written before the script they check; VII every number in the evidence comes from raw CSV/JSON; VIII names unchanged (`argocd` namespace, new `webhook-relay` and `detection` objects named in the plan); IX kubeconfig files only, loopback only, `~/.kube/config` asserted unchanged; the GitHub side is the only external effect and is bounded (see Risks). No violations.

## Design decisions
- **D1 Variant A is ArgoCD as installed: the polling keys are left UNSET.** The defaults (controller 120 s + 0 to 60 s jitter, repo-server revision cache 180 s) are recorded in `argocd/versions.env` as facts of the pinned release, not as manifest values, because one key feeds both the controller and the repo-server: writing `120s` would change the cache to 120 s. Spec 004's 180 s was an error; corrected here (patch, static checks, acceptance test, docs, erratum in 004's checklist).
- **D2 Variant B keeps a long fallback (3600 s, `--fallback`)**, not 0: upstream advises against 0 (a lost webhook would never be noticed), and a long interval keeps polling from explaining a detection inside a run. Recorded in `docs/decisions/006-fallback-interval.md`. The jitter stays 60 s so that the two variants differ by the interval and the hook only.
- **D3 Relay: Cloudflare quick tunnel + a path-gating nginx**, in one pod of the `argocd` namespace, no account, no credential. GitHub delivers the signed payload unchanged to the gate, which forwards only `POST /api/webhook` to `argocd-server`; ArgoCD verifies the HMAC itself (end to end). Rejected: smee.io (outbound-only, which is attractive, but a third party parses and forwards the payload, so the HMAC may not survive; not tested here); exposing `argocd-server` directly through the tunnel (would publish the UI and API); a host-side relay with port-forwards (fragile during measurements). Recorded in `docs/decisions/006-webhook-relay-cloudflared.md`.
- **D4 The secret** is generated per cluster at switch time with `openssl rand`, kept in a shell variable, written to `argocd-secret` (`webhook.github.secret`) through a patch read from standard input and to GitHub through `gh api --input -`; never an argument, file, log line. A stub test with fake `kubectl`/`gh` proves it.
- **D5 State**: a ConfigMap `detection` (variant, fallback, tunnel URL, GitHub hook id, time) is the record `--status` compares with the live settings; spec 004's bootstrap re-run resets the interval to 120 s, which `--status` then reports as a disagreement for a cluster recorded as `webhook`.
- **D6 Probe**: ten Applications (`detect-probe-NN`, project `detection-probe`, manual sync, path `detection/probe`) follow ten branches `detect/probe-NN`; one `git push` updates all ten; per Application the time of the first `kubectl get --watch` event with the new revision, relative to the return of the push. The same code runs under both variants. One-second resolution is not needed: events arrive in milliseconds.
- **D7 GitHub side effects are bounded**: webhooks are created by the script and deleted by `poll` and by `--cleanup-hooks`; probe branches live under `detect/` (pushes to non-`main` branches trigger no workflow of this repository) and are deleted at the end; the test asserts that nothing remains.
- **D8 CI**: the hosted runner cannot create webhooks, so the CI job runs the static checks, the stub test and the cluster test in the mode without a GitHub hook, replacing GitHub by a synthetic signed `push` sent to the PUBLIC tunnel URL; the real GitHub path and the two distributions are measured on the host.

## Files
```
argocd/set-detection.sh   argocd/lib/detection.sh?   (variant logic, state, status)
argocd/versions.env       (ARGOCD_RECONCILIATION=120s, ARGOCD_RECONCILIATION_JITTER=60s, WEBHOOK_FALLBACK=3600s, relay images and digests)
infrastructure/argocd/detection/relay/{kustomization.yaml,deployment.yaml,gate.conf}
infrastructure/argocd/install/patches/argocd-cm.yaml   (120s + jitter)
argocd/tests/{detection_checks.py (called by static_checks.py), detection_stub_test.sh, detection.sh, detection_probe.py, detection_evidence_tables.py}
docs/{detection.md,argocd.md}  docs/decisions/{006-webhook-relay-cloudflared.md,006-fallback-interval.md}
.github/workflows/argocd-detection.yaml   Makefile   README.md
specs/006-change-detection-variants/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
specs/004-argocd-bootstrap/checklists/requirements.md   (erratum)
```

## Risks
- **External effects** on the public repository (temporary webhooks, branches `detect/*`) and a public, path-gated endpoint while the relay runs: the live phase needs the owner's go-ahead.
- Cloudflare quick tunnels are offered for testing and development, without uptime guarantee: stated as a limit; the fallback interval covers a lost delivery.
- GitHub's delivery time varies and is outside the experiment: reported, not tuned.
- Docker Hub rate limits for the two relay images on shared CI runners: the CI job pulls them once.
- Restarting the controller resets the refresh timers: measurements start after the restart has settled.
