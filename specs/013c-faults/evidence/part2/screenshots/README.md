# Screenshots (spec 013c part 2, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `runner-tests-01.png` | Terminal rendering of `../evidence.log`: the exit codes of the suites, the test cases, the deliberate defects caught and the static checks | `experiments/tests/evidence.sh` (`scripts/evidence/term_shot.py`) | 2026-12-22 | none needed: the log holds no host, user or path |
| `../../part1/screenshots/events-tests-01.png` | Terminal rendering of the events and collector suites on the final shared code (part 1 is regenerated, see `../../part1/figure-map.md`) | `argocd/tests/events_evidence.sh` | 2026-12-22 | none needed |
| `../stimuli/screenshots/stimuli-01.png` | The 19 checks of the two stimuli (the bad release in docker and in a throw-away cluster, the invalid commit against the API server) | `experiments/tests/stimuli_check.sh` | 2026-12-20 | none needed: the log holds no host, user or path |
| `../pause/screenshots/pause-01.png` | The 15 checks of what `docker pause` does to a cluster of one control plane and two workers | `experiments/tests/pause_check.sh` | 2026-12-22 | none needed |
| `../../real/<scenario>/<treatment>/screenshots/real-01.png`, `real-02.png` | Terminal rendering of `real.log`, the transcript of each of the nine real runs | `experiments/run.py` (`term_shot.py`) | 2026-12-21 | the home directory, the host name and the user are replaced in the transcript before it is rendered; the leak scan of the run checks the files |
| `../../real/screenshots/argocd-invalid-manifest-retrying-01.png` | The ArgoCD UI (v3.4.16) of the dev cluster while the window of `invalid-manifest` ran: `app1-dev` Healthy and **OutOfSync** from `main (55ee16b)`, the last sync Syncing, "Retrying attempt #4", the error of the API server | `argocd/tests/ui_window.py`, headless browser on a loopback window, while an extra run was kept (`--keep`) | 2026-12-21 | none needed: the author of the revision shown is the runner's (`experiment-runner`), read in the page text before the image |
| `../../real/screenshots/argocd-invalid-manifest-failed-02.png` | The operation of the same Application after the fifth retry: phase **Failed**, the message (`imagePullPolicy: Unsupported value: "Sometimes"`, retried 5 times), duration 5m10s, initiated by the automated sync policy; the Deployment SyncFailed and Healthy | same | 2026-12-21 | same check |
| `../../real/screenshots/argocd-bad-image-progressing-01.png` | The ArgoCD UI while the window of `bad-image` ran, 3 minutes after the sync: **Synced**, last sync "Sync OK" (Succeeded), app health **Progressing** (the Deployment is not complete) | same, a second extra run | 2026-12-21 | none needed: the author is the pipeline's bot (`github-actions[bot]`), read in the page text |
| `../../real/screenshots/argocd-bad-image-degraded-02.png` | The same Application 11 minutes after the sync: still **Synced** and "Sync OK", app health **Degraded** (the Deployment exceeded its progress deadline of 600 s) | same | 2026-12-21 | same check |
| `../../real/screenshots/github-bad-image-push-red-run-01.png` | The page of the run of `deploy-apps` of the bad release in push: build, tag and verification green, **Apply to dev red** after 5m 21s | headless browser, anonymous view of the public repository | 2026-12-22 | the avatar was hidden; the public handle of the repository owner remains; no name or e-mail in the page text |
| `../../real/screenshots/github-invalid-manifest-push-red-run-01.png` | The page of the manually triggered run of `deploy-apps` after the invalid commit: **Apply to dev red** after 22 s (the server-side dry run refused the manifest) | same | 2026-12-22 | same |
| `../../real/figures/*.png` | Figures of the samples of the three faults (replicas wanted, ready, available, pods that exist; the marks of the events; the pause) | `experiments/plot_samples.py` from `samples.csv` and `events.jsonl` | 2026-12-22 | none: data only |

The images are presentation only; the evidence is the data they show (`real/tables.md` and the files it names).

## The ArgoCD images come from two extra runs
The cells of `real/` were run without `--keep`, so their clusters are gone. The UI images are of two more runs in `pull-polling`, made with `--keep` on commit `fa211d3` (the one of the six last cells; clean tree): `invalid-manifest` (run id `xp-20261221T225353Z`, class contained, 32 checks, none failed) and `bad-image` (run id `xp-20261221T230834Z`, class degraded, 40 checks, none failed). Their evidence directories were not kept (they duplicate `real/invalid-manifest/pull-polling/` and `real/bad-image/pull-polling/`); the images were taken **while the window ran**, because the states they show (OutOfSync with a failed sync, Synced with a Degraded health) are gone once the change is reverted.
```bash
export PATH=$PWD/.tools/bin:$PATH
experiments/run.py --treatment pull-polling --scenario invalid-manifest --github --keep --evidence DIR   # the dev cluster stays after the run
# once experiments/run.py has written `delivery_moment` to DIR/state.csv:
python3 argocd/tests/ui_window.py --kubeconfig .tools/experiments/pull-polling/kube/dev-cluster.kubeconfig --env dev --target argocd --port 13000 &
# headless browser, viewport 1600 wide: http://127.0.0.1:13000/applications/argocd/app1-dev?view=tree
#   and ...?view=tree&operation=true (the operation panel with the message); the page text is checked for a name or e-mail before each image
KIND_KUBECONFIG_DIR=$PWD/.tools/experiments/pull-polling/kube kind/teardown-kind.sh dev
```
`ui_window.py` listens on 127.0.0.1 only, refuses a kubeconfig whose API server is not loopback and logs in by itself, so no password reaches a screen or a log. The run pages of push were opened without a login.

## The figures were regenerated from the raw data
The first version of `real/figures/api-outage.png` had ticks that crowded at the right edge of a short panel (they ran from 0 although the axis starts at the pause), a mark written twice and texts over the right edge; the generator was changed (tests first, `PlotTests`, commit `36e8cd5`) and the three figures were drawn again from the same `samples.csv` and `events.jsonl` (a generator-only change, `docs/evidence.md`).
