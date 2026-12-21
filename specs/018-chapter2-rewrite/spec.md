# Feature Specification: Chapter 2 (Literature Review) rewritten from the SLR synthesis

**Feature Branch**: `018-chapter2-rewrite` (stacked on `016-slr-rerun`)

**Created**: 2026-12-21

**Status**: Draft, implemented; waiting for the owner's review

**Input**: Issue triplom/infrastructure-repo-argocd#18 (T3 *Chapter 2 rewrite from the SLR synthesis*); the SLR re-run #16 (25 studies assessed in full text, 15 in the synthesis); `docs/research-design.md` (accepted 2026-12-07: RQ1 to RQ3, treatments PUSH, PULL-POLL, PULL-HOOK); the owner's instruction of 2026-12-21: *rewrite and update the entire Chapter 2 on the 25 papers and use S22 and S11 as the related-work case studies*.

**Milestone**: Thesis writing | **Depends on**: #16 (SLR re-run), #17 (research design, accepted) | **Counterpart**: none (the push repository is not affected)

## User Scenarios & Testing

### User Story 1 - Every claim of the literature review traces to a study and a page (Priority: P1)
As the author, defending the thesis, I want each study and each number in Chapter 2 to come from one of the 25 studies of the SLR (or from a named document), so that an examiner can follow any figure to its source.

**Why this priority**: constitution VII (measurement integrity and traceability) and the evidence audit #28; the v13 chapter cited blog-level sources and unverifiable cases.

**Independent Test**: `checks/check_chapter2.py` on the generated `.docx`: every citation resolves, every new reference is cited, every key number of the text is in `evidence/claims-map.csv`, and every claim of the map has a page of a PDF (or a URL).

**Acceptance Scenarios**:
1. **Given** the 25 studies, **when** Chapter 2 is read, **then** each one is cited at least once with its reference number, and Table 1a gives the correspondence S01-S25 to reference numbers; the studies below the quality threshold are named as background and are not used as evidence.
2. **Given** a number of the text (for example "214 ± 96 minutes"), **when** the claims map is searched, **then** a row gives the study, the page and an excerpt.
3. **Given** a study whose paper contradicts itself (S11: memory "similar" against 120 MB and 520 MB), **when** Chapter 2 reports it, **then** the numbers of the results section are used and the inconsistency is stated.

### User Story 2 - S22 and S11 are the two related-work case studies (Priority: P1)
As the author I want the two studies closest to my research developed as case studies (context, method, results, limitations, relevance), so that Chapter 2 replaces the three unverifiable cases of v13 by two that were read in full.

**Independent Test**: section 2.2.1 (S22, Georgian company) and 2.2.2 (S11, ArgoCD/FluxCD/ConfigSync) each have the five parts; Tables 1b and 1c carry the numbers; Figure 7a recaps them.

**Acceptance Scenarios**:
1. **Given** S22, **then** Table 1b has the six before/after metrics of its Table 6, the limitations that the authors state and the ones that the assistant adds (one organisation, no control group, no statistical test).
2. **Given** S11, **then** Table 1c has the test bed, the procedure (20 repetitions) and the results by tool, and the relevance part says what it does not measure (the delay with which a change is noticed).

### User Story 3 - The chapter agrees with the frozen research design (Priority: P1)
As the author I want the chapter organised by RQ1 (push against pull: speed and reliability), RQ2 (drift, operational effort, scalability) and RQ3 (credential exposure and auditability), and the gaps to match objectives O1 to O6, so that Chapters 4 to 7 do not contradict it.

**Independent Test**: section 2.4 lists one gap per objective O1-O6 (and one for evidence quality), each with the studies that show it and the part of the evaluation that answers it; `docs/research-design.md` §2-§3 is the reference.

### User Story 4 - The corrections of issue #18 are made (Priority: P2)
| Issue #18 checklist item | Requirement | State |
|---|---|---|
| Structure: DevOps/CI-CD, GitOps (OpenGitOps v1.0.0), Kubernetes, ArgoCD architecture (polling/webhook, reconciliation), push vs pull, DORA | FR-002 | done (2.1, 2.3) |
| Case studies kept only if sources are verifiable (check [13]) | FR-005 | S22 and S11 verified from the PDFs; [11], [12], [13] **not verifiable by the assistant**: kept with a yellow note, owner decision OQ1 |
| Gaps consistent with the SLR and the contribution | FR-006 | done (2.4) |
| Tooling table captioned; Jenkins X is a CD Foundation project; ArgoCD vs Flux wording (both poll by default and support webhooks) | FR-007 | done (Table 1e, text); the caption is plain text, see OQ3 |
| Paragraph split mid-sentence fixed; DORA thresholds cited to the State of DevOps report | FR-008 | done (one paragraph, [55]) |

### Edge Cases
- A study cited by the thesis already (S20 is reference [18], Garg et al.): it keeps its number; the new numbers are [31] to [54] and the documents [55] to [58].
- Deleting the practitioner reports changes SEQ figure numbers (Figures 5 to 7): see `evidence/case-source-check.md`.
- A paper whose table is an image (S22, Table 6): read at 170 dpi, marked `manual-image` in the claims map.

