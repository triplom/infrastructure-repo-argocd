# Baseline analysis — pull-based repository (as-is at `thesis-v14-pre-remediation`)

Commit analysed: `0cad017` (main, 2026-11-06). Tag `thesis-v13-baseline` points to `ad37116`
(last commit before the v13 document date, 2026-04-23). Every statement below was verified against
the files at the analysed commit.

## What exists
- 3 KIND cluster configs, `kind/setup-kind.sh`, `kind/monitoring-stack.sh`, plus an unrelated
  `girus-cluster-config.yaml` (a `girus` KIND cluster is currently running on the host)
- 6 workflows: `ci-pipeline`, `deploy-apps`, `deploy-argocd`, `deploy-infrastructure`,
  `deploy-monitoring`, `promote-apps`
- ArgoCD installed from a vendored `infrastructure/argocd/base/install.yaml` via kustomize; projects
  in `infrastructure/argocd/projects/`; repo credentials in `infrastructure/argocd/repositories/`
- App-of-Apps as three Helm charts: `root-app` -> `app-of-apps`, `app-of-apps-infra`,
  `app-of-apps-monitoring`; applications as Kustomize base/overlays in `apps/`
- Application sources in `src/app1`, `src/app2`
- Root-level helper scripts: `bootstrap.sh`, `setup-multi-cluster.sh`, `access.sh`,
  `argocd-ops-guide.sh`, `argocd-sync-resolver.sh`, `cleanup.sh`, `update-image.sh`,
  `scripts/setup-self-hosted-runner.sh`

## Must not change (principle VIII)
Repository URL; cluster names and contexts; namespaces `<app>-<env>`; app names `app1`, `app2`;
the App-of-Apps concept (root application -> child applications) and one ArgoCD per cluster
(the thesis security argument depends on credentials staying inside each cluster).

## Findings (each is addressed by a spec)

| ID | Finding (evidence) | Principle | Addressed by |
|---|---|---|---|
| L-01 | **Two CI pipelines trigger on `src/**` push to main**: `ci-pipeline.yaml` (GHCR, `GHCR_TOKEN`) and `deploy-apps.yaml` (Docker Hub, `DOCKERHUB_*`) -> double builds, concurrent commits to `main`, two registries | I, II | 003 |
| L-02 | `ci-pipeline.yaml` publishes and deploys tag **`latest`** (L104, L192, L207 `newTag = "latest"`): mutable, ArgoCD sees no diff | I | 003 |
| L-03 | Overlays are out of step: `app1` dev/qa `newTag: sha-ead41b0`, **prod `main-dcdaf90`**; image match key is the placeholder `ghcr.io/triplom/app1:pipeline-test` | I, III | 003, 007 |
| L-04 | **CI touches the cluster**: `deploy-apps` (self-hosted + `KUBECONFIG` + `argocd` CLI), `promote-apps` (`KUBECONFIG`), `deploy-monitoring` (`argocd app sync ... \|\| true`). Contradicts the pull-based premise "CI never holds cluster credentials" | II, V | 003, 007 |
| L-05 | "simulation mode" `exit 0` on missing kubeconfig (`deploy-infrastructure` L122); `\|\| true` after waits/sync in `deploy-apps` L206,208, `deploy-argocd` L291, `deploy-infrastructure` L161,222-223, `deploy-monitoring` L112,119,177-185, `promote-apps` L176,179 | IV | 004, 007, 008 |
| L-06 | Unpinned tooling: `argocd-linux-amd64` from `releases/latest` (5 workflows), `yq` from `releases/latest`; no recorded ArgoCD version; kind/node image not pinned | I | 002, 004 |
| L-07 | AppProject `applications`: `sourceRepos` contains `'*'` and `https://github.com/triplom/*`; destinations are glob namespaces (`app*`, `demo-app*`, `finance`, `automation`, ...) | V | 005 |
| L-08 | `app-of-apps/values.yaml`: the `app1`/`app2` **ApplicationSets are `enabled: false`** ("ApplicationSet CRD is not installed in this cluster"); enabled are `shinyStockApp` and `headlamp`. The effective path that deploys `app1`/`app2` must be established and documented; `root-app` and `infrastructure/argocd/applications/root.yaml` are two competing roots | III, VI | 005 |
| L-09 | **Two monitoring definitions**: hand-written Deployments in `apps/prometheus`, `apps/grafana` vs kube-prometheus-stack in `infrastructure/monitoring` + `app-of-apps-monitoring`; push repo uses only the chart -> parity broken | II | 008 |
| L-10 | Application source lives in `src/<app>` here but `apps/<app>` in the push repo; different Dockerfile paths -> not the same image build | II | 003 |
| L-11 | `root-app`/child apps use `targetRevision: HEAD` and `project: default`; all three environments are declared against `https://kubernetes.default.svc` in each cluster (per-cluster ArgoCD must select only its own environment) | III | 005 |
| L-12 | No automated verification of the root-level helper scripts or of rendered manifests; overlap between scripts and workflows | VI | 001 (gates), all specs |
| L-13 | No instrumentation that measures deployment/detection/recovery time. The only recording rules in history (`aae8854`, removed in `d386068`) compare ArgoCD *today vs yesterday* (`offset 1d`) rather than push vs pull | VII | 009 |
| L-14 | `actions-runner`-style self-hosted runner is referenced by label `[self-hosted, linux, x64, triplom-linux]`; the registration script is `scripts/setup-self-hosted-runner.sh` (not pinned, no teardown) | I, V | 004 |

