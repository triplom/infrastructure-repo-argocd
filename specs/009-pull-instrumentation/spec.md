# Feature Specification: Timing events of the pull scenario in the shared schema (`gitops-events/1`)

**Feature Branch**: `009-pull-instrumentation`

**Created**: 2026-12-18

**Status**: Draft (design D1 to D6 in `plan.md` for the owner's review)

**Input**: Issue triplom/infrastructure-repo-argocd#11; baseline finding L-13 (Chapter 6 metrics that no component produces); the schema, the validator and the reading of the cluster come from push spec 008 (`scripts/events/events.py`, `docs/events.md`, shared files); issue #74 and cloudflare/cloudflared#1835 for the webhook variant.

**Milestone**: M1 Artefacts | **Depends on**: 004 (ArgoCD), 005 (root and the application children), 006 (the detection variants), 008 (merged: the platform), push 008 (the schema) | **Counterpart**: push spec 008 (the same schema, filled from GitHub's records); the shared files change in BOTH repositories.

## Facts that shape this spec (checked on 2026-12-18)
- The pull pipeline up to the dev overlay is the push pipeline's: `ci-pipeline.yaml` calls the shared `build-images.yaml` (job `Build images / build-images`, step `Build, smoke-test and publish`), then the job `Update dev overlays` (step `Commit the dev tags (...)`) runs `scripts/images/update-dev-overlay.sh --push`. The tag commit's message is `chore: update dev image tags to <sha of the commit that triggered the run> sources [skip ci]`: **the tag commit can be found by its message**, without guessing from times.
- After that, ArgoCD does the rest inside the cluster. What a person can observe from outside: the Application objects (`status.sync.revision`, `status.operationState.{phase,startedAt,finishedAt,syncResult.revision}`, `operation.sync.revision`, `status.history[].{revision,deployStartedAt,deployedAt}`), their Kubernetes watch stream, and the pods. ArgoCD v3.4.16 records **no timestamp for the moment a revision is first noticed**: `status.reconciledAt` is overwritten by every later refresh, and the `managedFields` time by every later status write. The moment is visible only in the watch.
- With automated sync the controller submits the sync operation (`operation.sync.revision` = the compared revision, `initiatedBy.automated`) and persists the compared status in the same reconcile: the first event of the watch that **names the new revision** may be either of them (to be shown by the real run, not assumed: the collector accepts both).
- The webhook variant adds a visible signal: the webhook handler asks the Applications to refresh with the annotation `argocd.argoproj.io/refresh`, which appears in the watch. The polling variant has none.
- The cluster reader of spec 008 (`events.py cluster`) already works here: the namespace of an application is `<app>-<env>`, as in `root-app/` (spec 005).
- **The webhook variant is exposed through a Cloudflare quick tunnel whose name currently does not resolve** (cloudflared#1835, open; spec 006 test red in hosted CI, issue #74). A real run of the webhook variant cannot be made until Cloudflare publishes the names; it is not simulated (a harness that signs a payload and posts it itself would measure the gate, not GitHub's delivery).
- Appendix D of the thesis (v13) queries nothing that exists (the six names are in `docs/events.md`). The legacy `thesis-chapter6-metrics` rules (offset-1d comparisons, boolean durations, arbitrary scores) were removed by spec 008 with the legacy monitoring; this spec adds a check that they do not come back.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The events of a pull run are read from GitHub's records, the Application objects and the pods; nothing of the pipeline is touched (Priority: P1)
As the experimenter I want the same chain of events as in the push scenario (`change_pushed` to `all_ready`), filled from what the pull pipeline and ArgoCD already record, so that the two scenarios are measured with one instrument and the pipeline measured is the one deployed.

**Independent Test**: with canned GitHub answers and canned watch streams (no network, no cluster) the collector writes the events of a change, and the validator accepts them with `--complete`; with each deliberate defect the right check fails.

**Acceptance Scenarios**:
1. **When** `scripts/events/argocd_events.py github --commit C1 ...` runs after `ci-pipeline.yaml` ended, **Then** it finds exactly one run of that commit, writes `build_started`, `image_pushed` and `manifest_committed` (GitHub's clock, from the same job and step names as the push collector reads), and names the tag commit `C2` (found by its message, a descendant of `C1`) in the `detail` of `manifest_committed`; a run that did not succeed, a missing job or step, no tag commit or more than one is an error.
2. **When** `scripts/events/argocd_events.py watch` runs, **Then** it records every event of the Applications' watch (arrival time in milliseconds on the host's clock, name, resource version and the few fields above, nothing else) into a JSON Lines file, refuses a kubeconfig that is not the loopback cluster `kind-<env>-cluster`, and stops cleanly on SIGTERM.
3. **When** `scripts/events/argocd_events.py events --watch FILE --revision C2 --app A ...` runs, **Then** it writes `change_detected` (the first watch event of that Application that names `C2` anywhere, with `detail.trigger` = `refresh-annotation` if a refresh request came before it, else `periodic`), `apply_started` (the earliest `operationState.startedAt` of the operation for `C2` among the applications) and, per application, `apply_finished` (`operationState.finishedAt`, phase `Succeeded` only); an application with no event naming `C2`, an operation of another revision, a phase other than `Succeeded` or a stream with a gap is an error that says which.
4. **Then** the shared `events.py cluster` writes `ready` and `all_ready` and `events.py validate --complete` accepts the sequence for the treatments `pull-polling` and `pull-webhook`.
5. **Then** no workflow, script or manifest of the pipeline or of ArgoCD is changed for the measurement (observation from outside): the job and step names and the Application fields the collector reads are a contract that a static check enforces.

### User Story 2 - A real run produces a complete, ordered sequence (Priority: P1)
As the experimenter I want proof on a real cluster and a real `ci-pipeline` run from `main` that the events of one change are complete and in order, for the polling variant, and for the webhook variant when its exposure works.

**Acceptance Scenarios**:
1. **Given** a throw-away dev cluster with ArgoCD and the applications (spec 005) and the variant set (spec 006), **When** a source change of `app1` is pushed to `main` and the pipeline and ArgoCD finish, **Then** the collected events pass `validate --complete`, the pods of `app1` run the new image (`--expect-image`), the first event naming `C2` and the operation's revision are `C2`, and the intervals are tabulated with their uncertainty (build, verification, tag commit, detection, sync, rollout).
2. **Then** the change is reverted, the cluster is removed and `main` holds the sources and the dev tags it held before (the pipeline's bot commits excepted, as in push spec 008).
3. **For the webhook variant** the same run is made with the real GitHub webhook and the real tunnel, once the name of a new quick tunnel resolves; until then the task stays open and the pull request says so (no simulation).

### User Story 3 - The vocabulary says what each pull event is, and what is not comparable (Priority: P1)
`docs/events.md` (shared) gets the exact pull meaning of `change_detected`, `apply_started`, `apply_finished`, the field each is read from, the fact that **detection in the pull scenario includes ArgoCD's resolution, rendering and comparison** (the first moment anything shows the new revision), and the corrected note on what is and is not comparable (the earlier text put the rendering after `change_detected`). The names of the Prometheus metrics that ArgoCD really exports (`argocd_app_sync_total`, `argocd_app_info`, ...) are named as **not** the instrument, with the reason (the scrape interval, 15 s, is coarser than the intervals measured).

### User Story 4 - Evidence for the thesis (Priority: P2)
The collector tested without network and without cluster (canned answers) with deliberate defects, the static checks with deliberate drifts, the real run (watch stream, events, intervals, run records, snapshots of the Applications, screenshots) in the format of `docs/evidence.md`, the CI run collected.

## Edge Cases
- **Several Applications name `C2`** (every Application compares the new commit): only the applications of the change (`--app`) are read; the others are ignored, and the file says which were read.
- **An operation for an older revision is still running** when `C2` arrives: the operation for `C2` is the one read; an application whose last operation is not for `C2` is an error.
- **The watch connection restarts** (the API server closes it): the collector resumes from the last resource version and records the gap; a stream that has a gap before the event it needs is refused (the true first event may have been missed), not guessed.
- **`startedAt` and `finishedAt` have a resolution of one second** (RFC 3339 without fraction); the watch arrival has milliseconds but a delivery delay of a few milliseconds: the window of every event stays one second (`argocd-api`, `docs/events.md`).
- **Automated sync is delayed by a sync window, a retry or a failed first attempt**: the interval is what it is; a failed operation followed by a retry is recorded with `detail.attempts` and the sequence is accepted only if the last operation succeeded.
- **Detection by refresh versus by polling**: both appear as the first event naming `C2`; `detail.trigger` tells which, so the two variants are not confused in the analysis.
- **The clock**: ArgoCD runs in the KIND nodes (the host's kernel clock): the clock is `local`; the offset to GitHub's clock is measured as in spec 008.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `scripts/events/argocd_events.py` MUST implement `github`, `watch` and `events` (User Story 1) in the Python standard library, calling only `gh` and `kubectl`, with explicit kubeconfig files, loopback clusters only and no `|| true`.
- **FR-002**: The collector MUST read only the Application fields named in `docs/events.md` and MUST fail, saying why, when a field it needs is absent, so a change of ArgoCD's status format is not silently measured wrong.
- **FR-003**: `docs/events.md` (shared) MUST define the pull events as in User Story 3; the same text in both repositories (parity); no Prometheus metric is claimed as an instrument.
- **FR-004**: The tests (`argocd_events_test.py` with a fake `gh` and canned watch streams, a self-test that mutates the code one way at a time, the static checks with deliberate drifts) MUST exist and run in hosted CI before the code they check was written.
- **FR-005**: `argocd/tests/real-events-run.sh --github --evidence DIR` MUST implement User Story 2 with the safety of the earlier real runs (one throw-away cluster, explicit kubeconfig, `~/.kube/config` asserted unchanged, loopback only, main restored on any failure, never a force push, refuses without `--github`); it starts the watch before the change and stops it after `all_ready`.
- **FR-006**: A static check MUST fail if a recording rule or a dashboard with the legacy `thesis-chapter6` names, `offset 1d` comparisons or boolean durations returns, or if a document names an ArgoCD metric that does not exist.
- **FR-007**: The workflow `argocd-events.yaml` MUST run the static checks, the tests and their self-tests on a hosted runner without a cluster.
- **FR-008**: The shared-file follow-ups carried from PR #73 are done in both repositories with this spec: `scripts/evidence/collect-ci-run.sh` reads the job log through the API and fails on an empty log; the push `grafana_window.py` timer is a daemon.

### Key Entities
Event, run, treatment (`pull-polling`, `pull-webhook`), watch record, Application, operation (`C2`), trigger (`periodic`, `refresh-annotation`), tag commit.

## Success Criteria *(mandatory)*
- **SC-001**: For the polling variant, the real run's events pass `validate --complete`; the offset interval is non-empty and narrower than one second; every interval has its uncertainty; the pods run the new image; the operation is for `C2`.
- **SC-002**: Every deliberate defect of the collector, the validator use and the static checks is caught; hosted CI is green except a job whose failure is documented as upstream.
- **SC-003**: After the real run: `main` as before (the revert), no cluster, `~/.kube/config` untouched.
- **SC-004**: The webhook variant's real run is either done with the real webhook, or the pull request states that it is blocked by cloudflared#1835 and which task remains open. Nothing simulated is presented as the webhook variant.

## Outcome (2026-12-18)
- Both variants were run for real, from the same code, one at a time on the same host: `evidence/real-polling/` (41 checks, 0 failed) and `evidence/real-webhook/` (44 checks, 0 failed; the relay, its GitHub webhook and the quick tunnel were set up and removed by the run). The name of the quick tunnel resolved this time (the hosted detection job of this pull request also passed, after 22 min 43 s): the block of cloudflare/cloudflared#1835 is intermittent, not permanent, and the thesis says so (Chapter 6, threats to validity).
- SC-001 to SC-004 hold. `main` ended each run with the tree it had before (the revert) and eight net-zero commits; two new public images (`app1` sha-c038197 and sha-0063a41, the images of the two changes) remain in GHCR (immutable tags).
