# Validation matrix (spec 013)

The scenarios of the experiment (`docs/research-design.md` §5), defined **before** they are run: what is done, what each treatment is expected to do (and which document of this or the push repository says so), what is recorded and how everything is restored. A run that does something else is a finding: the document that made the claim is corrected in both repositories. The expectations below are hypotheses; they are not results.

Treatments: **push** (`triplom/infrastructure-repo`: the pipeline applies; self-hosted runner), **pull-polling** (this repository, ArgoCD as installed), **pull-webhook** (this repository, ArgoCD refreshed by the relay, `docs/detection.md`). One throw-away `dev-cluster` at a time, one scenario at a time, the minimal environment of the earlier real runs (cluster, Gateway API CRDs, applications).

An expectation cites the document that states it; where no document does, it is marked **hypothesis** and the run is what documents it.

Status of this document: **design** (spec 013). `experiments/matrix.json` will be the source of the table, and a static check will fail on any difference; until then the table below is the design.

## Rules for every scenario
- **Baseline**: dev at the head of `main`, the baseline tags, every application Ready, nothing pending (no operation, no run in progress, no pull request open). The pre-flight refuses otherwise.
- **Stimulus**: the same Git commit (or the same injection into the cluster) in every treatment. What a person must do afterwards in a treatment is a *result*, scripted and counted (`manual_actions`), not part of the stimulus.
- **Restore**: a Git stimulus is reverted by `git revert` on top of `origin/main` (never forced); the events of the restore are marked and never measured; the cluster and everything created on the host are removed; `~/.kube/config` is byte-identical.
- **Safety** (constitution IX): explicit kubeconfig files in a directory of the checkout, loopback API servers only, no `use-context`, one cluster, `--github` required, the owner's go-ahead for every real run.

## Outcome fields and classes
Each run writes `result.json` with `reported` (what the delivery mechanism said: `success`, `failure`, `none`), `reached` (the committed desired state runs and is verified), `unchanged` (the cluster's objects equal their state before the stimulus), `service_kept` (the baseline pods stayed Ready throughout, sampled every second), `manual_actions`, `files_touched`, `lines_changed`, `notes`. The class is derived:

| Class | Definition |
|---|---|
| `converged` | the desired state was reached and verified, and no person did anything after the stimulus |
| `contained` | the change was not applied, the mechanism reported a failure, the objects are unchanged and the service was kept |
| `degraded` | the change was applied, the desired state was not reached, and the mechanism reported a failure or a degraded health |
| `false-success` | the mechanism reported success and the desired state was not reached within the timeout |
| `needs-action` | the desired state was reached only after a person acted (the actions are listed) |

## The scenarios
| Scenario | Sub-spec | Stimulus | push (expected, source) | pull-polling and pull-webhook (expected, source) | Recorded |
|---|---|---|---|---|---|
| `first-deploy` | 013a | an empty dev cluster with the delivery mechanism installed; the three applications appear from Git | a dispatch of `deploy-apps` builds (nothing new: the images exist), commits no new tag and applies `--all` (`docs/cd.md`, push) | the root application renders and syncs the three Applications (`docs/argocd.md`, "The root application") | the events of the chain, the manual actions (push: the dispatch; pull: `root.sh`) |
| `incremental-change` | 013a | a source change of `app1` pushed to `main` | the 008 chain: build, tag commit, apply on the runner (`docs/cd.md`, push; `docs/events.md`) | the 009 chain: build, tag commit, ArgoCD notices (polling: within the interval, the repo-server cache and per-Application jitter; webhook: the delivery) (`docs/detection.md`, `docs/events.md`) | the 9 events and their intervals; the outcome |
| `rollback` | 013b | `git revert` of the change of `incremental-change`, pushed | the same chain with the old image, which exists: nothing is built (push 008 evidence) | the same (pull 009 evidence) | the chain of the revert; steps to roll back (1: the revert) |
| `drift-scale` | 013b | `kubectl scale` of a Deployment of dev to 5 replicas | stays until the next apply; not detected (`docs/cd.md`, push: "No continuous reconciliation") | detected (OutOfSync) and reverted by self-heal (`root-app/templates/_helpers.tpl`; tested in `argocd/tests/root.sh`) | `drift_injected`, `drift_detected` (pull), `drift_corrected`; for push also the manual dispatch that corrects it |
| `drift-edit` | 013b | `kubectl set image` of a Deployment to another existing immutable tag | same as `drift-scale` | same as `drift-scale` | same |
| `drift-delete` | 013b | `kubectl delete` of a Deployment | stays missing until the next apply (`docs/cd.md`, push) | recreated by self-heal (`argocd/tests/root.sh`) | same |
| `bad-image` | 013c | a **bad release**: a source change of `app1` that builds, passes the smoke test (which runs the image outside Kubernetes) and exits at start when `KUBERNETES_SERVICE_HOST` is set | the apply's rollout wait fails after its timeout, the job is red, the Deployment stays applied (`docs/cd.md`, push: "A rollout that does not finish") | the sync reports success, the new pods crash-loop, the Application is Progressing and then Degraded; the previous ReplicaSet keeps serving (a hypothesis: no document of this repository states it yet; the run documents it) | `reported`, `reached`, `service_kept`, time to the report, manual actions (the revert) |
| `invalid-manifest` | 013c | a commit that changes only `apps/app1/base`: valid YAML that the API server refuses | nothing starts; a dispatch of `deploy-apps` is refused before the apply by the server-side dry run, the cluster unchanged (`docs/cd.md`, push: "A failure before the apply leaves the objects unchanged") | ArgoCD syncs by itself and the sync fails, with retries (5, backoff 5 s to 3 min, `root-app/templates/_helpers.tpl`); nothing is applied (a hypothesis to be observed) | as above |
| `api-outage` | 013c | the node container of the throw-away cluster paused for a fixed time at the delivery moment of the treatment (push: the apply job has started; pull: the first record naming the new revision), during an `incremental-change` | the apply fails or waits; the run is red and a person re-runs it (`docs/cd.md`, push: "Git is ahead of the cluster") | ArgoCD retries and converges when the API is back (the retry policy is in `root-app/templates/_helpers.tpl`; the outcome is a hypothesis) | as above; the pause is recorded |
| `scale-3`, `scale-5`, `scale-10` | 013d | the first deploy of N applications (the three real ones, and synthetic copies for 5 and 10) | one apply of `--all`, applications in sequence (`docs/cd.md`, push) | the controller syncs the Applications, in parallel where the waves allow (`docs/argocd.md`) | time to all Ready; the work of the delivery mechanism over the interval |
| `promotion` | 013e | `dev` to `qa` (and `qa` to `prod`, once, with the owner's approval of the Environment) | `promote-apps` after the Environment gate: one job commits the target overlay and applies (`docs/cd.md`, push; `docs/promotion.md`) | a pull request that changes the target overlay only; ArgoCD applies it after the merge (`docs/promotion.md`) | files and lines per promotion; manual actions |
| `bootstrap` | 013e | an empty host: cluster, the delivery mechanism, platform, monitoring, applications | the sequence of the push specs 002 to 007 | the sequence of the pull specs 002 to 008 | steps, commands, time to the baseline |

The `scale-N` scenarios and the repetition (n of at least 30) belong to spec 010 for their statistics; here each cell is run once to show that it works and what it does.
