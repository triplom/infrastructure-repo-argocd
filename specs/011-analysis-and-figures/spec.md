# Feature Specification: analysis and figures (011)

**Issue**: #13 | **Date**: 2026-12-25 | **Design**: `docs/research-design.md` (amended 2026-12-24)

## What it is
One command turns the committed data into every table and figure that Chapter 6 uses, and sets each hypothesis beside what was observed. The analysis is descriptive: there is one run per cell. The statistics
that #13 first asked for (tests, effect sizes, bootstrap intervals) and the radar chart are dropped.

## User stories
- As the author I want every number of Chapter 6 generated from committed raw data, so that none is typed.
- As an examiner I want each comparison to compare like with like, and to be told where it does not.
- As the author I want each hypothesis beside what was observed, so that Chapter 6 claims no more than the data shows.

## Requirements
- **FR-001** The inputs are the final pass (spec 010), the repeated change-detection samples (spec 006) and the resource measurements (specs 004 and 008). No run of a sub-spec of 013 is an input.
- **FR-002** One command writes the tables (CSV, and Markdown with caption and source) and the figures (PNG). A check fails when a committed table differs from what the data gives.
- **FR-003** Deployment time is shown with its stages. Treatments are compared from the commit of the desired state to all Ready; the build stage, which is the same code in every treatment, is shown apart.
- **FR-004** A fault shows what the mechanism reported first, what it reported last, the state of the cluster and what a person had to do.
- **FR-005** A comparison that is not like with like is marked so where it is shown (scale from the request, bootstrap).
- **FR-006** Each hypothesis has its observed numbers (generated) and an outcome, `consistent`, `partly` or `not consistent`, with a reason (the author's, `validation/hypotheses.json`).
- **FR-007** No average, interval or test across treatments. Quartiles only for the repeated samples of spec 006.

## Success criteria
- **SC-001** The command, from a clean tree, gives the committed tables byte for byte.
- **SC-002** Every table and figure of Chapter 6 of v13 is replaced, or dropped with a reason.
- **SC-003** Every hypothesis of the research design has an outcome.

## Out of scope
The text of the thesis (#22), the `.docx` tooling (012), new runs.
