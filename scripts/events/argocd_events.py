#!/usr/bin/env python3
"""The timing events of a pull run (spec 009): the records GitHub keeps of a `ci-pipeline.yaml` run (build, verification, the commit of the new tags), the watch of the ArgoCD Application
objects (the first moment anything names the new revision, and the operation's own start and end), written in the schema of scripts/events/events.py. Nothing of the pipeline or of ArgoCD is
changed: the job and step names, the commit message of the tag commit and the Application fields read here are a contract that argocd/tests/events_checks.py enforces.

  argocd_events.py github --repo OWNER/REPO --commit C1 --file F --run-id R --scenario S --treatment pull-polling|pull-webhook [--env dev] [--workflow-run ID]
  argocd_events.py watch --kubeconfig K --env ENV --out FILE [--max-restarts N]          runs until SIGTERM or SIGINT; one JSON line per Application event (arrival in ms, host clock)
  argocd_events.py events --watch FILE --revision C2 --since TS --file F --run-id R --scenario S --treatment T --app APP [--app APP ...] [--env dev] [--created] [--allow-failed]
  argocd_events.py drift --watch FILE --since TS --file F --run-id R --scenario S --treatment T --app APP [--env dev]
  argocd_events.py fault --watch FILE --revision C2 --since TS --file F --run-id R --scenario S --treatment T --app APP [--env dev]

`github` writes build_started, image_pushed and manifest_committed (GitHub's clock) and prints `tag_commit=<sha>`: the commit that ArgoCD must follow, found by its message. `events` writes
change_detected (the first watch record of an application of the change that names the revision), apply_started (the earliest start of the operation for the revision) and, per application,
apply_finished (its end, Succeeded only). Refuses, saying why, what it cannot read exactly: a gap in the watch before the detection, a watch that started after the change, an operation
of another revision, one that did not succeed (`--allow-failed`, spec 013c: an operation that ended Failed or Error writes no apply_finished, an application that never started one has only its
detection). `fault` writes fault_reported: the first record after the revision was named that shows a failed operation (Failed or Error), a retried one (retryCount of 1 or more) or a Degraded health;
it exits 3, a finding and not an error, when the watch shows none. The harness's events (change_pushed, clock_offset) and the pods' (ready, all_ready: events.py cluster) come from their own
commands. Exit 0 | 1 | 2 | 3.
"""
import argparse
import codecs
import json
import os
import re
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import events as E  # noqa: E402

WORKFLOW = "ci-pipeline.yaml"
BUILD_JOB, BUILD_STEP = "Build images / build-images", "Build, smoke-test and publish"
TAG_JOB, TAG_STEP = "Update dev overlays", "Commit the dev tags"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TREATMENTS = ("pull-polling", "pull-webhook")
REFRESH = "argocd.argoproj.io/refresh"
MESSAGE = 300  # characters of the operation's message that the watch keeps
FAILED = ("Failed", "Error")


class Fail(Exception):
    pass


class NotDetected(Fail):
    """The watch has no record of a drift after the injection: a finding about the treatment, not an error of the data (exit 3)."""