## Requirements

### Functional Requirements
- **FR-001**: Chapter 2 cites each of the 25 studies assessed in full text, by reference number, and identifies the 10 below the quality threshold (9 quality, 1 EC6) as background. Table 1a lists them.
- **FR-002**: Section 2.1 covers DevOps and CI/CD, GitOps with the OpenGitOps 1.0.0 principles, Kubernetes, the architecture of ArgoCD with change detection (default polling of 3 minutes, webhooks; Flux interval and receivers), push-based against pull-based delivery, and benefits and challenges. Section 2.3 covers the DORA metrics with the thresholds of the 2018 State of DevOps report.
- **FR-003**: Chapter 2 is organised by RQ1, RQ2 and RQ3 of `docs/research-design.md`.
- **FR-004**: Section 2.2 develops S22 [51] and S11 [41] as case studies (context, method, results, limitations, relevance) with Tables 1b and 1c, and Figure 7a.
- **FR-005**: Practitioner reports whose source cannot be verified are flagged in the text for the owner (yellow note); no unverified number is added.
- **FR-006**: Section 2.4 states one gap per objective O1 to O6 and one for the quality of the evidence, each with the studies that show it.
- **FR-007**: The tool comparison (Table 1e) rests on sources: measured values of S11, qualitative statements of S24, documentation of Argo CD and Flux, S09 for constrained networks. It states that both tools poll by default and accept webhooks, and that Jenkins X belongs to the CD Foundation.
- **FR-008**: The DORA paragraph is one paragraph (the v13 text was split mid-sentence) and its thresholds are cited to the 2018 report [55], with the note that later editions use another lead-time threshold.
- **FR-009**: New references [31] to [58] are in the reference list in IEEE style, each with the bookmark `_ref_N` that the citations link to.
- **FR-010**: No SEQ field is added or removed; the new captions (Table 1a-1e, Figure 7a) are plain text, as those of the SLR (Table 2a-2h, Figure 10a-10d).
- **FR-011**: Every number of the text that carries a claim is in `evidence/claims-map.csv` with study, reference number, page, excerpt and verification mode.
- **FR-012**: Chapter 3 is changed only where it contradicted Chapter 2: the S05 detection-time sentence now says "cloud resources", and one sentence points to Table 1a.

### Key Entities
- **Study**: S01-S25 (SLR identifier), reference number, decision, score (`evidence/reference-map.csv`).
- **Claim**: a number or statement of Chapter 2, its study, page and excerpt (`evidence/claims-map.csv`).

## Success Criteria
- **SC-001**: `python3 checks/check_chapter2.py --self-test` passes (nine rules, nine deliberate defects caught).
- **SC-002**: 50 of 50 claims located (46 in PDFs: 45 as text and 1 as an image; 4 by URL).
- **SC-003**: The `.docx` converts to PDF with LibreOffice and Chapter 2 tables fit the page; SEQ counts are 61 and 12.
- **SC-004**: The owner reads `evidence/chapter2.md` (about 6 800 words with tables) and the 7 open questions below.

## Assumptions
- The SLR decisions of #16 are final for this chapter (the borderline S01, S02 and S10 are the owner's to confirm).
- `docs/research-design.md` is the frozen design; Chapter 1 is realigned by #17 and may still show the old RQ2 text.
- The hand-formatted references are placeholders for the Zotero export of #25.

## Out of Scope
Chapter 1 (#17), the references in Zotero (#25), Chapters 7 and 8 (their citations of [11] and of "existing literature" are listed in plan.md, risk R3), the scripted `.docx` pipeline (#14) and any experiment.

## Open questions for the owner
- **OQ1** The practitioner reports [11], [12], [13]: keep with the note, delete (Figures 5-7 renumber), or replace (see `evidence/case-source-check.md`).
- **OQ2** S01, S02 (2.5/6) and S10 (scheduled Ansible, not a pull controller): confirm the decisions.
- **OQ3** The captions Table 1a-1e and Figure 7a are plain text, so they are **not in the automatic Lists of Tables and Figures** (the lists use `SEQ`). Issue #18 asks that the tooling table appear in the List of Tables. Converting them to SEQ renumbers every later table and figure; do it once, in the formatting pass T11 (#26), with the cross-references.
- **OQ4** The v13 sentence "CNCF Annual Survey [28]" was removed: [28] is the GitOps principles whitepaper, not a survey. If a CNCF survey is wanted, add it as a reference.
- **OQ5** Chapter 7 ("Comparison with Existing Literature") still cites [11] for "prior research"; it should cite the studies of this chapter (T8, #23).
- **OQ6** The 2018 DORA thresholds were verified from excerpts of the report; check the page in the PDF (claim D03).
- **OQ7** The GitHub Project item that the owner mentioned could not be read (the token lacks `read:project`); the work is tracked on issue #18.
