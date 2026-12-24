"""The one-second sampler of a Deployment (spec 013b, b17 to b19): the instrument that tells when a drift is gone.

A row is one `kubectl get deployment -o json`: its replicas, what is ready and available, its image tag, its generation and its uid. `drift_corrected` is the first row after the injection that
equals the baseline with a complete rollout, once the drift held (the Deployment changed: a row differs, or its generation grew, or it is another object). The judging functions are pure.
"""
import json
import os

from xp import observe
from xp.core import Refused

MAX_GAP = 5
FIELDS = ["seconds", "utc", "state", "generation", "uid", "replicas", "status_replicas", "ready", "available", "updated", "tag", "call_ms"]
NOT_FOUND = "NotFound"


class NotHeld(RuntimeError):
    """The injection exited 0 and nothing changed: the cell cannot say what a treatment does about a drift that did not happen."""


def parse(doc):
    """One row (without the time columns) from a Deployment document; the API omits a count that is zero."""
    spec, status = doc["spec"], doc.get("status", {})
    container = spec["template"]["spec"]["containers"][0]
    return {"state": "present", "generation": doc["metadata"]["generation"], "uid": doc["metadata"]["uid"], "replicas": spec["replicas"], "status_replicas": status.get("replicas", 0),
            "ready": status.get("readyReplicas", 0), "available": status.get("availableReplicas", 0), "updated": status.get("updatedReplicas", 0), "observed": status.get("observedGeneration", 0),
            "tag": container["image"].rsplit(":", 1)[-1], "image": container["image"], "container": container["name"]}


def absent_row():
    return {"state": "absent", "generation": None, "uid": None, "replicas": 0, "status_replicas": 0, "ready": 0, "available": 0, "updated": 0, "observed": 0, "tag": "", "image": "", "container": ""}


def error_row():
    return {"state": "error", "generation": None, "uid": None, "replicas": None, "status_replicas": None, "ready": None, "available": None, "updated": None, "observed": None, "tag": "", "image": "",
            "container": ""}


def read(ctx, app, env=None):
    """One sample: the row, the host time after `kubectl` returned and how long the call took."""
    t0 = ctx.clock.now()
    r = ctx.kubectl("-n", observe.namespace(ctx, app, env), "get", "deployment", app, "-o", "json")
    call_ms = round((ctx.clock.now() - t0) * 1000)
    if r.rc == 0:
        row = parse(json.loads(r.out))
    else:
        row = absent_row() if NOT_FOUND in r.err else error_row()
    row["utc"], row["call_ms"] = ctx.clock.utc_ms(), call_ms
    return row


def is_complete(row):
    """The rollout is complete: every count equals the replicas and the controller has seen the latest generation."""
    if row["state"] != "present" or not row["replicas"]:
        return False
    n = row["replicas"]
    return row["observed"] >= row["generation"] and all(row[k] == n for k in ("status_replicas", "ready", "available", "updated"))


def is_baseline(row, baseline):
    return row["state"] == "present" and row["replicas"] == baseline["replicas"] and row["tag"] == baseline["tag"] and is_complete(row)


def took_hold(rows, baseline):
    """The drift held: a row differs from the baseline, or the Deployment changed (a higher generation, another uid) before the first row, as a controller with self-heal may undo it quickly."""
    for r in rows:
        if r["state"] == "absent" or not is_baseline(r, baseline):
            return True
        if r["generation"] != baseline["generation"] or r["uid"] != baseline["uid"]:
            return True
    return False


def service_kept(rows):
    """True when every row had an available replica; False when one had none (an absent Deployment has none); None when a row could not be read and none was False."""
    if not rows:
        return None
    if any(r["state"] != "error" and not r["available"] for r in rows):
        return False
    return None if any(r["state"] == "error" for r in rows) else True


def baseline(ctx, app, env=None):
    """The Deployment before the injection; it must exist and have a complete rollout, or the run is refused before anything is changed."""
    row = read(ctx, app, env)
    if row["state"] != "present":
        raise Refused(f"the Deployment {app} of {env or ctx.env} cannot be read ({row['state']}): there is no baseline")
    if not is_complete(row):
        raise Refused(f"the Deployment {app} of {env or ctx.env} has no complete rollout (replicas {row['replicas']}, ready {row['ready']}, updated {row['updated']}): there is no baseline")
    return row


def take(ctx, app, t0, rows, env=None):
    """One more row: read, timed since `t0` (the host clock when the injection returned), appended to `rows` and to samples.csv."""
    row = read(ctx, app, env)
    row["seconds"] = round(ctx.clock.now() - t0, 3)
    rows.append(row)
    path = ctx.path("samples.csv")
    new = not os.path.isfile(path)
    with open(path, "a") as f:
        if new:
            f.write(",".join(FIELDS) + "\n")
        f.write(",".join("" if row.get(k) is None else str(row[k]) for k in FIELDS) + "\n")
    return row


def rollout_stuck(rows, new_tag):
    """The Deployment names `new_tag` in a row and no row is a complete rollout of it: the release took hold and never became the running one (spec 013c). Absent and unreadable rows say nothing."""
    named = [r for r in rows if r["state"] == "present" and r["tag"] == new_tag]
    return bool(named) and not any(is_complete(r) for r in named)


def held_baseline(rows, base):
    """Every row is the Deployment of the baseline: the same object (uid), the same generation, tag and replicas. Its status may move (a pod restarts); an absent or unreadable row, or no row, does not hold."""
    return bool(rows) and all(r["state"] == "present" and r["uid"] == base["uid"] and r["generation"] == base["generation"] and r["tag"] == base["tag"] and r["replicas"] == base["replicas"]
                              for r in rows)


def max_gap(rows):
    """The largest number of seconds between two consecutive rows (0 for fewer than two): a gap is a time in which the Deployment was not looked at."""
    return max([b["seconds"] - a["seconds"] for a, b in zip(rows, rows[1:])] + [0.0])


def sample_until(ctx, app, base, t0, limit, rows, env=None):
    """Rows, one a second (the call counts in the second), until the first corrected one or until `limit` seconds after `t0`; None at the limit. The first row of an injection must show a drift that
    held (NotHeld otherwise), so every later row that is the baseline is a correction. The corrected row is the last of `rows`."""
    while True:
        started = ctx.clock.now()
        row = take(ctx, app, t0, rows, env)
        if len(rows) == 1 and not took_hold(rows, base):
            raise NotHeld(f"the first sample after the injection equals the baseline and the Deployment did not change (generation {row['generation']}, uid {row['uid']})")
        if is_baseline(row, base):
            return row
        if ctx.clock.now() - t0 >= limit:
            return None
        ctx.clock.sleep(max(0.0, 1.0 - (ctx.clock.now() - started)))


def sample_window(ctx, app, t0, window, rows, stop=None, env=None):
    """Rows, one a second (the call and `stop` count in the second), until `stop(row)` is true (that row is returned) or `window` seconds have passed after `t0`; None at the end of the window."""
    while True:
        started = ctx.clock.now()
        row = take(ctx, app, t0, rows, env)
        if stop is not None and stop(row):
            return row
        if ctx.clock.now() - t0 >= window:
            return None
        ctx.clock.sleep(max(0.0, 1.0 - (ctx.clock.now() - started)))
