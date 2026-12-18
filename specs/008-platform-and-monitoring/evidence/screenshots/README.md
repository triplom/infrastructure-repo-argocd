# Screenshots (spec 008, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `platform-01.png` to `platform-05.png` | Terminal rendering of `../platform.log`, the complete live test: the offline checks, then for dev, qa and prod one cluster at a time: the cluster and ArgoCD, `argocd/root.sh` with the real values, every child Synced and Healthy from the pinned charts in the order of the waves, the platform, the monitoring, the three refusals by the projects, the second `root.sh`, the control of the HTTPRoute health (dev), the cluster removed | `scripts/evidence/term_shot.py` from the log | by the wrapper at the end of the evidence run (commit `75cd304`) | none needed: the log holds no host or user name, no home path and no password (the run asserts it) |
| `argocd-applications-table-dev-01.png` | The ArgoCD UI (v3.4.16) of the dev cluster: the 13 Applications, each Synced and Healthy, with their project, source (the four charts with their pinned versions: cert-manager v1.20.5, kube-prometheus-stack 92.22.0, metrics-server 3.14.0, traefik 42.4.3; every other child a path of this repository), target revision and destination; the filters count 13 Synced, 13 Healthy, 13 Sync OK | headless Chromium on `argocd/tests/ui_window.py --target argocd`, on a kept dev cluster (`platform.sh --keep`, commit `f22b00b`) | 2026-12-18 | the page text was checked for the author's name, the e-mail domain, `@` and `password` before the image was saved |
| `argocd-root-tree-dev-01.png` | The resource tree of the `root` Application: the 12 child Applications it created from Git, each Healthy and Synced, and the AppProjects (`apps`, `monitoring`, `platform`, ...), 8 to 9 minutes after the start of `root.sh` | same | 2026-12-18 | the **Author** row of the sync-status panel (the commit author's name, organisational unit and e-mail) was hidden by the capture before the image was saved; the same text check as above |
| `grafana-gitops-apps-dev-01.png` | Grafana of the dev cluster, reached **through the Gateway** (Traefik, HTTPS, the certificate verified against the local CA, host `grafana-dev.gitops.local`), the dashboard `GitOps applications` loaded from Git: request rate and latency p95 of `app1-dev` and `app2-dev`, available replicas, container restarts; `Server errors` shows "No data" because no request failed (the panel is a share of 5xx) | headless Chromium on `argocd/tests/ui_window.py --target grafana`, same kept cluster | 2026-12-18 | none needed: the login is added by the window inside its own process from the Secret (no password on the screen, in a URL or in a log); the page text was checked for `password` |

| `ci-platform-checks-01.png`, `ci-argocd-root-01.png`, `ci-argocd-detection-01.png` | The hosted runs of this pull request (#73, commit `9706c3b`): `ArgoCD platform checks` (static checks, the chart digests, their tests and self-tests) Success, `ArgoCD root application` (the live acceptance test of spec 005 on a throw-away cluster on a GitHub-hosted runner) Success, and `ArgoCD change detection` (the live test of spec 006) **Failure**, with the cause in `../ci/argocd-detection/job.log` (an upstream fault: the name of the quick tunnel never resolved) | the run pages, anonymous headless Chromium; the data is `../ci/<label>/run.json` | 2026-12-18 | the account avatar and the name of the account that opened the pull request were hidden; the page text was checked for the author's name, the e-mail domain and `@`; the page is cut above the reviewer list |

The images are presentation only; the evidence is the data they show (`tables.md` and the files it names).

## How the three browser images were made
```bash
export PATH=$PWD/.tools/bin:$PATH
argocd/tests/platform.sh --keep --revision 008-platform-and-monitoring           # dev cluster and the whole stack stay up (29 checks)
kind export kubeconfig --name dev-cluster --kubeconfig .kube/dev-cluster.kubeconfig
python3 argocd/tests/ui_window.py --kubeconfig .kube/dev-cluster.kubeconfig --env dev --target argocd  --port 13000 &
python3 argocd/tests/ui_window.py --kubeconfig .kube/dev-cluster.kubeconfig --env dev --target grafana --port 13100 &
# headless browser, viewport 1600 wide: http://127.0.0.1:13000/applications?view=table&showFavorites=false (20 per page, height 1250),
#   http://127.0.0.1:13000/applications/argocd/root?view=tree (height 1700), http://127.0.0.1:13100/d/gitops-apps?from=now-30m&to=now (height 1000)
kind/teardown-kind.sh dev
```
`ui_window.py` listens on 127.0.0.1 only, refuses a kubeconfig whose API server is not loopback, logs in by itself (ArgoCD: the session cookie from the initial admin Secret; Grafana: basic authentication from `grafana-admin`, forwarded to the Gateway on its loopback host port with the server name `grafana-dev.gitops.local` and the CA of the cluster) and stops after `--seconds` (default 900).
