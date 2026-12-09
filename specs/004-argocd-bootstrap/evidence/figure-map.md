# Figure map: ArgoCD bootstrap (spec 004, infrastructure-repo-argocd)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations follow the issue "Thesis impact" (Ch. 5 §5.8.5, Appendix B.6 and B.7, Ch. 6 §6.1.2) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E8) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md`, timings table; `timings.csv` | E1 | Ch. 5 §5.8.5; Appendix B.6 | ArgoCD is installed from zero in dev, qa and prod; seconds until each workload is Ready |
| `tables.md`, running images table; `components.csv`, `../../../argocd/versions.env` | E2 | Ch. 6 §6.1.2 ("ArgoCD v3.x" becomes v3.4.16); Appendix A.4 | Every container in every cluster runs a digest recorded in `versions.env`; the version choice follows the upstream Kubernetes test matrix (`../../../docs/argocd.md`) |
| `tables.md`, settings table; `settings.csv` | E3 | Ch. 5 §5.8.5; Ch. 3 (variants A and B) | `timeout.reconciliation`, `server.insecure`, Dex off and resource limits are in Git and verified live; the API reports the pinned version |
| `tables.md`, metrics table; `metrics.csv` | E4 | Appendix B.7 | The three ArgoCD metrics endpoints answer with Prometheus text (the scrape itself is spec 008) |
| `tables.md`, repository access table; `repo-access.csv` | E5 | Ch. 5 §5.8.5 | The repo-server reads the public repository with no credential |
| `tables.md`, checks and negative tests tables; `checks.tsv`, `bootstrap.log` | E6 | Appendix B; Ch. 6 threats to validity | Non-loopback cluster refused, wrong checksum, image digest drift and a workload that is not Ready each stop the bootstrap; re-run reconciles; teardown removes everything; `~/.kube/config` unchanged |
| `tables.md`, footprint and host tables; `resources.csv`, `host.csv` | E7 | Ch. 6 §6.1.2 (host budget) | What ArgoCD costs per cluster next to the nine KIND nodes |
| `screenshots/argocd-login-*.png` | E8 | Ch. 5 §5.8.5 (figure) | The ArgoCD UI of each cluster after the bootstrap, through a loopback port-forward (login page only: no password is typed or shown) |
| `screenshots/bootstrap-*.png`, `bootstrap.log` | E8 | Appendix B (cited, not printed) | Terminal rendering and complete transcript of the acceptance test |
| `ci/argocd-bootstrap/` (`run.json`, `job.log`) and `screenshots/ci-argocd-bootstrap-01.png` | E8 | Appendix B | The acceptance test passing on a GitHub-hosted runner (`.github/workflows/argocd-bootstrap.yaml`, dev only: 42 checks, 0 failed, 2 min 33 s). The run tested commit `d834385` of this branch (the first run of the workflow, run 48370850456, failed because `argocd/lib/common.sh` was not committed: checklist, finding 8) |
| `env-manifest.json` | E1 | Ch. 4 §4.x environment | Host, tool versions, pins and commit of the run |
| `../../../docs/argocd.md` | - | Ch. 5 §5.8.5; Appendix A | Commands, pins, version rationale, polling interval, login and repository access |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows, where it came from; integrity of the evidence files |

## Notes
- The first cluster of the run is not a cold start (the negative tests ran on it first and pulled images): see the caption of the timings table and the checklist.
- The evidence was produced twice. The first run used a file that git did not track (checklist, finding 8); it was repeated from the corrected commit and only the second run is kept.
- The UI screenshots come from a separate session (`argocd-ui.md`), not from the acceptance test run, because the test removes ArgoCD at its end.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make argocd-evidence OTHER=<path of the push repository>        # needs no existing kind cluster, Docker, internet; about 25 minutes
sha256sum -c specs/004-argocd-bootstrap/evidence/SHA256SUMS      # same files; timings and footprint vary between runs
```
