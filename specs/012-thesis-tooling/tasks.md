# Tasks: thesis tooling (012)

## 012a
- [x] T001 The author approves the design (plan.md, d1-d4; approved 2026-12-26)
- [x] T002 Compare Chapters 2 and 3 of the extract with today's v13; list what the transplant would change outside the parts spec 018 rewrote
- [x] T003 Tests of the transplant on made-up documents (chapter bounds, section breaks, images, links), failing, with their deliberate defects
- [x] T004 `thesis-tools/build.py`: copy, transplant, PDF, text difference, manifest
- [x] T005 Tests of each audit check, failing; `thesis-tools/audit.py`
- [x] T006 A real build; evidence E1 to E3; CI step
- [x] T007 Pull request; hosted CI green; the author's go-ahead to merge

## 012b
- [x] T008 Tests of the Markdown converter (what it takes, what it refuses), failing
- [x] T009 Chapters from Markdown, tables and figures of spec 011, captions and cross-references
- [x] T010 Citations by key, numbering by first appearance, carried Mendeley citations
- [x] T011 A real build with one sample chapter; evidence; pull request; go-ahead; close #14

## 012c
- [x] T012 Tests of the render in Word, failing; `build.py` renders through `word.ps1` in place of LibreOffice and refuses a Word that changes more than the lists
- [x] T013 A real build rendered by Word; evidence; pull request; go-ahead

## 012d
- [x] T014 Tests of the targeted edits (what each does, what it refuses), failing
- [x] T015 `thesis-tools/edits.py`; a caption paragraph with two figures gives each reference its own number
- [x] T016 A real build with the edits of the front matter and Chapters 1 to 3; evidence; pull request; go-ahead

## 012e
- [x] T017 Tests of the diagrams and of the code styles, failing
- [x] T018 `thesis-tools/diagrams.py` and `docs/diagrams/`; code blocks in the styles of v13
- [x] T019 A real build with Chapter 4; evidence; pull request; go-ahead

## 012f
- [x] T020 Tests of the digit-only numbering, of the audit of typed numbers and of code in table cells, failing
- [x] T021 Sequence and cross-reference fields for the typed numbers; audit codes `F-TYPED`, `T-TYPED`; size of code in cells
- [x] T022 A real build; evidence; pull request; go-ahead

## 012g
- [x] T023 Tests of the divider before the appendices and of the size of references in cells, failing
- [x] T024 The divider ends the chapter before it; the code of a field and a citation in a cell have the size of the cell
- [x] T025 A real build; evidence; pull request; go-ahead

## 012h
- [x] T026 Tests of the appendices and of the listings from a tag, failing
- [x] T027 `appendix-X.md` and `::source name@tag:path`; `--repo` in the build and in the evidence script
- [x] T028 Tests of the check of the appendices against the tag, failing; `thesis-tools/appendix_check.py`, in the evidence script and in CI
- [x] T029 A real build with the appendices; evidence; pull request; go-ahead

## 012i
- [x] T030 Tests of the form of the document (page numbers, headings, floating table, acronym list), failing
- [x] T031 `thesis-tools/layout.py`, run by the build after the edits
- [x] T032 Tests of `label`, `like` and `split columns` in `edits.md`, failing; then the operations
- [x] T033 Text of #26: spelling, names, references to Table 1 and Figure 6, the acronym list
- [x] T034 A real build; evidence; pull request; go-ahead

## 012j
- [x] T035 Tests of the Mendeley references and of dropping a figure and its mention, failing
- [x] T036 `thesis-tools/bibliography.py` and `build.py --mendeley`; `drop second figure`, `drop reference` and `append` in `edits.md`
- [x] T037 Text of #25: `bibliography.tsv`; Figure 2 removed; the use of AI in Section 3.4 and Appendices F and G
- [x] T038 A real build; evidence; pull request; go-ahead

## 012k
- [x] T039 Tests of the references before the appendices, failing
- [x] T040 `layout.references_first`; the sentence on the origin of the Argo project now says what its source says
- [x] T041 A real build; evidence; pull request; go-ahead
- [x] T042 A range stays a range after a refresh in Word (failing test first); Section 3.4 and the mentions of AI use removed from the text, at the author's request
