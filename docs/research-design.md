# Research design (draft for supervisor approval) — thesis v14

Status: **ACCEPTED by the author on 2026-12-07** (RQ3 and the webhook relay included; experiment built from scratch).
Supervisor confirmation is still to be recorded (§8, item 1). Issue: #17 (T1).
Replaces the objectives, RQs and hypotheses of thesis v13 Chapter 1 and defines what Chapter 6 may claim.

## 1. Problem and gap (as it must be stated in Chapter 1)
Teams adopting GitOps on Kubernetes choose between a **push-based** pipeline (the CI/CD system
applies the desired state to the cluster) and a **pull-based** operator (ArgoCD reconciles the
cluster from Git). Practitioner sources assert advantages of the pull model for speed, reliability,
operational effort and security, but controlled side-by-side comparisons on identical clusters,
workloads and automation are rare (to be substantiated by the re-run SLR, issue #16).

## 2. Objectives (measurable)
| ID | Objective | Linked RQ |
|---|---|---|
| O1 | Measure end-to-end deployment latency (commit to all pods Ready) of push, pull with default polling, and pull with webhook-triggered refresh | RQ1 |
| O2 | Measure deployment reliability under injected faults (bad image, invalid manifest, transient API/network error): outcome correctness, false-success rate and need for manual action | RQ1 |
| O3 | Measure detection and recovery time for configuration drift (scale, edit, delete) in each treatment | RQ2 |
| O4 | Quantify operational effort: manual interventions per scenario, files/lines changed per release and per promotion, steps to roll back | RQ2 |
| O5 | Quantify scalability and overhead with 3, 5 and 10 applications: deployment time, CPU/memory of the delivery mechanism (ArgoCD namespace vs runner) | RQ2 |
| O6 | Compare the security posture: inventory of credentials and privileges held outside the cluster, scope of each, and auditability of changes | RQ3 |
| O7 | Deliver a documented, reproducible artefact (both pipelines, scripts, manifests, harness, data) and the guidelines derived from it | DSR |

## 3. Research questions and hypotheses
Treatments: **PUSH**, **PULL-POLL** (ArgoCD default reconciliation interval), **PULL-HOOK**
(webhook-triggered refresh through a relay). Same applications, images, clusters, platform
components and monitoring (constitution II).

**RQ1.** How do push-based and pull-based (ArgoCD) delivery differ in deployment speed and
reliability on identical Kubernetes environments?
- RQ1_H1 (speed): median commit-to-Ready time of PULL-HOOK is lower than PUSH; PULL-POLL is not
  lower than PUSH (it is expected to be higher by up to one polling interval). *Both directions are
  reported; v13's claim that pull is faster regardless of detection mechanism is not assumed.*
- RQ1_H2 (reliability): under injected faults the pull treatments have a lower false-success rate
  (pipeline reports success while the cluster has not converged) and a higher share of faults
  contained without manual action than PUSH.

**RQ2.** How do the approaches differ in drift handling, operational effort and scalability?
- RQ2_H1 (drift / human error): pull treatments detect and correct drift without manual action
  and recover faster than PUSH (which requires a pipeline re-run or manual `kubectl`); manual
  interventions per scenario are fewer.
- RQ2_H2 (scalability / overhead): deployment time grows less with the number of applications in
  PULL than in PUSH, at the cost of a measurable constant overhead of the in-cluster controller.

**RQ3 (new; requires approval).** How do the approaches differ in credential exposure and
auditability?
- RQ3_H1: PULL needs fewer cluster credentials stored outside the cluster than PUSH (measured as an
  inventory of secrets and their privilege scope, not as a percentage of "risk").
- RQ3_H2: both provide a complete Git audit trail; PULL additionally records reconciliation events.

*Dropped from v13:* the statements "reduce human intervention to < 5%", "20-30% faster sync on large
clusters", "reduce security risk by at least 50%", "reduce resource usage by 25%" and "validation in
live environments" are not testable on this setup and are removed from §1.2 (or rephrased as
non-quantified expectations).

