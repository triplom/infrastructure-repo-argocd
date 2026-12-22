# slr/scripts: scripts that produced the SLR and Chapter 2 text of thesis v14

These scripts are the interim, local pipeline of the SLR re-run (#16) and of the Chapter 2 rewrite (#18, spec 018).
The scripted `.docx` pipeline of spec 012 (#14) replaces them. They are committed so that every table, figure and
paragraph can be traced to a script, a data file and a source.

| Script | Does |
|---|---|
| `gen_doc.py` | Rebuilds the SLR section of Chapter 3 in a copy of the thesis `.docx` (v13 -> v14-SLR) from the screening data, then `exec`s `ch2.py` and `post.py` |
| `ch2.py`, `ch2_refs.py` | Chapter 2 text, tables 1a-1e, figure 5 and the references [11]-[13], [31]-[57] (the 25 studies keep the numbers of `evidence/reference-map.csv`) |
| `post.py` | Citations of the removed sources, renumbering of the figures (-2), cached table-of-contents entries; runs after `ch2.py` |
| `chart_ch2.py` | Figure 5 (the numbers are those of `evidence/claims-map.csv`, claims Q22e, Q11b, Q11d) |
| `fulltext.py` | Full-text scores and decisions of the 25 studies (input of Tables 2f, 2h and 1a) |
| `claims_locate.py` | Finds each claim of `evidence/claims-map.csv` in the study PDF (page and excerpt) |
| `export_chapter2_md.py` | Exports Chapter 2 of the `.docx` to `evidence/chapter2.md` |

Inputs that are **not** committed (licence, size, or personal files): the study PDFs (`~/Downloads/SLR-20-papers/`),
the raw database exports and abstracts (`screened.json`, `all_records.json`, ...), the original thesis `.docx`.
Run from a directory that holds these JSON files; the paths at the top of `gen_doc.py` and `claims_locate.py` are the
author's local ones.
