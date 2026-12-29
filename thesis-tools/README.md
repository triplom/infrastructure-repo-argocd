# thesis-tools (spec 012, #14)

Builds thesis v14 from a copy of v13 and audits it. v13 is only read. The rewritten chapters are Markdown files in the private repository `triplom/thesis-v14`. Needs the libraries of `requirements.txt` and, for the PDF, WSL with Microsoft Word on the Windows host.

```bash
python3 thesis-tools/build.py --base V13.docx --source slr/122279-Marcel-Martins-MSc-2025-v14-SLR-chapters-2-3.docx --out BUILD_DIR --pdf
python3 thesis-tools/audit.py BUILD_DIR/…-v14.docx --base V13.docx \
    --numbers specs/011-analysis-and-figures/evidence/results/*.csv specs/011-analysis-and-figures/evidence/results/tables.md --report BUILD_DIR/audit.md
```

Add `--text DIR --data specs/011-analysis-and-figures/evidence/results --data docs` to write the chapters that have a `chapter-N.md` in DIR, to make the edits of
`DIR/edits.md` and to give the document its form (below).

The appendices are written from `appendix-X.md` in the same way. Where they list files, also give the repositories: `--repo push=DIR --repo pull=DIR`.

The build replaces Chapters 2 and 3, the reference list and the chapters and appendices written in Markdown, makes the edits of `edits.md`, and leaves everything else as in v13.
Figures and tables are numbered with digits only: a caption of the extract typed by hand (`Table 2a`) gets a sequence field, and each typed name of it a
cross-reference, after the edits, so `edits.md` still uses the words of the extract. A table of a cited paper, written `Table 6 of [51]`, stays. It writes the `.docx`, the PDF, `text-diff.txt` and
`manifest.json` (hashes and counts). A v14 edited in Word is not overwritten without `--force`: every build starts from v13 again, so edit in Word last.

With `--pdf`, Word opens a copy of the built document, makes the contents and the lists of figures and tables again, saves it and exports the PDF. The `.docx` you get is
the one Word saved. It works in a Word of its own, so one you have open is left alone. If Word changes anything outside those lists, the build is refused.

The audit exits 1 while an error is open. Findings you keep on purpose go to a file of `code<TAB>key<TAB>reason` lines (`--accept`).

In Word, afterwards: Review > Compare against v13. Without `--pdf`, select all and press F9 first: the lists are still those of v13.

## Writing chapters

