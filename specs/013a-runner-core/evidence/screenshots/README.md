# Screenshots (spec 013a, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `runner-tests-01.png` | Terminal rendering of `../evidence.log`: the exit codes of the suites, the number of test cases, the deliberate defects caught and the static checks | `experiments/tests/evidence.sh` (`scripts/evidence/term_shot.py`) | 2026-12-19 | none needed: the log holds no host name, user name or path (the leak scan of the evidence found none) |
| `../real/<treatment>/screenshots/real-01.png`, `real-02.png` | Terminal rendering of `real.log`, the transcript of each real run (push, pull-polling, pull-webhook) | `experiments/run.py` (`term_shot.py`) | 2026-12-19 | the home directory and the paths of the repositories are replaced in the transcript before it is written (`~`, `<repo>`, `<push-repo>`); the leak scan of the evidence found no user or host name |
| `../real/pull-polling/screenshots/argocd-app1-dev-tree-01.png` | The ArgoCD UI (v3.4.16) of the dev cluster after the polling run: `app1-dev` Healthy and Synced to the head of `main`, the last sync, the resources (ConfigMap, Service, Deployment at `rev:3`, HTTPRoute, ServiceMonitor) | headless browser through `argocd/tests/ui_window.py` (loopback only, logs in by itself) | 2026-12-19 | the page text was checked for the names of the owner before the image: only `github-actions[bot]` appears as an author |
| `../real/pull-polling/screenshots/argocd-app1-dev-history-01.png` | The history of `app1-dev`: the syncs of the tag commits of the bot, each initiated by the automated sync policy | same | 2026-12-19 | same check |
| `../real/pull-polling/screenshots/ci-pipeline-change-01.png`, `ci-pipeline-revert-01.png` | The run pages of `ci-pipeline` for the change and for its revert (jobs, durations) | headless browser, anonymous view of the public repository | 2026-12-19 | the page text was checked for the names of the owner; the avatars were hidden |

The images are presentation only; the evidence is the data they show (`tables.md` and the files it names).

## How the browser images were made
```bash
export PATH=$PWD/.tools/bin:$PATH
experiments/run.py --treatment pull-polling --scenario incremental-change --github --keep --evidence DIR        # the dev cluster stays after the run
python3 argocd/tests/ui_window.py --kubeconfig .tools/experiments/pull-polling/kube/dev-cluster.kubeconfig --env dev --target argocd --port 13000 &
# headless browser, viewport 1600 wide: http://127.0.0.1:13000/applications/argocd/app1-dev?view=tree
#   and ...?view=tree&conditions=false&rollback=0 (the history panel)
KIND_KUBECONFIG_DIR=$PWD/.tools/experiments/pull-polling/kube kind/teardown-kind.sh dev
```
`ui_window.py` listens on 127.0.0.1 only, refuses a kubeconfig whose API server is not loopback and logs in by itself, so no password reaches a screen or a log. The run pages were opened without a login.
The `SHA256SUMS` of `real/pull-polling/` was recomputed after the browser images were added to it.
