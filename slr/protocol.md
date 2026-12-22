# SLR protocol (re-run, issue #16)

Guidelines: Kitchenham and Charters (EBSE-2007-01); reporting: PRISMA 2020.

## Research questions
- RQ1: How do push-based and pull-based GitOps deployment differ in the literature (latency, reliability, operational effort)?
- RQ2: How is configuration drift detected and corrected (self-healing) in GitOps?
- RQ3: What security properties and risks are reported for push vs pull GitOps?
- RQ4: What scalability evidence exists (clusters, applications, repositories)?
- RQ5: Which metrics and evaluation methods do prior studies use?

## Protocol decisions (fixes applied before searching)
| Item | Decision |
|------|----------|
| Date range | **2019-01-01 to 2026-12-31** (single range; the 2019/2021 contradiction is removed) |
| Languages | English; Portuguese strings listed in `search-strings.md` (PT-PT) and run on Scopus, IEEE Xplore and Web of Science (no hits in Portuguese) |
| Databases | Scopus, IEEE Xplore, ACM Digital Library, Web of Science Core Collection (the four databases of the review; decision of the owner, 2026-12-21) |
| Supplement | OpenAlex search (GitOps terms) + backward/forward snowballing of the studies found in the four databases |
| ResearchGate | Not a database; retrieval source for full texts only |
| Grey literature | Separate stream (see below) |
| Access | Iscte VPN (GlobalProtect, `vpn.iscte-iul.pt`) so publishers see the institutional IP |

## Inclusion criteria
- IC1: Addresses GitOps (pull- or push-based), Argo CD, Flux, or an equivalent declarative Git-driven delivery model.
- IC2: Published 2019-2026.
- IC3: Peer-reviewed (journal, conference, workshop) or, in the grey stream, meets the quality criteria below.
- IC4: Reports design, evaluation, case study, or empirical measurement.

## Exclusion criteria
- EC1: Not about delivery/deployment automation (e.g. "Git" used only as VCS).
- EC2: No full text accessible after VPN and library request.
- EC3: Duplicate or superseded version of an included study (keep the most complete).
- EC4: Slides, posters, abstracts only, or non-English/non-Portuguese full text.

## Grey-literature policy
Included only as a labelled secondary stream (blogs, vendor docs, preprints, BSc/MSc theses, CNCF reports).
A grey item needs score >= 3 of 4: (1) author/organisation identifiable and credible,
(2) method or data described, (3) dated and versioned, (4) not purely marketing.
Grey items are never counted in the PRISMA peer-reviewed totals; they get their own row.

## Screening process
1. Export from each database to `search-log.csv` (one row per database x string) and the raw RIS/CSV to `exports/`.
2. Import all RIS into Mendeley Reference Manager (folder `SLR-GitOps-2026`), deduplicate, record the count.
3. Title/abstract screening in `screening.csv` (decision: include / exclude / maybe + reason code).
4. Full-text screening; record reason for each exclusion (EC1-EC4).
5. Quality assessment in `quality-assessment.csv` (Q1-Q6, each 0 / 0.5 / 1).
6. Data extraction into `included-studies.csv`.
7. PRISMA 2020 flow counts in `prisma-counts.csv`.

## Quality criteria (0 / 0.5 / 1 each)
- Q1: Clear research question or objective.
- Q2: Method described well enough to replicate.
- Q3: Evaluation uses data (measurements), not only opinion.
- Q4: Threats to validity discussed.
- Q5: Compares against a baseline or alternative (e.g. push vs pull).
- Q6: Artefacts or data available.
Threshold: include in synthesis at >= 3 of 6.

## Reproducibility
Record for every search: date, database, exact string, filters, hit count, exporter. Do not edit strings after the first run
without logging a new row.

## Amendments after the first run (2026-12-21)
- **IC7 (research focus):** the study applies GitOps delivery to Kubernetes/cloud-native workloads (Argo CD or an equivalent pull-based reconciliation approach) AND addresses delivery efficiency (deployment speed, performance/latency, scalability/multi-cluster, drift correction/self-healing/rollback/recovery, operational effort), or explicitly compares push-based and pull-based delivery.
- **EC6:** GitOps present but efficiency with Argo CD / pull-based GitOps is not the focus (domain application, security-only, tool list).
- **ACM DL:** the search interface corrupts combined queries, so it was searched manually with the GitOps terms only (Title and Abstract fields, 2019-2026). Two 2018 records were removed by the date filter.
- **Screening stages:** identification -> cross-database deduplication -> document type (EC4) -> GitOps focus (IC1/EC1) -> research focus (IC7/EC6) -> full-text assessment and quality scoring (pending).
- **Result:** 267 records retrieved, 148 unique, 109 peer-reviewed items, 81 meeting IC1, 20 meeting IC7 (see `prisma-counts.csv`, `screening.csv`, `included-studies.csv`).
- Relevance screening was performed on titles and abstracts by an assistant and must be verified by the owner.

