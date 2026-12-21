# Implementation Plan: Chapter 2 rewritten from the SLR synthesis (018)

**Branch**: `018-chapter2-rewrite` | **Date**: 2026-12-21 | **Spec**: [spec.md](spec.md) | **Issue**: #18 | **Depends on**: `016-slr-rerun` (the study data), `docs/research-design.md`

## Summary
Chapter 2 of the thesis copy `122279-Marcel-Martins-MSc-2025-v14-SLR.docx` is rebuilt (the original v13 stays untouched) by `slr/scripts/ch2.py`, which runs inside `gen_doc.py` after the SLR section of Chapter 3, followed by `slr/scripts/post.py` (citations of the removed sources, figure renumbering, cached table-of-contents entries). Four sections: 2.1 GitOps and ArgoCD (background), 2.2 Related Work (two case studies, evidence by research question, practitioner reports, summary), 2.3 Comparative Overview of GitOps Tooling, 2.4 Research Gaps and Opportunities. The text cites the 25 studies by reference numbers [18] and [31]-[54] and four documents ([55]-[57] and [13]). The evidence (claims map, reference map, text export, figure map, source check) is generated from the study PDFs and committed under `evidence/`.

## Evidence plan (written first, `docs/evidence.md`)
| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | `claims-map.csv`: 50 claims (46 from the study PDFs with page and excerpt, 4 from web documents with URL), each with the location in Chapter 2 | `slr/scripts/claims_locate.py` (regular expression per claim, searched in the PDF text) + the 4 web rows | Ch. 2, all tables | Every number of the chapter is in a source |
| E2 | `reference-map.csv`: study, reference number, decision, score | `slr/scripts/fulltext.py`, `ch2_refs.py` | Table 1a | The 25 studies and their numbers |
| E3 | `chapter2.md`: the chapter as generated, for review without Word | `slr/scripts/export_chapter2_md.py` | Ch. 2 | What the `.docx` says |
| E4 | `checks/check_chapter2.py --self-test` output: twelve rules, twelve deliberate defects caught | the script | Appendix E (protocol) | The chapter is internally consistent (citations, references, captions, bookmarks, SEQ counts, numbers in the map) |
| E5 | `figure-map.md` and `fig_ch2_cases.png` | `slr/scripts/chart_ch2.py` | Figure 5 | Reported results of the two case studies |
| E6 | `case-source-check.md` | the assistant's check of [11], [12], [13] | Ch. 2 section 2.2.4 | Which practitioner sources could not be verified |
| E7 | Build manifest (below) | `sha256sum`, tool versions | none | Which file the evidence belongs to |

**Build manifest** (2026-12-21): `.docx` `122279-Marcel-Martins-MSc-2025-v14-SLR.docx` sha256 `b3fbfa52f171c5323600c65795522509979a4204773afa053030a5c70d36307b`; source `...-v13.docx` sha256 `232b59c16ad35a5640fd8b3fea0629ba48e6565ca10c68627548a335dc31dafc`; python-docx 1.2.0, matplotlib 3.11.2, LibreOffice 26.2.7.3 (rendering check only), Python 3.14.4. The sha256 changes with every regeneration; rerun the checks on the `.docx` that is reviewed.

## Technical Context
Python, python-docx and matplotlib (the `.docx` is edited in place at the XML level: headings of v13 are reused so that their bookmarks and the table of contents entries survive; new text copies the paragraph templates of the SLR section). The checks use the standard library only. No cluster, no experiment, no secret.

## Design decisions (for the owner's review)
- **d1 Structure.** Keep the four v13 sections and their headings where possible (2.1 GitOps and ArgoCD, 2.2 Related Work, 2.3 Comparative Overview, 2.4 Gaps); the old "Future work" section becomes the gaps section and now comes last; the comparative overview moves before it.
- **d2 Two case studies, chosen by the owner.** S22 [51] (real organisation, before/after) and S11 [41] (the only ArgoCD against Flux benchmark). Each has context, method, results, limitations and relevance; the assistant adds appraisal (no control group, internal inconsistencies of S11).
- **d3 Organisation by RQ1-RQ3** of the frozen design, not by the v13 RQ2 wording (drift and human error), which the design replaced.
- **d4 Below-threshold studies are cited as background**, in one paragraph, with the reason (no set-up, tutorial, overview), and never as evidence.
- **d5 The v13 tool-feature table is replaced** by Table 1e with sources, because it said that ArgoCD is event-driven and Flux polling-based (both poll by default and accept webhooks: [56], [57]), gave Jenkins X as CNCF Sandbox (it is a CD Foundation project [58]) and had no source or caption.
- **d6 Detection delay is explained in 2.1** (3-minute default polling, jitter, webhooks) because the evaluation compares PULL-POLL with PULL-HOOK (O1).
- **d7 DORA thresholds come from the 2018 report [55]**, not from the book [23] that the v13 text cited; the text says that later editions use another lead-time threshold.
- **d8 Numbers of S11 come from its results section.** The summary of the paper says the memory footprints of ArgoCD and Flux are similar and that Flux is faster; its results give 520 MB against 120 MB and a slightly faster ArgoCD. Both are stated.
- **d9 S25 is read as confounded**: its table compares a monolith with microservices managed by GitOps and ArgoCD, so the 45% is not an effect of ArgoCD alone. S05's polling figures concern cloud resources (Crossplane), not Kubernetes drift; its Kubernetes figures are separate.
- **d10 Captions.** Table 1a-1e are plain text (no table number moves; OQ3 agreed, conversion in #26). The figure of Chapter 2 is a SEQ figure (Figure 5) because Figures 5-7 are deleted and all later figure numbers move by -2 (script `post.py`).
- **d11 References [31]-[57] are hand-formatted and checked against Crossref** from the publisher PDFs and the RIS file (`slr/included-studies.ris`); authors with a single-letter family name in the RIS (Senthilkumar S. et al., Saikiran Reddy J. et al.) are written as printed in the paper.
- **d12 Practitioner reports deleted** (owner's decision, OQ1): section, Figures 5-7, references [11]-[13] and all citations. The freed numbers hold [11] Kitchenham and Charters, [12] Page et al. and [13] CDF (Jenkins X), so that no later number changes.

## Risks
- **R1** Hand-typed numbers (Tables 1b-1e) could differ from the paper: C5 ties the key numbers to the claims map; the owner should spot-check five rows.
- **R2** The assessor of the studies is a single person (the assistant): S01, S02, S10 are borderline (OQ2).
- **R3** Chapters 1, 7 and 8 still carry v13 statements (RQ2 wording; "[11] prior research"; "Future Work"); they are covered by #17, #23.
- **R4** S24 is a journal of limited visibility whose reference list contains unrelated papers; its statements are used as qualitative and marked as such.

## Deviations from the evidence plan
The rules C10 to C12 (removed sources, consecutive figure numbers, figure mentions) were added with the owner's decision to delete the practitioner reports. The checks (E4) were written after the first complete draft of the text, not before it, because the draft was produced in the same working session as the SLR full-text assessment. They were run on the final `.docx` and each rule has a deliberate defect that they catch.
