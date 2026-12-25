# Screenshots of the final pass (spec 010, evidence E4)

The terminal view of each cell is in its own directory, `../<scenario>/<treatment>/screenshots/real-NN.png` (made by `scripts/evidence/term_shot.py` from `real.log`). Screenshots are presentation only: the data are the raw files and tables.

Captured on 2026-12-25 with a headless browser at 1600x900, light theme. GitHub pages: the browser was not signed in, and the avatars were hidden. The handle `triplom` is the public owner of the repositories.

| File | What it shows | URL, time (UTC) | Redactions |
|---|---|---|---|
| `argocd-bootstrap-applications-01.png` | The ArgoCD UI (v3.4.16) of the cluster of the last cell (`bootstrap`, pull-webhook): 13 Applications, all Synced and Healthy | `http://127.0.0.1:13000/applications`, 18:44 (kept with `--keep-last`, `argocd/tests/ui_window.py`; the cluster was removed afterwards) | none needed |
| `github-first-deploy-push-run-01.png` | `first-deploy`, push: the dispatched `deploy-apps` run: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51692281508`, 18:51-18:53 | avatars hidden |
| `github-incremental-change-push-run-01.png` | `incremental-change`, push: the run of the source change: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51693700821`, 18:51-18:53 | avatars hidden |
| `github-rollback-push-run-01.png` | `rollback`, push: the run of the revert: success, the images reused | `https://github.com/triplom/infrastructure-repo/actions/runs/51699959068`, 18:51-18:53 | avatars hidden |
| `github-drift-scale-push-run-01.png` | `drift-scale`, push: the run a person dispatched to undo the drift: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51708015582`, 18:51-18:53 | avatars hidden |
| `github-drift-edit-push-run-01.png` | `drift-edit`, push: the same | `https://github.com/triplom/infrastructure-repo/actions/runs/51709850499`, 18:51-18:53 | avatars hidden |
| `github-drift-delete-push-run-01.png` | `drift-delete`, push: the same | `https://github.com/triplom/infrastructure-repo/actions/runs/51711620698`, 18:51-18:53 | avatars hidden |
| `github-bad-image-push-run-01.png` | `bad-image`, push: the run of the bad release: failure at the rollout wait | `https://github.com/triplom/infrastructure-repo/actions/runs/51712866249`, 18:51-18:53 | avatars hidden |
| `github-invalid-manifest-push-run-01.png` | `invalid-manifest`, push: the dispatched run: failure, the manifest refused before the apply | `https://github.com/triplom/infrastructure-repo/actions/runs/51726075466`, 18:51-18:53 | avatars hidden |
| `github-api-outage-push-run-01.png` | `api-outage`, push: the run of the change while the control plane was paused: failure | `https://github.com/triplom/infrastructure-repo/actions/runs/51738107446`, 18:51-18:53 | avatars hidden |
| `github-api-outage-push-run-02.png` | `api-outage`, push: the run a person dispatched after the pause: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51738611506`, 18:51-18:53 | avatars hidden |
| `github-scale-3-push-run-01.png` | `scale-3`, push: the dispatched run of 3 applications: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51782537207`, 18:51-18:53 | avatars hidden |
| `github-scale-5-push-run-01.png` | `scale-5`, push: of 5 applications: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51783725612`, 18:51-18:53 | avatars hidden |
| `github-scale-10-push-run-01.png` | `scale-10`, push: of 10 applications: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51788648534`, 18:51-18:53 | avatars hidden |
| `github-promotion-push-run-01.png` | `promotion`, push: `promote-apps`, dev to qa: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51793594286`, 18:51-18:53 | avatars hidden |
| `github-bootstrap-push-run-01.png` | `bootstrap`, push: `deploy-infrastructure` of the bootstrap: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51799068391`, 18:51-18:53 | avatars hidden |
| `github-bootstrap-push-run-02.png` | `bootstrap`, push: `deploy-monitoring`: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51799258066`, 18:51-18:53 | avatars hidden |
| `github-bootstrap-push-run-03.png` | `bootstrap`, push: `deploy-apps`: success | `https://github.com/triplom/infrastructure-repo/actions/runs/51799602686`, 18:51-18:53 | avatars hidden |
