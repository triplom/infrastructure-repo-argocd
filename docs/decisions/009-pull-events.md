# Decision record: the timing events of the pull scenario (spec 009)

Status: proposed, for the owner's review in the pull request. Context: the schema, the validator and the reading of the cluster are shared with the push repository (push spec 008, `docs/decisions/008-events.md` there); this record decides what is read from ArgoCD and why.

## D1 Observe from outside, with a watch
ArgoCD v3.4.16 keeps no timestamp for the moment it first sees a revision: `status.reconciledAt` is overwritten by every later refresh and the `managedFields` time by every later status write. The only record is the stream of changes of the Application object. The harness therefore starts a **watch** (`kubectl get applications --watch --output-watch-events`, a client of the API server that changes nothing) before the change; the collector reads it afterwards. Rejected: reading ArgoCD's logs (an unstable format, one more thing to parse), Prometheus metrics (a 15-s scrape; no timestamp), patching ArgoCD (the measured system would not be the deployed one).

## D2 `change_detected` is the first record that names the new revision
It is the earliest moment at which anything outside the controller can see the revision, and it comes after ArgoCD resolved, rendered and compared it. With automated sync the controller builds the operation from the compared status (`operation.sync.revision`) and persists the status in the same reconcile, so either may be the first record: the collector accepts both and `detail.named_by` records which. In the push scenario `change_detected` is the pick-up of the apply job, which has no render stage. The earlier text of `docs/events.md` placed the rendering between `change_detected` and `apply_started`; it is corrected. The difference is a limit of the comparison, small against the detection delay, and measured by the real run (E6: the gap between the first record and `operationState.startedAt`).

## D3 The revision to follow is the tag commit, found by its message
`scripts/images/update-dev-overlay.sh` writes `chore: update dev image tags to <C1> sources [skip ci]`, with `C1` the commit that triggered the run. The collector lists the commits of `main` since the run was created and takes the one with that message that descends from `C1`; none or more than one is an error. No guessing from times. A static check ties the two strings together: changing the message in the script without the collector fails the checks.

## D4 `apply_started` and `apply_finished` come from the operation's own times
`status.operationState.startedAt` and `finishedAt` of the operation whose revision is `C2`: the controller's record is closer to the event than the delivery of a watch record. Resolution one second (`argocd-api`). `apply_finished` is the end of ArgoCD's **sync operation** (the resources are applied; with a single wave it does not wait for health); readiness comes from the pods as in the push scenario.

## D5 No simulation of the webhook variant
The webhook variant is measured only by a real run (`real-events-run.sh --variant webhook`): GitHub must deliver to the relay's quick tunnel. While Cloudflare does not publish the name of a new quick tunnel (cloudflare/cloudflared#1835, issue #74) the run cannot be made, and a harness that signs a payload and posts it itself would time the gate, not the delivery that the thesis compares: in that case the evidence records why the run is missing (E8) instead of a simulated number. The collector is the same for both variants (`detail.trigger` tells them apart), so it is tested for both with canned data, and the real polling run proves the method.

## D6 The collector is per scenario; the GitHub reading is duplicated, not shared
Spec 008 decided that what is read from the pipeline is per scenario. `push_events.py` and `argocd_events.py` differ in the workflow, the jobs and the steps; the helper functions are small. The names read are a contract enforced by a static check in each repository; `events.py` (shared) is the part that must not differ.

## Consequences
- The pull column of the vocabulary is exact and generated (`events.py vocabulary`); `docs/events.md` is corrected in both repositories.
- The watch must be running before the change; a watch that started later, or a gap, makes the sequence unusable and says so.
- Appendix D of the thesis is replaced by the events, as in push spec 008; ArgoCD's real metrics are named in the document as not the instrument.
