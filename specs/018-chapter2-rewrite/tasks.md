# Tasks: Chapter 2 rewrite (018)

**Rule**: acceptance checks before what they check (constitution VI). Here T001 was written after the first draft (see plan.md, deviations).

## Phase 1: Checks and evidence first
- [x] T001 `checks/check_chapter2.py` (nine rules, `--self-test` with nine deliberate defects)
- [x] T002 `evidence/claims-map.csv` (`slr/scripts/claims_locate.py`): 46 claims located in the PDFs, 4 by URL; one image table marked `manual-image`
- [x] T003 `evidence/reference-map.csv` and the 25-study mapping (S20 keeps [18])

## Phase 2: Implementation
- [x] T004 References [31]-[58] in the reference list with `_ref_N` bookmarks (`slr/scripts/ch2_refs.py`)
- [x] T005 Section 2.1 (DevOps, GitOps and OpenGitOps 1.0.0, push/pull, ArgoCD architecture and change detection, benefits, challenges)
- [x] T006 Section 2.2: S22 and S11 case studies (Tables 1b, 1c), evidence by RQ1-RQ3 (Table 1d), below-threshold studies, practitioner reports (flagged), summary and Figure 7a
- [x] T007 Section 2.3: Table 1e, selection of ArgoCD, DORA (one paragraph, [55]); section 2.4: gaps O1-O6 and opportunities
- [x] T008 Chapter 3: S05 sentence corrected; pointer to Table 1a; S14 tool and S23 year corrected in `slr/included-studies.csv`
- [x] T009 Render with LibreOffice: tables fit, SEQ counts 61 and 12, no duplicate bookmarks

## Phase 3: Evidence and hand-over
- [x] T010 `evidence/chapter2.md`, `figure-map.md`, `case-source-check.md`, `references-new.md`, `fig_ch2_cases.png`; scripts in `slr/scripts/` with a README
- [x] T011 Issue #18: checklist updated, comment with the result and the open questions; draft pull request
- [ ] T012 Owner: OQ1 to OQ7 (spec.md)
- [ ] T013 Owner's go-ahead to merge (after #16)
