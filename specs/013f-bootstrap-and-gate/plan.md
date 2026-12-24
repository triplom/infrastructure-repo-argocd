# Implementation Plan: the gate of the matrix (013f)

**Branch**: `013f-bootstrap-gate` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

## Summary
A scenario `bootstrap` in the runner that runs the documented commands of a treatment one by one from a fresh clone and watches the baseline; a generator of `validation/matrix.md`; the defects register with its check. Then three real runs.

## Evidence plan (written first, `docs/evidence.md`)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E2 | Tables of the new test cases and deliberate defects, each caught | `experiments/tests/evidence.sh` | Appendix B | The scenario, the generator and the register check are tested without network or cluster |
| E4 | One real run per treatment: `steps.csv`, `baseline.csv` (each condition every 10 s), `workloads.csv`, `result.json`, `checks.tsv`, `real.log`, `clock.csv`, `host.csv`, `ci/` (push), tables | `experiments/run.py`, `experiments/cell_tables.py` | Ch. 5 deployment process; Ch. 6 §6.2 | Each repository reproduces its environment from nothing; steps and time per treatment |
| E5 | `validation/matrix.md` | `experiments/matrix_tables.py --results` | Ch. 6; Ch. 7 (first indications, one run per cell) | Where the documents' claims hold and where not |
| E6 | Screenshots, anonymous: ArgoCD applications page (pull), the three workflow runs (push), one terminal table of the workloads | Playwright, `term_shot.py` | Ch. 5 | The finished state (presentation only) |
| E7 | `defects.md`, host record (in `env-manifest.json`, plus clusters and ports before the run), `parity-check` both directions | hand-written register, `defects_check.py` | Ch. 6 test environment, threats | What "validation green" covers |
| E8 | Hosted CI of this pull request, and of 013e (carried) | `scripts/evidence/collect-ci-run.sh` | Appendix B | The checks pass on a clean runner |

## Design decisions (the owner approves them before the code)
- **f1 Three cells, `dev`, one run each.** The result is a description, not a speed comparison: one run, and network downloads dominate part of it. Spec 010 decides whether to repeat it.
- **f2 Steps.**
  - `pull-polling`: clone, `install-tools.sh smoke`, `setup-kind.sh dev`, `bootstrap.sh dev`, `root.sh --revision main dev`.
  - `pull-webhook`: the same plus `set-detection.sh webhook dev`.
  - `push`: clone, `install-tools.sh smoke`, `setup-kind.sh dev`, `publish-kubeconfigs.sh dev`, then dispatch `deploy-infrastructure`, `deploy-monitoring`, `deploy-apps`, each awaited.
  - One-time, listed and not executed again (push): register the runner (`setup-runner.sh`, `sudo`), `environments.sh`, `settings.sh`.
  `smoke` (changed while implementing, both repositories): the pinned kind, kubectl and kustomize are all a bootstrap needs; `all` would add the gate tools.
  The number of commands depends on how the author cut the scripts; the thesis says so next to the count.
- **f3 One baseline check for all**, sampled every 10 s from the first step; "time to the baseline" is the first sample in which all conditions hold, and the run ends green only if they still hold after the last step.
- **f4 No `events.jsonl`** (a written deviation from FR-004 of spec 013): the shared schema describes the delivery of one change, and a bootstrap is not one. `steps.csv` and `baseline.csv` are the data, so no shared file and no push pull request is needed.
- **f5 Class `needs-action`** by construction, as for `first-deploy`; every command is a manual action.
- **f6 Judgements are written by hand**, one per cell, in `validation/findings.json` (`agrees`, `partly` or `differs`, and one sentence). The generator marks the column as the author's judgement; everything else in the matrix is read from the result files.
- **f7 Evidence stays where each sub-spec put it** (`specs/013*/evidence/real/`); `validation/` holds the matrix and the judgements and links to them (the design of 013 said `validation/<treatment>/<scenario>/`).

## Technical risks
- The quick tunnel of `pull-webhook` depends on a free service whose DNS is sometimes late (#74): a failure there is recorded, and the cell is run again.
- Push images and charts come from the network; a registry or rate-limit failure aborts the run, which is then repeated.
- A step that fails on a fresh clone is exactly what this spec is for: it is a finding (FR-001).

## Go-ahead list for the real runs (asked when the code is green)
| Cell | Side effects outside this host |
|---|---|
| `push` | three workflow runs on `main` of the push repository (dispatch); no commit, no image published |
| `pull-polling` | none (reads the public repository) |
| `pull-webhook` | one webhook created on this repository and removed; one public quick tunnel from the cluster for the run |
