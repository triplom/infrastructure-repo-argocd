# Tasks: Chapter 2 rewrite (018)

**Rule**: acceptance checks before what they check (constitution VI). Here T001 was written after the first draft (see plan.md, deviations).

## Phase 1: Checks and evidence first
- [x] T001 `checks/check_chapter2.py` (twelve rules, `--self-test` with twelve deliberate defects)
- [x] T002 `evidence/claims-map.csv` (`slr/scripts/claims_locate.py`): 46 claims located in the PDFs, 4 by URL; one image table marked `manual-image`
- [x] T003 `evidence/reference-map.csv` and the 25-study mapping (S20 keeps [18])

## Phase 2: Implementation
- [x] T004 References [31]-[57] after [30] and [11]-[13] in the places of the removed sources, with `_ref_N` bookmarks (`slr/scripts/ch2_refs.py`); data checked against Crossref
- [x] T005 Section 2.1 (DevOps, GitOps and OpenGitOps 1.0.0, push/pull, ArgoCD architecture and change detection, benefits, challenges)
- [x] T006 Section 2.2: S22 and S11 case studies (Tables 1b, 1c), evidence by RQ1-RQ3 (Table 1d), below-threshold studies, summary and Figure 5
- [x] T007 Section 2.3: Table 1e, selection of ArgoCD, DORA (one paragraph, [55]); section 2.4: gaps O1-O6 and opportunities
- [x] T008 Chapter 3: S05 sentence corrected; pointer to Table 1a; S14 tool and S23 year corrected in `slr/included-studies.csv`
- [x] T009 Render with LibreOffice: tables fit, SEQ counts 59 and 12, no duplicate bookmarks

## Phase 3: Evidence and hand-over
- [x] T010 `evidence/chapter2.md`, `figure-map.md`, `case-source-check.md`, `references-new.md`, `fig_ch2_cases.png`; scripts in `slr/scripts/` with a README
- [x] T011 Issue #18: checklist updated, comment with the result and the open questions; draft pull request
- [x] T012 Owner's answers of 2026-12-21 applied: practitioner reports deleted (T014), decisions confirmed, DORA page found (page 14), Chapter 7 citations replaced (T015)
- [x] T014 Delete 2.2.4, Figures 5-7, references [11]-[13] and their citations; fill the placeholders of Chapter 3 with [11], [12]; renumber the later figures (-2) with `slr/scripts/post.py`; checks C10-C12
- [x] T015 Replace the citations of [11]/[12] in Chapters 3 and 7 by studies of the SLR (table in `evidence/case-source-check.md`)
- [ ] T016 Owner: Word *Ctrl+A, F9*; read the five replaced citations of Chapters 3 and 7; Mendeley export (#25); status of #18 on the project board
- [ ] T013 Owner's go-ahead to merge (after #16)
