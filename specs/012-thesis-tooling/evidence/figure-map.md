# Figure map of the thesis tooling (spec 012a)

| Artefact | Thesis location | Claim |
|---|---|---|
| `raw/build-test.log`, `raw/build-selftest.log`, `raw/audit-test.log`, `raw/audit-selftest.log`, `exit-codes.tsv` | Appendix B (tooling) | The builder cannot lose a chapter, a break, a picture or a link unnoticed, and each audit check finds its defect (on made-up documents) |
| `raw/red-build-test.log`, `raw/red-audit-test.log` | none (record of the method) | The tests were written first and failed against empty stubs: all 26 builder tests, 17 of 25 audit tests; the 8 that passed expect "nothing to report" |
| `build-manifest.json`, `raw/real-build.log` | Appendix E (which inputs made the document) | SHA-256 of v13, of the chapter extract and of the built v14, and what changed in counts |
| `audit-counts-v14.tsv`, `audit-counts-v13.tsv`, `raw/audit-build.log`, `raw/audit-base.log` | none (state of the draft) | Findings by code in this v14 draft and in v13; the errors left are in chapters not yet rewritten |
| `env-manifest.json`, `raw/libraries.log`, `raw/static-checks.log` | Appendix E | Host, versions and commit of the runs |

Notes:
- After the red runs, three test expectations were corrected while the code was written (a range of citations that left an entry uncited, a plural acronym, the
  input-is-output case), and tests were added for drawing numbers, the PDF of an earlier build and product names. None of these was seen red on its own; the
  self-test shows that each fails for its defect.
- The built `.docx`, its PDF, the text difference and the full audit reports quote the thesis and are not here (FR-009).
