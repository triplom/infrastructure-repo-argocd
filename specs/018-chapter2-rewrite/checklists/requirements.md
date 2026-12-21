# Checklist: Chapter 2 rewrite (018)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned (plan.md, E1 to E6) and the checks written (tasks.md, T001; their disclosed deviation is in plan.md)
- [x] Scope bounded: Chapter 2 only; Chapter 1 realignment (#17), references in Mendeley (#25), Chapters 7 and 8 are not in it
- [x] Every item of the checklist of issue #18 maps to a requirement (spec.md, table "Issue #18 checklist")
- [x] Open questions for the owner listed (spec.md, OQ1 to OQ7)
- [ ] Design reviewed by the owner (at the pull request)

## Implementation
- [x] `checks/check_chapter2.py` passes on the generated `.docx`, and each of its twelve rules has a deliberate defect that it catches (`--self-test`)
- [x] The 25 studies are cited with their reference numbers; every number of Chapter 2 that carries a claim is in `evidence/claims-map.csv` with the page of the PDF (46 claims) or the page/URL of the document (4)
- [x] Practitioner reports [11], [12], [13] deleted: section, Figures 5-7, references and every citation (C10); the numbers [11]-[13] are reused, no later reference number changes
- [x] Figures renumbered (-2) in the cached SEQ results, the list entries and the plain-text mentions (C11, C12); 59 SEQ figures, 12 SEQ tables
- [x] Placeholders of Chapter 3 filled ([11] Kitchenham and Charters, [12] Page et al.); five citations in Chapters 3 and 7 replaced by SLR studies
- [x] Reference data checked against Crossref (all DOIs); DORA 2018 thresholds checked in the report PDF (page 14)
- [x] The `.docx` renders (LibreOffice, `soffice --convert-to pdf`) and the tables fit the page

## Owner actions (not done by the assistant)
- [ ] Word: *Ctrl+A, F9* (lists of figures and tables, table of contents, cross-references)
- [ ] Read the five replaced citations of Chapters 3 and 7 (`evidence/case-source-check.md`)
- [ ] Mendeley export replaces the hand-formatted references (T10, #25); captions of Table 1a-1e to SEQ in the formatting pass (T11, #26)
- [ ] Project board: status of #18 (needs the `project` scope for the assistant)
- [ ] The owner approved the merge
