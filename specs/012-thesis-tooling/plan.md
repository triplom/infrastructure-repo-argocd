# Implementation Plan: thesis tooling (012)

**Branch**: `012-thesis-tooling` | **Date**: 2026-12-26 | **Spec**: [spec.md](spec.md)

## Summary
`thesis-tools/build.py` and `thesis-tools/audit.py`, Python with `python-docx` 1.2.0 and `lxml` 6.1.0 (pinned); Microsoft Word, reached from WSL through PowerShell, for the PDF. In steps, each with its own pull request, as spec 013 was split:

| Step | Gives | Needed by |
|---|---|---|
| 012a | v14 = v13 with the new Chapters 2, 3 and references; audit; PDF; text difference | a first v14 to read, and the audit of what v13 still has wrong |
| 012b | chapters from Markdown, with tables, figures, cross-references and citations | the writing of Chapters 1 and 4 to 8 |
| 012c | Microsoft Word renders the built document | a PDF with the layout of the thesis |
| 012d | targeted edits of paragraphs that stay | the front matter and Chapters 1 to 3 (#17, #18, #19) |
| 012e | architecture diagrams; the code styles of v13 | Chapter 4 (#20) |
| 012f | numbers with digits only; code in table cells at the size of the cell | the caption rule of the author; Chapter 5 (#21) |
| 012g | the divider before the appendices stays; references and citations in table cells at the size of the cell | Chapters 7 and 8 (#23) |

The appendices from a release tag come with #24.

## How a build works
1. Copy v13. Find each chapter by its heading paragraphs (`05CAPTULO`, `06TITULOCAPITULO`).
2. Replace Chapters 2 and 3 and the reference list with the elements of the extract, moving its images and links with them. The section break after Chapter 3 stays.
   Kept chapters are not edited: a citation in them that now means another source is an audit error (`C-STALE`, [extract-findings.md](extract-findings.md)).
3. (012b) Replace every chapter that has a Markdown file, using the styles of v13 (`chapters.py`), then give figures, tables, sections and references their
   numbers (`numbering.py`): the cached values F9 would give.
   (012d) Then make the targeted edits of `edits.md` in the text directory (`edits.py`). All paragraphs are found before the first one is changed.
   A chapter changed by edits still counts as kept for the numbering of the references; how it is renumbered at the end is decided with #25.
4. Save. With `--pdf`, `word.ps1` opens a copy in a new Word, updates the contents and the lists only, saves it and exports the PDF; the build compares the two documents
   outside those lists. Then write the text difference and a manifest (hashes and counts).

Checked on v13 on 2026-12-26: the chapters are marked as above, the section breaks lie between chapters, and every paragraph style of the extract exists in v13.

## Evidence plan (`docs/evidence.md`)
| # | Evidence | Thesis location | Claim |
|---|---|---|---|
| E1 | Tests on made-up documents, each with a deliberate defect; hosted CI | Appendix B | The builder cannot lose a chapter, a break or a citation unnoticed, and each audit check finds its defect |
| E2 | Manifest of a real build: SHA-256 of the inputs and of v14, counts of paragraphs, figures, tables and citations | Appendix E | Which inputs made the submitted file |
| E3 | Audit of the real v14: finding codes and counts | Appendix E | The state of the document at each build |

The hosted runner has no v13: E2 and E3 are produced on the author's machine.

## Design decisions (approved by the author on 2026-12-26)
- **d1 Where the chapter text lives.** This repository is public, so text committed here is readable before the thesis is submitted, and a similarity check could match it. **Decided**: the Markdown files live in the private repository `triplom/thesis-v14`; the tools stay here. (The text of Chapters 2 and 3 is already public, from spec 018.)
- **d2 Word comes last.** Every build starts from v13 again, so an edit made in Word is lost at the next build. Mendeley citations, F9 and Compare Documents are done once the text is final.
- **d3 Numbers.** The audit reports a number with a unit in Chapters 6 to 8 that is in no generated table. A number from elsewhere is listed by hand with its source.
- **d4 Word renders** (the author, 2026-12-26; this replaces "Word is not automated, LibreOffice renders"). Word updates the contents and the lists, not the other fields: the builder
  already writes the numbers of captions and references, checked equal to Word's for Chapters 2, 3 and 6, and updating every field would change chapters kept from v13
  (stale cross-references, and a web address in a code block that Word turns into an error text). Compare Documents stays with the author.

## Technical risks
- The render needs WSL with Word on the Windows host; the hosted runner tests it with a stand-in. A render stopped by the 15-minute limit can leave a hidden Word running.
- Word shows "Error! Reference source not found." for the broken references of v13 Chapters 1 and 5 until those chapters are rewritten (audit `L-BROKEN`, `P-HOLDER`).
- The reference list becomes plain text with links until Mendeley replaces it (#25).
- The extract was made on another machine from a v13 whose SHA-256 differs from the current one; 012a reports every paragraph of Chapter 3 outside the SLR section that differs from today's v13.
