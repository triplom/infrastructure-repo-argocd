#!/usr/bin/env python3
"""Tables of the REAL pull timing-events run (spec 009, evidence E4 to E6), generated from the raw files that argocd/tests/real-events-run.sh wrote. Nothing is typed by hand
(constitution principle VII).

usage: events_tables.py DIR
Inputs in DIR: events.jsonl, intervals.csv, clock.csv, checks.tsv, state.csv, host.csv, watch.jsonl, detection-status.json, applications-{before,after}.json,
ci/run-change/{run.json,images.json}, ci/run-revert/{run.json,images.json}, ci/run-promotion/run.json.
Output: DIR/tables.md
"""
import collections
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "scripts" / "events"))
from evidence_tables import read_csv, table  # noqa: E402
import events as E  # noqa: E402

MEANING = {
    "change_pushed->build_started": "from the push to the start of the build job (GitHub queue and runner start)",
    "build_started->image_pushed": "build, smoke test and publish of the images",
    "image_pushed->manifest_committed": "verification jobs of the build workflow (anonymous pull, pull by a KIND cluster) and the tag commit",
    "manifest_committed->change_detected": "from the tag commit to the first record of the Application that names it: ArgoCD's refresh finds the commit (polling: up to the interval plus the jitter; webhook: GitHub's delivery to the relay and the refresh it asks for), resolves, renders and compares it",
    "change_detected->apply_started": "from that first record to the start of ArgoCD's sync operation for the revision (the controller's own start time, whole seconds): below its resolution, the records of the watch give the order and the delay in milliseconds",
    "apply_started->apply_finished": "ArgoCD's sync operation: the resources are applied (not yet Ready)",
    "apply_finished->all_ready": "from the end of the operation to the last pod Ready (the rollout)",
    "manifest_committed->all_ready": "the deploy latency: from the tag commit to Ready pods (the interval comparable with the push scenario)",
    "manual_action->change_detected": "from the person's action to the first record of the Application that names the revision (the Application is created, resolved, rendered and compared)",
    "manual_action->all_ready": "a first deploy: from the person's action to Ready pods of every application",
    "drift_injected->drift_detected": "from the change by hand to the first record of the Application that reports it (OutOfSync, an operation request or a new operation)",
    "drift_detected->apply_started": "from that record to the start of the sync operation that corrects the object (the controller's own start time, whole seconds)",
    "apply_started->drift_corrected": "from the start of the sync operation to the first sample at which the live object equals the baseline and the rollout is complete: the correction as the sampler sees it",
    "apply_finished->drift_corrected": "from the end of the operation, as the operation reports it (whole seconds), to that sample; negative when the sampler saw the correction before the operation reported its end (the two are not ordered)",
    "drift_injected->drift_corrected": "how long the live state differed from Git",
    "change_pushed->manual_action": "from the push of the invalid change to the person's dispatch of the workflow (the quiet time that was waited to show that nothing started by itself)",
    "change_pushed->change_detected": "from the push of a change to the first record or log of the delivery that names it (a refused manifest has no tag commit)",
    "change_detected->fault_reported": "from the first sign that the delivery has the change to the first signal that something is wrong",
    "apply_started->fault_reported": "from the start of the apply or sync to the first signal that something is wrong",
    "change_pushed->fault_reported": "from the push to the first signal: how long a person waits before the mechanism says that something is wrong",
    "manual_action->fault_reported": "from the person's dispatch to the first signal that something is wrong",
    "fault_reported->manual_action": "from the first signal to the person's dispatch again (the retry)",
    "change_detected->outage_started": "from the first sign that the delivery has the change to the pause of the node: the lag of the live detection of the delivery moment",
    "outage_started->outage_ended": "how long the node was paused (docker pause to docker unpause)",
    "outage_ended->all_ready": "from the end of the pause to the last pod Ready: the recovery",
    "outage_ended->manual_action": "from the end of the pause to the person's dispatch again",
    "apply_finished->fault_reported": "from the end of the sync operation, which said that it had succeeded, to the first signal: for a bad release the progress deadline of the Deployment (`progressDeadlineSeconds`, 600 s unless the manifest sets it)",
    "change_pushed->all_ready": "the total: from the push to Ready pods",
}

# What differs in a promotion (spec 013e): the person dispatches promote.yaml and merges the pull request it opens; the merge is the manifest_committed event and ArgoCD notices the merge commit.
MEANING_OF = {
    "promotion": {
        "manual_action->manifest_committed": "from the person's dispatch of promote.yaml to the merge of the pull request it opened (the workflow run that makes the commit and opens the pull request, and the merge that follows at once)",
        "manifest_committed->change_detected": "from the merge of the pull request to the first record of the Application that names the merge commit: ArgoCD's refresh finds the commit (polling: up to the interval plus the jitter; webhook: GitHub's delivery to the relay and the refresh it asks for), resolves, renders and compares it",
        "manifest_committed->apply_started": "from the merge of the pull request to the start of ArgoCD's sync operation for the merge commit",
        "manual_action->change_detected": "from the person's dispatch to the first record of the Application of the target environment that names the merge commit (the workflow, the merge and ArgoCD's detection)",
        "manual_action->all_ready": "the promotion end to end: from the person's dispatch to Ready pods of the promoted application (the workflow, the merge, ArgoCD's detection and sync, the rollout)",
    },
}


