# Feature Specification: the final pass (010)

**Issue**: #12 | **Date**: 2026-12-24 | **Design**: `docs/research-design.md` (amended 2026-12-24)

## What it is
Every cell of the matrix (scenario and treatment) is run **once**, on the same code of both repositories. Chapter 6 of the thesis takes its results from this pass and from nothing else, except the repeated
change-detection samples of spec 006.

## User stories
- As the author I want one data set in which every row comes from the same code, so that an examiner cannot ask which version a number belongs to.
- As the author I want to see, for every cell, what was expected before the first run and what was observed, so that Chapter 6 states no more than one run can show.
- As the author I want a failed run to stop the pass and be explained, so that no result is replaced because it was unwelcome.

## Requirements
- **FR-001** The cells are those of `experiments/matrix.json` (35, with `bootstrap`), run one at a time in the order of that file, the treatments of a scenario one after another.
- **FR-002** Before a cell: both checkouts are clean and at the commits recorded when the pass began; `main` of both repositories on GitHub holds the same files as those commits; no `dev`, `qa` or `prod` KIND
  cluster exists; the host is quiet (5500 MiB available, load below 4); for push, the self-hosted runner is online.
- **FR-003** A cell that fails stops the pass. It is run again only with a written reason that names one of `host`, `network`, `github` or `instrument`. Every attempt has its row in `pass.csv`.
  A failed check that is how the treatment behaved is a result, not a fault: the attempt is kept as the cell's result, with a reason that starts with `result`.
  A fault of the instrument may be fixed during the pass: the change is recorded in `pass.json` with its cause, and the cells that have a result keep it only if the change cannot alter what they measured.
- **FR-004** A pass that is interrupted goes on where it stopped; a completed cell is never run again.
- **FR-005** `validation/matrix.md` is generated from the results of this pass only; a result of another spec no longer counts.
- **FR-006** Each cell's raw data, manifest, tables and terminal screenshots are committed as the runner writes them.

## Success criteria
- **SC-001** 35 cells with a result, each with `tracked_files_modified: false` and the commits that `pass.json` names for the time it ran.
- **SC-002** `validation/matrix.md` generated, with a judgement and reason for every cell.
- **SC-003** Both repositories hold the same files on `main` after the pass as before it, apart from the history of the changes and their reverts.
- **SC-004** No KIND cluster, webhook, published kubeconfig or changed repository setting is left; `~/.kube/config` is unchanged.

## Out of scope
Repeats, statistics, CPU and memory of the push runner, new scenarios.
