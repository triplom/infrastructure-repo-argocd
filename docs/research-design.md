# Research design — thesis v14

Status: **ACCEPTED by the author on 2026-12-07, amended by the author on 2026-12-24** (security question removed; one run per scenario;
no practitioner feedback; the webhook relay stays; experiment built from scratch).
The amended design is reviewed and approved, as reported by the author on 2026-12-25 (§8, item 1). Issue: #17 (T1).
Replaces the objectives, RQs and hypotheses of thesis v13 Chapter 1 and defines what Chapter 6 may claim.

## 1. Problem and gap (as it must be stated in Chapter 1)
Teams adopting GitOps on Kubernetes choose between a **push-based** pipeline (the CI/CD system
applies the desired state to the cluster) and a **pull-based** operator (ArgoCD reconciles the
cluster from Git). Practitioner sources assert advantages of the pull model for speed, reliability
and operational effort, but controlled side-by-side comparisons on identical clusters,
workloads and automation are rare (to be substantiated by the re-run SLR, issue #16).

## 2. Objectives (measurable)
| ID | Objective | Linked RQ |
|---|---|---|
| O1 | Measure end-to-end deployment latency (commit to all pods Ready) of push, pull with default polling, and pull with webhook-triggered refresh | RQ1 |
| O2 | Measure deployment reliability under injected faults (bad image, invalid manifest, transient API/network error): outcome correctness, false-success rate and need for manual action | RQ1 |
| O3 | Measure detection and recovery time for configuration drift (scale, edit, delete) in each treatment | RQ2 |
| O4 | Quantify operational effort: manual interventions per scenario, files/lines changed per release and per promotion, steps to roll back | RQ2 |
| O5 | Quantify scalability and overhead with 3, 5 and 10 applications: deployment time, CPU/memory of the delivery mechanism (ArgoCD namespace vs runner) | RQ2 |
| O7 | Deliver a documented, reproducible artefact (both pipelines, scripts, manifests, harness, data) and the guidelines derived from it | DSR |

O6 (security posture) was removed on 2026-12-24. The other identifiers are not renumbered here.

## 3. Research questions and hypotheses
Treatments: **PUSH**, **PULL-POLL** (ArgoCD default reconciliation interval), **PULL-HOOK**
(webhook-triggered refresh through a relay). Same applications, images, clusters, platform
components and monitoring (constitution II).

Each hypothesis is checked by **one run** per treatment and scenario. It is reported as consistent or
not consistent with what was observed, never as accepted or rejected by a statistical test.

**RQ1.** How do push-based and pull-based (ArgoCD) delivery differ in deployment speed and
reliability on identical Kubernetes environments?
- RQ1_H1 (speed): commit-to-Ready time of PULL-HOOK is lower than PUSH; PULL-POLL is not lower than
  PUSH (it is expected to be higher by up to one polling interval). *Both directions are reported;
  v13's claim that pull is faster regardless of detection mechanism is not assumed.* The one repeated
  measurement is change detection (spec 006: polling 90 samples, median 189 s, range 5 to 409 s;
  webhook 240 samples, median 2.4 s).
- RQ1_H2 (reliability): under the injected faults the pull treatments have fewer false successes
  (the pipeline or sync reports success while the cluster has not converged) and more faults
  contained without manual action than PUSH.

**RQ2.** How do the approaches differ in drift handling, operational effort and scalability?
- RQ2_H1 (drift / human error): pull treatments detect and correct drift without manual action
  and recover faster than PUSH (which requires a pipeline re-run or manual `kubectl`); manual
  interventions per scenario are fewer.
- RQ2_H2 (scalability / overhead): deployment time grows less with the number of applications in
  PULL than in PUSH, at the cost of a measurable constant overhead of the in-cluster controller.

*Dropped from v13:* the statements "reduce human intervention to < 5%", "20-30% faster sync on large
clusters", "reduce security risk by at least 50%", "reduce resource usage by 25%" and "validation in
live environments" are not testable on this setup and are removed from §1.2 (or rephrased as
non-quantified expectations).

*Dropped on 2026-12-24:* RQ3 (credential exposure and auditability) and every security claim of v13.
Security appears only as background literature in Chapter 2.

