# Figure map of the thesis tooling (spec 012a to 012l)

| Artefact | Thesis location | Claim |
|---|---|---|
| `raw/build-test.log`, `raw/chapters-test.log`, `raw/edits-test.log`, `raw/diagrams-test.log`, `raw/audit-test.log`, `raw/appendix-check-test.log`, `raw/layout-test.log`, `raw/bibliography-test.log`, their `*selftest.log`, `exit-codes.tsv` | Appendix B (tooling) | The builder cannot lose a chapter, a break, a picture or a link unnoticed, the Markdown it does not take is refused, an edit that cannot be made exactly is refused, a reference that is cited nowhere or has no Mendeley item is refused, the committed diagrams are those of their descriptions and can be read, and each audit check finds its defect (made-up documents) |
| `docs/diagrams/*.png` and `.drawio` (repository root) | Chapter 4, the architecture figures | Drawn by `thesis-tools/diagrams.py`; the tree of applications is that of `root-app/values.yaml` |
| `raw/appendix-check.log` | Appendices A to C | Every script, workflow, manifest and application source of the tag `thesis-v14` is listed or linked, and every link leads to something the tag has |
| `raw/red-*.log` | none (record of the method) | The tests failed before the code, or without it (see below) |
| `build-manifest.json`, `raw/real-build.log` | Appendix E (which inputs made the document) | SHA-256 of v13, of the chapter extract, of the chapter files and tables read, and of the built v14; the commit of the private text repository |
| `audit-counts-v14.tsv`, `audit-counts-v13.tsv`, `raw/audit-build.log`, `raw/audit-base.log` | none (state of the draft) | Findings by code in this v14 draft and in v13; the errors left are in chapters not yet rewritten |
| `env-manifest.json`, `raw/libraries.log`, `raw/static-checks.log` | Appendix E | Host, versions and commit of the runs |

How the tests were seen failing (tests written before the code in every case):
- builder and audit (012a): run against empty stubs before the code; all 26 builder tests and 17 of 25 audit tests failed, the other 8 expect "nothing to report";
- Markdown chapters (012b): `red-chapters-test.log` was taken **after** the code was written, against empty modules in its place: all 25 tests failed;
- column widths: 2 tests failed before the code (`red-column-widths.log`);
- render in Word (012c): the 9 new tests failed before the code (`red-word-render.log`), all for the same reason, that the build had no such option. What shows
  that each check catches its own defect is the self-test. The tests use a stand-in for PowerShell and Word; `word.ps1` itself is run only by the real build.

Not seen failing on their own (the self-test shows that each fails for its defect): the tests added or corrected while the code was written (in 012a: a range of
citations, a plural acronym, input as output, drawing numbers, the PDF of an earlier build, product names; in 012b: citations written "[3] to [5]"; in 012c: a
table or a Mendeley citation that Word changes; in 012d: the refusal to insert into a table or after a section break).

Targeted edits (012d): the 24 first tests failed before the code (`red-edits.log`); the two on naming one of several equal paragraphs failed before that was
added (`red-edits-place.log`), and the one on the formatting of a set paragraph before its fix (`red-edits-look.log`).


Diagrams, code styles and headings that stay with their text (012e): the tests were run before the code (no `diagrams` module; 2 tests of the code styles
failed, and later 1 of the headings). `red-diagrams.log` and `red-code-styles.log` were taken **after** the code was written, against an empty module and
against the code of `main`. Not seen failing on its own before the code: the check that no label covers the title of a group, added while the diagrams were
drawn (it failed on the first layout of the pull diagram).

Numbers with digits only and code in table cells (012f): 8 tests failed before the code (`red-plain-numbers-build.log` 5, `-audit.log` 2, `-chapters.log` 1).
A later one failed before its fix: a bookmark inside the result of an existing field, which Word would drop on F9 (`red-plain-numbers-bookmark.log`).
Not seen failing on their own (added or strengthened after the self-test showed a defect that no test caught): the typed caption beside a numbered one, and
the name of a cited paper's table that has the number of a table of the thesis,
and the bookmark around a simple field. The test that a name which is already a field stays passed before the code.

The divider before the appendices and references in table cells (012g): each test failed before its fix (`red-appendices-divider.log`,
`red-cell-references.log`). The first fix left references to tables large in the render, and the switch that corrects them had its test fail first
(`red-cell-references-switch.log`). All of this was found by looking at the pages Word rendered. That the render now shows the right size was checked on a real
build; no test runs Word.

Appendices from Markdown, listings from a tag and the check against the tag (012h): each group of tests failed before its code (`red-appendices.log`: all six
for the same reason, that the build had no `repos` option; `red-appendix-check.log`: 6 of 8 against an empty stub, the other 2 expect a clean pass;
`red-link-columns.log`, `red-appendix-check-root.log`, `red-appendix-headings.log`). What each of the first six asserts was not seen red on its own; the
deliberate defects show that each new behaviour is caught. The last one was found on the pages of a real build: what an edit inserted after the appendices had
lost its automatic number, and Word printed "Section 0".

The form of the document (012i): `red-layout.log` is the new tests against an empty module (10 of 11 fail; the eleventh says that the footer of the cover
stays empty, which an empty module also gives, and the defect "the cover gets a number" covers it). `red-edit-layout.log` and `red-edit-column.log` are the
tests of the new operations of `edits.md`, refused as unknown operations.

The references and the dropped figure (012j): `red-bibliography.log` and `red-drop-figure.log` are the tests at the commit that added them, before the code (all 17
for the same reason, that the build had no `mendeley` option; 3 of the edit tests, refused as unknown operations). `red-append.log` is the same for the two
tests of `append`, added later. `red-citation-controls.log` and
`red-italics.log` are the later tests against the finished code without the part that makes them pass. The first was found on v13, which has controls that hold
a full stop too, the second on a page of a real build, where an entry written again was all in italics.

The references before the appendices (012k): `red-references-first.log` is the four new tests before the code.

The built `.docx`, its PDF, the text difference and the full audit reports quote the thesis and are not here (FR-009).

A range after a refresh (012l): the test failed before the code (`red-range.log`, taken with the module of `main`).