## 4. Metric -> RQ -> data
All events are UTC timestamps in the shared JSONL schema (specs 008, 009, 010). Run identifiers tie
every metric to the environment manifest.

| Metric | Definition (start -> stop) | RQ | Instrument | Analysis |
|---|---|---|---|---|
| T_total | commit pushed to Git -> last pod of the release Ready | RQ1_H1 | harness event log | median, IQR, CI; Mann-Whitney (Holm) |
| T_detect | commit pushed -> change detected (workflow start / ArgoCD refresh) | RQ1_H1 | harness + ArgoCD status | descriptive + decomposition of T_total |
| T_apply | apply start -> Ready | RQ1_H1 | kubectl / ArgoCD operation state | descriptive |
| FalseSuccess | runs where pipeline/Sync reports success but desired state not reached within timeout | RQ1_H2 | harness | proportion, exact CI |
| Contained | injected faults not requiring manual action | RQ1_H2 | harness | proportion |
| T_drift_detect, T_drift_recover | drift injected -> out-of-sync observed / -> converged | RQ2_H1 | harness + ArgoCD | median, IQR; push uses scheduled/pipeline re-run |
| ManualActions | operator commands needed to complete a scenario | RQ2_H1 | scripted counter | count per scenario |
| FilesTouched, LinesChanged | files/lines modified per release and per promotion | RQ2 | `git diff --stat` | descriptive |
| T_total(N) | T_total for N = 3, 5, 10 applications | RQ2_H2 | harness | slope per treatment |
| Overhead | CPU/memory of ArgoCD namespace (PULL) or runner job (PUSH) during runs | RQ2_H2 | Prometheus | median over window |
| CredInventory | list of secrets/privileges outside the cluster per treatment | RQ3_H1 | checklist + manifests | table |
| AuditTrail | evidence available for "who changed what when" per treatment | RQ3_H2 | checklist | table |

## 5. Experimental protocol (summary; full text in Appendix E)
- Design: within-host, repeated measures; scenarios: first deploy, incremental change, promotion,
  drift (scale/edit/delete), rollback, bad image, invalid manifest, N = 3/5/10 applications.
- Repetitions: n >= 30 per treatment x scenario; treatments executed in randomised blocks; the three
  KIND clusters of the *other* scenario are not running; host reset between blocks.
- Warm-up: first run of each block discarded and recorded; exclusion rules written before the runs.
- Host: 4 CPU / 16 GB; host load recorded per run; `girus` cluster stopped.
- Analysis: median/IQR, bootstrap 95% CI, Kruskal-Wallis across treatments, pairwise Mann-Whitney
  with Holm correction, Cliff's delta. Raw data and scripts are released under tag `thesis-data-v1.0`.

## 6. Threats to validity (to be carried into Chapter 6/8)
Single host and KIND (no cloud network effects); relay used for PULL-HOOK; self-hosted runner
co-location; small application set; operator-dependent manual steps are scripted; versions pinned.

## 7. Traceability rules
Every number in the thesis is generated from `data/` by `experiments/analysis` (spec 011) and
imported as `results/*.csv`; nothing is typed by hand.

**v13 numbers are not reused.** The author confirmed on 2026-12-07 that no raw data exists for the v13 results
(issue #28; evidence in `specs/000-sdd-bootstrap/evidence-inventory.md`), so the evaluation is built from scratch:
all results in v14 come from the new harness. Documents that carry the v13 numbers are tracked in issue #29.

## 8. Decisions
| # | Decision | Status |
|---|---|---|
| 1 | RQ3 (security) and the revised, mechanism-conditional hypotheses | **Included** (author, 2026-12-07). Supervisor confirmation: *pending, to be recorded here* |
| 2 | v13 raw data | **Resolved**: none exists; experiment from scratch (author, 2026-12-07) |
| 3 | PULL-HOOK: relay (smee.io/cloudflared) as the way to deliver webhooks to a local cluster | **Accepted** (author, 2026-12-07); the relay and its limits are described in Chapter 6 (spec 006) |
| 4 | Collect expert/practitioner feedback (promised in Chapter 1 and §3.1.5) or drop the promise | **Open** (decide before T1 closes) |
