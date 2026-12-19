"""The result of a run (spec 013, design D5): the fields that are observed, and the class that is derived from them by one function.

`reported`        what the delivery mechanism said: success, failure or none (push: the conclusion of the workflow run; pull: the operation phase and the health of the Application)
`reached`         the committed desired state runs on the cluster and was verified
`unchanged`       the objects of the cluster equal their state before the stimulus
`service_kept`    the pods of the baseline stayed Ready during the whole observation (None: not observed)
`manual_actions`  what a person had to do after the stimulus to reach the desired state: [{"action": ..., "ts": ...}] (the stimulus and the clean-up are not counted)
`files_touched`, `lines_changed`  of the commits of the stimulus
"""
import json

CLASSES = ("converged", "contained", "degraded", "false-success", "needs-action")
REPORTED = ("success", "failure", "none")
FIELDS = ("reported", "reached", "unchanged", "service_kept", "manual_actions", "files_touched", "lines_changed", "notes")


def problems(r):
    """The structural problems of a result (empty when it is well formed)."""
    out = []
    for k in FIELDS:
        if k not in r:
            out.append(f"the field '{k}' is missing")
    for k in r:
        if k not in FIELDS and k not in ("schema", "run_id", "scenario", "treatment", "class"):
            out.append(f"the field '{k}' is not in the schema")
    if out:
        return out
    if r["reported"] not in REPORTED:
        out.append(f"reported '{r['reported']}' is not one of {', '.join(REPORTED)}")
    for k in ("reached", "unchanged"):
        if not isinstance(r[k], bool):
            out.append(f"{k} is not a boolean")
    if r["service_kept"] is not None and not isinstance(r["service_kept"], bool):
        out.append("service_kept is neither a boolean nor null")
    if not isinstance(r["manual_actions"], list) or not all(isinstance(a, dict) and "action" in a for a in r["manual_actions"]):
        out.append("manual_actions is not a list of {action, ts}")
    for k in ("files_touched", "lines_changed"):
        if not isinstance(r[k], int) or isinstance(r[k], bool) or r[k] < 0:
            out.append(f"{k} is not a non-negative integer")
    if not isinstance(r["notes"], list):
        out.append("notes is not a list")
    return out


def classify(r):
    """The class of a well-formed result. Order matters: what was reached decides first, then what the mechanism said."""
    bad = problems(r)
    if bad:
        raise ValueError("; ".join(bad))
    if r["reached"]:
        return "needs-action" if r["manual_actions"] else "converged"
    if r["reported"] == "success":
        return "false-success"
    if r["reported"] == "failure":
        return "contained" if (r["unchanged"] and r["service_kept"] is True) else "degraded"
    return "needs-action"


def make(run_id, scenario, treatment, reported, reached, unchanged, service_kept, manual_actions, files_touched, lines_changed, notes=()):
    r = {"schema": "gitops-result/1", "run_id": run_id, "scenario": scenario, "treatment": treatment, "reported": reported, "reached": reached, "unchanged": unchanged,
         "service_kept": service_kept, "manual_actions": list(manual_actions), "files_touched": files_touched, "lines_changed": lines_changed, "notes": list(notes)}
    r["class"] = classify(r)
    return r


def write(path, r):
    with open(path, "w") as f:
        json.dump(r, f, indent=2, sort_keys=True)
        f.write("\n")