def gh(*args):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise Fail(f"gh api {args[-1] if args else ''} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def documents(text):
    dec, i, out = json.JSONDecoder(), 0, []
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        obj, i = dec.raw_decode(text, i)
        out.append(obj)
    return out


def find_run(repo, commit, run_id):
    runs = json.loads(gh(f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?head_sha={commit}&event=push&per_page=20")).get("workflow_runs", [])
    if run_id is not None:
        runs = [r for r in runs if str(r["id"]) == str(run_id)]
    if not runs:
        raise Fail(f"no run of {WORKFLOW} for the commit {commit[:7]}" + (f" with the id {run_id}" if run_id is not None else ""))
    if len(runs) > 1:
        raise Fail(f"more than one run of {WORKFLOW} for the commit {commit[:7]} ({', '.join(str(r['id']) for r in runs)}): name one with --workflow-run")
    run = runs[0]
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise Fail(f"the run {run['id']} is {run.get('status')}/{run.get('conclusion')}, not completed/success: a sequence is collected only from a run that succeeded")
    return run


def pick(jobs, name, step_prefix):
    job = next((j for j in jobs if j["name"] == name), None)
    if job is None:
        raise Fail(f"the job '{name}' is not in the run (jobs: {', '.join(j['name'] for j in jobs)})")
    step = next((s for s in job.get("steps", []) if s["name"].startswith(step_prefix)), None)
    if step is None:
        raise Fail(f"the step '{step_prefix}...' is not in the job '{name}'")
    for k in ("started_at", "completed_at"):
        if not job.get(k) or not step.get(k):
            raise Fail(f"the job '{name}' or its step '{step['name']}' has no {k}")
    return job, step


def tag_commit(repo, commit, since):
    """The commit of the pipeline's bot that holds the new dev tags: `update-dev-overlay.sh` names the commit that triggered the run in its message."""
    tag_message = f"chore: update dev image tags to {commit} sources [skip ci]"
    listing = json.loads(gh(f"repos/{repo}/commits?sha=main&since={since}&per_page=100"))
    tags = [c for c in listing if (c["commit"]["message"].splitlines() or [""])[0] == tag_message]
    if not tags:
        raise Fail(f"no tag commit on main since {since}: no commit with the message '{tag_message}'")
    if len(tags) > 1:
        raise Fail(f"more than one tag commit for {commit[:7]} ({', '.join(t['sha'][:7] for t in tags)}): the revision to follow is not unique")
    sha = tags[0]["sha"]
    cmp = json.loads(gh(f"repos/{repo}/compare/{commit}...{sha}"))
    if cmp.get("status") != "ahead":
        raise Fail(f"the tag commit {sha[:7]} does not descend from {commit[:7]} (compare says '{cmp.get('status')}')")
    return sha


def collect_github(repo, commit, run_id, scenario, treatment, env, workflow_run):
    run = find_run(repo, commit, workflow_run)
    attempt = run.get("run_attempt", 1)
    jobs = documents(gh("--paginate", f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100", "--jq", ".jobs[]"))
    build, build_step = pick(jobs, BUILD_JOB, BUILD_STEP)
    tag, tag_step = pick(jobs, TAG_JOB, TAG_STEP)
    c2 = tag_commit(repo, commit, run.get("created_at") or "1970-01-01T00:00:00Z")
    base = {"run": run["id"], "attempt": attempt}

    def api(event, job, step, ts, **more):
        return E.make(run_id, scenario, treatment, event, "github-api", E.from_github_ts(ts), env, None, dict(base, job=job["name"], step=step["name"] if step else None, **more))

    return [api("build_started", build, None, build["started_at"]), api("image_pushed", build, build_step, build_step["completed_at"]),
            api("manifest_committed", tag, tag_step, tag_step["completed_at"], tag_commit=c2)], c2


def distill(doc, arrived):
    """One event of `kubectl get applications --watch --output-watch-events -o json` -> the record of the watch file, or None for a bookmark."""
    kind = doc.get("type")
    obj = doc.get("object") or {}
    if kind == "BOOKMARK":
        return None
    if kind == "ERROR":
        raise ValueError(f"the API server sent an error event: {obj.get('message', obj)}")
    if kind not in ("ADDED", "MODIFIED", "DELETED"):
        raise ValueError(f"unknown watch event type {kind!r}")
    if obj.get("kind") != "Application":
        raise ValueError(f"the watched object is a {obj.get('kind')}, not an Application")
    meta, status = obj.get("metadata") or {}, obj.get("status") or {}
    state = status.get("operationState") or {}
    return {
        "arrived": arrived, "type": kind, "app": meta.get("name"), "rv": meta.get("resourceVersion"),
        "sync_status": (status.get("sync") or {}).get("status"), "sync_revision": (status.get("sync") or {}).get("revision"),
        "spec_operation_revision": ((obj.get("operation") or {}).get("sync") or {}).get("revision"),
        "op_revision": (state.get("syncResult") or {}).get("revision") or (((state.get("operation") or {}).get("sync")) or {}).get("revision"),
        "op_phase": state.get("phase"), "op_started": state.get("startedAt"), "op_finished": state.get("finishedAt"), "retry_count": state.get("retryCount", 0),
        "refresh": (meta.get("annotations") or {}).get(REFRESH), "health": (status.get("health") or {}).get("status"), "created": meta.get("creationTimestamp"),
        "op_message": (state.get("message") or None) and state["message"][:MESSAGE],
    }


def names(r, revision):
    """A record names the revision when the status, the operation request or the operation state does: the first of them to appear is the first sign of the revision outside the controller."""
    return not r.get("gap") and (r.get("sync_revision") == revision or r.get("spec_operation_revision") == revision or r.get("op_revision") == revision)


def write_record(f, rec):
    f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    f.flush()


def read_stream(pipe, f):
    """Reads the watch from the pipe as it arrives; writes a record per event; returns why the stream ended."""
    dec, buf, text = json.JSONDecoder(), "", codecs.getincrementaldecoder("utf-8")()
    fd = pipe.fileno()
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            return "the watch ended (the connection was closed)"
        arrived = E.now_ts()
        buf += text.decode(chunk)
        while True:
            buf = buf.lstrip()
            if not buf:
                break
            try:
                doc, end = dec.raw_decode(buf)
            except ValueError:
                break
            buf = buf[end:]
            try:
                rec = distill(doc, arrived)
            except ValueError as e:
                return str(e)
            if rec is not None:
                write_record(f, rec)


def run_watch(a):
    E.check_kubeconfig(a.kubeconfig, a.env)
    stop = {"now": False, "child": None}

    def on_signal(_signo, _frame):
        stop["now"] = True
        if stop["child"] is not None:
            stop["child"].terminate()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    restarts = 0
    with open(a.out, "a") as f:
        while not stop["now"]:
            err = tempfile.TemporaryFile()
            child = subprocess.Popen(["kubectl", "--kubeconfig", a.kubeconfig, "-n", "argocd", "get", "applications.argoproj.io", "--watch", "--output-watch-events", "-o", "json"],
                                     stdout=subprocess.PIPE, stderr=err)
            stop["child"] = child
            if stop["now"]:
                child.terminate()
            reason = read_stream(child.stdout, f)
            rc = child.wait()
            child.stdout.close()
            stop["child"] = None
            if stop["now"]:
                return 0
            err.seek(0)
            tail = err.read().decode("utf-8", "replace").strip()[-200:]
            reason = f"{reason}; kubectl exited {rc}" + (f": {tail}" if tail else "")
            write_record(f, {"arrived": E.now_ts(), "gap": True, "reason": reason})
            if restarts >= a.max_restarts:
                print(f"ERROR: {reason}", file=sys.stderr)
                return 1
            restarts += 1
    return 0


def read_watch(path):
    rows = []
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError as e:
                    raise Fail(f"{path} line {n} is not JSON: {e}")
    return rows


CREATED_DELAY = 2.5  # seconds: the creationTimestamp has a resolution of 1 s, the delivery of the event takes milliseconds


def check_created(first, name, since):
    """The first record of an Application that the stimulus created: its creation, delivered at once (a watch that connected late cannot satisfy this)."""
    if first["type"] != "ADDED":
        raise Fail(f"the first record of {name} is {first['type']}, not ADDED: the watch did not see the Application being created")
    if not first.get("created"):
        raise Fail(f"the first record of {name} has no creationTimestamp (a watch file of before spec 013b cannot be read with --created)")
    created = E.parse_ts(E.from_github_ts(first["created"]))
    if created + 1.0 <= E.parse_ts(since):
        raise Fail(f"{name} existed before the stimulus (created {first['created']}, stimulus {since}): this is not a first deploy")
    delay = E.parse_ts(first["arrived"]) - created
    if delay > CREATED_DELAY:
        raise Fail(f"the watch of {name} connected late: the record of its creation arrived {delay:.1f} s after its creationTimestamp (limit {CREATED_DELAY} s), so its first records may be missing")


def collect_events(rows, apps, env, revision, since, run_id, scenario, treatment, created=False, allow_failed=False):
    started, finished, detections = [], [], []
    for name in (f"{a}-{env}" for a in apps):
        mine = [r for r in rows if not r.get("gap") and r.get("app") == name]
        if not mine:
            raise Fail(f"the watch has no record of {name}")
        if created:
            check_created(mine[0], name, since)
        elif mine[0]["arrived"] > since:
            raise Fail(f"the watch of {name} started after the change ({mine[0]['arrived']} is later than {since}): the first sign of the revision may have been missed")
        named = [r for r in rows if r.get("app") == name and names(r, revision)]
        if not named:
            raise Fail(f"no record of {name} names the revision {revision[:7]}")
        first = named[0]
        for g in (r for r in rows if r.get("gap")):
            if g["arrived"] >= since and g["arrived"] <= first["arrived"]:
                raise Fail(f"the watch has a gap at {g['arrived']} between the change and the first record of {name} that names the revision ({g.get('reason')}): the true first record may be missing")
        trigger = "refresh-annotation" if any(r.get("refresh") and since <= r["arrived"] <= first["arrived"] for r in mine) else "periodic"
        by = [w for w, field in (("status", "sync_revision"), ("operation-request", "spec_operation_revision"), ("operation-state", "op_revision")) if first.get(field) == revision]
        detections.append((first["arrived"], {"app": name, "rv": first["rv"], "revision": revision, "named_by": "+".join(by), "trigger": trigger}))
        ops = [r for r in mine if r.get("op_revision") == revision]
        if not ops:
            if allow_failed:
                continue
            raise Fail(f"no sync operation of {name} is for the revision {revision[:7]} (operations seen: {sorted({str(r.get('op_revision'))[:7] for r in mine if r.get('op_revision')}) or 'none'})")
        last = ops[-1]
        if last["op_phase"] == "Running":
            raise Fail(f"the operation of {name} for {revision[:7]} is not finished at the end of the watch (phase Running)")
        if last["op_phase"] != "Succeeded" and not (allow_failed and last["op_phase"] in FAILED):
            raise Fail(f"the operation of {name} for {revision[:7]} ended in the phase {last['op_phase']}, not Succeeded")
        if not last.get("op_started") or (last["op_phase"] == "Succeeded" and not last.get("op_finished")):
            raise Fail(f"the operation of {name} has no startedAt or finishedAt")
        started.append(E.from_github_ts(last["op_started"]))
        if last["op_phase"] != "Succeeded":
            continue
        finished.append((name, E.from_github_ts(last["op_finished"]), {"app": name, "revision": revision, "phase": last["op_phase"], "attempts": last["retry_count"] + 1, "started": last["op_started"]}))
    first_seen, detail = min(detections, key=lambda d: d[0])
    out = [E.make(run_id, scenario, treatment, "change_detected", "argocd-api", first_seen, env, None, detail)]
    if started:
        out.append(E.make(run_id, scenario, treatment, "apply_started", "argocd-api", min(started), env, None, {"revision": revision}))
    for name, ts, d in finished:
        out.append(E.make(run_id, scenario, treatment, "apply_finished", "argocd-api", ts, env, name.rsplit("-", 1)[0], d))
    return out


def collect_drift(rows, app, env, since, run_id, scenario, treatment):
    """The events of a live object changed by hand at `since`: the first record after it that reports the difference (OutOfSync, an operation request, or an operation not seen before), and the
    sync operation(s) that follow. Only the Application of the drifted object is read."""
    name = f"{app}-{env}"
    mine = [r for r in rows if not r.get("gap") and r.get("app") == name]
    if not mine:
        raise Fail(f"the watch has no record of {name}")
    if mine[0]["arrived"] > since:
        raise Fail(f"the watch of {name} started after the injection ({mine[0]['arrived']} is later than {since}): the first sign of the drift may have been missed")
    before = {r["op_started"] for r in mine if r["arrived"] < since and r.get("op_started")}

    def signs(r):
        out = []
        if r.get("sync_status") == "OutOfSync":
            out.append("sync-status")
        if r.get("spec_operation_revision"):
            out.append("operation-request")
        if r.get("op_started") and r["op_started"] not in before:
            out.append("operation-state")
        return out

    after = [r for r in mine if r["arrived"] >= since]
    first = next((r for r in after if signs(r)), None)
    if first is None:
        raise NotDetected(f"no record of {name} after the injection ({since}) reports OutOfSync, an operation request or a new operation: ArgoCD did not report the drift in this watch")
    for g in (r for r in rows if r.get("gap")):
        if since <= g["arrived"] <= first["arrived"]:
            raise Fail(f"the watch has a gap at {g['arrived']} between the injection and the first record of {name} that reports the drift ({g.get('reason')}): the true first record may be missing")
    out = [E.make(run_id, scenario, treatment, "drift_detected", "argocd-api", first["arrived"], env, app, {"app": name, "rv": first["rv"], "named_by": "+".join(signs(first))})]
    operations = {}
    for r in after:
        if r.get("op_started") and r["op_started"] not in before:
            operations[r["op_started"]] = r
    if not operations:
        return out, "no sync operation after the injection: the drift was reported, nothing corrected it in this watch"
    for started, last in operations.items():
        if last["op_phase"] == "Running":
            raise Fail(f"the operation of {name} started at {started} is not finished at the end of the watch (phase Running)")
        if last["op_phase"] != "Succeeded":
            raise Fail(f"the operation of {name} started at {started} ended in the phase {last['op_phase']}, not Succeeded")
        if not last.get("op_finished"):
            raise Fail(f"the operation of {name} started at {started} has no finishedAt")
    first_start = min(E.from_github_ts(k) for k in operations)
    last_finish = max(E.from_github_ts(v["op_finished"]) for v in operations.values())
    out.append(E.make(run_id, scenario, treatment, "apply_started", "argocd-api", first_start, env, None, {"app": name}))
    out.append(E.make(run_id, scenario, treatment, "apply_finished", "argocd-api", last_finish, env, app, {"app": name, "phase": "Succeeded", "operations": len(operations)}))
    return out, f"{len(operations)} sync operation(s) after the injection"


def signals_of(r, revision):
    """What one record says is wrong, in the order failed, retried, degraded: the operation of the revision ended Failed or Error, its retryCount is at least 1, the health is Degraded."""
    out = []
    if r.get("op_revision") == revision:
        if r.get("op_phase") in FAILED:
            out.append("operation-failed")
        if (r.get("retry_count") or 0) >= 1:
            out.append("sync-retried")
    if r.get("health") == "Degraded":
        out.append("health-degraded")
    return out


def collect_fault(rows, app, env, revision, since, run_id, scenario, treatment):
    """The first record of the Application, once it names the revision, that shows a signal. A sync that succeeded and a health that is Progressing are no signal: NotDetected, a finding."""
    name = f"{app}-{env}"
    mine = [r for r in rows if not r.get("gap") and r.get("app") == name]
    if not mine:
        raise Fail(f"the watch has no record of {name}")
    if mine[0]["arrived"] > since:
        raise Fail(f"the watch of {name} started after the stimulus ({mine[0]['arrived']} is later than {since}): the first sign of the fault may have been missed")
    named = [r for r in mine if names(r, revision)]
    if not named:
        raise Fail(f"no record of {name} names the revision {revision[:7]}")
    hit = next((r for r in mine if r["arrived"] >= named[0]["arrived"] and signals_of(r, revision)), None)
    if hit is None:
        raise NotDetected(f"no record of {name} after the revision {revision[:7]} was named shows a failed or retried sync operation or a Degraded health: ArgoCD did not report a fault in this watch")
    for g in (r for r in rows if r.get("gap")):
        if since <= g["arrived"] <= hit["arrived"]:
            raise Fail(f"the watch has a gap at {g['arrived']} between the stimulus and the first record of {name} that shows a fault ({g.get('reason')}): the true first record may be missing")
    found = signals_of(hit, revision)
    detail = {"signal": found[0], "signals": found, "app": name, "rv": hit["rv"]}
    if found[0] != "health-degraded" and hit.get("op_message"):
        detail["message"] = hit["op_message"][:200]
    return [E.make(run_id, scenario, treatment, "fault_reported", "argocd-api", hit["arrived"], env, app, detail)], found[0]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="argocd_events.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("github")
    p.add_argument("--repo", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--workflow-run")
    p = sub.add_parser("watch")
    p.add_argument("--kubeconfig", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--max-restarts", type=int, default=20)
    p = sub.add_parser("events")
    p.add_argument("--watch", required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--since", required=True)
    p.add_argument("--app", action="append", required=True)
    p.add_argument("--created", action="store_true")
    p.add_argument("--allow-failed", action="store_true")
    p = sub.add_parser("drift")
    p.add_argument("--watch", required=True)
    p.add_argument("--since", required=True)
    p.add_argument("--app", required=True)
    p = sub.add_parser("fault")
    p.add_argument("--watch", required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--since", required=True)
    p.add_argument("--app", required=True)
    for p in (sub.choices["github"], sub.choices["watch"], sub.choices["events"], sub.choices["drift"], sub.choices["fault"]):
        p.add_argument("--env", default="dev", choices=E.ENVS)
    for p in (sub.choices["github"], sub.choices["events"], sub.choices["drift"], sub.choices["fault"]):
        p.add_argument("--file", required=True)
        p.add_argument("--run-id", required=True)
        p.add_argument("--scenario", required=True)
        p.add_argument("--treatment", required=True, choices=TREATMENTS)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "watch":
            return run_watch(a)
        if a.cmd == "github":
            if not SHA_RE.match(a.commit):
                raise E.Refused("--commit must be a full 40-character sha")
            rows, c2 = collect_github(a.repo, a.commit, a.run_id, a.scenario, a.treatment, a.env, a.workflow_run)
            E.append(a.file, rows)
            print(f"collected {len(rows)} events of the run of {WORKFLOW} for {a.commit[:7]}; tag_commit={c2}")
            return 0
        if a.cmd in ("events", "fault") and not SHA_RE.match(a.revision):
            raise E.Refused("--revision must be a full 40-character sha (ArgoCD records the full sha)")
        if not E.TS_RE.match(a.since):
            raise E.Refused("--since must be a timestamp of the schema (UTC, milliseconds)")
        if a.cmd == "drift":
            rows, note = collect_drift(read_watch(a.watch), a.app, a.env, a.since, a.run_id, a.scenario, a.treatment)
            E.append(a.file, rows)
            print(f"collected {len(rows)} events of ArgoCD for the drift of {a.app}-{a.env}: {note}")
            return 0
        if a.cmd == "fault":
            rows, signal = collect_fault(read_watch(a.watch), a.app, a.env, a.revision, a.since, a.run_id, a.scenario, a.treatment)
            E.append(a.file, rows)
            print(f"collected 1 event of ArgoCD for the fault of {a.app}-{a.env}: signal={signal}")
            return 0
        rows = collect_events(read_watch(a.watch), a.app, a.env, a.revision, a.since, a.run_id, a.scenario, a.treatment, a.created, a.allow_failed)
        E.append(a.file, rows)
        print(f"collected {len(rows)} events of ArgoCD for the revision {a.revision[:7]}")
        return 0
    except E.Refused as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except NotDetected as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 3
    except (Fail, ValueError, KeyError, OSError, subprocess.SubprocessError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
