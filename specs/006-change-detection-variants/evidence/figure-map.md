# Figure map: change-detection variants (spec 006, infrastructure-repo-argocd)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations follow the issue "Thesis impact" (Ch. 3 / Ch. 6 methodology and threats to validity, the explanation of pull-based deployment time) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E9) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md` settings table; `raw/status-<env>-<step>.json` | E1 | Ch. 3 variants A and B; Ch. 6 §6.1.2; Appendix B | The variant a run used can be proved from the running pods: A is ArgoCD as installed (no polling variable), B is the webhook with a 3600 s fallback, the secret present, the relay Ready |
| `tables.md` switches table; `switch.csv` | E2 | Appendix B; Ch. 6 methodology | The switch is reproducible (poll, webhook, poll, webhook, idempotent re-run, poll) in all three clusters; how long it takes |
| `tables.md` variant A table and figure; `detect-poll.csv`, `detection-ecdf.png` | E3 | Ch. 6 (explains pull-based deployment time); Ch. 5 | Default polling detects a commit after a distribution of seconds that reaches beyond the 180 s interval, because of the repo-server's revision cache; the per-round rows show that the distribution depends on the phase of the refresh timers |
| `tables.md` variant B table, both-variants table and figure; `detect-webhook.csv`, `raw/deliveries-<env>.json`, `raw/<env>-webhook-server.log` | E4 | Ch. 6; research design RQ1_H1 | The webhook replaces the wait by seconds; GitHub's own delivery record (status and duration) and ArgoCD's own log agree with the probe; the first round after a switch is slower |
| `tables.md` exposure table; `exposure.csv` | E5 | Ch. 6 threats to validity; Appendix B | Through the public URL only a correctly signed `POST /api/webhook` reaches ArgoCD |
| `tables.md` secret-handling table; `raw/stub-test.log` | E6 | Ch. 6 threats to validity (security of the relay) | The generated webhook secret travels only on standard input; three deliberate leaks are caught by the test |
| `../../../docs/detection.md`, `../../../docs/decisions/006-*.md` | E7 | Ch. 6 threats to validity; Ch. 3 | What the relay is, exposes and risks; why a tunnel behind a gate and not smee.io; why the fallback is 3600 s; why variant A leaves the keys unset |
| `screenshots/detection-*.png`, `detection.log` | E8 | Appendix B (cited, not printed) | Terminal rendering and complete transcript of the acceptance test |
| `ci/argocd-detection/` (`run.json`, `job.log`), `ci/quality-gates/run.json`, `screenshots/ci-argocd-detection-01.png` | E8 | Appendix B | The static checks with their self-test, the stub test and the acceptance test without GitHub (the relay, the exposure tests and a signed push sent to the public URL) passing on a GitHub-hosted runner, and the quality gates of the same commit (`6a5bb7a`; the code is that of the evidence commit `beb6ae1`, documents only after it) |
| `tables.md` cleanup table; `raw/cleanup.json`, `raw/teardown.txt` | E9 | Ch. 6 (cost and hygiene of variant B) | After the run no webhook and no `detect/*` branch is left on GitHub |
| `env-manifest.json` | E1 | Ch. 4 §4.x environment | Tool versions, pins and commit of the run |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows; integrity of the evidence files |

## Notes
- **Unit of measurement**: `T_detect` is the time from the return of `git push` (the host's clock) to the first Kubernetes watch event that shows the new commit in the status of a probe Application (the same clock). Ten probe Applications per cluster follow ten branches; one push updates all of them, so the ten samples of a round in a cluster are not independent (they share the repository's revision cache and the controller's queue). Report the rounds, not only the pooled quantiles.
- **A first full run (not kept) saw one cluster miss a whole webhook round**: ten probe Applications of `qa-cluster` did not report the new commit within 120 s in the first webhook round although GitHub's record showed every delivery to that cluster answered 200. No diagnostics had been saved, the cause is unknown, it did not happen in the second run (all samples of all webhook rounds were detected, and the run saved diagnostics for such a case). It is a reminder that variant B has a failure mode that polling does not (a refresh that does not result in a detection, with the fallback an hour away), and the harness must treat a timeout as an outcome.
- **The first round after a switch is slower under both variants** (see the per-round rows): the Applications were just created or the components just restarted. The harness (spec 010) should discard or report a warm-up round.
- The polling distribution comes from three rounds of ten Applications in three clusters (the clusters run at the same time on one host, so they share its load); the webhook distribution from eight rounds. These are validation measurements of this spec, not the experiment of the thesis (n >= 30 per treatment and scenario inside the full protocol, spec 010).
- GitHub's delivery time is outside the experiment's control; the table of deliveries shows what GitHub waited for the answer, not the time GitHub took to send it.
- The webhooks and branches were created for the run and removed at its end; the cleanup table and the checks assert it.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
gh auth login -s repo        # the experimenter's login stays on the host
make detection-evidence OTHER=<path of the push repository>      # needs the owner's go-ahead (temporary webhooks and branches on the public repository); about 55 minutes
sha256sum -c specs/006-change-detection-variants/evidence/SHA256SUMS
```
