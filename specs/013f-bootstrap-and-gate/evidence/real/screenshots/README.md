# Screenshots of the real runs of 013f (evidence E6, thesis Chapter 5)

The terminal view of each of the three cells is in its own directory: `../bootstrap/<treatment>/screenshots/real-01.png` and `real-02.png` (made by `scripts/evidence/term_shot.py` from `real.log`; presentation only, the data are the tables and the raw files). The three cells side by side are in `../bootstrap/tables.md`.

| File | What it shows | How it was made |
|---|---|---|
| `argocd-bootstrap-applications-01.png` | The ArgoCD UI (v3.4.16) of the cluster of the `pull-polling` cell after its run: 13 Applications, all Synced and Healthy | the cluster kept with `--keep`, `argocd/tests/ui_window.py`, a headless browser; the cluster was removed afterwards with `--phase abort` |
| `github-bootstrap-push-run-infrastructure-01.png` | The dispatched run of `deploy-infrastructure.yaml` of the `push` cell: success | a headless browser that was not signed in, avatars hidden |
| `github-bootstrap-push-run-monitoring-02.png` | The same for `deploy-monitoring.yaml` | the same |
| `github-bootstrap-push-run-apps-03.png` | The same for `deploy-apps.yaml`: the images are verified, not rebuilt | the same |
