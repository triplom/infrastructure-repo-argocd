# Screenshots (spec 009, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `events-tests-01.png` | Terminal rendering of `../evidence.log`: the exit codes of the test suites, the counts of the cases and the deliberate defects caught | `argocd/tests/events_evidence.sh` (`scripts/evidence/term_shot.py`) | 2026-12-18 | none needed (no host path: the log is written with `<repo>`) |
| `../real-polling/screenshots/real-01.png`, `real-02.png`; `../real-webhook/screenshots/real-01.png`, `real-02.png` | Terminal rendering of `real.log`, the transcript of each real run | `argocd/tests/real-events-run.sh` (`term_shot.py`) | 2026-12-18 | the repository path is `<repo>` and the home directory `~` in the log itself |
| `../real-polling/screenshots/argocd-app1-dev-tree-01.png` | The ArgoCD UI (v3.4.16) of the dev cluster after the polling run: `app1-dev` Healthy and Synced to the head of `main`, the last sync, the resources (ConfigMap, Service, Deployment at `rev:3`, HTTPRoute, ServiceMonitor) | headless browser on a loopback window (`argocd/tests/ui_window.py`) while the cluster was kept (`--keep`) | 2026-12-18 | none needed: the commit author shown is the pipeline's bot (`github-actions[bot]`); the page text was checked for the user and host name before the image |
| `../real-polling/screenshots/argocd-app1-dev-history-01.png` | The history of `app1-dev`: the three syncs (the baseline, the change's tag commit and the revert's tag commit), each initiated by the automated sync policy and taking 1 s | same | 2026-12-18 | the author name and e-mail of the baseline commit (a person) were replaced by "[author hidden]" in the page before the image and the page text was checked; the other two authors are the bot |
| `../real-polling/screenshots/ci-pipeline-change-01.png`, `ci-pipeline-revert-01.png` | The run pages of `ci-pipeline` for the change and for its revert (jobs, durations) | headless browser, anonymous view of the public repository | 2026-12-18 | the avatar was hidden; the public handle of the repository owner remains |

The images are presentation only; the evidence is the data they show (`tables.md` and the files it names).

## How the browser images were made
```bash
export PATH=$PWD/.tools/bin:$PATH
argocd/tests/real-events-run.sh --github --evidence DIR --variant poll --keep        # the dev cluster stays after the run
python3 argocd/tests/ui_window.py --kubeconfig .tools/real-events/kube/dev-cluster.kubeconfig --env dev --target argocd --port 13000 &
# headless browser, viewport 1600 wide: http://127.0.0.1:13000/applications/argocd/app1-dev?view=tree
#   and ...?view=tree&conditions=false&rollback=0 (the history panel; the author of the baseline commit hidden in the page first)
KIND_KUBECONFIG_DIR=$PWD/.tools/real-events/kube kind/teardown-kind.sh dev
```
`ui_window.py` listens on 127.0.0.1 only, refuses a kubeconfig whose API server is not loopback and logs in by itself, so no password reaches a screen or a log. The run pages were opened without a login.
