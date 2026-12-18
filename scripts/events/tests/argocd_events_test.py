#!/usr/bin/env python3
"""Tests of scripts/events/argocd_events.py (spec 009): the collector of the pull scenario, against a fake `gh` that serves canned run, job and commit records, a fake `kubectl` that serves
a canned watch of the Application objects, and canned watch files. No network, no cluster, no GitHub. The commands of the events code are also run together as the harness uses them
(the harness, the clock, the collector, the cluster, the validation) for both pull treatments.

usage: argocd_events_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import events_test as T  # noqa: E402  (the helpers and the fakes of the shared tests)
from events_test import (NEW, RUN, SCRIPTS, EVENTS, cat, deployment, dump, ev, fake_bin, good, pod, touch, write)  # noqa: E402,F401

E = T.E
ARGO = os.path.join(SCRIPTS, "argocd_events.py")
REPO = "triplom/infrastructure-repo-argocd"
C1 = "a" * 40  # the commit that triggered the run (the harness's source change)
C2 = "b" * 40  # the tag commit of the pipeline's bot: the revision ArgoCD must follow
OLD = "9" * 40  # the revision before the change
SINCE = "2026-12-18T10:00:00.000Z"  # change_pushed, the host's clock

FAKE_GH = r"""#!/usr/bin/env bash
# fake gh: serves the records of $FAKE_GH_DIR; logs every call
printf '%s\n' "$*" >>"${FAKE_GH_DIR}/calls.log"
case "$*" in
  *"/runs?"*) cat "${FAKE_GH_DIR}/runs.json" ;;
  *"/jobs?"*) cat "${FAKE_GH_DIR}/jobs.jsonl" ;;
  *"/commits?"*) cat "${FAKE_GH_DIR}/commits.json" ;;
  *"/compare/"*) all="$*"; id="${all##*...}"; id="${id%% *}"; cat "${FAKE_GH_DIR}/compare-${id}.json" ;;
  *) echo "fake gh: unexpected call: $*" >&2; exit 9 ;;
esac
"""
FAKE_KUBECTL = r"""#!/usr/bin/env bash
# fake kubectl: serves the config and the canned watch of $FAKE_KUBECTL_DIR; logs every call
printf '%s\n' "$*" >>"${FAKE_KUBECTL_DIR}/calls.log"
case "$*" in
  *"config view"*) cat "${FAKE_KUBECTL_DIR}/config.json" ;;
  *"get applications"*) cat "${FAKE_KUBECTL_DIR}/watch.json"; if [ -n "${FAKE_KUBECTL_HOLD:-}" ]; then exec sleep "${FAKE_KUBECTL_HOLD}"; fi ;;
  *) echo "fake kubectl: unexpected call: $*" >&2; exit 9 ;;
