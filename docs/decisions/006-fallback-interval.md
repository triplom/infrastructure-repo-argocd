# Decision 006: variant B keeps a long fallback polling interval (3600 s), not 0 and not the default

**Status**: accepted (2026-12-10, proposed in spec 006) | **Spec**: `specs/006-change-detection-variants/`

## Context
With a webhook, polling is no longer the way a change is noticed, but it is the only safety net when a delivery is lost (GitHub does not retry automatically; the relay may be down). Upstream advises against `0` for that reason and suggests a low-frequency interval when webhooks are used. The variants should differ by the mechanism and nothing else that matters for `T_detect`.

## Options
| Fallback | For | Against |
|---|---|---|
| default (120 s + 60 s) | Realistic "belt and braces"; no change to the interval | A detection inside a run can be the poll instead of the hook: the two mechanisms are mixed in the data of variant B |
| **3600 s** (chosen) | Longer than any run, so a detection inside a run is the webhook; a lost delivery is still caught within the hour and shows up as a detection by the fallback (recorded) | A run that loses a delivery waits until its own timeout: that is a finding (reliability of the relay), not hidden |
| 0 (no polling) | Cleanest | A lost webhook would never be noticed; upstream advises against it |

## Decision
`WEBHOOK_FALLBACK=3600s` in `argocd/versions.env`, a parameter of `set-detection.sh webhook` (`--fallback`, at least 600 s), recorded in the ConfigMap `detection` and in every run's manifest. The jitter stays at 60 s.

## Consequences
- `T_detect` of variant B is the webhook path unless a delivery is lost; the probe reports the share detected by the webhook and by the fallback.
- The harness (spec 010) must record the variant and the fallback with each run (`--status`).
