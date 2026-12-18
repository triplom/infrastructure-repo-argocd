# Change detection in the pull scenario: variants A and B (spec 006)

How ArgoCD learns that Git changed is an experimental factor of the thesis (research design §3 and §4, metric `T_detect`). `argocd/set-detection.sh` puts a cluster into one of two variants and proves which one it is in.

| | Variant A `poll` | Variant B `webhook` |
|---|---|---|
| Mechanism | ArgoCD polls Git | GitHub sends a `push` event; ArgoCD refreshes the Applications of that repository and branch |
| `timeout.reconciliation` | **not set**: ArgoCD as installed (controller default **120 s**) | the fallback, **3600 s** by default (`--fallback`) |
| `timeout.reconciliation.jitter` | **not set** (default **60 s** per Application) | 60 s (the default, written explicitly, so the variants differ by the interval and the hook only) |
| Repo-server cache of branch-to-commit resolutions (the *revision cache*) | **180 s** (its default when the key is unset) | the fallback (3600 s), **bypassed** by a webhook-triggered refresh (a requested refresh is compared with `CompareWithLatestForceResolve`, i.e. without the revision cache; read in the pinned release) |
| Time until a change is noticed | a distribution, not "about three minutes": see below and the evidence | seconds: GitHub's delivery plus the relay (measured, see the evidence) |
| Needs | nothing | a relay in the cluster, a GitHub webhook, `webhook.github.secret` |

**Variant A is ArgoCD as installed.** `argocd-cm` has neither key, so every component uses its own default (read from the pinned release, recorded in `argocd/versions.env`): the application controller refreshes each Application every 120 s plus a random 0 to 60 s of jitter, and the repo-server caches the branch-to-commit resolution of a repository for 180 s. One key, `timeout.reconciliation`, feeds both the controller and the repo-server, so writing `120s` explicitly would have changed the cache from 180 s to 120 s: a stock install is reproduced only by leaving the keys unset. Spec 004 had configured 180 s and called it the default; that was wrong (erratum in `specs/004-argocd-bootstrap/checklists/requirements.md`).

### Why polling takes longer than the interval
A timer-based refresh asks the repo-server for the current commit of the branch and gets the **cached** answer until it expires (180 s), and the cache is shared by every Application of the repository. A commit therefore waits for the cache to expire (up to 180 s) and then for the next refresh of that Application (120 to 180 s later): the latency is of the order of the sum, not of the interval, and the measurement exceeded the sum once (queueing in the controller adds to it). A **webhook-triggered refresh bypasses the cache** (a normal refresh requested by the webhook handler), which is why variant B works with a fallback of an hour. The measured distribution is in `specs/006-change-detection-variants/evidence/` (tables and figure).

## Commands

```bash
argocd/set-detection.sh poll dev qa prod                # variant A
argocd/set-detection.sh webhook dev qa prod             # variant B (needs gh logged in with the repo scope; creates one GitHub webhook per cluster)
argocd/set-detection.sh --fallback 1800s webhook dev    # another fallback (at least 600 s)
argocd/set-detection.sh --no-github-hook webhook dev    # relay and secret only; the CI test sends a signed push to the public URL itself
argocd/set-detection.sh --status dev qa prod            # JSON per cluster; exit 1 when the record and the live settings disagree
argocd/set-detection.sh --cleanup-hooks [--yes]         # list (delete) the webhooks of this repository that point at a quick tunnel
```

The controller and the repo-server read the interval **at start**, so a switch restarts both and waits for them. The variant is recorded in the ConfigMap `detection` of the `argocd` namespace; `--status` compares it with what the running pods report (`ARGOCD_RECONCILIATION_TIMEOUT` and `ARGOCD_RECONCILIATION_JITTER`; **absent** under variant A), the presence (never the value) of the webhook secret, the relay and the GitHub webhook. Re-running `argocd/bootstrap.sh` does not touch the polling keys it no longer owns; a cluster recorded as `webhook` stays `webhook`.

## How variant B works

```
git push -> GitHub -> POST https://<random>.trycloudflare.com/api/webhook  (signed: X-Hub-Signature-256)
                      -> Cloudflare edge -> tunnel (outbound connection of the pod) -> gate (nginx, 127.0.0.1:8080)
                      -> argocd-server /api/webhook (verifies the signature) -> refresh of every Application with that repository and branch
```

The relay is one pod in the `argocd` namespace (`infrastructure/argocd/detection/relay`): `cloudflared` (a Cloudflare *quick tunnel*, no account, no credential) and a **gate**, an nginx that forwards nothing but `POST /api/webhook` and answers 404 to every other path, so the ArgoCD UI and API are never published. ArgoCD verifies the GitHub signature itself, end to end, because the payload reaches it byte for byte. The tunnel URL is random and changes whenever the relay restarts; the script reads it from the log and updates the GitHub webhook.

## The secret

