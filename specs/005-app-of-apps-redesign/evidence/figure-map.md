# Figure map: App-of-Apps redesign (spec 005, infrastructure-repo-argocd)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations follow the issue "Thesis impact" (Ch. 4 §4.2.3, Ch. 5 §5.8.6, Ch. 6 §6.1.2 and threats to validity, Appendix B and C.6) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E9) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md` Applications table; `raw/<env>-main-applications.json` | E1 | Ch. 4 §4.2.3; Ch. 5 §5.8.6; Appendix C.6 | Each cluster runs exactly the children of its own environment, all Synced and Healthy, followed revision explicit |
| `tables.md` namespaces matrix; `raw/<env>-main-namespaces.json` | E2 | Ch. 4 §4.2.3; Ch. 6 §6.1.2 | `dev-cluster` no longer runs `qa` or `prod` workloads (baseline finding L-11 fixed) |
| `tables.md` AppProjects table; `raw/<env>-main-appprojects.json` | E3 | Ch. 4 §4.2.3 (security); Appendix C.6 | One source, derived destinations, explicit kinds, no wildcard; `default` locked down (baseline finding L-07 fixed) |
| `tables.md` order tables (with and without the health check) and `argocd-cm` settings table; `raw/<env>-main-applications.json`, `raw/dev-control-applications.json`, `raw/<env>-<run>-argocd-cm.json` | E4 | Ch. 4 §4.2.3; Ch. 5 §5.8.6 | The layers are ordered only because ArgoCD assesses the health of child Applications (removed upstream in 1.8): with it every child is created after the previous layer is Healthy, without it the monitoring layer is created tens of seconds before the platform layer is Healthy. The sync operation of a child is not the marker (it ends when resources are applied) |
| `tables.md` healing table; `heal.csv` | E5 | Ch. 4 §4.2.3; Ch. 6 §6.1.2 | A deleted Deployment, a drifted replica count and a deleted child Application are restored by `selfHeal`, in the seconds shown |
| `tables.md` negative tests, bad-revision and refusal tables; `checks.tsv`, `root.log`, `raw/dev-bad-revision.log`, `raw/dev-default-project-refusal.txt` | E6 | Appendix B; Ch. 6 threats to validity | HEAD, a wildcard revision, an unknown environment, a values file outside the chart, a non-loopback cluster and a foreign kubeconfig are refused with exit 2 before any change; a revision that does not exist fails loudly with ArgoCD's reason and removes nothing; the `default` project refuses Applications |
| `tables.md` rendered-environments table; `rendered/<env>.yaml`; `../../../docs/decisions/005-helm-templated-applications.md` | E7 | Ch. 4 §4.2.3 (design rationale) | The three environments render identically except for the environment name; why Helm and not an ApplicationSet |
| `screenshots/argocd-tree-<env>-01.png` | E8 | Ch. 4 Figure of the App-of-Apps; Ch. 5 §5.8.6 | The structure the thesis describes is the structure that runs (root, five children, three projects) |
| `screenshots/argocd-apps-<env>-01.png` | E8 | Ch. 5 §5.8.6 | The six Applications of each cluster with project, status, revision, path and namespace |
| `screenshots/root-*.png`, `root.log` | E9 | Appendix B (cited, not printed) | Terminal rendering and complete transcript of the acceptance test |
| `ci/argocd-root/` (`run.json`, `job.log`), `ci/quality-gates/run.json` and `screenshots/ci-argocd-root-01.png` | E9 | Appendix B | The static checks with their self-test and the acceptance test passing on a GitHub-hosted runner (`.github/workflows/argocd-root.yaml`, dev only), and the quality gates of the same commit (`5c26c9a`, documents only after the evidence commit `72f4cd2`) |
| `env-manifest.json` | E1 | Ch. 4 §4.x environment | Tool versions, pins and commit of the run |
| `../../../docs/argocd.md` | - | Ch. 5 §5.8.6; Appendix A | Commands, the root, the layers, least privilege, the ServiceMonitor and Ingress caveats |
| `converge.csv`, `tables.md` convergence table | E1 | Ch. 6 §6.1.2 | Seconds from `argocd/root.sh` to a converged root (includes the image pulls); not a performance measurement of ArgoCD |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows and where it came from; integrity of the evidence files |

## Notes
- The standard application set is `app1`, `app2` and `php-web-app` (the demo page shows its environment). The children `order-platform` and `order-monitoring` of the tables are the **fixture** of the acceptance test (`root-app/ci/order-values.yaml`): a platform Deployment that needs about 20 s to be Ready and a stub of the `ServiceMonitor` CRD. The real platform and monitoring layers are spec 008; until then `argocd/root.sh` without `--values` does not converge for `app1` and `app2` (their `ServiceMonitor` has no CRD). This is stated in `docs/argocd.md`.
- **An Ingress counts as Healthy once it exists** (`argocd-cm` patch): KIND has no load balancer, so ArgoCD would never see an address. State this in the threats to validity: whether an Ingress routes is not something ArgoCD measures here.
- The seconds of the convergence and healing tables vary between runs (image pulls, host load); the claims are about the order and the mechanism, not the numbers. The evidence was produced twice (the second run adds the `label` column, the `argocd-cm` snapshot and the tables for every cluster); only the second is kept, from commit `72f4cd2` (see `env-manifest.json`).
- The UI screenshots come from the same session as the second run, on the same clusters, with anonymous read-only access enabled only for the capture (`screenshots/README.md`).
- The static checks and their self-test (the unmodified copy passes, every deliberate drift is detected: `argocd/tests/static-checks.sh --self-test`) and the hosted-runner run of the workflow were collected into `ci/` from the PR run.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make argocd-root-evidence REVISION=<that branch, pushed> OTHER=<path of the push repository>   # needs no existing kind cluster, Docker, internet; about 40 minutes
sha256sum -c specs/005-app-of-apps-redesign/evidence/SHA256SUMS                                 # same files; seconds vary between runs
```
