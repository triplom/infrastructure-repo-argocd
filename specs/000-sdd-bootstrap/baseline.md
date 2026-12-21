# Baseline analysis — pull-based repository (as-is at `thesis-v14-pre-remediation`)

Commit analysed: `ee6824b` (main, 2026-11-06). Tag `thesis-v13-baseline` points to `1de949f`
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
| L-03 | Overlays are out of step: `app1` dev/qa `newTag: sha-a6f61e3`, **prod `main-dcdaf90`**; image match key is the placeholder `ghcr.io/triplom/app1:pipeline-test` | I, III | 003, 007 |
| L-04 | **CI touches the cluster**: `deploy-apps` (self-hosted + `KUBECONFIG` + `argocd` CLI), `promote-apps` (`KUBECONFIG`), `deploy-monitoring` (`argocd app sync ... \|\| true`). Contradicts the pull-based premise "CI never holds cluster credentials" | II, V | 003, 007 |
| L-05 | "simulation mode" `exit 0` on missing kubeconfig (`deploy-infrastructure` L122); `\|\| true` after waits/sync in `deploy-apps` L206,208, `deploy-argocd` L291, `deploy-infrastructure` L161,222-223, `deploy-monitoring` L112,119,177-185, `promote-apps` L176,179 | IV | 004, 007, 008 |
| L-06 | Unpinned tooling: `argocd-linux-amd64` from `releases/latest` (5 workflows), `yq` from `releases/latest`; no recorded ArgoCD version; kind/node image not pinned | I | 002, 004 |
| L-07 | AppProject `applications`: `sourceRepos` contains `'*'` and `https://github.com/triplom/*`; destinations are glob namespaces (`app*`, `demo-app*`, `finance`, `automation`, ...) | V | 005 |
| L-08 | `app-of-apps/values.yaml`: the `app1`/`app2` **ApplicationSets are `enabled: false`** ("ApplicationSet CRD is not installed in this cluster"); enabled are `shinyStockApp` and `headlamp`. The effective path that deploys `app1`/`app2` must be established and documented; `root-app` and `infrastructure/argocd/applications/root.yaml` are two competing roots | III, VI | 005 |
| L-09 | **Two monitoring definitions**: hand-written Deployments in `apps/prometheus`, `apps/grafana` vs kube-prometheus-stack in `infrastructure/monitoring` + `app-of-apps-monitoring`; push repo uses only the chart -> parity broken | II | 008 |
| L-10 | Application source lives in `src/<app>` here but `apps/<app>` in the push repo; different Dockerfile paths -> not the same image build | II | 003 |
| L-11 | `root-app`/child apps use `targetRevision: HEAD` and `project: default`; all three environments are declared against `https://kubernetes.default.svc` in each cluster (per-cluster ArgoCD must select only its own environment) | III | 005 |
| L-12 | No automated verification of the root-level helper scripts or of rendered manifests; overlap between scripts and workflows | VI | 001 (gates), all specs |
| L-13 | No instrumentation that measures deployment/detection/recovery time. The only recording rules in history (`3ae45ae`, removed in `39be632`) compare ArgoCD *today vs yesterday* (`offset 1d`) rather than push vs pull | VII | 009 |
| L-14 | `actions-runner`-style self-hosted runner is referenced by label `[self-hosted, linux, x64, triplom-linux]`; the registration script is `scripts/setup-self-hosted-runner.sh` (not pinned, no teardown) | I, V | 004 |

_Findings L-15 to L-21 were added by spec 001 (first run of the quality gates on 2026-12-07)._

