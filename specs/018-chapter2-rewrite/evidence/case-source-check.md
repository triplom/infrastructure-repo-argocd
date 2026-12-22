# Source check of the three practitioner reports and the decision (issue #18: "case studies kept only if sources are verifiable")

Checked on 2026-12-21 by the assistant. The assistant does not bypass login or bot challenges (constitution V; the owner downloads paywalled PDFs).

| Ref. (v13) | Source | What was checked | Result |
|---|---|---|---|
| [11] | D. Chittibala, "GitOps: Revolutionizing Configuration Management in DevOps", IJSR vol. 10 no. 12, Dec. 2021 | The DOI resolves to the IJSR abstract page only. The abstract is general and names no financial services company and no deployment counts. The DOI suffix `SR24...` points to a 2024 registration, while the reference gives Dec. 2021. | Not verified (abstract only) |
| [12] | K. de A. M. Silva, BSc thesis, UFCG, 2024 | A web search for the exact title returned no matching document in the UFCG repository. | Not located |
| [13] | J. Mukaj, "Containerization: ...", 2023 (ResearchGate) | The DOI and the ResearchGate page answer HTTP 403. The title does not suggest an Airflow/ArgoCD case. | Not verified |

## Decision (owner, 2026-12-21): delete
The owner agreed to delete the three reports. What was done:
- Section "Practitioner Reports Outside the Systematic Review" (the old 2.2.4), its three case texts, the yellow note and the **Figures 5, 6 and 7** (with their list-of-figures entries) are removed from Chapter 2.
- References [11], [12], [13] are removed from the reference list. Their numbers are reused: [11] Kitchenham and Charters (2007) and [12] Page et al. (2021), which fill the two `[add reference: ...]` placeholders of Chapter 3, and [13] the CD Foundation post on Jenkins X (it was [58]). The numbers [14] to [57] do not change and the list has no gap.
- Five citations of the removed sources outside Chapter 2 are replaced by studies of the SLR that support the same statement (Chapters 3 and 7):

| Where | Statement | Old | New | Why these studies |
|---|---|---|---|---|
| Ch. 3, evaluation dimension "Security and Access Boundary Analysis" | credential exposure, permission scoping and auditability | [11] | [49], [51] | Ramadoni et al. start from direct cluster access; Tseradze et al. argue Git-based audit |
| Ch. 3, push-based GitOps without continuous drift monitoring | push needs multi-step updates, no continuous drift monitoring | [12] | [43], [52] | Drift persists 214 min under push [52]; Ansible against GitOps [43] |
| Ch. 7, "These findings align ..." | pull-based GitOps and security posture | [11] | [39], [49], [51] | Wording changed: the literature argues the advantage from the design and does not measure it (Chapter 2, RQ3) |
| Ch. 7, least-privilege model; pull-based GitOps and external actors | controllers inside the cluster; no external actors | [11], [12] | [3]; [39], [49] | [3] is the ArgoCD book; [39] pull-only on isolated networks; [49] direct cluster access |
| Ch. 7, "Comparison with Existing Literature" | prior research on rollouts, errors, consistency | [11] | [34], [51], [52] | Measured results; the claim "rarely documented" now says that only [52] measures a push pipeline against ArgoCD |

## Consequence for the numbering
Deleting three figures renumbers the figures after them. The script `slr/scripts/post.py` moves every later figure number by -2 (the figure of Chapter 2 takes the place 5 as a real `SEQ` figure): the cached numbers of the SEQ fields, the list-of-figures entries, and the plain-text mentions ("Figure 11", "Figures 42 and 43", "Figure 10a-10d" which become 9, 40 and 41, 8a-8d). The check C11 verifies that the 59 figure numbers run 1..59 and C12 that no mention points beyond them. Word updates the REF fields and the lists with *Ctrl+A, F9*.