## Verification baseline (to be re-run as the first task of each spec)
- `kustomize build` for every overlay; `helm template`/`helm lint` for the three Helm charts;
  `actionlint`; `shellcheck`; `yamllint` with the repo config; `kubeconform` on rendered output
- Record the results in the spec's `plan.md` ("Baseline results") before changing anything.

## Spec <-> issue map

| Issue | Title |
|---|---|
| #3 | 001 CI quality gates (actionlint, shellcheck, yamllint, kubeconform, kustomize, helm, gitleaks, KIND smoke) |
| #4 | 002 KIND cluster provisioning (identical to push, pinned, parity check) |
| #5 | 003 GHCR CI pipeline (single workflow, immutable tags, no cluster credentials) |
| #6 | 004 ArgoCD bootstrap (pinned v3.x, declarative repo credentials, configurable polling, metrics) |
| #7 | 005 App-of-Apps redesign (single root, per-cluster environment, kustomize-aware, least-privilege projects) |
| #8 | 006 Change-detection variants (A polling, B webhook relay) |
| #9 | 007 PR-based promotion (dev -> qa -> prod) without cluster credentials in CI |
| #10 | 008 Platform and monitoring through ArgoCD (same components and versions as push) |
| #11 | 009 Pull instrumentation (ArgoCD events and metrics in the shared schema) |
| #12 | 010 Experiment harness (push / pull-polling / pull-webhook, n>=30, raw data committed) |
| #13 | 011 Analysis and figures (statistics, Ch.6 figures and tables regenerated) |
| #14 | 012 Thesis tooling (scripted .docx pipeline, appendix regeneration, audit gate) |
| #15 | 013 Validation matrix and parity gate (both scenarios green on a clean host) |
| #16 | SLR re-run (owner task): up-to-date systematic literature review |
| #17 | T1 Research design freeze + Chapter 1 realignment (objectives, RQ3, hypotheses, roadmap) |
| #18 | T3 Chapter 2 rewrite from the SLR synthesis |
| #19 | T4 Chapter 3 Methodology (SLR protocol/PRISMA, DSR mapping, experimental protocol) |
| #20 | T5 Chapter 4 Proposed Solution rewrite from the validated architecture |
| #21 | T6 Chapter 5 Implementation rewrite (heading hierarchy, correct references, release tags) |
| #22 | T7 Chapter 6 Evaluation rewritten from the experiment data |
| #23 | T8 Chapters 7-8: hypothesis outcomes, honest conclusions, Future Work trimmed |
| #24 | T9 Appendices A-D regenerated from the release tag; new Appendix E (protocol and data) |
| #25 | T10 References rebuilt in Zotero (IEEE) and citation audit |
| #26 | T11 Front matter, language and formatting pass |
| #27 | T12 Final audit and supervisor review package |
| #28 | Evidence audit: v13 results are not traceable to data (decision needed) |
| #29 | Propagate v14 results to papers and presentations (CENTERIS 139, iSCSi 596, defense slides) |

The push repository has its own specs 001-008 (see `triplom/infrastructure-repo` issues #3-#10).
