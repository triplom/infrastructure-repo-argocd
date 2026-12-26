# Figure map of the thesis tooling (spec 012a, 012b and the tall table rows)

| Artefact | Thesis location | Claim |
|---|---|---|
| `raw/build-test.log`, `raw/chapters-test.log`, `raw/audit-test.log`, their `*selftest.log`, `exit-codes.tsv` | Appendix B (tooling) | The builder cannot lose a chapter, a break, a picture or a link unnoticed, the Markdown it does not take is refused, and each audit check finds its defect (made-up documents) |
| `raw/red-*.log` | none (record of the method) | The tests failed before the code, or without it (see below) |
| `build-manifest.json`, `raw/real-build.log` | Appendix E (which inputs made the document) | SHA-256 of v13, of the chapter extract, of the chapter files and tables read, and of the built v14; the commit of the private text repository |
| `audit-counts-v14.tsv`, `audit-counts-v13.tsv`, `raw/audit-build.log`, `raw/audit-base.log` | none (state of the draft) | Findings by code in this v14 draft and in v13; the errors left are in chapters not yet rewritten |
| `env-manifest.json`, `raw/libraries.log`, `raw/static-checks.log` | Appendix E | Host, versions and commit of the runs |

How the tests were seen failing (tests written before the code in every case):
- builder and audit (012a): run against empty stubs before the code; all 26 builder tests and 17 of 25 audit tests failed, the other 8 expect "nothing to report";
- Markdown chapters (012b): `red-chapters-test.log` was taken **after** the code was written, against empty modules in its place: all 25 tests failed;
- column widths: 2 tests failed before the code (`red-column-widths.log`);
- tall table rows: the test failed before the code (`red-table-rows.log`). That LibreOffice then shows every row was checked on the PDF of Chapter 6
  (3 rows of the hypotheses table were missing before, none after); the tests do not run LibreOffice.

Not seen failing on their own (the self-test shows that each fails for its defect): the tests added or corrected while the code was written (in 012a: a range of
citations, a plural acronym, input as output, drawing numbers, the PDF of an earlier build, product names; in 012b: citations written "[3] to [5]").

The built `.docx`, its PDF, the text difference and the full audit reports quote the thesis and are not here (FR-009).
