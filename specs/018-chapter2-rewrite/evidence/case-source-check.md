# Source check of the three practitioner reports kept in Chapter 2 (issue #18: "case studies kept only if sources are verifiable")

Checked on 2026-12-21 by the assistant. The assistant does not bypass login or bot challenges (constitution V; the owner downloads paywalled PDFs).

| Ref. | Source | What was checked | Result |
|---|---|---|---|
| [11] | D. Chittibala, "GitOps: Revolutionizing Configuration Management in DevOps", IJSR vol. 10 no. 12, Dec. 2021, pp. 1456-1462 | `https://doi.org/10.21275/SR24203190625` resolves to the IJSR abstract page. The abstract is general (GitOps as configuration management; keyword ArgoCD). It names no financial services company and no deployment counts. The full text was not read. The DOI suffix `SR24...` points to a 2024 registration, while the reference gives Dec. 2021: the owner should check the citation data. | **Not verified** (abstract only). Figure 5 (monthly deployments 2020-2021) cannot be traced to the source |
| [12] | K. de A. M. Silva, BSc thesis, UFCG, 2024 | A web search for the exact title returned no matching document in the UFCG repository (`dspace.sti.ufcg.edu.br`). | **Not located** |
| [13] | J. Mukaj, "Containerization: Revolutionizing Software Development and Deployment Through Microservices Architecture Using Docker and Kubernetes", 2023 (ResearchGate, DOI 10.13140/RG.2.2.23804.51841; other papers cite it as a bachelor's thesis, Epoka University) | The DOI and the ResearchGate page answer HTTP 403 (access restricted). The title does not suggest an Airflow/ArgoCD case. | **Not verified**; issue #18 asks exactly this check |

## Consequence in the thesis text
Chapter 2, section "Practitioner Reports Outside the Systematic Review", keeps the three reports in condensed form, with a **yellow-highlighted note** that asks the author to check each against its full text and to delete the report that cannot be confirmed.

If a report is deleted: Figures 5, 6 and 7 are numbered by SEQ fields, so every later figure number moves by up to three after *Ctrl+A, F9*. References written as plain text in Chapters 3 to 8 ("Figure 46 shows ...") would then point to the wrong figure and must be searched. The captions added by this spec (Table 1a-1e, Figure 7a) are plain text on purpose and do not move.

## Owner decision (open question OQ1 of spec.md)
Keep with the note, delete the unverifiable ones, or replace them by a verified source.
