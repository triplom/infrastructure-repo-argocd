# Decision 006: the webhook relay is a Cloudflare quick tunnel behind a path-gating nginx

**Status**: accepted (2026-12-10, proposed in spec 006; the owner reviews it with the PR) | **Spec**: `specs/006-change-detection-variants/` | **Scenario**: pull only

## Context
Variant B needs GitHub to tell ArgoCD about a push. The clusters are KIND on a laptop with loopback API servers, so GitHub cannot reach them: something has to relay the event. The research design names smee.io or cloudflared. Both were checked from the host (smee.io answers over HTTPS; the Cloudflare tunnel edge is reachable on port 7844) and the repository's token may manage webhooks.

## Options
| | Option | For | Against |
|---|---|---|---|
| A | **smee.io** (a channel; a client in the cluster pulls events and forwards them) | Outbound-only: nothing of the cluster is published; no inbound surface at all | A third party receives, parses and forwards the payload; a re-serialised body can invalidate the HMAC (reported for smee clients, **not tested here**), so ArgoCD's secret check could fail or have to be dropped; one more service in the path of every measurement |
| B | **Cloudflare quick tunnel straight to `argocd-server`** | Simplest | Publishes the whole ArgoCD UI and API at a random URL: rejected |
| C | **Quick tunnel + path-gating nginx** (chosen) | GitHub's signed payload reaches ArgoCD unchanged, so the signature is verified end to end; only `POST /api/webhook` is published; no account, no credential; one pod, declared in Git | A public (random, unlisted) URL exists while the relay runs; Cloudflare sees the payload (public metadata of a public repository); quick tunnels have no uptime guarantee and a new URL at every restart (the script updates the webhook) |
| D | A host-side relay with `kubectl port-forward` | No extra image | Port-forwards break; they would sit inside the measurements |

## Decision
Option C: `infrastructure/argocd/detection/relay` (two containers, images pinned by digest, non-root, read-only root file system), applied and removed by `argocd/set-detection.sh`, not by the root application (the variant is an experimental factor, not part of the cluster's desired state).

## Consequences
- The exposure and its limits are written in `docs/detection.md` for Chapter 6; `argocd/tests/static-checks.sh` keeps the gate to one proxied location and the tunnel pointing at the gate only.
- The CI test sends a synthetic signed `push` to the PUBLIC URL, so the relay and ArgoCD are tested in CI without a GitHub token; the real GitHub path is measured on the host.
- Revisit if the network blocks the tunnel (then option A, with a test of the signature round trip first), or if the repository becomes private.
