# What the transplant of Chapters 2 and 3 changes (T002, 2026-12-26)

Compared: the extract of spec 018 against today's v13 (`text` of every paragraph and table).

| Where | What | Who deals with it |
|---|---|---|
| Chapter 3, outside the SLR section | only two figure numbers (8 to 6, 9 to 7) | nothing to do |
| Chapters 6 and 7 (kept from v13) | their citations of [11] and [12] now point to other sources (audit `C-STALE`). Spec 018 had rewritten those sentences on the other machine; that text is not in the extract | the rewrite of Chapters 6 and 7; the build does not edit kept chapters |
| Chapters 4 to 8 (kept from v13) | figure numbers are 2 lower after Chapter 2 lost three figures and gained one | F9 in Word |
| Table of contents, lists of figures and tables | stale until F9 | F9 in Word |
| Chapter 2 of the extract | still groups the literature by RQ3 (security), which the research design dropped | #18 |
| Chapter 2 of the extract | some of its tables are not referred to by the text (audit `T-UNREF`) | #18 |

v13 itself has cross-references without a target (audit `L-BROKEN`), among them those to Figures 1 and 2 in Chapter 1: after F9, Word would show
"Error! Reference source not found" there.