## 4. Metric -> RQ -> data
All events are UTC timestamps in the shared JSONL schema (specs 008, 009, 010). Run identifiers tie
every metric to the environment manifest.

| Metric | Definition (start -> stop) | RQ | Instrument | Reported as |
|---|---|---|---|---|
| T_total | commit pushed to Git -> last pod of the release Ready | RQ1_H1 | harness event log | value of the run |
| T_detect | commit pushed -> change detected (workflow start / ArgoCD refresh) | RQ1_H1 | harness + ArgoCD status; spec 006 for the repeated samples | value of the run; quartiles for spec 006 |
| T_apply | apply start -> Ready | RQ1_H1 | kubectl / ArgoCD operation state | value of the run |
| FalseSuccess | pipeline/sync reports success but the desired state is not reached within the timeout | RQ1_H2 | harness | count of fault scenarios |
| Contained | injected faults not requiring manual action | RQ1_H2 | harness | count of fault scenarios |
| T_drift_detect, T_drift_recover | drift injected -> out-of-sync observed / -> converged | RQ2_H1 | harness + ArgoCD | value of the run; push uses scheduled/pipeline re-run |
| ManualActions | operator commands needed to complete a scenario | RQ2_H1 | scripted counter | count per scenario |
| FilesTouched, LinesChanged | files/lines modified per release and per promotion | RQ2 | `git diff --stat` | value per scenario |
| T_total(N) | T_total for N = 3, 5, 10 applications | RQ2_H2 | harness | the three values per treatment |
| Overhead | CPU/memory of ArgoCD | RQ2_H2 | `docker stats` (spec 004, idle) and `kubectl top` (spec 008, loaded) | value per cluster; the push runner is not measured |

## 5. Experimental protocol (summary; full text in Appendix E)
- Design: within-host; scenarios: first deploy, incremental change, promotion, drift
  (scale/edit/delete), rollback, bad image, invalid manifest, API outage, N = 3/5/10 applications.
  The treatments that are run in each are those of `docs/validation-matrix.md`.
- Runs: **one per treatment x scenario**, all from one commit on one host, one environment at a time,
  each on freshly created clusters.
- A run is repeated only when the host, the network, GitHub or the instrument failed, never because
  of its result; every repetition is reported with its reason.
- Host: 4 CPU / 16 GB; host load recorded per run; `girus` cluster stopped.
- Analysis: descriptive. Each result is set beside the expectation written before the run; no
  averages, intervals or tests across treatments. Raw data and scripts are released under tag
  `thesis-data-v1.0`.

## 6. Threats to validity (to be carried into Chapter 6/8)
**One run per treatment and scenario**: no measure of variance, so a small difference in time means
nothing and the polling wait alone varies by minutes. Single host and KIND (no cloud network
effects); relay used for PULL-HOOK; self-hosted runner co-location; small application set;
operator-dependent manual steps are scripted; versions pinned.

## 7. Traceability rules
Every number in the thesis is generated by committed scripts from the committed raw data (spec 011);
nothing is typed by hand.

**v13 numbers are not reused.** The author confirmed on 2026-12-07 that no raw data exists for the v13 results
(issue #28; evidence in `specs/000-sdd-bootstrap/evidence-inventory.md`), so the evaluation is built from scratch:
all results in v14 come from the new harness. Documents that carry the v13 numbers are tracked in issue #29.

## 8. Decisions
| # | Decision | Status |
|---|---|---|
| 1 | RQ3 (security) and the revised, mechanism-conditional hypotheses | RQ3 included on 2026-12-07 and **removed** by the author on 2026-12-24; the other hypotheses stay. The amended design is reviewed and approved (reported by the author, 2026-12-25) |
| 2 | v13 raw data | **Resolved**: none exists; experiment from scratch (author, 2026-12-07) |
| 3 | PULL-HOOK: relay (smee.io/cloudflared) as the way to deliver webhooks to a local cluster | **Accepted** (author, 2026-12-07); the relay and its limits are described in Chapter 6 (spec 006) |
| 4 | Collect expert/practitioner feedback (promised in Chapter 1 and §3.1.5) or drop the promise | **Dropped** (author, 2026-12-24): the promise is removed from the text |
| 5 | Repetitions | **One run per treatment x scenario** (author, 2026-12-24), in place of n >= 30; no statistical tests |
