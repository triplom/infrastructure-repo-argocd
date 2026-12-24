# Screenshots of the real runs of 013e (evidence E6, thesis Chapter 6)

The terminal view of each of the three cells is in its own directory: `../promotion/<treatment>/screenshots/real-01.png` and `real-02.png` (made by `scripts/evidence/term_shot.py` from `real.log`; presentation only, the data are the tables and the raw files). The three cells side by side are in `../tables.md`.

| File | What it shows | How it was made |
|---|---|---|
| `argocd-promotion-app2-qa-01.png` | The ArgoCD UI (v3.4.16) of `app2-qa` after a promotion in `pull-polling`: **Synced** to the throw-away base branch at the merge commit, **Healthy**, the last sync OK, the Deployment at its second revision | an **extra** run with `--keep` (not one of the three cells; its evidence is not kept); `argocd/tests/ui_window.py`, a headless browser |
| `argocd-promotion-app2-qa-history-02.png` | The same run, "History and rollback": two deployments by the automated sync policy, first the preparation (the `qa` tag of `app2` one release back, author `experiment-runner`), then the merge of the pull request of the promotion | the same |
| `github-promotion-push-run-01.png` | The page of the dispatched run of `promote-apps.yaml` of the `push` cell: one job, "Promote all dev to qa", success | a headless browser that was not signed in |
| `github-promotion-pull-request-01.png` | The pull request of the `pull-polling` cell (#92): opened by `github-actions`, labels `env:qa` and `promotion`, one line changed, merged into the base branch of the run | the same |

## What was changed in the pages and checked before each image
- **ArgoCD UI:** the name and e-mail of the commit author were replaced by "(commit author hidden)" in the page before the picture was taken. The merge commit of a pull promotion is made in the name of the person who is logged in to `gh`. The e-mail of `experiment-runner` was replaced by the same rule. Nothing else was changed.
- **GitHub pages:** the avatars were hidden by a style rule. The only name is the public handle `triplom`.
- The text of every page was read, or searched in the browser, before the image was kept: no personal name, no e-mail, no host name, no user name, no home path, no password.
- The images of the UI were taken within two minutes of the end of the run, after the run had deleted its branches. ArgoCD shows the state of its last refresh.
- The cluster of the extra run was removed with `kind/teardown-kind.sh qa`, `ui_window.py` was stopped, and `~/.kube/config` was byte-identical before and after.
