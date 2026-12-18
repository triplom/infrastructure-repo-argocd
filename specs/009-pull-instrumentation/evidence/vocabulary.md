| Event | Push | Pull | Source (push) | Source (pull) |
|---|---|---|---|---|
| `change_pushed` | The commit of the change reaches `origin/main`: the harness records the time `git push` returns | same | `harness` | `harness` |
| `build_started` | The build job of `build-images.yaml` starts (GitHub-hosted runner) | same: the pull repository calls the same workflow | `github-api` | `github-api` |
| `image_pushed` | The step `Build, smoke-test and publish` ends: every image is in GHCR | same | `github-api` | `github-api` |
| `manifest_committed` | The step that commits the new tags to the dev overlays ends: the commit is on `origin/main` (after the verification jobs of `build-images.yaml`) | same | `github-api` | `github-api` |
| `change_detected` | The runner picks up the apply job (`started_at` of the job) | ArgoCD has resolved, rendered and compared the new revision: the first record of the Application's watch that names it (its status, its operation request or its operation state); polling: ArgoCD's next refresh finds it; webhook: the refresh that the relay asks for (`detail.trigger`) | `github-api` | `argocd-api` |
| `apply_started` | The apply step starts: `scripts/cd/apply-env.sh` begins, and its validation is part of the interval | ArgoCD's sync operation for the revision starts (`status.operationState.startedAt`; the earliest of the applications of the change) | `github-api` | `argocd-api` |
| `apply_finished` | Per application: the last `APPLIED` line of the step's log (the server-side apply returned) | Per application: its sync operation for the revision ended Succeeded (`status.operationState.finishedAt`): the resources are applied, not yet Ready | `github-log` | `argocd-api` |
| `ready` | Per application: the latest `Ready` transition of its pods, once the rollout is complete | same | `kubernetes-api` | `kubernetes-api` |
| `all_ready` | The latest `ready` of the change | same | `kubernetes-api` | `kubernetes-api` |
| `clock_offset` | The interval in which GitHub's clock minus the host's lies (meta event, not part of the chain) | same | `harness` | `harness` |