## Supplementary methods and quality scoring (2026-12-21)
- **Databases**: only the four databases above are used (decision of the owner, 2026-12-21). The supplement is OpenAlex (GitOps terms, 2019-2026) plus backward/forward snowballing of the 20 database studies, screened with the same stages (type EC4, language EC2, IC1, IC7). OpenAlex indexes Springer and many journals that the four databases do not cover.
- **Result:** 431 unique new records -> 245 EC4 -> 16 EC2 -> 115 EC1 -> 7 not assessable (no abstract) -> 43 EC6 -> **5 included (S21-S25)**. Total in synthesis: 25 (20 + 5).
- **EC2 applied:** a Ukrainian-language conference paper with a push/pull/hybrid Argo CD comparison was excluded for language. See `supplementary-screening.csv` and decide whether to widen the language criterion.
- **Grey stream:** 9 high-relevance non-peer-reviewed items are flagged `priority_grey` in `supplementary-screening.csv` for the owner to score against the 4 grey criteria.
- **Quality scoring:** abstract level uses Q1, Q2, Q3, Q5 only (score out of 4, threshold >= 2); full text (S11, S20, S21-S24) uses all six (threshold >= 3). Six studies are below threshold (S01, S08, S14, S16, S18, S20) and flagged, not removed.
- **Language (confirmed 2026-12-21):** English and Portuguese only, also for the grey stream. Three high-relevance grey items (Ukrainian, German, Indonesian) are excluded by EC2.
- **Grey stream:** 3 items included after reading the full text and scoring the 4 grey criteria (>= 3 of 4): Argo CD vs Flux preprint (3.5), GitOps at Scale (3.0), Politecnico di Torino MSc thesis on Argo CD (4.0). Three more excluded by scope (KTH 5G/Flux thesis, DriGitScale, push-based Docker Compose playbook). Open copies are kept locally by the owner, not in the repo.

## Full-text assessment (2026-12-21)
All 25 full texts were obtained (publisher PDFs through the owner's institutional login, open repositories and author copies). Each was re-assessed against IC7 and scored on Q1-Q6 (threshold 3 of 6), see `quality-assessment.csv`.
- **Excluded for quality (<3):** S01, S02, S12, S14, S15, S16, S17, S18, S20. **Excluded EC6:** S07 (Argo CD is only a component of the toolchain; cloud providers are compared). **Retained with a flag:** S10 (scheduled Ansible runs, not a pull-based controller).
- **Final synthesis: 15 studies** (S03, S04, S05, S06, S08, S09, S10, S11, S13, S19, S21, S22, S23, S24, S25). Argo CD is the tool of 12 of them; Flux in S09, S11, S24.
- Scores are from a single assessor (assistant) and must be verified by the owner; S01 and S02 (2.5) and S10 are the borderline cases.

## Reference document (2026-12-21)
`122279-Marcel-Martins-MSc-2025-v14-SLR-chapters-2-3.docx`: Chapters 2 and 3 of the thesis as rewritten from this review (v14-SLR), with the reference list; the other chapters are those of v13 and are not included. Produced from the full v14-SLR `.docx` by `scripts/extract_chapters.py`. Chapter 2 is reviewed in pull request #85 (spec 018). After opening it in Word press Ctrl+A, F9.

`supporting-sources.ris` holds three of the six sources of Chapters 2 and 3 that are not studies of the review (references [11], [12], [55] of the thesis); the three web pages ([13], [56], [57]) are listed in `supporting-sources-web-pages.md` and added to Mendeley by hand, because Mendeley does not import web-page records from RIS. Both are imported into the same Mendeley library as `included-studies.ris` (tag `Thesis-v14-Chapters-2-3`). Reference manager: Mendeley (decision of the owner, 2026-12-21; v13 already used it).
