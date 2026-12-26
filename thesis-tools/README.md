# thesis-tools (spec 012, #14)

Builds thesis v14 from a copy of v13 and audits it. v13 is only read. Needs `python-docx` and `lxml` (`requirements.txt`) and, for the PDF, LibreOffice.

```bash
python3 thesis-tools/build.py --base V13.docx --source slr/122279-Marcel-Martins-MSc-2025-v14-SLR-chapters-2-3.docx --out BUILD_DIR --pdf
python3 thesis-tools/audit.py BUILD_DIR/…-v14.docx --base V13.docx \
    --numbers specs/011-analysis-and-figures/evidence/results/*.csv specs/011-analysis-and-figures/evidence/results/tables.md --report BUILD_DIR/audit.md
```

The build replaces Chapters 2 and 3 and the reference list and leaves everything else as in v13. It writes the `.docx`, the PDF, `text-diff.txt` and
`manifest.json` (hashes and counts). A v14 edited in Word is not overwritten without `--force`: every build starts from v13 again, so edit in Word last.

The audit exits 1 while an error is open. Findings you keep on purpose go to a file of `code<TAB>key<TAB>reason` lines (`--accept`).

In Word, afterwards: select all and press F9 (table of contents, lists, figure numbers, cross-references), then Review > Compare against v13.
LibreOffice lays pages out differently from Word: the PDF shows the content, not the final pagination.

| Code | Finds |
|---|---|
| `F-UNREF`, `T-UNREF` | a figure or table the text never refers to |
| `F-MISSING`, `T-MISSING`, `X-APPENDIX` | a number or letter that no figure, table or appendix has |
| `L-BROKEN` | a link or cross-reference without a target |
| `C-NOENTRY`, `C-UNCITED`, `C-ORDER`, `C-STALE` | citations against the reference list; `C-STALE`: a sentence of v13 whose number now means another source |
| `P-HOLDER` | placeholders and Word's "Error!" texts |
| `N-UNTRACED` | a number with a unit in Chapters 6 to 8 that no generated table has |
| `S-SPELLING`, `A-ACRONYM`, `A-UNUSED` | American spelling; acronyms against the list of acronyms |

Tests: `thesis-tools/tests/build_test.py` and `audit_test.py`, each with `--self-test`.
