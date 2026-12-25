# Attempts that are not results (spec 010)

`api-outage-pull-polling-1` is the first attempt of the cell `api-outage`, pull-polling (2026-12-25, pull `689905a`, push `08474b0`). It is **not a result**: the run was aborted and has no `result.json`.

- `events.py validate --complete` refused its events (`validate.txt`): the pod was Ready during the pause, before ArgoCD could record the end of the sync. That was a fault of the validator, fixed in pull
  requests #105 (pull) and #69 (push); the events of this attempt pass the fixed validator.
- `watch.jsonl` is kept because it shows what the run that counts does not: the pause began while a sync was open, the sync was retried once and succeeded. The run that counts
  (`../real/api-outage/pull-polling/`) finished its sync before the pause.