| ID | Finding | Principle | Addressed by |
|---|---|---|---|
| L-15 | **Secrets in public git history** (16 findings; remediated 2026-12-08, see `docs/security/history-rewrite-2026-12-08.md`): a hard-coded GitHub token in `setup-multi-cluster.sh` (2025-10-12, removed in the next commit); an **OpenSSH private key** pasted in `GITHUB-ACTIONS-SETUP-GUIDE.md` (2025-10-12; looks real); the n8n stack Secret manifest with database/redis passwords (2026-04-02); the ArgoCD admin password of a local KIND cluster in three report files (2025-08-30); default Grafana credentials in a script; 8 KIND kubeconfig key occurrences (same as the push repo). The history was rewritten and the stale branch deleted; the old commits stay reachable by SHA through `refs/pull/*` until GitHub Support purges them, so the credentials count as compromised and the owner must revoke/rotate them | V | history rewrite (done), owner action (revoke/rotate), issue #32, spec 004 |
| L-16 | 8 files change the current kubectl context (`kubectl config use-context`): 5 workflows, `kind/*.sh`, `setup-multi-cluster.sh` | IX | 002, 004, 007 |
| L-17 | 9 kustomizations do not build: `apps/external-app2/overlays/*` (patch targets `external-app-deployment`, which does not exist), `apps/prometheus/base` (missing `rbac.yaml`) + its dev overlay, `infrastructure/ingress-nginx/base` (empty kustomization) + 3 overlays | III, VI | 005, 008 |
| L-18 | (reserved) kubeconform: vendored ArgoCD CRDs have no published schema; handled by skipping the kind `CustomResourceDefinition` in the gate | VI | spec 001 |
| L-19 | 76 YAML files fail yamllint (mostly formatting) | VI | opportunistic, ratchet (spec 001) |
| L-20 | shellcheck warnings in `access.sh`, `bootstrap.sh`, `kind/setup-kind.sh`, `setup-registry.sh` | IV, VI | 002, 003 |
| L-21 | shellcheck findings (SC2086 info, SC2337) inside `run:` steps of 6 workflows | VI | 003, 004, 007 |
| L-22 | **The configs mount the host `/etc/resolv.conf` into the control-plane node** (`extraMounts`, read-only; the push repo has no mount): on this host (Docker 29.10.1, systemd-resolved stub) the node never boots (kind: `could not find a log line that matches "Reached target .*Multi-User System.*"`), so the committed configs cannot create a cluster here and parity with the push repo is broken. A plain config resolves `github.com` and `ghcr.io` from pods and pulls images (probe 2026-12-08) | II | 002 |
| L-23 | Same defects as P-21: `kind/setup-kind.sh` is byte-identical to the push repo's (sudo installs, unpinned tools, kubeconfig and base64 files in the repository root, no `--kubeconfig`, `--wait` returns before workers are Ready, broken clusters skipped) | I, V, IV, IX | 002 |
| L-24 | `kind/clusters/girus-cluster-config.yaml` (Kubernetes v1.33.7, API server `192.168.1.85`, non-loopback) is committed next to the experiment clusters; the `girus` cluster is a separate learning environment, not part of the experiment | II, IX | 002 |
| L-25 | CI warning on every run (observed 2026-12-08): `actions/checkout@v4` and `actions/upload-artifact@v4` target Node.js 20, which GitHub is deprecating (forced to Node 24); the actions are pinned by major version only | I | 001 follow-up (bump when pinning actions) |
| L-26 | **The two repositories build different programs called `app1` and `app2`**: push = Flask under gunicorn on port 8000 with `ENV`, `/metrics` as JSON; pull = Flask development server on 8080 with a metrics server on 9090 and `ENVIRONMENT`; Dockerfiles, dependency pins (Flask/Werkzeug/gunicorn/requests versus Flask/Werkzeug/prometheus_client) and manifests (ports, probes) differ. "Same applications, images" (constitution II) does not hold | II | 003 |
| L-27 | The thesis' PHP app (`triplom/k8s-web-app-php`) is Sylius 1.7.0 RC on PHP ^7.3 (end of life) with MySQL and 151 Composer packages; its php-fpm and nginx images contain no application code (the source is mounted from a volume), so it cannot be deployed as an immutable image pair; neither scenario repository contains a PHP app source | II, I | 003 (stand-in, owner to confirm) |
| L-28 | Overlays of the standard apps have no `images:` entry (push: the deploy `sed -i s/newTag:.../` is a silent no-op) or placeholder and stale tags (`ghcr.io/triplom/app1:pipeline-test` as match key, `main-dcdaf90` in prod); base deployments use `:latest` (push) or `:pipeline-test` (pull) | I, III | 003 |
| L-29 | **ingress-nginx is retired** (observed 2026-12-14): the Kubernetes SIG Network and the Security Response Committee retired it in March 2026 (repository archived on 24 Mar 2026; last chart 4.15.1 = the version this repository pins; no further releases or security fixes). The thesis v13 and both repositories use it. The application `Ingress` objects name a ClusterIssuer `selfsigned-issuer` that is defined nowhere, and the AppProject of the apps whitelisted `Ingress`. **Owner decision (2026-12-14): the Kubernetes Gateway API** (push spec 006a for the applications, push spec 006 and pull spec 008 for the platform) | I, II, VI | 006a, 008 |

_Findings L-22 to L-24 were added by spec 002 (2026-12-08); L-25 was observed in the first CI run of spec 002; L-26 to L-28 were added by spec 003 (2026-12-09)._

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
| #25 | T10 References rebuilt in Mendeley (IEEE) and citation audit |
| #26 | T11 Front matter, language and formatting pass |
| #27 | T12 Final audit and supervisor review package |
| #28 | Evidence audit: v13 results are not traceable to data (decision needed) |
| #29 | Propagate v14 results to papers and presentations (CENTERIS 139, iSCSi 596, defense slides) |

The push repository has its own specs 001-008 (see `triplom/infrastructure-repo` issues #3-#10).