def meaning(rows, interval):
    """What an interval covers: the text of the scenario of the run where it has one, else the general one."""
    scenario = rows[0]["scenario"] if rows else ""
    return MEANING_OF.get(scenario, {}).get(interval) or MEANING.get(interval, "")


def load(path):
    p = pathlib.Path(path)
    return json.loads(p.read_text()) if p.exists() else None


def default(value, fallback):
    return f"default ({fallback})" if value in (None, "", "-") else value


def seconds(a, b):
    f = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return int((f(b) - f(a)).total_seconds())


def short(v):
    return "-" if v in (None, "") else str(v)[:7]


def main(d):
    d = pathlib.Path(d)
    parts = ["# Evidence tables: the real pull timing-events run (spec 009)", "",
             "Generated by `argocd/tests/events_tables.py` from the raw files in this directory. Do not edit by hand.", ""]
    n = 0

    def add(caption, body, source):
        nonlocal n
        n += 1
        parts.extend([f"**Table {n}.** {caption}", "", body, "", f"Source: {source}", ""])

    checks = read_csv(d / "checks.tsv", "\t")
    if checks:
        per = collections.OrderedDict()
        for r in checks:
            c = per.setdefault(r["step"], [0, 0, 0])
            c[0] += 1
            c[1 if r["result"] == "ok" else 2] += 1
        add("Checks of the real run per step.", table(["Step", "Checks", "Passed", "Failed"], [[k, v[0], v[1], v[2]] for k, v in per.items()]), "`checks.tsv`")
    status = load(d / "detection-status.json")
    if status:
        add(f"How ArgoCD learns about a change in this run (variant {status['recorded_variant']} of spec 006: poll is ArgoCD as installed, webhook a long fallback interval and the relay).",
            table(["Recorded variant", "Controller interval", "Controller jitter", "Repo-server interval", "Webhook secret", "Relay", "Consistent"],
                  [[status["recorded_variant"], default(status["live_controller_interval"], "120 s"), default(status["live_controller_jitter"], "60 s"), default(status["live_repo_server_interval"], "180 s"),
                    "no" if not status["webhook_secret_present"] else "yes", "no" if not status["relay_present"] else "yes", status["consistent"]]]), "`detection-status.json`")
    rows = []
    if (d / "events.jsonl").exists():
        rows = [json.loads(line) for line in (d / "events.jsonl").read_text().splitlines()]
        names = [n for n, _ in E.chain_of(rows[0]["scenario"])]
        order = {n: i for i, n in enumerate(names + E.META)}
        seq = sorted([r for r in rows if r["event"] in names], key=lambda r: (order[r["event"]], r.get("app", "")))
        body = []
        for r in seq:
            det = r.get("detail", {})
            if "job" in det:
                src = f"job `{det['job']}`" + (f", step `{det['step'][:40]}`" if det.get("step") else "")
            elif "named_by" in det and "revision" in det:
                src = f"first record naming `{short(det['revision'])}` (by {det['named_by']}; trigger {det['trigger']})"
            elif "named_by" in det:
                src = f"first record of `{det['app']}` that reports the drift (by {det['named_by']})"
            elif "operations" in det:
                src = f"{det['operations']} sync operation(s) after the injection: {det['phase']}"
            elif "phase" in det:
                src = f"operation for `{short(det['revision'])}`: {det['phase']}, {det['attempts']} attempt(s), started {det['started']}"
            elif "action" in det:
                src = f"the person's action: {det['action']}"
            elif "kind" in det:
                src = f"{det['kind']} of `{det['object']}`"
            elif "revision" in det:
                src = f"operation for `{short(det['revision'])}`"
            elif "pods" in det:
                src = f"{det['pods']} pod(s)"
            else:
                src = ""
            body.append([f"`{r['event']}`", r.get("app", "-"), r["ts"], f"{r['clock']} / {r['source']}", E.SOURCES[r["source"]][1], src])
        add("The events of the run in the order of the chain (the file is `events.jsonl`, one JSON object per line).", table(["Event", "Application", "Time (UTC)", "Clock / source", "Resolution (s)", "Read from"], body), "`events.jsonl`")
    iv = read_csv(d / "intervals.csv")
    if iv:
        add("The intervals of the sequence with their uncertainty (half of the sum of the widths of the two windows; the window of an event on GitHub's clock is widened by the width of the clock-offset interval when it is mapped to the host's clock, so the offset adds half of its width).",
            table(["Interval", "Seconds", "+- seconds", "What it covers"], [[f"`{r['interval']}`", r["seconds"], r["plus_minus_seconds"], meaning(rows, r["interval"])] for r in iv]), "`intervals.csv`")
    clock = read_csv(d / "clock.csv")
    if clock:
        meas = collections.OrderedDict()
        for r in clock:
            meas.setdefault(r["measurement"], []).append(r)
        body = []
        for k, v in meas.items():
            lo, hi = max(int(r["window_lo_ms"]) for r in v), min(int(r["window_hi_ms"]) for r in v)
            body.append([k.split("@", 1)[1], len(v), min(int(r["rtt_ms"]) for r in v), max(int(r["rtt_ms"]) for r in v), lo, hi, hi - lo])
        add("The clock offset (GitHub's clock minus the host's), measured before and after the run: the intersection of the windows of the samples of the `Date` header.",
            table(["Measured at (UTC)", "Samples", "Round trip min (ms)", "Round trip max (ms)", "Offset from (ms)", "Offset to (ms)", "Width (ms)"], body), "`clock.csv`")
    watch = []
    if (d / "watch.jsonl").exists():
        watch = [json.loads(line) for line in (d / "watch.jsonl").read_text().splitlines() if line.strip()]
    state = {r["what"]: r["value"] for r in read_csv(d / "state.csv")}
    if watch and rows and state.get("tag_commit"):
        c2 = state.get("tag_commit", "")
        pushed = next((r["ts"] for r in rows if r["event"] == "change_pushed"), "")
        per = collections.OrderedDict()
        for r in watch:
            if r.get("gap"):
                continue
            c = per.setdefault(r["app"], [0, 0, ""])
            c[0] += 1
            if r["arrived"] >= pushed:
                c[1] += 1
            if not c[2] and c2 and c2 in (r.get("sync_revision"), r.get("spec_operation_revision"), r.get("op_revision")):
                c[2] = r["arrived"]
        gaps = sum(1 for r in watch if r.get("gap"))
        add(f"What the watch of the Application objects recorded: the records per application (in all, and since the change was pushed), the arrival of the first record that names the tag commit `{short(c2)}` (`-`: the refresh of that application after the tag commit came after the watch was stopped), and the gaps of the watch ({gaps}).",
            table(["Application", "Records", "Since the push", "First record naming the tag commit (UTC)"], [[k, v[0], v[1], v[2] or "-"] for k, v in per.items()]), "`watch.jsonl`")
        body = []
        for r in watch:
            if r.get("gap") or r["app"] != "app1-dev" or r["arrived"] < pushed:
                continue
            body.append([r["arrived"], r["type"], r["rv"], short(r.get("sync_revision")), r.get("sync_status") or "-", short(r.get("spec_operation_revision")), short(r.get("op_revision")), r.get("op_phase") or "-",
                         r.get("op_started") or "-", r.get("op_finished") or "-", "yes" if r.get("refresh") else "-", r.get("health") or "-"])
        add("The records of `app1-dev` from the push on, in the order they arrived (arrival on the host's clock, milliseconds): what ArgoCD wrote into the Application while it noticed, synced and checked the health of the change. The columns are the status revision, the sync status, the revision of the operation request, the revision and the phase of the operation state, its start and its end, whether a refresh request was on the object, and the health.",
            table(["Arrived (UTC)", "Type", "Resource version", "Status revision", "Sync", "Operation request", "Operation revision", "Phase", "Started", "Finished", "Refresh", "Health"], body), "`watch.jsonl`")
    for label, title in (("run-change", "the change"), ("run-revert", "its revert"), ("run-promotion", "the promotion")):
        rj = load(d / "ci" / label / "run.json")
        if rj:
            body = [[j["name"], j["started_utc"], j["completed_utc"], seconds(j["started_utc"], j["completed_utc"]), j["conclusion"]] for j in rj["jobs"]]
            what = "promotion workflow" if label == "run-promotion" else "`ci-pipeline`"
            add(f"The jobs of the real {what} run{'' if label == 'run-promotion' else f' that {title} started'} (run {rj['run_id']}, event `{rj['event']}`, conclusion `{rj['conclusion']}`).", table(["Job", "Started (UTC)", "Completed (UTC)", "Seconds", "Conclusion"], body), f"`ci/{label}/run.json`")
        im = load(d / "ci" / label / "images.json")
        if im:
            add(f"The images the build reported for the run of {title}.", table(["Image", "Tag", "State", "Digest"], [[i["name"], i["tag"], i["state"], (i.get("digest") or "-")[:19]] for i in im]), f"`ci/{label}/images.json`")
    if state:
        add("Main (or the base branch of the run) and the cluster: the baseline, the preparation, the promotion, the merge and the end state." if rows and rows[0]["scenario"] == "promotion" else "Main and the cluster: the baseline, the change, the tag commit of the pipeline, the revert and the end state.", table(["What", "Value"], [[k, f"`{v}`"] for k, v in state.items()]), "`state.csv`")
    host = read_csv(d / "host.csv")
    if host:
        add("Memory available and load of the host while the run was in progress.", table(["When", "Time (UTC)", "MemAvailable (MiB)", "Load (1 min)"], [[r["phase"], r["time_utc"], r["mem_available_mib"], r["load1"]] for r in host]), "`host.csv`")
    (d / "tables.md").write_text("\n".join(parts) + "\n")
    print(f"{n} tables written to {d / 'tables.md'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: events_tables.py DIR")
    main(sys.argv[1])
