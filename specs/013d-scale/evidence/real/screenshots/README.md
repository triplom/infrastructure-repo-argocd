# Screenshots of the real runs of 013d (evidence E6)

The terminal view of each of the six runs is in its own directory: `../scale-N/<treatment>/screenshots/real-01.png` and `real-02.png` (made by `scripts/evidence/term_shot.py` from `real.log`; presentation only, the data are the tables and the raw files).

| File | What it shows | How it was made |
|---|---|---|
| `argocd-scale-10-applications-01.png` | The ArgoCD UI (v3.4.16), list of applications, of an **extra** run of `scale-10` in `pull-polling` (`--keep`; not one of the six cells; its evidence is not kept, the six cells are the data): 13 Applications, all **Synced** and **Healthy**, all with the operation status Sync OK: the ten applications (`app1`, `app2`, `php-web-app`, `synth-01` to `synth-07`, each `-dev`), the root application and the two fixtures (platform, monitoring). The revision they follow is the throw-away branch of the run (`xp-<UTC time>-scale`). | `argocd/tests/ui_window.py` (a loopback window that logs in by itself, so no password reaches a screen or a file), a headless browser, the page cropped at the last row |
| `argocd-scale-10-root-tree-02.png` | The same run, the detail of the `root` Application: Synced to the revision of the branch, Sync OK, Healthy, one child Application per entry of the list `apps:` and the three AppProjects; the age of each child is two to three minutes | the same |
| `github-scale-10-push-run-01.png` | The page of the dispatched run of `deploy-apps` of the `scale-10` cell in `push` (run #135, commit of the stimulus, 3 min 14 s, success): the four jobs and their durations (the job that verifies the published images, 1 min 35 s, is most of the stages before the apply) | anonymous browser, no login; the avatars hidden by a style rule (nothing else changed) |

## What was checked before each image
- The text of every page was read before the image was kept: no commit author, no host name, no user name, no home path, no password. The only name is the public handle `triplom` of the repository. The commit that the pull Applications follow was made by `experiment-runner`.
- The images of the UI were taken within about three minutes of the end of the run, after the run had deleted its branch: ArgoCD shows the state of its last refresh (the branch is gone from GitHub, the next refresh would find it missing), so the page does not show that the branch is deleted and does not claim it; the check that it is deleted is in `../scale-5/pull-polling/checks.tsv` and `../scale-10/pull-polling/checks.tsv`.
- The cluster of the extra run was removed with `kind/teardown-kind.sh dev` and `ui_window.py` was stopped; `~/.kube/config` was byte-identical before and after.
