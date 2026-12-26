# Figure map of the analysis (spec 011)

Paths are relative to this directory. The tables are also in `results/tables.md`, numbered 1 to 10 in the order of their file names. One run per cell, except the repeated change detection.

| Artefact | Thesis location | Claim it supports |
|---|---|---|
| `results/T1-outcomes.csv`, `figures/F5-outcomes.png` | Ch. 6, overview of the results | What each treatment did in each scenario |
| `results/T2-deployment-time.csv`, `figures/F1-deployment-time.png` | Ch. 6, deployment speed (RQ1) | Where the time of a delivered change goes |
| `results/T3-change-detection.csv`, `figures/F2-change-detection.png` | Ch. 6, deployment speed (RQ1) | How long polling and a webhook take to notice a commit |
| `results/T4-drift.csv`, `figures/F3-drift.png` | Ch. 6, drift (RQ2) | Who corrects a drift, and how soon |
| `results/T5-faults.csv` | Ch. 6, reliability (RQ1) | What the mechanism reports and what becomes of the cluster after a fault |
| `results/T6-effort.csv` | Ch. 6, operational effort (RQ2) | Manual actions and size of each change |
| `results/T7-scale.csv`, `figures/F4-scale.png` | Ch. 6, scalability (RQ2) | Time to deploy 3, 5 and 10 applications |
| `results/T8a-argocd-loaded.csv`, `results/T8b-argocd-install.csv` | Ch. 6, overhead (RQ2) | What ArgoCD costs in a cluster; the push runner was not measured |
| `results/T9-hypotheses.csv` | Ch. 6 summary, Ch. 7 | What was observed for each hypothesis and the author's outcome |
| `env-manifest.json` | Appendix E | The commit the tables and figures were generated at |
| `tests/` | Appendix B | A number cannot differ from the data unnoticed |
| `ci/` | Appendix B | The checks pass on a hosted runner (commit `378a4ed`) |

## What becomes of the figures and tables of Chapter 6 of thesis v13

| v13 | What it showed | In v14 |
|---|---|---|
| Figures 28-31 | Screenshots of the clusters | Dropped from Chapter 6: a screenshot carries no measurement. The environment is given by the evidence of specs 002 and 008 |
| Figures 32-35 | ArgoCD UI | Chapter 5: `../../010-final-pass/evidence/real/screenshots/argocd-bootstrap-applications-01.png` |
| Figure 36 | Grafana, deployment metrics of push | Dropped: no time is read from Grafana. T2, F1 |
| Figure 37 | GitHub Actions pipelines | Chapter 5: the `github-*-push-run-*.png` screenshots of spec 010 |
| Figures 38-41 | Headlamp during an incremental deployment | Dropped: watched by hand. T2, F1 |
| Figures 42-45 | GitHub Actions deployment runs | T2, F1; screenshots of spec 010 in Chapter 5 |
| Figure 46 | Deployment time, push against pull | T2, F1, T3, F2 |
| Figure 47 | Grafana, compute | T8a, T8b |
| Figures 48-51 | Scaling the replicas of an application up and down | T7, F4 (the number of applications, not of replicas) |
| Figure 52 | Drift detection and recovery | T4, F3 |
| Figures 53-58 | Promotion and maintenance screenshots | T6, T1 |
| Figure 59 | Pipeline performance, success rate | T5, T1, F5 |
| Tables 4, 5 | Resources of all pods, dev and qa | T8a, T8b |
| Figure 60 | Radar chart | Dropped: its scores were not measured. F5 |
| Table 6, Figure 61 | Summary of the metrics | T9 |
| Section "Security Assessment" | Security comparison | Dropped with RQ3 (2026-12-24) |
