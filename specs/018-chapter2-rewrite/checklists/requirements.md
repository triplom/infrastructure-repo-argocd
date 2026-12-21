# Checklist: Chapter 2 rewrite (018)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned (plan.md, E1 to E6) and the checks written (tasks.md, T001; their disclosed deviation is in plan.md)
- [x] Scope bounded: Chapter 2 only; Chapter 1 realignment (#17), references in Zotero (#25), Chapters 7 and 8 are not in it
- [x] Every item of the checklist of issue #18 maps to a requirement (spec.md, table "Issue #18 checklist")
- [x] Open questions for the owner listed (spec.md, OQ1 to OQ7)
- [ ] Design reviewed by the owner (at the pull request)

## Implementation
- [x] `checks/check_chapter2.py` passes on the generated `.docx`, and each of its nine rules has a deliberate defect that it catches (`--self-test`)
- [x] The 25 studies are cited with their reference numbers; every number of Chapter 2 that carries a claim is in `evidence/claims-map.csv` with the page of the PDF (46 claims) or the URL (4)
- [x] No SEQ field added or removed (61 figures, 12 tables, as before); the new captions are plain text (Table 1a-1e, Figure 7a)
- [x] The `.docx` renders (LibreOffice, `soffice --convert-to pdf`) and the tables fit the page

## Owner actions (not done by the assistant)
- [ ] OQ1: verify or delete the three practitioner reports [11], [12], [13] (yellow note in the text)
- [ ] OQ2: read the full text of S01, S02 and S10 (borderline scores) and confirm the decisions
- [ ] OQ3: Word: *Ctrl+A, F9* (lists of figures and tables, table of contents); check that the yellow note is deleted
- [ ] OQ4: replace the hand-formatted references [31]-[58] by the Zotero export (T10, #25)
- [ ] OQ5: check the page of the 2018 DORA thresholds in the report PDF (claim D03 was verified from excerpts only)
- [ ] The owner approved the merge
