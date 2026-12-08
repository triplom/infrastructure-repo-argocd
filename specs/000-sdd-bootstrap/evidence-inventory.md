# Evidence inventory — what supports the numbers in thesis v13?

Purpose: record, before any rewrite, which claims of Chapter 6 / the abstract / the papers can be
traced to data, so that the new experiment (spec 010) replaces unsupported claims instead of
repeating them. This document states facts found in the repositories and workspace; it makes no
assumption about data that may exist elsewhere (see "Open question for the author").

## Claims under review

| Claim (thesis v13) | Where |
|---|---|
| Push mean 34.2 s (σ 3.8, n=30) vs pull 18.1 s (σ 1.4, n=30); Mann-Whitney U=47, p<0.001; "47% reduction" | Ch.6 §6.2.1.5, Ch.7, Ch.8, Table 6, abstract-level claims |
| Drift detected in < 2 s; push drift recovery "manual, ~10 min" | §6.2.2.3, Table 6 |
| "65% reduction in YAML modifications" | §6.2.3, Table 6 |
| Radar-chart scores (Fig. 60) | §6.5.3.1 |

## What was searched and found

1. **Repositories (full history, both repos):** no script, CSV, notebook or log that records repeated
   deployment timings; no occurrence of 34.2, 18.1, `47%`, or a statistical test in any tracked file.
2. **Measurement scripts that existed in history** (removed in `39be632`, 2026-03-24, pull repo;
   `0133991` push repo): `test-metrics-chapter6.sh`, `validate-chapter6-metrics.sh`,
   `monitor-gitops-pipeline.sh`, `thesis-dashboard.json`, `test-end-to-end-workflow.sh`,
   `validate-external-apps-workflow.sh`. They print **point-in-time status** (application counts,
   health/sync state, last `finishedAt`, memory of ArgoCD pods). None runs a repeated
   commit-to-ready timing loop. The closing "next steps" of `validate-chapter6-metrics.sh` list
   "collect data over time", "compare against push-based scenario" as *still to do*.
3. **Prometheus recording rules** (`apps/prometheus/base/thesis-chapter6-metrics.yaml`, commit
   `3ae45ae`): all rules carry the label `deployment_method: "pull-based"` or no method; there is no
   push-based equivalent. Notable definitions:
   - `rq1_deployment_time_improvement:percentage` = (avg incremental duration *now* − avg incremental
     duration *offset 1d*) / (…*offset 1d*) × 100, i.e. **ArgoCD vs ArgoCD yesterday**, not push vs pull.
   - `drift_detection_duration_seconds` = `increase(argocd_app_reconcile_count{...}[5m]) > 0`, i.e. a
     boolean/count, not a duration.
   - `rq2_operational_complexity:score` = 0.3·CPU + 0.3·memory/1024/1024 + 0.4·scalability time, a
     weighted sum of unrelated units.
   - `rq2_human_error_reduction:count` = `sum(self_healing_actions:count)`; self-healing count is not
     a human-error measure.
4. **Workspace (`~/ISCTE/THESIS`):** no spreadsheet, CSV, notebook or analysis script. The values
   34.2 / 18.1 / 47% / Mann-Whitney appear in the thesis, the conference papers
   (`docs/papers/camera-ready/139_CENTERIS_Martins.docx`, `iSCSi_596_Martins.docx`, drafts) and the
   presentation builders (`docs/presentations/build_*.py`), i.e. only in documents derived from the
   thesis.
5. **Protocol feasibility:** ArgoCD's default repository polling interval is ~3 minutes
   (`timeout.reconciliation`); the pull-based workflow in this repository itself prints
   "ArgoCD polls Git every ~3 minutes". Without a webhook (not possible for local KIND clusters
   unless relayed) a 16-24 s commit-to-Ready time requires a manual refresh/sync that the thesis
   does not describe.
6. **Runners:** the workflows run kubectl steps on `ubuntu-latest`; the thesis states self-hosted
   runners co-located with the clusters (only the April 2026 pull-repo commits introduce them).

## Consequence for v14
- No v13 numeric result is carried into v14 unless the author supplies the underlying raw data and
  protocol; otherwise they are replaced by the results of the new harness (spec 010/011).
- Documents that reproduce the numbers (conference papers, presentations) are tracked in issue
  "Propagate v14 results to papers and presentations" and need the author's and supervisor's decision.

## Open question for the author
Do raw measurements (spreadsheets, logs, screenshots with timestamps, notebooks) exist outside these
repositories? If yes, add them under `experiments/legacy/` with a short README on how they were
collected; they will be evaluated as supporting material, not silently dropped.