| Write | Gives |
|---|---|
| `# Title` (first line) | the title of the chapter |
| `##`, `###`, `####` | numbered headings; `## Title {#sec:id}` to refer to it. Like a paragraph that is all bold or ends with `:`, a heading does not end a page |
| a blank line between paragraphs | body paragraphs |
| `- item`, `1. item` (two spaces more for a second level) | lists |
| `**bold**`, `*italic*`, `` `code` ``, `[words](https://…)`, `\*` | the same in Word; a `\` keeps a mark as it is |
| lines between three backquotes | a code block; after ```` ```bash ```` or ```` ```yaml ```` in the code style of v13, as one paragraph |
| `[@key]`, `[@key; @key]` | citations, keys from `references.tsv`; `[@mendeley:3]` carries the third citation control of v13 |
| `@fig:id`, `@tab:id`, `@sec:id` | the number of a figure, table or section: write `Figure @fig:id` |
| `![Caption](file.png){#fig:id width=12cm}` | a figure; the file is looked up in DIR, then in `--data` |
| a pipe table, then `Table: caption {#tab:id}` | a table |
| `::table file.csv {#tab:id}`, optionally `Columns: A; B`, then `Table: caption` | a table from a generated file |
| `::source push@thesis-v14:path/in/repo` | a bar with the path and the lines of that file as the tag has them (`--repo push=DIR`); the file is never typed |
| `<!-- note -->` | nothing |

Anything else is refused with its file and line, and so is a citation typed as `[12]`.

An appendix file is named `appendix-a.md` and its title starts `Appendix A`. It replaces what v13 has below that title; a letter v13 does not have is added before
the reference list. The headings have no automatic number, so type it (`## A.1 …`) and refer to it in words: `@sec:` to such a heading is refused, because Word would
show 0. Each appendix after the first starts a page.

`references.tsv` has `key<TAB>=N` (entry N of the reference list of the extract) or `key<TAB>the entry` for a new source. References are numbered by first
appearance once no chapter kept from v13 cites; until then they keep the numbers of the extract and new ones are added at the end.

The appendices are checked against the tag: every script, workflow, manifest and application source must be listed or linked, and every link must lead to
something the tag has.

```bash
python3 thesis-tools/appendix_check.py --text DIR --tag thesis-v14 \
    --repo push=../../push-based/infrastructure-repo=triplom/infrastructure-repo --repo pull=.=triplom/infrastructure-repo-argocd
```

## Editing paragraphs that stay

`edits.md` changes a paragraph of the front matter or of a chapter that has no `chapter-N.md`, and leaves the rest of its formatting as it is. An edit starts with
`@ chapter | words`: the chapter (`front`, `1`, `2`, …, `appendix-a`) and words that exactly one of its paragraphs holds. Where several
hold the same words, `@ chapter | words | 2 of 2` means the second of the two. All paragraphs are found before the first change.

| Lines that follow | Do |
|---|---|
| `- old words`, then `+ new words` | replace them (several pairs may follow; `+` alone removes them); the new words take the marks and citations of the table above |
| `set`, then the new text | replace the whole text of the paragraph; it takes the formatting most of the old words had, so mark a bold label with `**` |
| `delete` / `delete row` | remove the paragraph / the table row that holds it |
| `add row \| cell \| cell` | a row after that one, one cell for each column |
| `insert`, then Markdown | what the Markdown gives, after the paragraph |
| `bookmark NAME Figure 1` | put a lost bookmark back around these words, so that its cross-references work |
| `label tab:NAME` / `label fig:NAME` | name the number of the caption in the paragraph, so that `@tab:NAME` or `@fig:NAME` refers to it |
| `like other words` | give the paragraph the look (style, alignment, size) of the paragraph of the same chapter that holds these other words |
| `column`, then `- old` / `+ new` pairs | replace the words in every cell below the header cell the edit names (`@ 3 \| GitOps tool \| 1 of 4`) |
| `split columns` | for a caption paragraph with two figures below their two pictures: a table without borders, each picture over its own caption, so that the List of Figures has both |
| `drop second figure` | for the same paragraph: remove the second picture and its caption |
| `drop reference NAME` | remove the cross-reference to the bookmark `NAME` and the parentheses around it, `(See …)` |
| `append words` | add the words at the end of the paragraph, after a citation or a link too |

Refused: words that are not found exactly once, or that run into a link, a citation, a field or a picture; a change that would drop a citation, field, picture or
section break without saying so; an edit of a chapter written in Markdown or of the reference list. A chapter that only has edits still counts as v13 for the
numbering of the references.

## The references

With `--mendeley ITEMS.docx` (and `--text`), every citation of the thesis, typed, linked or already a control, becomes a citation of Mendeley Cite
(`thesis-tools/bibliography.py`). The references are numbered in the order of first citation and listed in that order inside the bibliography control, so that
Mendeley Cite in Word can read and refresh them. The data of each source comes from the citations of `ITEMS.docx`, which wins, and of v13; an entry is matched to it
by DOI, else by address, else by title and first author. To make `ITEMS.docx`, insert every source of the library once into an empty document with Mendeley Cite.

`bibliography.tsv`, beside the text, changes the list; its keys are those of `references.tsv`:

| Line (tabs between the parts) | Do |
|---|---|
| `key drop` | remove the entry and every citation of it |
| `key as other-key` | cite the other entry wherever this one was cited |
| `key entry text` | write the words of the entry again (inline Markdown) |
| `key item {json}` | replace these fields of its Mendeley item |

An entry that nothing cites or that has no item, and a range such as `[3] to [7]` that no longer runs, are refused. A range is recorded as edited by hand, so that
a refresh in Word keeps it as a range. After a refresh the list is made by Mendeley Cite from its library, so a correction belongs in the library too.

## The form of the document

With `--text`, the build also does what holds for the whole text, whatever its words (`thesis-tools/layout.py`):

- a footer that says its page number with typed text, or says nothing, gets a `PAGE` field; the front matter is numbered in lower roman without a restart, and a
  section break in place of the page break before Chapter 1 starts it on page 1;
- a heading loses the spaces and the colon at its ends and stays with the paragraph that follows it;
- a floating table and a framed caption are set in the text, the table kept on one page;
- the reference list comes before the divider page of the appendices, as after the conclusions in the ISCTE template;
- with `acronyms.tsv` in the text directory (`acronym<TAB>meaning`), the List of Acronyms is written from it, in alphabetical order and in the look of v13.

## Diagrams

`thesis-tools/diagrams.py` draws the architecture diagrams of the thesis into `docs/diagrams/`, each as a PNG and as a draw.io file from one description; the
tree of applications is read from `root-app/values.yaml`. Change the description in the script and run it again: the tests and `--check` fail while the
committed files are not those of the script. A chapter uses them as `![Caption](diagrams/push.png){#fig:push}` with `--data docs`.

## Audit codes

| Code | Finds |
|---|---|
| `F-UNREF`, `T-UNREF` | a figure or table the text never refers to |
| `F-TYPED`, `T-TYPED` | a caption whose number is typed by hand or has a letter |
| `F-MISSING`, `T-MISSING`, `X-APPENDIX` | a number or letter that no figure, table or appendix has |
| `L-BROKEN` | a link or cross-reference without a target |
| `C-NOENTRY`, `C-UNCITED`, `C-ORDER`, `C-STALE` | citations against the reference list; `C-STALE`: a sentence of v13 whose number now means another source |
| `P-HOLDER` | placeholders and Word's "Error!" texts |
| `N-UNTRACED` | a number with a unit in Chapters 6 to 8 that no generated table has |
| `S-SPELLING`, `A-ACRONYM`, `A-UNUSED` | American spelling; acronyms against the list of acronyms |

Tests: `build_test.py`, `chapters_test.py`, `edits_test.py`, `diagrams_test.py`, `audit_test.py` and `appendix_check_test.py` in `thesis-tools/tests/`, each with `--self-test`.
