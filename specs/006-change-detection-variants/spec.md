# Feature Specification: Change-detection variants (pull scenario)

**Feature Branch**: `006-change-detection-variants`

**Created**: 2026-12-10

**Status**: Draft (awaiting owner review)

**Input**: Issue triplom/infrastructure-repo-argocd#8; baseline finding L-13 (measurement validity); research design §2 (O1, O3) and §4 (T_detect); the facts found while preparing this spec (below); owner rule: every bootstrap, deployment, test and metric needs evidence (`docs/evidence.md`), planned before implementing.

**Milestone**: M1 Artefacts | **Depends on**: 004 (ArgoCD) | **Counterpart**: none (the push scenario has no controller; its detection is the workflow trigger, measured by spec 008/010)

## Facts that shape this spec (verified against the pinned release, commit `49548d9` of Argo CD v3.4.16)
- The **default** polling: the application controller refreshes every Application every **120 s plus a random 0 to 60 s of jitter** (`defaultAppResyncPeriod = 120`, `defaultAppResyncPeriodJitter = 60`), and the repo-server **caches the branch-to-commit resolution of a repository for 180 s** (`--revision-cache-expiration`, 3 minutes when the key is unset). A timer-based refresh uses that cache (shared by all Applications of the repository), a webhook-triggered refresh does not: so a commit can wait for the cache to expire and then for the next refresh: the latency under polling is NOT bounded by 180 s (a rehearsal saw 244 s).
- **One key, `timeout.reconciliation`, feeds both** the controller and the repo-server. Writing `120s` explicitly therefore changes the cache from 180 s to 120 s: a stock install is reproduced only by leaving the keys **unset**. Variant A is ArgoCD as installed.
- **Spec 004 set `timeout.reconciliation: 180s` and called it the upstream default. That is wrong** (an interval of 180 to 240 s and a 180 s cache). Corrected here: the keys are no longer set; an erratum in spec 004's checklist keeps its evidence as the record of what was then configured.
- The setting is read **at start** by the application controller and by the repo-server: changing it needs a restart of both.
- A GitHub `push` webhook to `argocd-server` `/api/webhook` triggers a **normal refresh of every Application whose repository URL and `targetRevision` (branch) match** (`util/webhook/webhook.go`), is answered immediately and processed from a queue; `ping` events are accepted and ignored. With `webhook.github.secret` in `argocd-secret` the payload must carry a valid `X-Hub-Signature-256`.
- The clusters are KIND on a laptop behind loopback API servers: GitHub cannot reach them, so a **relay** is needed (smee.io or a tunnel). Both `smee.io` and the Cloudflare tunnel edge are reachable from the host; the repository's GitHub token may manage webhooks (admin on the repository).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One command switches the detection variant in every cluster (Priority: P1)

As the experimenter, I want `argocd/set-detection.sh <poll|webhook> [dev|qa|prod ...]` to put every named cluster into variant A or B, reproducibly and verifiably, so that the harness can state "this run used variant X" and prove it.

**Independent Test**: switch dev, qa and prod to `webhook`, back to `poll`, to `webhook` again; after each step `--status` reports the variant, the live settings agree, and a re-run changes nothing.

**Acceptance Scenarios**:
1. **Given** ArgoCD from spec 004, **When** `set-detection.sh poll` runs, **Then** the running controller and repo-server have no `ARGOCD_RECONCILIATION_TIMEOUT` or `ARGOCD_RECONCILIATION_JITTER` (ArgoCD as installed), no webhook secret exists, no relay runs, no webhook of this repository points at the cluster.
2. **When** `set-detection.sh webhook` runs, **Then** the polling interval is the fallback (default 3600 s, `--fallback`), the relay is Ready, a GitHub webhook exists for the cluster and GitHub's `ping` was answered with 200, and `--status` says `webhook`.
3. **When** an unknown variant, an invalid duration, a non-loopback kubeconfig or a missing GitHub login (variant `webhook`) is given, **Then** the script exits 2 before any change.

### User Story 2 - Variant A is the real default and its detection latency is measured (Priority: P1)

As the author, I want the latency from `git push` to "ArgoCD has seen the new commit" measured under variant A with an instrument that does not depend on the variant, so that Chapter 6 can state the distribution instead of "about three minutes".

**Acceptance Scenarios**:
1. **Given** variant A, **When** a commit is pushed to the branches ten probe Applications follow, **Then** each one reports the new revision; the 30 or more samples (ten Applications, several rounds, three clusters) give min, quartiles, median and maximum, which are compared with what the defaults imply (a refresh every 120 to 180 s behind a 180 s cache).

### User Story 3 - Variant B works end to end without a committed secret (Priority: P1)

As the author, I want a GitHub push to refresh the Applications of the clusters in seconds through a relay, with the relay exposing nothing but the webhook path and no token or secret in Git, in logs, in process arguments or in the evidence.

**Acceptance Scenarios**:
1. **Given** variant B, **When** the probe branches are pushed, **Then** every probe Application reports the new revision long before the fallback interval, and ArgoCD's log shows the webhook as the cause.
2. **Given** the public URL of the relay, **Then** `POST /api/webhook` with a valid signature is accepted, with a wrong or missing signature rejected (400), any other path or method answered by the gate (404 or 405) and never reaching `argocd-server`.
3. **Given** the script runs against stub `kubectl` and `gh` commands, **Then** the generated webhook secret appears only on standard input, never in an argument, a file or the output.

### User Story 4 - Variant B's latency is measured with the same instrument (Priority: P1)

