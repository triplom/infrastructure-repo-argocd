# Implementation Plan: the final pass (010)

**Branch**: `010-final-pass` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

## Summary
A small driver, `experiments/final_pass.py`, that runs the 35 cells with the existing runner one after another and stops at the first failure; the matrix generator reads the pass instead of the sub-specs.
The runner itself does not change.

## Evidence plan (written first, `docs/evidence.md`)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Tests of the driver and of the generator, with their deliberate defects | `experiments/tests/evidence.sh` | Appendix B | The pass cannot skip, repeat or replace a cell unnoticed |
| E2 | `evidence/real/pass.json` (commits, start), `pass.csv` (every attempt), one directory per cell as the runner writes it | `experiments/final_pass.py`, `experiments/run.py` | Ch. 6; Appendix E | What each treatment did in each scenario, once |
| E3 | `validation/matrix.md`, `validation/findings.json` | `experiments/matrix_tables.py --results` | Ch. 6 | Observed against expected, for every cell |
| E4 | Screenshots: the terminal view of each cell; anonymous GitHub run pages of the push cells; the ArgoCD applications page of the last cell | `term_shot.py`, Playwright | Ch. 5; Appendix E | Presentation only |
| E5 | Hosted CI of the pull request | `scripts/evidence/collect-ci-run.sh` | Appendix B | The checks pass on a clean runner |

## Design decisions (approved by the owner on 2026-12-24, g6 with them)
- **g1 All 35 cells**, `bootstrap` included, although it is not a scenario of the protocol: it costs about 25 minutes and leaves the matrix without exceptions.
- **g2 A driver, not a change of the runner.** `final_pass.py --evidence DIR` with `--list` (the cells and their state), `--retry CELL --reason "network: ..."`, `--accept CELL --reason "result: ..."`
  (keeps a failed check that is how the treatment behaved; added while implementing, because without it the only way on would be to run the cell again) and `--keep-last` (leaves the cluster of the last
  cell for the ArgoCD screenshot). The driver passes `--push-repo` to every cell, so that every manifest names both commits.
- **A change of code during the pass (added at cell 22, approved by the owner).** `events.py validate` refused a real `api-outage`/pull-polling run: the pause began 0.8 s after the sync began, so the pod was
  Ready before ArgoCD could record the end of the operation. The two events are not ordered for `api-outage` (a relaxation of one scenario: the cells before it pass under either rule and are checked again
  with the new one). `--new-code` records the change; the idle wait rises from 30 to 60 minutes, because the CD checks of the push repository take about 30.
- **The pass runs from `main`.** The driver is merged first; the results and the change of the generator come in a second pull request.
- **g3 The same code, not the same commit of `main`.** Cells that change `main` revert it, so its history grows. Before each cell the driver compares the files of `main` on GitHub with those of the recorded
  commit; a difference stops the pass.
- **g4 A failed cell stops the pass.** I read the log, say which of the four causes it is, and repeat only for one of them. A surprising behaviour of a treatment is a result and stays.
- **g5 The matrix reads `specs/010-final-pass/evidence/real/`.** The expectations (`validation/expected.json`) stay as they were before the first run of all. The judgements are written again, by me, for the
  author to check.
- **g6 The evidence of the sub-specs of 013 stays** as their acceptance evidence (the event tests and one drift of the static checks read it). The thesis and the matrix cite the pass only. This departs from
  the rule that superseded evidence is deleted, and needs the owner's agreement.

## Technical risks
- About 6 hours of machine time (the span of the host samples of the earlier runs of the same cells, without cleanup). The host should not be used heavily, and nothing may be merged into either `main`
  meanwhile.
- The quick tunnel of the webhook cells depends on a free service whose DNS is sometimes late (#74).
- GitHub rate limits or an outage stop the pass; it goes on later.
- The runs of the sub-specs were made over several days; six hours in a row may show a limit (disk, image cache, registry rate) that they did not.

## Go-ahead list for the real runs (asked when the code is green)
| Cells | Side effects outside this host |
|---|---|
| `incremental-change`, `rollback`, `api-outage`, `bad-image`, `invalid-manifest` (15) | a change and its revert on `main` (of the pull or the push repository), in pull also the tag commit of the bot; images built and pushed to GHCR where the tag does not exist yet, which stay there; push: workflow runs on the self-hosted runner |
| `first-deploy`, `drift-*` (8) | push: one dispatched `deploy-apps` run each; pull: none |
| `scale-*` (6) | push: dispatched runs, and for 5 and 10 applications a commit and its revert on `main`; pull: a throw-away branch for 5 and 10 |
| `promotion` (3) | pull: a throw-away branch, a pull request opened and merged into it, and "Actions may create pull requests" ON until the pull request exists; push: two commits on `main` that together change nothing, a dispatched run |
| `bootstrap` (3) | push: three dispatched runs; webhook: one webhook |
| every webhook cell | one webhook created and removed; one public quick tunnel from the cluster for the run |
| every push cell | the kubeconfig of the throw-away cluster published to the self-hosted runner for the cell, then removed |
