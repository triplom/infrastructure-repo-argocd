# Figure map of the final pass (spec 010)

Paths are relative to this directory. `<cell>` is `real/<scenario>/<treatment>` (35 cells).

| Artefact | Thesis location | Claim it supports |
|---|---|---|
| `../../../validation/matrix.md` | Ch. 6, the results table | What each treatment did in each scenario, against what was expected before the first run |
| `real/pass.json`, `real/pass.csv` | Ch. 4 (method), Appendix E | Every cell was run once; the code each ran at; which cell was repeated and why |
| `<cell>/events.jsonl`, `intervals.csv`, `tables.md` | Ch. 6, the timing of each scenario | The times of one run of each cell |
| `<cell>/result.json`, `result.md`, `checks.tsv`, `real.log` | Ch. 6, Appendix E | The outcome class and what was checked |
| `<cell>/env-manifest.json`, `host.csv`, `clock.csv` | Ch. 4, the test bed | Where and from which code each cell ran; the host was quiet |
| `<cell>/screenshots/real-NN.png` | Appendix E | The terminal view of the run (presentation) |
| `real/screenshots/argocd-bootstrap-applications-01.png` | Ch. 5, the pull implementation | The applications of the app-of-apps, Synced and Healthy after a bootstrap |
| `real/screenshots/github-*-push-run-NN.png` | Ch. 5, the push implementation; Appendix E | The jobs of the push pipeline and what the mechanism reported |
| `failed/api-outage-pull-polling-1/` | Ch. 6, limitations | A pause that does catch an open sync is retried; whether it does depends on tenths of a second |
| `tests/` | Appendix B | The driver and the generator cannot skip, repeat or replace a cell unnoticed |
| `ci/` | Appendix B | The checks pass on a hosted runner (commit `c3d3bb1`) |
