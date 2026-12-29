# Feature Specification: thesis tooling (012)

**Issue**: #14 | **Date**: 2026-12-26

## What it is
One command builds thesis v14 from a copy of v13, the rewritten chapters and the generated tables and figures; a second one audits the result. v13 is never changed.

## User stories
- As the author I want v14 built from sources I can review line by line, so that a change to the text or to a number is visible and repeatable.
- As the author I want the tables and figures of Chapter 6 taken from the generated files, so that no number is typed twice.
- As an examiner's proxy I want the document checked for broken references and unsupported numbers before anyone reads it.

## Requirements
- **FR-001** The base is `122279-Marcel-Martins-MSc-2025-v13.docx` (the author, 2026-12-26). It is read, never written. Its SHA-256 is recorded in each build.
- **FR-002** Chapters 2 and 3 and the reference list come from the extract spec 018 committed (`slr/…-chapters-2-3.docx`), with their tables, figures, links and the Mendeley citations of Chapter 3.
- **FR-003** A chapter with a text file is replaced between its title and the next chapter; a chapter without one stays as in v13. Page layout (the section breaks), headers and footers stay.
- **FR-004** The text is written in Markdown (the author, 2026-12-26). What the converter does not understand is refused, never dropped.
- **FR-005** Tables and figures are named in the text and read from the committed files; captions are numbered by Word fields and referred to by cross-reference fields.
- **FR-006** A citation is written as a key; the builder numbers the references by first appearance (IEEE) and links each citation to its entry. A Mendeley citation of v13 can be carried into the new text as it is.
  While a chapter kept from v13 still cites, the numbers stay those of the extract (kept text is not edited) and new entries are added at the end, unless FR-024 applies.
- **FR-007** The audit reports: a figure or table that the text never refers to; a figure, table or appendix number that does not exist; a link or reference field without a target; a citation without an entry,
  an entry nobody cites, numbering out of the order of citation, and a kept sentence whose number now means another source; placeholders; a number with a unit in Chapters 6 to 8 that is in no generated table;
  American spelling; acronyms against the list of acronyms (the criteria of #14). Accepted findings are listed with a reason.
- **FR-008** A build gives the Word file, a PDF and the difference in text against v13. The PDF comes from Microsoft Word on the author's Windows host, never from LibreOffice,
  which lays the pages out differently (the author, 2026-12-26). Word also makes the contents and the lists of figures and tables again, in the delivered Word file; if it changes anything else, the build is refused.
- **FR-010** A paragraph that stays (a chapter of v13 or of the extract, or the front matter) is changed by naming it: the chapter and words only it holds. What can be done is
  to replace words, set, delete or insert paragraphs, add or delete a table row, and restore a bookmark. Everything else of the document keeps its formatting. An edit that does
  not find its paragraph or its words exactly once, that would lose a citation, field or picture without saying so, or that changes a chapter written in Markdown, is refused (012d).
- **FR-011** The architecture diagrams of the thesis are drawn by a committed script, which writes each as a PNG and as an editable draw.io file from one description;
  the application tree is read from `root-app/values.yaml` (012e, #20).
- **FR-012** A code block with a language takes the code style that v13 uses for it (`FencedCodebash`, `FencedCodeyaml`), as one paragraph (012e).
- **FR-013** Figures and tables are numbered with digits only, in the order of the document (the author, 2026-12-27). The lettered captions of the extract and their
  typed names become sequence and cross-reference fields. A letter that no caption has, or one number for two captions, is refused. The audit reports a caption
  number that is typed by hand or has a letter (012f).
- **FR-014** The divider page before the appendices belongs to no chapter: a chapter that is rewritten ends before it (012g).
- **FR-015** A cross-reference or a citation written in a table cell has the size of the cell, also after Word has updated the field (012g).
- **FR-016** An appendix is written from a file `appendix-X.md`: what v13 has below the title of that appendix is replaced, and one v13 does not have is added
  before the reference list. Its headings have no automatic number, as in v13, and each appendix after the first starts a page (012h, #24).
- **FR-017** A file listed in an appendix is read from a named tag of a repository, never typed. The commit of the tag and the SHA-256 of each file are in the manifest,
  and what cannot be read as asked is refused (012h, #24).
- **FR-018** A check reports a script, workflow, manifest or application source of the tag that no appendix lists or links, a link that leads nowhere and a link to
  another revision (012h, #24).
- **FR-009** No thesis text, render or name of the author goes into the evidence of this repository: hashes, counts and finding codes only.
- **FR-019** The page number in a footer is a field, never typed text. The front matter is numbered in lower roman without a restart and Chapter 1 starts on page 1:
  a section break takes the place of the page break between the List of Acronyms and Chapter 1, as in the ISCTE template (012i, #26).
- **FR-020** A heading has no space or colon at either end and stays on the page of the text that follows it (012i, #26).
- **FR-021** No table floats and no caption is in a frame: such a table is set in the text, kept on one page, with its caption after it (012i, #26).
- **FR-022** The List of Acronyms is written from `acronyms.tsv`, in alphabetical order and in the look of v13; an entry given twice or without its meaning is
  refused (012i, #26).
- **FR-023** `edits.md` can label a caption of v13 so that `@tab:` and `@fig:` refer to it, give a paragraph the look of another one, and set two figures that
  share one caption paragraph each over its own caption, so that each has its own entry in the List of Figures (012i, #26).
- **FR-024** Given a document whose Mendeley citations hold the sources, every citation of the thesis becomes a citation of Mendeley Cite, the references are numbered in
  the order of first citation and listed in that order inside its bibliography control, and Mendeley Cite's own list of citations is written with them. An entry that nothing
  cites or that has no item, a range that no longer runs and a citation that cannot be converted are refused. A file beside the text drops an entry, lets another one stand
  for it, or corrects its words and its item (012j, #25).
- **FR-025** `edits.md` can remove the second of two figures that share a caption paragraph, and a cross-reference together with the parentheses around it, and can add
  words at the end of a paragraph, after a citation too (012j, #25).
- **FR-026** With the text directory, the reference list and its title come before the divider page of the appendices (the author, 2026-12-28; 012k, #25).

## Success criteria
- **SC-001** Built twice from the same inputs, the document has the same content.
- **SC-002** With no text file, v14 differs from v13 in Chapters 2 and 3 and the reference list only.
- **SC-003** Every audit check is shown to fail on a document that has its defect.
- **SC-004** A paragraph that no chapter file and no edit names is the same as in its source, numbers aside.

## Out of scope
Writing the chapters (#17 to #23), the library in Mendeley (the author), Compare Documents in Word (the author).