**Acceptance Scenarios**:
1. The same probe, the same number of samples: the distribution of `T_detect` under variant B, its decomposition (push to delivery by GitHub, delivery to refresh), and the share detected by the webhook rather than by the fallback.

### User Story 5 - The limits and security implications are written down (Priority: P2)

As the author, I want `docs/detection.md` to state what the relay is, what it exposes, what can go wrong (delivery lost, relay down, quick-tunnel limits, third-party trust) and what was not tested, in the words Chapter 6 and the threats to validity need.

### User Story 6 - Evidence for the thesis (Priority: P2)

Tables, raw data, a figure of the two distributions and the decision records in the evidence format (`docs/evidence.md`), with the host and personal data left out.

## Edge Cases
- Changing the polling interval restarts the controller: Applications are re-evaluated at once and the refresh timers start again; measurements start after the restart has settled.
- A webhook that GitHub cannot deliver (relay down) is not retried automatically by GitHub; the fallback interval is the safety net, which is why it is not `0`.
- The quick-tunnel URL changes every time the relay restarts: the script updates the GitHub webhook; a cluster deleted without `set-detection.sh poll` leaves a webhook that points nowhere (`--cleanup-hooks` lists and removes those).
- One `git push` of several branches produces one delivery per branch; the probe relies on that.
- Docker Hub rate limits apply to the two relay images (pinned by digest, pulled by the nodes).
- The hosted CI runner cannot create GitHub webhooks (no token with that right): the CI test covers the relay and ArgoCD with a synthetic signed push through the public URL, the real GitHub path is tested on the host.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `argocd/set-detection.sh [--fallback DURATION] [--no-github-hook] [--status] [--cleanup-hooks] <poll|webhook> [dev|qa|prod ...]` MUST implement the two variants, address clusters by kubeconfig file only, refuse non-loopback API servers, restart the controller and the repo-server and wait for them, record the variant in a ConfigMap `detection` of the `argocd` namespace and be idempotent.
- **FR-002**: Variant A MUST be ArgoCD as installed: `argocd-cm` (spec 004's patch, corrected) sets neither `timeout.reconciliation` nor the jitter; `argocd/versions.env` records the defaults of the pinned release (`ARGOCD_DEFAULT_RECONCILIATION`, `_JITTER`, `ARGOCD_DEFAULT_REVISION_CACHE`), checked by the static checks; spec 004's acceptance test expects the key unset; the documents that said 180 s are corrected.
- **FR-003**: Variant B MUST set the polling interval to a fallback (default 3600 s), deploy the relay (`infrastructure/argocd/detection/relay`), create the webhook on GitHub, set `webhook.github.secret` and verify the chain with GitHub's `ping`.
- **FR-004**: The relay MUST consist of a path-gating nginx (only `POST /api/webhook` reaches `argocd-server`) and a Cloudflare quick tunnel to it, images pinned by digest, non-root, read-only root file system, resource limits, no `latest`; the tunnel needs no account and no credential.
- **FR-005**: The webhook secret MUST be generated per cluster at switch time (or taken from `DETECTION_WEBHOOK_SECRET` for tests), travel only on standard input, and never appear in an argument, a file, a log line or the evidence; nothing secret is committed (gitleaks stays green).
- **FR-006**: `--status` MUST report, as JSON and with exit 1 on disagreement, the recorded variant, the live interval and jitter read from the pods, the presence (not the value) of the webhook secret, the relay state and the webhook on GitHub.
- **FR-007**: `argocd/tests/detection_probe.py` MUST measure `T_detect` the same way under both variants: ten Applications follow ten branches, one `git push` updates all of them, the time of the first watch event that shows the new revision is taken per Application relative to the return of the push; raw samples are written as CSV.
- **FR-008**: Static checks (with self-test) MUST cover pins, the relay manifests, the gate configuration, the scripts' safety and the documents; a stub test MUST prove FR-005; `argocd/tests/detection.sh` MUST prove User Stories 1 to 4 on real clusters; a CI job MUST run the part that needs no GitHub webhook.
- **FR-009**: `docs/detection.md` and the decision records `docs/decisions/006-*.md` (relay: cloudflared and a gate rather than smee.io; fallback interval) MUST state the limits and security implications.
- **FR-010**: Evidence per `docs/evidence.md` in `specs/006-change-detection-variants/evidence/`.

## Success Criteria *(mandatory)*
- **SC-001**: After `set-detection.sh poll` the running pods have no polling variable; after `webhook` both carry the fallback interval; read from the running pods in all three clusters; `~/.kube/config` unchanged.
- **SC-002**: The sequence poll, webhook, poll, webhook leaves every cluster in the stated variant each time; a re-run changes nothing.
- **SC-003**: Variant A: n of 30 or more samples; the distribution is reported against what the defaults imply, including any sample beyond the 180 s interval (the revision cache).
- **SC-004**: Variant B: n of 30 or more samples detected by the webhook, the median in seconds, none by the fallback; each cluster verified.
- **SC-005**: Through the public URL only the signed `POST /api/webhook` reaches ArgoCD; every other request is answered by the gate.
- **SC-006**: The webhook secret is found nowhere (arguments, files, logs, evidence, Git history).
- **SC-007**: After the evidence run no webhook of this repository and no `detect/*` branch remains.

## Assumptions
- The experiments of spec 010 call `set-detection.sh` before a treatment and `--status` after; this spec measures the detection latency itself as a validation and as input to Chapter 6, with n = 30 per variant (the harness repeats it inside the full protocol).
- GitHub's delivery time is outside the experiment's control and is reported, not tuned.
- smee.io is documented as the alternative and not implemented (decision record).