esac
"""


def job(job_id, name, started, completed, steps, conclusion="success"):
    return {"id": job_id, "name": name, "status": "completed", "conclusion": conclusion, "started_at": started, "completed_at": completed, "run_attempt": 1,
            "steps": [{"name": n, "number": i + 1, "status": "completed", "conclusion": "success", "started_at": s, "completed_at": c} for i, (n, s, c) in enumerate(steps)]}


TAG_STEP = "Commit the dev tags (dev overlays only, serialised, [skip ci])"
TAG_MESSAGE = f"chore: update dev image tags to {C1} sources [skip ci]"


def commit(sha, message, parents=()):
    return {"sha": sha, "commit": {"message": message, "committer": {"date": "2026-12-18T10:03:00Z"}}, "parents": [{"sha": p} for p in parents]}


def github_records(d, run=None, jobs=None, commits=None, compare=None):
    run = run if run is not None else {"workflow_runs": [{"id": 888, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": C1, "event": "push", "created_at": "2026-12-18T10:00:03Z"}]}
    dump(os.path.join(d, "runs.json"), run)
    jobs = jobs if jobs is not None else [
        job(11, "Build images / build-images", "2026-12-18T10:00:05Z", "2026-12-18T10:01:31Z",
            [("Set up job", "2026-12-18T10:00:05Z", "2026-12-18T10:00:07Z"), ("Build, smoke-test and publish", "2026-12-18T10:00:20Z", "2026-12-18T10:01:30Z")]),
        job(12, "Build images / verify-published", "2026-12-18T10:01:32Z", "2026-12-18T10:02:50Z", [("Anonymous pull of every image (empty Docker configuration)", "2026-12-18T10:01:40Z", "2026-12-18T10:02:00Z")]),
        job(13, "Update dev overlays", "2026-12-18T10:02:55Z", "2026-12-18T10:03:01Z", [("Checkout main", "2026-12-18T10:02:56Z", "2026-12-18T10:02:57Z"), (TAG_STEP, "2026-12-18T10:02:58Z", "2026-12-18T10:03:00Z")]),
    ]
    with open(os.path.join(d, "jobs.jsonl"), "w") as f:
        for j in jobs:
            f.write(json.dumps(j) + "\n")
    commits = commits if commits is not None else [commit(C2, TAG_MESSAGE, [C1]), commit(C1, "feat: a source change of app1", [OLD])]
    dump(os.path.join(d, "commits.json"), commits)
    for sha in (C2, "d" * 40):
        dump(os.path.join(d, f"compare-{sha}.json"), compare if compare is not None else {"status": "ahead", "ahead_by": 1, "behind_by": 0})


def app_object(name, rv, sync_revision=None, sync_status="Synced", spec_op=None, op_revision=None, op_phase=None, started=None, finished=None, retry=0, refresh=None, health="Healthy"):
    """A watch event body as kubectl prints it with --output-watch-events (only the fields the collector reads, and a few it must ignore)."""
    meta = {"name": name, "namespace": "argocd", "resourceVersion": str(rv), "annotations": {"argocd.argoproj.io/refresh": refresh} if refresh else {}}
    obj = {"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": meta, "spec": {"project": "apps", "source": {"path": f"apps/{name.rsplit('-', 1)[0]}", "targetRevision": "main"}},
           "status": {"health": {"status": health}, "sync": {"status": sync_status}, "resources": [{"kind": "Deployment", "name": "x"}]}}
    if sync_revision:
        obj["status"]["sync"]["revision"] = sync_revision
    if spec_op:
        obj["operation"] = {"sync": {"revision": spec_op}, "initiatedBy": {"automated": True}}
    if op_phase or op_revision:
        st = {"phase": op_phase or "Running", "message": "m", "retryCount": retry, "operation": {"sync": {"revision": op_revision}}}
        if started:
            st["startedAt"] = started
        if finished:
            st["finishedAt"] = finished
        if op_phase == "Succeeded":
            st["syncResult"] = {"revision": op_revision, "resources": [{"kind": "Deployment", "name": "x"}]}
        obj["status"]["operationState"] = st
    return obj


def watch_doc(kind, obj):
    return json.dumps({"type": kind, "object": obj}, indent=2)


def rec(arrived, app, rv, **kw):
    """A distilled record of the watch file (the format the collector writes)."""
    d = {"arrived": arrived, "type": "MODIFIED", "app": app, "rv": str(rv), "sync_status": "Synced", "sync_revision": None, "spec_operation_revision": None, "op_revision": None, "op_phase": None,
         "op_started": None, "op_finished": None, "retry_count": 0, "refresh": None, "health": "Healthy"}
    d.update(kw)
    return d


def gap(arrived, reason="the watch ended"):
    return {"arrived": arrived, "gap": True, "reason": reason}


def watch_file(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def stream(app="app1-dev", trigger="periodic", first="status", started="2026-12-18T10:03:22Z", finished="2026-12-18T10:03:25Z", phase="Succeeded", more=()):
    """The records of one Application for the change: quiet, then the revision C2 is named (by the status or by the operation request), the operation runs and finishes."""
    rows = [rec("2026-12-18T09:59:30.000Z", app, 100, type="ADDED", sync_revision=OLD)]
    if trigger == "refresh-annotation":
        rows.append(rec("2026-12-18T10:03:20.100Z", app, 101, sync_revision=OLD, refresh="normal"))
    if first == "status":
        rows.append(rec("2026-12-18T10:03:21.400Z", app, 102, sync_revision=C2, sync_status="OutOfSync"))
        rows.append(rec("2026-12-18T10:03:21.600Z", app, 103, sync_revision=C2, sync_status="OutOfSync", spec_operation_revision=C2))
    else:
        rows.append(rec("2026-12-18T10:03:21.400Z", app, 102, sync_revision=OLD, spec_operation_revision=C2))
        rows.append(rec("2026-12-18T10:03:21.700Z", app, 103, sync_revision=C2, sync_status="OutOfSync", spec_operation_revision=C2))
    rows.append(rec("2026-12-18T10:03:22.300Z", app, 104, sync_revision=C2, sync_status="OutOfSync", op_revision=C2, op_phase="Running", op_started=started))
    rows.append(rec("2026-12-18T10:03:25.900Z", app, 105, sync_revision=C2, sync_status="Synced", op_revision=C2, op_phase=phase, op_started=started, op_finished=finished))
    return rows + list(more)


class DistillTest(unittest.TestCase):
    def setUp(self):
        import argocd_events as A
        self.A = A

    def test_the_fields_of_a_watch_event_are_reduced_to_the_ones_the_collector_reads(self):
        obj = app_object("app1-dev", 12, sync_revision=C2, sync_status="OutOfSync", spec_op=C2, op_revision=C2, op_phase="Succeeded", started="2026-12-18T10:03:22Z", finished="2026-12-18T10:03:25Z", retry=2, refresh="normal")
        r = self.A.distill({"type": "MODIFIED", "object": obj}, "2026-12-18T10:03:26.000Z")
        self.assertEqual(r, {"arrived": "2026-12-18T10:03:26.000Z", "type": "MODIFIED", "app": "app1-dev", "rv": "12", "sync_status": "OutOfSync", "sync_revision": C2, "spec_operation_revision": C2,
                             "op_revision": C2, "op_phase": "Succeeded", "op_started": "2026-12-18T10:03:22Z", "op_finished": "2026-12-18T10:03:25Z", "retry_count": 2, "refresh": "normal", "health": "Healthy"})

    def test_what_is_absent_is_none_not_an_error(self):
        r = self.A.distill({"type": "ADDED", "object": app_object("app1-dev", 1)}, "2026-12-18T10:00:00.000Z")
        for k in ("sync_revision", "spec_operation_revision", "op_revision", "op_phase", "op_started", "op_finished", "refresh"):
            self.assertIsNone(r[k], k)

    def test_the_revision_of_the_operation_is_taken_from_the_operation_state_when_it_has_no_result_yet(self):
        r = self.A.distill({"type": "MODIFIED", "object": app_object("app1-dev", 2, op_revision=C2, op_phase="Running", started="2026-12-18T10:03:22Z")}, "2026-12-18T10:03:22.100Z")
        self.assertEqual((r["op_revision"], r["op_phase"]), (C2, "Running"))

    def test_an_object_that_is_not_an_application_is_refused(self):
        with self.assertRaises(ValueError):
            self.A.distill({"type": "ADDED", "object": {"kind": "Pod", "metadata": {"name": "x"}}}, "2026-12-18T10:00:00.000Z")

    def test_the_bookmark_and_error_events_are_not_records(self):
        self.assertIsNone(self.A.distill({"type": "BOOKMARK", "object": {"kind": "Application", "metadata": {"resourceVersion": "9"}}}, "2026-12-18T10:00:00.000Z"))
        with self.assertRaises(ValueError):
            self.A.distill({"type": "ERROR", "object": {"kind": "Status", "message": "too old resource version"}}, "2026-12-18T10:00:00.000Z")

    def test_a_record_names_a_revision_by_its_status_its_operation_request_or_its_operation_state(self):
        for field in ("sync_revision", "spec_operation_revision", "op_revision"):
            self.assertTrue(self.A.names(rec("2026-12-18T10:00:00.000Z", "a", 1, **{field: C2}), C2), field)
        self.assertFalse(self.A.names(rec("2026-12-18T10:00:00.000Z", "a", 1, sync_revision=OLD), C2))
        self.assertFalse(self.A.names(gap("2026-12-18T10:00:00.000Z"), C2))


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.w = os.path.join(self.d, "watch.jsonl")
        self.out = os.path.join(self.d, "e.jsonl")

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_events(self, rows, apps=("app1",), treatment="pull-polling", revision=C2, since=SINCE, extra=()):
        watch_file(self.w, rows)
        args = [sys.executable, ARGO, "events", "--watch", self.w, "--revision", revision, "--since", since, "--file", self.out, "--run-id", RUN, "--scenario", "incremental-change", "--treatment", treatment, "--env", "dev"]
        for a in apps:
            args += ["--app", a]
        return subprocess.run(args + list(extra), capture_output=True, text=True)

    def events(self):
        return {(e["event"], e.get("app")): e for e in (json.loads(line) for line in cat(self.out).splitlines())} if os.path.exists(self.out) else {}

    def test_the_three_events_come_from_the_first_record_that_names_the_revision_and_the_operation(self):
        r = self.run_events(stream())
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(e[("change_detected", None)]["ts"], "2026-12-18T10:03:21.400Z")
        self.assertEqual(e[("apply_started", None)]["ts"], "2026-12-18T10:03:22.000Z")
        self.assertEqual(e[("apply_finished", "app1")]["ts"], "2026-12-18T10:03:25.000Z")
        for k in (("change_detected", None), ("apply_started", None), ("apply_finished", "app1")):
            self.assertEqual((e[k]["clock"], e[k]["source"], e[k]["treatment"], e[k]["env"]), ("local", "argocd-api", "pull-polling", "dev"), k)
        self.assertEqual(len(e), 3)

    def test_the_operation_request_can_be_the_first_record_that_names_the_revision(self):
        r = self.run_events(stream(first="operation"))
        self.assertEqual(r.returncode, 0, r.stderr)
        d = self.events()[("change_detected", None)]
        self.assertEqual(d["ts"], "2026-12-18T10:03:21.400Z")
        self.assertEqual(d["detail"]["named_by"], "operation-request")

    def test_the_status_can_be_the_first_record_that_names_the_revision(self):
        self.run_events(stream(first="status"))
        self.assertEqual(self.events()[("change_detected", None)]["detail"]["named_by"], "status")

    def test_the_trigger_is_periodic_without_a_refresh_request_and_the_annotation_with_one(self):
        self.run_events(stream(trigger="periodic"))
        self.assertEqual(self.events()[("change_detected", None)]["detail"]["trigger"], "periodic")
        os.remove(self.out)
        self.run_events(stream(trigger="refresh-annotation"))
        self.assertEqual(self.events()[("change_detected", None)]["detail"]["trigger"], "refresh-annotation")

    def test_a_refresh_request_from_before_the_change_does_not_make_it_a_webhook_detection(self):
        rows = [rec("2026-12-18T09:00:00.000Z", "app1-dev", 90, sync_revision=OLD, refresh="hard")] + stream()
        self.run_events(rows)
        self.assertEqual(self.events()[("change_detected", None)]["detail"]["trigger"], "periodic")

    def test_the_detail_names_the_application_the_record_the_revision_and_the_attempts(self):
        self.run_events(stream())
        d = self.events()[("change_detected", None)]["detail"]
        self.assertEqual((d["app"], d["rv"], d["revision"]), ("app1-dev", "102", C2))
        self.assertEqual(self.events()[("apply_finished", "app1")]["detail"], {"app": "app1-dev", "revision": C2, "phase": "Succeeded", "attempts": 1, "started": "2026-12-18T10:03:22Z"})

    def test_a_retry_is_recorded_as_attempts(self):
        rows = stream()
        rows[-1]["retry_count"] = 2
        self.run_events(rows)
        self.assertEqual(self.events()[("apply_finished", "app1")]["detail"]["attempts"], 3)

    def test_with_several_applications_the_earliest_detection_and_start_and_one_finish_per_application(self):
        a2 = [dict(r, app="app2-dev") for r in stream(started="2026-12-18T10:03:23Z", finished="2026-12-18T10:03:27Z")]
        for r in a2:
            if not r.get("gap"):
                r["arrived"] = r["arrived"].replace("10:03:21.4", "10:03:21.9")
        self.run_events(stream() + a2, apps=("app1", "app2"))
        e = self.events()
        self.assertEqual(e[("change_detected", None)]["ts"], "2026-12-18T10:03:21.400Z")
        self.assertEqual(e[("apply_started", None)]["ts"], "2026-12-18T10:03:22.000Z")
        self.assertEqual(e[("apply_finished", "app1")]["ts"], "2026-12-18T10:03:25.000Z")
        self.assertEqual(e[("apply_finished", "app2")]["ts"], "2026-12-18T10:03:27.000Z")

    def test_applications_that_are_not_in_the_change_are_ignored(self):
        other = [rec("2026-12-18T10:03:00.000Z", "platform-dev", 7, sync_revision=C2, sync_status="OutOfSync")]
        self.run_events(other + stream())
        self.assertEqual(self.events()[("change_detected", None)]["ts"], "2026-12-18T10:03:21.400Z")

    def test_the_application_is_found_by_its_name_with_the_environment(self):
        r = self.run_events(stream(app="app1-qa"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("app1-dev", r.stderr)

    def test_an_application_with_no_record_that_names_the_revision_is_an_error_naming_it(self):
        r = self.run_events(stream(), apps=("app1", "app2"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("app2-dev", r.stderr)
        self.assertEqual(self.events(), {})

    def test_an_operation_of_another_revision_is_not_taken_for_the_change(self):
        rows = [r for r in stream() if r.get("op_revision") is None]
        rows.append(rec("2026-12-18T10:03:25.900Z", "app1-dev", 105, sync_revision=C2, op_revision=OLD, op_phase="Succeeded", op_started="2026-12-18T10:03:22Z", op_finished="2026-12-18T10:03:25Z"))
        r = self.run_events(rows)
        self.assertEqual(r.returncode, 1)
        self.assertIn("operation", r.stderr)
        self.assertEqual(self.events(), {})

    def test_an_operation_that_did_not_succeed_is_an_error_saying_which_phase(self):
        for phase in ("Failed", "Error", "Terminating"):
            r = self.run_events(stream(phase=phase))
            self.assertEqual(r.returncode, 1, phase)
            self.assertIn(phase, r.stderr)
            self.assertEqual(self.events(), {})

    def test_an_operation_that_is_still_running_is_an_error(self):
        r = self.run_events(stream(phase="Running"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("not finished", r.stderr)

    def test_an_operation_without_its_times_is_an_error(self):
        for k in ("op_started", "op_finished"):
            rows = stream()
            rows[-1][k] = None
            self.assertEqual(self.run_events(rows).returncode, 1, k)

    def test_a_gap_before_the_first_record_that_names_the_revision_is_refused(self):
        rows = stream()
        rows.insert(2, gap("2026-12-18T10:02:00.000Z"))
        r = self.run_events(rows)
        self.assertEqual(r.returncode, 1)
        self.assertIn("gap", r.stderr)
        self.assertEqual(self.events(), {})

    def test_a_gap_before_the_change_or_after_the_detection_is_harmless(self):
        rows = stream()
        rows.insert(1, gap("2026-12-17T08:00:00.000Z"))
        rows.append(gap("2026-12-18T10:09:00.000Z"))
        self.assertEqual(self.run_events(rows).returncode, 0)

    def test_a_watch_that_started_after_the_change_is_refused(self):
        rows = [r for r in stream() if r["rv"] != "100"]
        r = self.run_events(rows)
        self.assertEqual(r.returncode, 1)
        self.assertIn("started after", r.stderr)

    def test_the_file_is_not_touched_when_an_event_cannot_be_written(self):
        self.run_events(stream(phase="Failed"))
        self.assertFalse(os.path.exists(self.out))

    def test_a_malformed_watch_line_is_an_error(self):
        touch(self.w, "{not json}\n")
        r = subprocess.run([sys.executable, ARGO, "events", "--watch", self.w, "--revision", C2, "--since", SINCE, "--file", self.out, "--run-id", RUN, "--scenario", "s", "--treatment", "pull-polling",
                            "--app", "app1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)

    def test_an_unknown_treatment_is_refused(self):
        r = self.run_events(stream(), treatment="push")
        self.assertNotEqual(r.returncode, 0)

    def test_the_revision_must_be_a_full_sha(self):
        r = self.run_events(stream(), revision="abc1234")
        self.assertEqual(r.returncode, 2)


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.kdir = os.path.join(self.d, "k")
        os.makedirs(self.kdir)
        fake_bin(self.d, "kubectl", FAKE_KUBECTL)
        dump(os.path.join(self.kdir, "config.json"), {"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://127.0.0.1:41999"}}]})
        touch(os.path.join(self.d, "dev.kubeconfig"), "x")
        docs = [watch_doc("ADDED", app_object("app1-dev", 100, sync_revision=OLD)), watch_doc("MODIFIED", app_object("app1-dev", 101, sync_revision=C2, sync_status="OutOfSync", spec_op=C2)),
                watch_doc("BOOKMARK", {"kind": "Application", "metadata": {"resourceVersion": "102"}}), watch_doc("MODIFIED", app_object("app1-dev", 103, sync_revision=C2, op_revision=C2, op_phase="Running", started="2026-12-18T10:03:22Z"))]
        touch(os.path.join(self.kdir, "watch.json"), "\n".join(docs) + "\n")
        self.out = os.path.join(self.d, "watch.jsonl")

    def tearDown(self):
        shutil.rmtree(self.d)

    def env(self, **kw):
        return dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_KUBECTL_DIR=self.kdir, **kw)

    def watch(self, *extra, env=None, kubeconfig=None):
        return subprocess.run([sys.executable, ARGO, "watch", "--kubeconfig", kubeconfig or os.path.join(self.d, "dev.kubeconfig"), "--env", "dev", "--out", self.out, "--max-restarts", "0", *extra],
                              capture_output=True, text=True, env=env or self.env(), timeout=60)

    def records(self):
        return [json.loads(line) for line in cat(self.out).splitlines()] if os.path.exists(self.out) else []

    def test_every_event_of_the_stream_is_a_record_with_its_arrival_in_milliseconds(self):
        r = self.watch()
        rows = [x for x in self.records() if not x.get("gap")]
        self.assertEqual([x["rv"] for x in rows], ["100", "101", "103"], r.stderr)
        self.assertEqual([x["type"] for x in rows], ["ADDED", "MODIFIED", "MODIFIED"])
        self.assertTrue(all(E.TS_RE.match(x["arrived"]) for x in rows))
        self.assertEqual(rows[1]["spec_operation_revision"], C2)
        self.assertEqual(rows[2]["op_phase"], "Running")

    def test_the_stream_that_ends_by_itself_is_a_gap_and_an_error(self):
        r = self.watch()
        self.assertEqual(r.returncode, 1)
        self.assertTrue(self.records()[-1].get("gap"))
        self.assertIn("ended", r.stderr)

    def test_a_stopped_watch_exits_cleanly_with_the_records_written(self):
        p = subprocess.Popen([sys.executable, ARGO, "watch", "--kubeconfig", os.path.join(self.d, "dev.kubeconfig"), "--env", "dev", "--out", self.out], env=self.env(FAKE_KUBECTL_HOLD="60"),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 20
        while time.time() < deadline and len([x for x in self.records() if not x.get("gap")]) < 3:
            time.sleep(0.1)
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(len([x for x in self.records() if not x.get("gap")]), 3)
        self.assertFalse(any(x.get("gap") for x in self.records()))

    def test_only_the_applications_are_asked_for_and_only_through_the_named_kubeconfig(self):
        self.watch()
        calls = [line for line in cat(os.path.join(self.kdir, "calls.log")).splitlines() if "get applications" in line]
        self.assertEqual(len(calls), 1)
        self.assertIn("--kubeconfig", calls[0])
        self.assertIn("dev.kubeconfig", calls[0])
        self.assertIn("--output-watch-events", calls[0])
        self.assertIn("-n argocd", calls[0])

    def test_a_cluster_that_is_not_loopback_is_refused_before_anything_is_watched(self):
        dump(os.path.join(self.kdir, "config.json"), {"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://10.1.2.3:6443"}}]})
        r = self.watch()
        self.assertEqual(r.returncode, 2)
        self.assertFalse(any("get applications" in line for line in cat(os.path.join(self.kdir, "calls.log")).splitlines()))
        self.assertEqual(self.records(), [])

    def test_a_kubeconfig_of_another_cluster_is_refused(self):
        dump(os.path.join(self.kdir, "config.json"), {"clusters": [{"name": "kind-qa-cluster", "cluster": {"server": "https://127.0.0.1:41999"}}]})
        self.assertEqual(self.watch().returncode, 2)

    def test_an_error_event_of_the_stream_is_a_gap_and_an_error(self):
        touch(os.path.join(self.kdir, "watch.json"), watch_doc("ERROR", {"kind": "Status", "message": "too old resource version"}) + "\n")
        r = self.watch()
        self.assertEqual(r.returncode, 1)
        self.assertIn("too old", r.stderr)

    def test_the_output_of_the_watch_is_what_the_events_command_reads(self):
        docs = [watch_doc("ADDED", app_object("app1-dev", 100, sync_revision=OLD)), watch_doc("MODIFIED", app_object("app1-dev", 101, sync_revision=C2, sync_status="OutOfSync")),
                watch_doc("MODIFIED", app_object("app1-dev", 102, sync_revision=C2, op_revision=C2, op_phase="Succeeded", started="2026-12-18T10:03:22Z", finished="2026-12-18T10:03:25Z"))]
        touch(os.path.join(self.kdir, "watch.json"), "\n".join(docs) + "\n")
        self.watch()
        since = E.fmt_ts(E.datetime.datetime.fromtimestamp(E.parse_ts(self.records()[0]["arrived"]) + 3600, E.datetime.timezone.utc))
        r = subprocess.run([sys.executable, ARGO, "events", "--watch", self.out, "--revision", C2, "--since", since, "--file", os.path.join(self.d, "e.jsonl"), "--run-id", RUN, "--scenario", "s",
                            "--treatment", "pull-polling", "--app", "app1"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("change_detected", cat(os.path.join(self.d, "e.jsonl")))


class GithubTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_bin(self.d, "gh", FAKE_GH)
        github_records(self.d)
        self.out = os.path.join(self.d, "e.jsonl")

    def tearDown(self):
        shutil.rmtree(self.d)

    def collect(self, *extra, treatment="pull-polling"):
        env = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.d)
        return subprocess.run([sys.executable, ARGO, "github", "--repo", REPO, "--commit", C1, "--file", self.out, "--run-id", RUN, "--scenario", "incremental-change", "--treatment", treatment, *extra],
                              capture_output=True, text=True, env=env)

    def events(self):
        return {e["event"]: e for e in (json.loads(line) for line in cat(self.out).splitlines())} if os.path.exists(self.out) else {}

    def test_the_events_come_from_the_jobs_and_the_steps(self):
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(e["build_started"]["ts"], "2026-12-18T10:00:05.000Z")
        self.assertEqual(e["image_pushed"]["ts"], "2026-12-18T10:01:30.000Z")
        self.assertEqual(e["manifest_committed"]["ts"], "2026-12-18T10:03:00.000Z")
        self.assertEqual(sorted(e), ["build_started", "image_pushed", "manifest_committed"])
        self.assertTrue(all((x["clock"], x["source"], x["treatment"], x["env"]) == ("github", "github-api", "pull-polling", "dev") for x in e.values()))

    def test_the_tag_commit_is_found_by_its_message_and_named_in_the_detail(self):
        self.collect()
        d = self.events()["manifest_committed"]["detail"]
        self.assertEqual(d["tag_commit"], C2)
        self.assertEqual((d["run"], d["job"]), (888, "Update dev overlays"))
        self.assertTrue(d["step"].startswith("Commit the dev tags"))

    def test_the_tag_commit_is_printed_for_the_harness(self):
        r = self.collect()
        self.assertIn(f"tag_commit={C2}", r.stdout)

    def test_the_workflow_asked_for_is_the_pull_pipeline(self):
        self.collect()
        self.assertIn("workflows/ci-pipeline.yaml/runs", cat(os.path.join(self.d, "calls.log")))

    def test_the_detail_of_the_first_two_events_names_the_run_the_job_and_the_step(self):
        self.collect()
        d = self.events()["image_pushed"]["detail"]
        self.assertEqual((d["run"], d["attempt"], d["job"], d["step"]), (888, 1, "Build images / build-images", "Build, smoke-test and publish"))

    def test_a_tag_commit_that_does_not_descend_from_the_commit_is_refused(self):
        github_records(self.d, compare={"status": "diverged", "ahead_by": 1, "behind_by": 1})
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("descend", r.stderr)
        self.assertEqual(self.events(), {})

    def test_no_tag_commit_is_an_error(self):
        github_records(self.d, commits=[commit(C1, "feat: a source change of app1", [OLD])])
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("tag commit", r.stderr)

    def test_two_tag_commits_for_the_same_run_are_an_error(self):
        github_records(self.d, commits=[commit("d" * 40, TAG_MESSAGE, [C2]), commit(C2, TAG_MESSAGE, [C1]), commit(C1, "feat", [OLD])])
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("more than one", r.stderr)

    def test_the_message_of_another_commit_is_not_a_tag_commit(self):
        other = commit(C2, "chore: update dev image tags to " + "e" * 40 + " sources [skip ci]", [C1])
        github_records(self.d, commits=[other, commit(C1, "feat", [OLD])])
        self.assertEqual(self.collect().returncode, 1)

    def test_no_run_for_the_commit_is_an_error(self):
        github_records(self.d, run={"workflow_runs": []})
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no run", r.stderr)

    def test_two_runs_for_the_commit_are_an_error(self):
        run = {"workflow_runs": [{"id": 1, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": C1}, {"id": 2, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": C1}]}
        github_records(self.d, run=run)
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("more than one", r.stderr)

    def test_a_run_that_did_not_succeed_is_an_error_and_nothing_is_written(self):
        for status, conclusion in (("completed", "failure"), ("completed", "cancelled"), ("in_progress", None)):
            github_records(self.d, run={"workflow_runs": [{"id": 888, "run_attempt": 1, "status": status, "conclusion": conclusion, "head_sha": C1, "created_at": "2026-12-18T10:00:03Z"}]})
            r = self.collect()
            self.assertEqual(r.returncode, 1, (status, conclusion))
            self.assertEqual(self.events(), {})

    def test_a_missing_job_is_an_error_naming_it(self):
        original = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        for gone in ("Build images / build-images", "Update dev overlays"):
            github_records(self.d, jobs=[j for j in original if j["name"] != gone])
            r = self.collect()
            self.assertEqual(r.returncode, 1, gone)
            self.assertIn(gone, r.stderr)

    def test_a_missing_step_or_time_is_an_error(self):
        original = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        for n, j in enumerate(original):
            if j["name"] == "Update dev overlays":
                broken = json.loads(json.dumps(original))
                broken[n]["steps"] = [s for s in broken[n]["steps"] if not s["name"].startswith("Commit the dev tags")]
                github_records(self.d, jobs=broken)
                self.assertEqual(self.collect().returncode, 1)
                broken = json.loads(json.dumps(original))
                broken[n]["steps"][1]["completed_at"] = None
                github_records(self.d, jobs=broken)
                r = self.collect()
                self.assertEqual(r.returncode, 1)
                self.assertIn("no completed_at", r.stderr)

    def test_the_latest_attempt_of_a_rerun_is_read(self):
        github_records(self.d, run={"workflow_runs": [{"id": 888, "run_attempt": 2, "status": "completed", "conclusion": "success", "head_sha": C1, "created_at": "2026-12-18T10:00:03Z"}]})
        self.collect()
        self.assertIn("attempts/2/jobs", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.events()["image_pushed"]["detail"]["attempt"], 2)


class TogetherTest(unittest.TestCase):
    """The commands of the events code as the harness uses them: the harness's events, the clock, the pipeline's records, ArgoCD's watch, the pods; then the validation."""

    def sequence(self, treatment, trigger):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        out = os.path.join(d, "events.jsonl")
        fake_bin(d, "gh", FAKE_GH)
        github_records(d)
        env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=d, FAKE_KUBECTL_DIR=d)
        base = ["--file", out, "--run-id", RUN, "--scenario", "incremental-change", "--treatment", treatment]
        steps = [
            [sys.executable, EVENTS, "emit", *base, "--event", "clock_offset", "--source", "harness", "--ts", "2026-12-18T10:00:00.500Z", "--detail", json.dumps({"lo_ms": 300, "hi_ms": 700, "samples": 20, "method": "date-header"})],
            [sys.executable, EVENTS, "emit", *base, "--event", "change_pushed", "--source", "harness", "--ts", SINCE, "--env", "dev"],
            [sys.executable, ARGO, "github", "--repo", REPO, "--commit", C1, *base],
        ]
        watch = os.path.join(d, "watch.jsonl")
        watch_file(watch, stream(trigger=trigger))
        steps.append([sys.executable, ARGO, "events", "--watch", watch, "--revision", C2, "--since", SINCE, *base, "--app", "app1"])
        for s in steps:
            r = subprocess.run(s, capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, (s[1:3], r.stderr))
        # the pods: the cluster reader of the shared code (the same call as in the push scenario)
        fake_bin(d, "kubectl", T.FAKE_KUBECTL)
        dump(os.path.join(d, "config.json"), {"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://127.0.0.1:41999"}}]})
        dump(os.path.join(d, "deployments-app1-dev.json"), {"items": [deployment("app1")]})
        dump(os.path.join(d, "pods-app1-dev.json"), {"items": [pod("app1-x", NEW, "2026-12-18T10:03:30Z"), pod("app1-y", NEW, "2026-12-18T10:03:29Z")]})
        touch(os.path.join(d, "kc"), "x")
        r = subprocess.run([sys.executable, EVENTS, "cluster", "--kubeconfig", os.path.join(d, "kc"), "--env", "dev", "--app", "app1", "--expect-image", NEW, *base], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return out

    def test_both_treatments_give_a_complete_valid_sequence(self):
        for treatment, trigger in (("pull-polling", "periodic"), ("pull-webhook", "refresh-annotation")):
            out = self.sequence(treatment, trigger)
            self.assertEqual(E.validate_file(out, complete=True), [], treatment)
            r = subprocess.run([sys.executable, EVENTS, "validate", out, "--complete"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_intervals_of_the_chain_are_computed_with_their_uncertainty(self):
        out = self.sequence("pull-polling", "periodic")
        r = subprocess.run([sys.executable, EVENTS, "intervals", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("manifest_committed->change_detected", r.stdout)
        self.assertIn("change_pushed->all_ready", r.stdout)


DEFECTS = [
    ("a record that names the revision only by its status", "argocd_events.py", 'or r.get("spec_operation_revision") == revision or r.get("op_revision") == revision', ""),
    ("the first record is the last one that names the revision", "argocd_events.py", "first = named[0]", "first = named[-1]"),
    ("a refresh request from before the change counts", "argocd_events.py", 'r.get("refresh") and since <= r["arrived"] <= first["arrived"]', 'r.get("refresh") and r["arrived"] <= first["arrived"]'),
    ("a gap before the detection is accepted", "argocd_events.py", 'if g["arrived"] >= since and g["arrived"] <= first["arrived"]:', "if False:"),
    ("a watch that started after the change is accepted", "argocd_events.py", 'if mine[0]["arrived"] > since:', "if False:"),
    ("an operation that did not succeed is accepted", "argocd_events.py", 'if last["op_phase"] != "Succeeded":', "if False:"),
    ("an operation that is still running is accepted", "argocd_events.py", 'if last["op_phase"] == "Running":', "if False:"),
    ("an operation of another revision is taken", "argocd_events.py", 'ops = [r for r in mine if r.get("op_revision") == revision]', "ops = [r for r in mine if r.get(\"op_revision\")]"),
    ("apply_started is the latest start", "argocd_events.py", "started = min(", "started = max("),
    ("apply_finished is the arrival of the record", "argocd_events.py", 'E.from_github_ts(last["op_finished"])', 'last["arrived"]'),
    ("the attempts ignore the retry count", "argocd_events.py", 'last["retry_count"] + 1', "1"),
    ("an application that is not in the change is read", "argocd_events.py", 'mine = [r for r in rows if not r.get("gap") and r.get("app") == name]', 'mine = [r for r in rows if not r.get("gap")]'),
    ("a bookmark is a record", "argocd_events.py", 'if kind == "BOOKMARK":\n        return None', "if kind == 'BOOKMARK':\n        pass"),
    ("an error event of the stream is ignored", "argocd_events.py", 'if kind == "ERROR":', "if False:"),
    ("a cluster that is not loopback is watched", "argocd_events.py", "E.check_kubeconfig(a.kubeconfig, a.env)", "pass"),
    ("the watch does not ask for the watch events", "argocd_events.py", '"--output-watch-events", ', ""),
    ("a stream that ended is not a gap", "argocd_events.py", 'write_record(f, {"arrived": E.now_ts(), "gap": True, "reason": reason})', "pass"),
    ("two tag commits are accepted", "argocd_events.py", "if len(tags) > 1:", "if False:"),
    ("a tag commit that does not descend from the commit is accepted", "argocd_events.py", 'if cmp.get("status") != "ahead":', "if False:"),
    ("the message of any commit is a tag commit", "argocd_events.py", 'tag_message = f"chore: update dev image tags to {commit} sources [skip ci]"', 'tag_message = ""'),
    ("a run that did not succeed is read", "argocd_events.py", 'if run.get("status") != "completed" or run.get("conclusion") != "success":', "if False:"),
    ("two runs of a commit are accepted", "argocd_events.py", "if len(runs) > 1:", "if False:"),
    ("the first attempt of a rerun is read", "argocd_events.py", 'attempt = run.get("run_attempt", 1)', "attempt = 1"),
    ("any step is taken for the named one", "argocd_events.py", 's["name"].startswith(step_prefix)', "True"),
    ("a job without times is accepted", "argocd_events.py", "if not job.get(k) or not step.get(k):", "if False:"),
    ("the revision is not required to be a full sha", "argocd_events.py", "SHA_RE.match(a.revision)", "True"),
]


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(T.run_self_test(DEFECTS, os.path.abspath(__file__), ("events.py", "argocd_events.py")))
    if "--report" in sys.argv:
        T.report(sys.argv[sys.argv.index("--report") + 1], sys.modules[__name__])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
