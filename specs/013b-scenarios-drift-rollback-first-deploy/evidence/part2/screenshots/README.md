# Screenshots (spec 013b part 2, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `runner-tests-01.png` | Terminal rendering of `../evidence.log`: the exit codes of the suites, the test cases, the deliberate defects caught and the static checks | `experiments/tests/evidence.sh` (`scripts/evidence/term_shot.py`) | 2026-12-20 | none needed: the log holds no host, user or path |
| `../../real/<scenario>/<treatment>/screenshots/real-01.png`, `real-02.png` | Terminal rendering of `real.log`, the transcript of each real run | `experiments/run.py` (`term_shot.py`) | 2026-12-20 | the home directory, the host name and the user are replaced in the transcript before it is rendered; the leak scan of the run checks the files |
| `../../real/screenshots/argocd-app1-dev-tree-01.png` | The ArgoCD UI (v3.4.16) of a dev cluster after a self-heal of a scale drift: `app1-dev` Healthy and Synced to the head of `main`; the last sync is the self-heal | `argocd/tests/ui_window.py`, headless browser on a loopback window | 2026-12-20 | none: the author of the revision is the bot `github-actions[bot]` (read in the page text before the image was taken); no host, user or password is on the page |
| `../../real/screenshots/argocd-app1-dev-history-01.png` | The history panel of `app1-dev`: one entry, the baseline sync (initiated by the automated sync policy), older than the last sync of the previous image | same | 2026-12-20 | same check |
| `../../real/figures/*.png` | Figures of the samples of the drifts (replicas wanted, ready, available) | `experiments/plot_samples.py` from `samples.csv` and `events.jsonl` | 2026-12-20 | none: data only |

The images are presentation only; the evidence is the data they show (`real/tables.md` and the files it names).

## The ArgoCD images come from an extra run
The cells of `real/` were run without `--keep`, so their clusters are gone. The UI images are of one more run of the cell `drift-scale` in `pull-polling` (run id `xp-20261220T163358Z`, class converged, every check passed), made with `--keep` on commit `5b6fcdf` (the one of `part2/env-manifest.json`); its evidence directory was not kept (it duplicates `real/drift-scale/pull-polling/`).
```bash
export PATH=$PWD/.tools/bin:$PATH
experiments/run.py --treatment pull-polling --scenario drift-scale --github --keep --evidence DIR      # the dev cluster stays after the run
python3 argocd/tests/ui_window.py --kubeconfig .tools/experiments/pull-polling/kube/dev-cluster.kubeconfig --env dev --target argocd --port 13000 &
# headless browser, viewport 1600 wide: http://127.0.0.1:13000/applications/argocd/app1-dev?view=tree
#   and ...?view=tree&conditions=false&rollback=0 (the history panel)
KIND_KUBECONFIG_DIR=$PWD/.tools/experiments/pull-polling/kube kind/teardown-kind.sh dev
```
`ui_window.py` listens on 127.0.0.1 only, refuses a kubeconfig whose API server is not loopback and logs in by itself, so no password reaches a screen or a log.

## The figures of the drifts were regenerated from the raw data
The first version of `real/figures/*.png` had whole-second ticks on the axis of a run of one second and `service kept True` in the label; the generator was changed (tests first, `PlotTests`) and the figures were drawn again from the same `samples.csv` and `events.jsonl` (a generator-only change, `docs/evidence.md`).