`webhook.github.secret` is generated per cluster at switch time (`openssl rand`), written to `argocd-secret` and to the GitHub webhook **through standard input only**: never an argument (visible in `ps`), a file, a log line or the evidence. `argocd/tests/detection_stub_test.sh` proves it by running the script against fake tools that log every argument and all input, including three deliberate leaks that the test must catch. The tunnel has no credential; the GitHub login of the experimenter (`gh`, repo scope) stays on the host and is never given to CI.

## What the relay exposes, and what can go wrong (for Chapter 6 and the threats to validity)

| Risk | What happens | Mitigation / what is not covered |
|---|---|---|
| The public URL is guessed or leaked | An attacker can send requests to the gate | Only `POST /api/webhook` passes; without a valid `X-Hub-Signature-256` ArgoCD answers 400; the worst case is load on the webhook queue, never a deployment (ArgoCD deploys what Git says). The URL is not a secret |
| A forged event | A fake `push` would only cause a refresh of Applications whose repository and branch match | Signature checked by ArgoCD; a refresh compares with Git and changes nothing that Git does not say |
| Cloudflare sees the payload | The commit metadata of a *public* repository transits a third party | Accepted for this public repository; not suitable for private code |
| The relay or the tunnel is down | GitHub does not retry automatically; the change is noticed only by the fallback poll | The fallback is long but not 0 (an hour), documented; a lost delivery shows up as a detection by the fallback, which the measurement records |
| Quick tunnels have no uptime guarantee | Cloudflare offers them for testing and development | A limit of the experiment: reported, not tuned |
| The URL of a new quick tunnel does not resolve at once | Measured on 2026-12-16: the tunnel registers within 8 s, the name reaches 1.1.1.1 after 76 s and the authoritative server after 132 s. `set-detection.sh` therefore gives the public URL `DETECTION_DNS_WAIT` (300 s) after the tunnel registered, and a failure prints what curl said. The tunnel uses `--protocol http2`: QUIC (UDP) did not connect from the development host, HTTP/2 did at once | A limit of the webhook variant: the first minutes after a switch are not served by the webhook (the fallback poll applies); reported, not tuned. **A worse case on 2026-12-18**: the hosted test failed twice on the same content (the tunnel registered at once, `cloudflared` 2026.12.0, and the name did not resolve through the runner's resolver, 1.1.1.1 or 8.8.8.8 for 300 s); the log of the failed run says so. It is an upstream fault, cloudflare/cloudflared#1835: Cloudflare confirmed on 2026-12-17 the delays of the DNS records of new quick tunnels and that it is reworking how they are provisioned; users reported 2 to 22 minutes. A new tunnel gets a new name and starts the wait again, so the script does not restart the tunnel; the hosted test waits 12 minutes (`DETECTION_DNS_WAIT=720` in the workflow) |
| A webhook that outlives its cluster | GitHub keeps posting to a dead URL | `set-detection.sh poll` deletes it; `--cleanup-hooks` finds orphans |
| One relay per cluster | A single point of failure per cluster and a new URL at every restart | Per-cluster hooks; the script handles the URL |
| smee.io instead of a tunnel | Outbound-only (nothing is published), but a third party parses and forwards the payload, so the signature may not survive | Not implemented, not tested here (decision record) |
| Time | `T_detect` is measured with the clock of the host; ArgoCD's own log has one-second resolution | The probe uses the Kubernetes watch (milliseconds) and the host's clock for both ends |

## Measuring `T_detect`

`argocd/tests/detection_probe.py` runs the same measurement under both variants: ten Applications (`detect-probe-NN`, manual sync, project `detection-probe`) follow ten branches `detect/probe-NN`; one `git push` updates all ten; per Application the first watch event that shows the new revision, relative to the return of the push. A webhook produces one delivery per branch. The first round after a switch is slower under both variants (see the per-round rows of the evidence): discard or report a warm-up round. The ten Applications of a cluster share the repository's revision cache and the controller's queue, so the samples of a round are not independent. A first full run also saw one cluster miss a whole webhook round (not detected within 120 s although GitHub's record showed 200 for every delivery; cause unknown, not repeated in the second run, which saved diagnostics): variant B has a failure mode that polling does not, and a timeout is an outcome, not a test error. The branches and the Applications are removed at the end; pushes to branches other than `main` trigger no workflow of this repository. The evidence is in `specs/006-change-detection-variants/evidence/` (distribution, figure, decomposition).

The timing events of a whole change read the moment of detection the same way (`change_detected`: the first watch record of the Application that names the new revision, [events.md](events.md), [decisions/009-pull-events.md](decisions/009-pull-events.md)); there the Application follows `main` and the revision is the pipeline's tag commit.

Decisions: [006-webhook-relay-cloudflared.md](decisions/006-webhook-relay-cloudflared.md) (relay), [006-fallback-interval.md](decisions/006-fallback-interval.md) (fallback interval).
