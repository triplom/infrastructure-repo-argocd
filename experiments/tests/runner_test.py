#!/usr/bin/env python3
"""Tests of the experiment runner (spec 013a): the classification of a result, the guards, the Git stimulus and its revert against a local bare repository, the observation, the call
sequence of each driver against a fake command runner, and the scenario `incremental-change` end to end against a fake world (a local origin, a fake pipeline, a fake treatment) including
every failure path that must end in the abort phase. No network, no cluster, no GitHub.

usage: runner_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ROOT = os.environ.get("XP_ROOT", os.path.join(SRC_ROOT, "experiments"))
sys.path.insert(0, ROOT)
import cell_tables  # noqa: E402
import matrix_tables  # noqa: E402
from xp import core, drivers, gitops, observe, results, scenarios  # noqa: E402
from xp.core import Clock, Ctx, Out, Refused  # noqa: E402

E = core.E
BASE_TAG = "sha-1111111"
NEW_TAG = "sha-2222222"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def cat(path):
    with open(path) as f:
        return f.read()


def read_json(path):
    with open(path) as f:
        return json.load(f)


def read_rows(path):
    return [json.loads(line) for line in cat(path).splitlines()]


class FakeClock(Clock):
    def __init__(self):
        self.t = 1_800_000_000.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def utc_ms(self):
        return E.fmt_ts(__import__("datetime").datetime.fromtimestamp(self.t, __import__("datetime").timezone.utc))

    def ts(self, delta):
        return E.fmt_ts(__import__("datetime").datetime.fromtimestamp(self.t + delta, __import__("datetime").timezone.utc))


class FakeProc:
    def __init__(self):
        self.stopped = 0

    def stop(self):
        self.stopped += 1
        return 0


class FakeSh:
    """Records every call; `routes` are functions (args, cwd, env) -> Out or None; the first that answers wins; the default answer is success with no output."""

    def __init__(self, routes=()):
        self.calls, self.routes, self.spawned = [], list(routes), []

    def run(self, args, cwd=None, env=None, timeout=None, stdin=None):
        self.calls.append((list(args), cwd, env))
        for r in self.routes:
            out = r(list(args), cwd, env)
            if out is not None:
                return out
        return Out(0, "", "")

    def spawn(self, args, out_path, err_path, cwd=None, env=None):
        self.calls.append((list(args), cwd, env))
        p = FakeProc()
        self.spawned.append(p)
        return p

    def seen(self, *parts):
        """The calls whose arguments contain every part (as a substring of the joined command)."""
        return [c for c in self.calls if all(p in " ".join(c[0]) for p in parts)]

    def index(self, *parts):
        for i, c in enumerate(self.calls):
            if all(p in " ".join(c[0]) for p in parts):
                return i
        return -1


def numbers(mem=8000, load=0.5):
    return lambda: (mem, load)


def make_ctx(tmp, sh=None, treatment="pull-polling", mem=8000, load=0.5, keep=False, push_repo=""):
    evid, work = os.path.join(tmp, "evid"), os.path.join(tmp, "work")
    os.makedirs(os.path.join(evid, "ci"), exist_ok=True)
    os.makedirs(os.path.join(work, "kube"), exist_ok=True)
    ctx = Ctx(sh or FakeSh(), FakeClock(), treatment, "incremental-change", evid, work, os.path.join(tmp, "repo"), push_repo, "run-1", keep=keep, numbers=numbers(mem, load), out=lambda *_: None)
    write(ctx.path("checks.tsv"), "step\tcheck\tresult\n")
    write(ctx.path("host.csv"), "phase,time_utc,mem_available_mib,load1\n")
    return ctx


class ResultTests(unittest.TestCase):
    def r(self, **kw):
        base = dict(reported="success", reached=True, unchanged=False, service_kept=True, manual_actions=[], files_touched=1, lines_changed=2, notes=[])
        base.update(kw)
        return base

    def test_converged(self):
        self.assertEqual(results.classify(self.r()), "converged")

    def test_reached_after_a_manual_action_needs_action(self):
        self.assertEqual(results.classify(self.r(manual_actions=[{"action": "dispatch", "ts": "x"}])), "needs-action")

    def test_success_reported_but_not_reached_is_false_success(self):
        self.assertEqual(results.classify(self.r(reached=False)), "false-success")

    def test_failure_reported_unchanged_and_service_kept_is_contained(self):
        self.assertEqual(results.classify(self.r(reached=False, reported="failure", unchanged=True)), "contained")

    def test_failure_reported_and_changed_is_degraded(self):
        self.assertEqual(results.classify(self.r(reached=False, reported="failure", unchanged=False)), "degraded")

    def test_failure_reported_unchanged_but_service_lost_is_degraded(self):
        self.assertEqual(results.classify(self.r(reached=False, reported="failure", unchanged=True, service_kept=False)), "degraded")

    def test_failure_reported_unchanged_service_not_observed_is_degraded(self):
        self.assertEqual(results.classify(self.r(reached=False, reported="failure", unchanged=True, service_kept=None)), "degraded")

    def test_nothing_reported_and_not_reached_needs_action(self):
        self.assertEqual(results.classify(self.r(reached=False, reported="none")), "needs-action")

    def test_a_malformed_result_is_refused(self):
        for bad in (self.r(reported="maybe"), self.r(reached="yes"), self.r(files_touched=-1), self.r(manual_actions=["x"]), self.r(notes="x")):
            with self.assertRaises(ValueError):
                results.classify(bad)
        missing = self.r()
        del missing["reached"]
        self.assertIn("the field 'reached' is missing", results.problems(missing))
        self.assertTrue(any("not in the schema" in p for p in results.problems(dict(self.r(), extra=1))))

    def test_make_writes_the_class_and_the_file_reads_back(self):
        r = results.make("run-1", "incremental-change", "push", "success", True, False, True, [], 1, 2)
        self.assertEqual(r["class"], "converged")
        with tempfile.TemporaryDirectory() as d:
            results.write(os.path.join(d, "result.json"), r)
            self.assertEqual(read_json(os.path.join(d, "result.json")), r)


class CoreTests(unittest.TestCase):
    def test_wait_until_succeeds_at_once_and_after_some_time(self):
        c = FakeClock()
        self.assertTrue(core.wait_until(c, 10, lambda: True))
        self.assertEqual(c.t, 1_800_000_000.0)
        state = {"n": 0}

        def third():
            state["n"] += 1
            return state["n"] >= 3

        self.assertTrue(core.wait_until(c, 60, third, interval=5))
        self.assertEqual(c.t, 1_800_000_010.0)

    def test_wait_until_gives_up_at_the_limit_and_treats_an_error_as_not_yet(self):
        c = FakeClock()

        def boom():
            raise RuntimeError("not yet")

        self.assertFalse(core.wait_until(c, 20, boom, interval=5))
        self.assertGreaterEqual(c.t - 1_800_000_000.0, 20)

    def test_the_host_is_quiet_only_with_memory_and_a_low_load(self):
        self.assertTrue(core.host_quiet(numbers(5500, 3.9)))
        self.assertFalse(core.host_quiet(numbers(5499, 0.1)))
        self.assertFalse(core.host_quiet(numbers(9000, 4.0)))

    def test_a_kubeconfig_is_accepted_only_when_every_server_is_loopback(self):
        with tempfile.TemporaryDirectory() as d:
            ok = os.path.join(d, "ok")
            write(ok, "clusters:\n- cluster:\n    server: https://127.0.0.1:41234\n  name: kind-dev-cluster\n")
            self.assertEqual(core.loopback_kubeconfig(ok), "https://127.0.0.1:41234")
            remote = os.path.join(d, "remote")
            write(remote, "clusters:\n- cluster:\n    server: https://10.0.0.5:6443\n")
            with self.assertRaises(Refused):
                core.loopback_kubeconfig(remote)
            mixed = os.path.join(d, "mixed")
            write(mixed, "clusters:\n- cluster:\n    server: https://127.0.0.1:1\n- cluster:\n    server: https://example.com:443\n")
            with self.assertRaises(Refused):
                core.loopback_kubeconfig(mixed)
            none = os.path.join(d, "none")
            write(none, "clusters: []\n")
            with self.assertRaises(Refused):
                core.loopback_kubeconfig(none)
            with self.assertRaises(Refused):
                core.loopback_kubeconfig(os.path.join(d, "absent"))

    def test_clean_tree_is_the_absence_of_modified_tracked_files(self):
        self.assertTrue(core.clean_tree(FakeSh([lambda a, c, e: Out(0, "", "")]), "/x"))
        self.assertFalse(core.clean_tree(FakeSh([lambda a, c, e: Out(0, " M file\n", "")]), "/x"))
        self.assertFalse(core.clean_tree(FakeSh([lambda a, c, e: Out(128, "", "not a repository")]), "/x"))

    def test_checks_are_counted_written_and_an_exception_is_a_failed_check(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d)
            ctx.step("1. a step")
            self.assertTrue(ctx.check("true value", True))
            self.assertTrue(ctx.check("true callable", lambda: 1))
            self.assertFalse(ctx.check("false value", False))

            def boom():
                raise ValueError("no")

            self.assertFalse(ctx.check("raises", boom))
            self.assertEqual((ctx.checks, ctx.failed), (4, 2))
            rows = [line.split("\t") for line in cat(ctx.path("checks.tsv")).splitlines()[1:]]
            self.assertEqual([r[2] for r in rows], ["ok", "ok", "FAIL", "FAIL"])
            self.assertEqual({r[0] for r in rows}, {"1. a step"})

    def test_the_state_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d)
            ctx.save(BASE_SHA="abc", CHANGE_SHA="def")
            again = make_ctx(d)
            self.assertEqual(again.load_state(), {"BASE_SHA": "abc", "CHANGE_SHA": "def"})

    def test_host_rows_carry_the_memory_and_the_load(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d, mem=6000, load=1.25)
            ctx.host_row("before")
            self.assertTrue(cat(ctx.path("host.csv")).splitlines()[1].endswith(",6000,1.25"))

    def test_the_kubeconfig_of_a_run_is_a_file_of_the_work_directory(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d)
            self.assertTrue(ctx.kubeconfig.startswith(ctx.work))
            self.assertNotIn(os.path.expanduser("~/.kube"), ctx.kubeconfig)

    def test_kubectl_always_names_the_explicit_kubeconfig(self):
        with tempfile.TemporaryDirectory() as d:
            sh = FakeSh()
            ctx = make_ctx(d, sh)
            ctx.kubectl("get", "pods")
            args = sh.calls[0][0]
            self.assertEqual(args[:3], ["kubectl", "--kubeconfig", ctx.kubeconfig])


def git(*args, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="seed", GIT_AUTHOR_EMAIL="seed@example.invalid", GIT_COMMITTER_NAME="seed", GIT_COMMITTER_EMAIL="seed@example.invalid", GIT_CONFIG_GLOBAL="/dev/null")
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


class Origin:
    """A local bare repository as `origin` with the layout the scenario needs, and a way to make the commits of the pipeline's bot."""

    def __init__(self, tmp):
        self.bare = os.path.join(tmp, "origin.git")
        self.seed = os.path.join(tmp, "seed")
        git("init", "-q", "--bare", "-b", "main", self.bare)
        git("clone", "-q", self.bare, self.seed)
        write(os.path.join(self.seed, "src", "app1", "app.py"), "print('app1')\n")
        write(os.path.join(self.seed, "src", "app2", "app.py"), "print('app2')\n")
        self.set_tag(BASE_TAG, "seed")

    def set_tag(self, tag, message):
        write(os.path.join(self.seed, "apps", "app1", "overlays", "dev", "kustomization.yaml"), f"images:\n  - name: ghcr.io/triplom/app1\n    newTag: {tag}\n")
        git("add", "-A", cwd=self.seed)
        git("commit", "-q", "-m", message, cwd=self.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.seed)

    def bot(self, tag, message="chore: update dev image tags"):
        git("pull", "-q", "--rebase", "origin", "main", cwd=self.seed)
        self.set_tag(tag, message)

    def head(self):
        return git("rev-parse", "main", cwd=self.bare)


class GitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = Origin(self.tmp)
        self.work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "clone"))
        self.work.env.update({"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.work.clone()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_overlay_tag_is_read_from_origin_main(self):
        self.assertEqual(self.work.overlay_tag("app1"), BASE_TAG)
        self.origin.bot(NEW_TAG)
        self.assertEqual(self.work.overlay_tag("app1"), NEW_TAG)

    def test_a_missing_overlay_tag_is_an_error(self):
        write(os.path.join(self.origin.seed, "apps", "app1", "overlays", "dev", "kustomization.yaml"), "images: []\n")
        git("add", "-A", cwd=self.origin.seed)
        git("commit", "-q", "-m", "no tag", cwd=self.origin.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.origin.seed)
        with self.assertRaises(RuntimeError):
            self.work.overlay_tag("app1")

    def test_a_change_is_committed_pushed_and_counted(self):
        base = self.work.head()
        sha = self.work.commit_change("app1", "run-1", "test: a change")
        self.assertEqual(self.origin.head(), sha)
        self.assertEqual(self.work.numstat(sha), (1, 2))
        self.assertEqual(self.work.commits_since(base), 1)
        self.assertFalse(self.work.sources_equal(base))
        self.assertIn("run-1", cat(os.path.join(self.work.dir, "src", "app1", "app.py")))

    def test_a_change_to_an_application_without_a_source_is_refused(self):
        with self.assertRaises(Refused):
            self.work.commit_change("app9", "run-1", "test: a change")

    def test_the_author_of_the_runner_is_not_a_person(self):
        self.work.commit_change("app1", "run-1", "test: a change")
        author = git("log", "-1", "--format=%an <%ae>", cwd=self.origin.bare)
        self.assertEqual(author, "experiment-runner <experiment-runner@users.noreply.github.com>")

    def test_a_revert_restores_the_sources_and_adds_a_commit(self):
        base = self.work.head()
        change = self.work.commit_change("app1", "run-1", "test: a change")
        revert = self.work.revert(change)
        self.assertEqual(self.origin.head(), revert)
        self.assertTrue(self.work.sources_equal(base))
        self.assertEqual(self.work.commits_since(base), 2)

    def test_a_revert_when_the_bot_committed_meanwhile_rebases_and_never_forces(self):
        base = self.work.head()
        change = self.work.commit_change("app1", "run-1", "test: a change")
        self.origin.bot(NEW_TAG)
        revert = self.work.revert(change)
        self.assertEqual(self.origin.head(), revert)
        self.assertEqual(self.work.overlay_tag("app1"), NEW_TAG)
        self.assertEqual(self.work.commits_since(base), 3)
        log = git("log", "--format=%s", "main", cwd=self.origin.bare)
        self.assertIn("chore: update dev image tags", log)

    def test_a_revert_that_cannot_be_pushed_is_an_error(self):
        change = self.work.commit_change("app1", "run-1", "test: a change")
        git("config", "receive.denyNonFastForwards", "true", cwd=self.origin.bare)
        write(os.path.join(self.origin.bare, "hooks", "pre-receive"), "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(self.origin.bare, "hooks", "pre-receive"), 0o755)
        with self.assertRaises(RuntimeError):
            self.work.revert(change)

    def test_the_tree_of_a_source_directory_is_a_hash(self):
        self.assertRegex(self.work.tree("src/app1"), r"^[0-9a-f]{40}$")


class GhTests(unittest.TestCase):
    def test_a_call_is_retried_four_times_five_seconds_apart(self):
        clock, sh = FakeClock(), FakeSh([lambda a, c, e: Out(1, "", "boom")])
        gh = gitops.Gh(sh, clock, "o/r")
        with self.assertRaises(RuntimeError):
            gh.call("api", "x")
        self.assertEqual(len(sh.calls), 4)
        self.assertEqual(clock.t - 1_800_000_000.0, 20)

    def test_find_run_waits_for_the_run_of_the_commit(self):
        clock = FakeClock()
        answers = iter(["", "", "12345\n"])
        sh = FakeSh([lambda a, c, e: Out(0, next(answers), "")])
        self.assertEqual(gitops.Gh(sh, clock, "o/r").find_run("w.yaml", "abc"), "12345")
        call = sh.calls[0][0]
        for part in ("--repo", "o/r", "--workflow", "w.yaml", "--event", "push", "--commit", "abc"):
            self.assertIn(part, call)

    def test_find_run_gives_up_after_the_tries(self):
        clock = FakeClock()
        sh = FakeSh([lambda a, c, e: Out(0, "", "")])
        self.assertIsNone(gitops.Gh(sh, clock, "o/r").find_run("w.yaml", "abc", tries=3))
        self.assertEqual(len(sh.calls), 3)

    def test_wait_run_returns_the_conclusion_and_a_failed_watch_is_not_a_failed_run(self):
        sh = FakeSh([lambda a, c, e: Out(1, "", "watch broke") if a[:3] == ["gh", "run", "watch"] else Out(0, "success\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").wait_run(7), "success")

    def test_quick_tunnel_hooks_are_counted_by_the_api(self):
        sh = FakeSh([lambda a, c, e: Out(0, "2\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").quick_tunnel_hooks(), 2)
        self.assertIn("hooks", " ".join(sh.calls[0][0]))


def application(sync="Synced", health="Healthy", rev="r1", phase="Succeeded", operation=None):
    a = {"status": {"sync": {"status": sync, "revision": rev}, "health": {"status": health}, "operationState": {"phase": phase}}}
    if operation is not None:
        a["operation"] = operation
    return a


class ObserveTests(unittest.TestCase):
    def test_converged_needs_every_condition(self):
        self.assertTrue(observe.converged(application(), "r1"))
        for bad in (application(sync="OutOfSync"), application(health="Progressing"), application(rev="r0"), application(phase="Running"), application(operation={"sync": {}})):
            self.assertFalse(observe.converged(bad, "r1"))
        self.assertFalse(observe.converged({}, "r1"))

    def test_conditions_are_sorted_types(self):
        self.assertEqual(observe.conditions({"status": {"conditions": [{"type": "B"}, {"type": "A"}]}}), ["A", "B"])
        self.assertEqual(observe.conditions({}), [])

    def test_the_tag_and_the_pods_are_read_from_kubectl_json(self):
        dep = {"spec": {"template": {"spec": {"containers": [{"image": "ghcr.io/triplom/app1:sha-abc1234"}]}}}}
        pods = {"items": [{"metadata": {"uid": "b"}}, {"metadata": {"uid": "a"}}]}

        def route(a, c, e):
            if "deployment" in a:
                return Out(0, json.dumps(dep), "")
            if "pods" in a:
                return Out(0, json.dumps(pods), "")
            return None

        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d, FakeSh([route]))
            self.assertEqual(observe.dep_tag(ctx, "app1"), "sha-abc1234")
            self.assertEqual(observe.pod_uids(ctx, "app1"), "a,b")
            self.assertIn("app1-dev", ctx.sh.calls[0][0])

    def test_a_failing_kubectl_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = make_ctx(d, FakeSh([lambda a, c, e: Out(1, "", "refused")]))
            with self.assertRaises(RuntimeError):
                observe.dep_tag(ctx, "app1")


class FakeGh:
    """The pipeline and GitHub of the fake world: a run per commit, and the bot's tag commit appears when the run is awaited."""

    def __init__(self, origin, work_dir):
        self.origin, self.runs, self.conclusion, self.waited = origin, {}, "success", []
        self.no_run_for = set()

    def find_run(self, workflow, sha, tries=60):
        if sha in self.no_run_for:
            return None
        self.runs[str(len(self.runs) + 100)] = sha
        return str(len(self.runs) + 99)

    def wait_run(self, run_id, limit=2700):
        self.waited.append(run_id)
        n = len(self.waited)
        self.origin.bot(NEW_TAG if n == 1 else BASE_TAG)
        return self.conclusion

    def jobs(self, run_id):
        return [{"name": "Apply to dev", "labels": ["self-hosted"]}]

    def quick_tunnel_hooks(self):
        return 0


class FakeDriver:
    """A treatment that works: it writes a valid, complete chain and records what the scenario asks of it. `fail` names a method that raises or fails a check."""
    workflow = "w.yaml"
    log_job = "job"
    github_repo = "o/r"
    variant = "poll"

    def __init__(self, origin, fail=None):
        self.origin, self.calls, self.fail = origin, [], fail
        self.deployed = BASE_TAG
        self.clusters_left = False
        self.scripts_repo = "/nonexistent-clean"

    def preflight(self, ctx):
        self.calls.append("preflight")
        ctx.check("the treatment's pre-flight", self.fail != "preflight")

    def up(self, ctx, work, base_sha):
        self.calls.append("up")
        if self.fail == "up":
            ctx.check("the environment is up", False)
        return BASE_TAG

    def begin(self, ctx):
        self.calls.append("begin")

    def run_checks(self, ctx, run_id):
        self.calls.append("run_checks")

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag):
        self.calls.append("collect")
        if self.fail == "collect":
            ctx.check("the events are collected", False)
            return
        self.deployed = new_tag
        c = ctx.clock
        rows = []
        for name, delta, app in (("build_started", 10, None), ("image_pushed", 30, None), ("manifest_committed", 40, None), ("change_detected", 45, None), ("apply_started", 46, None),
                                 ("apply_finished", 50, "app1"), ("ready", 60, "app1"), ("all_ready", 60, None)):
            rows.append(E.make(ctx.run_id, ctx.scenario, ctx.treatment, name, "harness", ts=c.ts(delta), env="dev", app=app))
        E.append(ctx.events, rows)
        c.sleep(61)

    def reported(self, ctx, conclusion):
        return "success"

    def settle(self, ctx, work, final_sha, base_tag):
        self.calls.append("settle")
        self.deployed = base_tag

    def down(self, ctx):
        self.calls.append("down")

    def post_checks(self, ctx):
        self.calls.append("post_checks")

    def no_clusters(self, ctx):
        self.calls.append("no_clusters")
        return self.clusters_left is False

    def abort(self, ctx):
        self.calls.append("abort")

    def redact_log(self, path):
        self.calls.append("redact")


def world_routes(origin, drv, uid_box):
    """The commands of the fake world: events.py for real (except the clocks), the CI collector, kubectl."""
    events_py = os.path.join(SRC_ROOT, "scripts", "events", "events.py")

    def route(a, c, e):
        if len(a) > 2 and a[1] == events_py:
            if a[2] == "clock-offset":
                f = a[a.index("--file") + 1]
                if "--raw" in a:
                    write(a[a.index("--raw") + 1], "measured_at,samples\nnow,20\n")
                if "--run-id" in a and a[a.index("--run-id") + 1] != "preflight":
                    E.append(f, [E.make(a[a.index("--run-id") + 1], a[a.index("--scenario") + 1], a[a.index("--treatment") + 1], "clock_offset", "harness", detail={"lo_ms": 0, "hi_ms": 500, "samples": 20})])
                return Out(0, "", "")
            r = subprocess.run(a, capture_output=True, text=True, cwd=c)
            return Out(r.returncode, r.stdout, r.stderr)
        if a[0].endswith("collect-ci-run.sh"):
            dest, label = a[4], a[3]
            tag = origin_tag(origin)
            built = label == "run-change"
            write(os.path.join(dest, label, "images.json"), json.dumps([{"name": "app1", "tag": tag, "state": "built" if built else "reused"}]))
            write(os.path.join(dest, label, "run.json"), "{}")
            write(os.path.join(dest, label, "job.log"), "log\n")
            return Out(0, "", "")
        if a[0] == "kubectl":
            if "deployment" in a:
                return Out(0, json.dumps({"spec": {"template": {"spec": {"containers": [{"image": f"ghcr.io/triplom/app1:{drv.deployed}"}]}}}}), "")
            if "pods" in a:
                return Out(0, json.dumps({"items": [{"metadata": {"uid": uid_box["uid"]}}]}), "")
        return None

    return route


def origin_tag(origin):
    text = git("show", "main:apps/app1/overlays/dev/kustomization.yaml", cwd=origin.bare)
    return text.split("newTag:")[1].split()[0]


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = Origin(self.tmp)
        self.uid = {"uid": "u1"}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, fail=None, mem=8000, dirty=False):
        self.drv = FakeDriver(self.origin, fail)
        sh = FakeSh()
        sh.routes.append(world_routes(self.origin, self.drv, self.uid))
        self.sh = sh
        ctx = make_ctx(self.tmp, sh, mem=mem)
        ctx.repo = os.path.join(self.tmp, "repo")
        if dirty:
            sh.routes.insert(0, lambda a, c, e: Out(0, " M x\n", "") if a[:2] == ["git", "-C"] and "status" in a else None)
        else:
            sh.routes.insert(0, lambda a, c, e: Out(0, "", "") if a[:2] == ["git", "-C"] and "status" in a else None)
        work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.gh = FakeGh(self.origin, work.dir)
        return ctx, work

    def run_scenario(self, **kw):
        ctx, work = self.build(**kw)
        before = self.origin.head()
        rc = scenarios.run(ctx, self.drv, work, self.gh)
        return ctx, work, rc, before

    def test_the_whole_scenario_passes_and_main_moves_by_four_commits(self):
        ctx, work, rc, before = self.run_scenario()
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(int(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare)), 4)
        self.assertEqual(origin_tag(self.origin), BASE_TAG)
        self.assertEqual(self.drv.calls, ["preflight", "up", "begin", "run_checks", "redact", "collect", "redact", "settle", "down", "post_checks"][:3] + self.drv.calls[3:])
        for n in ("preflight", "up", "begin", "collect", "settle", "down", "post_checks"):
            self.assertIn(n, self.drv.calls)
        self.assertLess(self.drv.calls.index("up"), self.drv.calls.index("begin"))
        self.assertLess(self.drv.calls.index("begin"), self.drv.calls.index("collect"))
        self.assertLess(self.drv.calls.index("collect"), self.drv.calls.index("settle"))
        self.assertLess(self.drv.calls.index("settle"), self.drv.calls.index("down"))

    def test_the_result_file_says_converged_with_the_commit_counted(self):
        ctx, work, rc, before = self.run_scenario()
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["reported"], r["reached"], r["unchanged"], r["service_kept"], r["manual_actions"]), ("converged", "success", True, False, True, []))
        self.assertEqual((r["files_touched"], r["lines_changed"]), (1, 2))
        self.assertEqual(results.problems({k: v for k, v in r.items() if k not in ("schema", "run_id", "scenario", "treatment", "class")}), [])

    def test_the_evidence_files_have_the_names_of_the_earlier_runs(self):
        ctx, work, rc, before = self.run_scenario()
        for n in ("checks.tsv", "events.jsonl", "intervals.csv", "clock.csv", "validate.txt", "state.csv", "host.csv", "result.json"):
            self.assertTrue(os.path.isfile(ctx.path(n)), n)
        for label in ("run-change", "run-revert"):
            self.assertTrue(os.path.isfile(ctx.path("ci", label, "images.json")))
        state = dict(line.split(",", 1) for line in cat(ctx.path("state.csv")).splitlines()[1:])
        for k in ("base_commit", "base_tag_app1", "base_tree_app1", "variant", "changed_commit", "new_tag_app1", "revert_commit", "final_tag_app1", "final_commit"):
            self.assertIn(k, state)
        self.assertEqual(state["final_tag_app1"], BASE_TAG)
        self.assertEqual(len(cat(ctx.path("intervals.csv")).strip().splitlines()), 10)
        self.assertEqual([r.split(",")[0] for r in cat(ctx.path("host.csv")).splitlines()[1:]], ["before", "after-bootstrap", "after-run", "after-sync", "after-revert"])

    def test_the_validation_output_names_no_path_of_the_host(self):
        ctx, work, rc, before = self.run_scenario()
        text = cat(ctx.path("validate.txt"))
        self.assertIn("events.jsonl: valid and complete", text)
        self.assertNotIn(self.tmp, text)
        self.assertNotIn("/", text.split(":")[0])

    def test_the_change_event_is_emitted_before_anything_is_collected(self):
        ctx, work, rc, before = self.run_scenario()
        rows = read_rows(ctx.events)
        self.assertEqual(rows[0]["event"] == "clock_offset" or rows[0]["event"] == "change_pushed", True)
        pushed = [r for r in rows if r["event"] == "change_pushed"][0]
        self.assertEqual(pushed["source"], "harness")
        self.assertIn("commit", pushed["detail"])

    def test_a_dirty_checkout_refuses_before_anything_is_created(self):
        ctx, work = self.build(dirty=True)
        with self.assertRaises(Refused):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertNotIn("up", self.drv.calls)
        self.assertFalse(os.path.isdir(os.path.join(work.dir, ".git")))
        self.assertNotIn("BASE_SHA", ctx.load_state())

    def test_a_host_that_is_not_quiet_refuses_before_anything_is_created(self):
        ctx, work = self.build(mem=3000)
        with self.assertRaises(Refused):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertNotIn("up", self.drv.calls)
        self.assertEqual(self.gh.runs, {})

    def test_a_failed_treatment_preflight_refuses_before_anything_is_created(self):
        ctx, work = self.build(fail="preflight")
        with self.assertRaises(Refused):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertNotIn("up", self.drv.calls)

    def test_a_failed_bring_up_stops_before_the_change(self):
        ctx, work = self.build(fail="up")
        with self.assertRaises(Refused):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertNotIn("begin", self.drv.calls)
        self.assertEqual(self.gh.runs, {})
        self.assertEqual(ctx.load_state()["BASE_SHA"], git("rev-parse", "main", cwd=self.origin.bare))

    def test_a_change_without_a_workflow_run_is_an_error_and_the_abort_reverts_it(self):
        ctx, work = self.build()
        before = self.origin.head()
        self.gh.no_run_for = {"anything"}
        orig = self.gh.find_run

        def none_for_change(workflow, sha, tries=60):
            return None if not self.gh.runs else orig(workflow, sha, tries)

        self.gh.find_run = none_for_change
        with self.assertRaises(RuntimeError):
            scenarios.run(ctx, self.drv, work, self.gh)
        st = ctx.load_state()
        self.assertTrue(st["CHANGE_SHA"])
        self.assertNotIn("REVERT_SHA", st)
        scenarios.abort(ctx, self.drv, work, self.gh)
        self.assertTrue(work.sources_equal(before))
        self.assertIn("abort", self.drv.calls)
        self.assertFalse(os.path.exists(ctx.state_file))

    def test_a_failed_run_conclusion_fails_the_check_and_stops_before_the_events(self):
        ctx, work = self.build()
        self.gh.conclusion = "failure"
        with self.assertRaises(RuntimeError):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertNotIn("collect", self.drv.calls)

    def test_a_failed_collection_stops_before_the_revert(self):
        ctx, work = self.build(fail="collect")
        with self.assertRaises(RuntimeError):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertNotIn("REVERT_SHA", ctx.load_state())
        self.assertNotIn("settle", self.drv.calls)

    def test_a_cluster_that_is_left_is_a_failed_check_and_a_kept_cluster_is_not_looked_for(self):
        ctx, work = self.build()
        self.drv.clusters_left = True
        rc = scenarios.run(ctx, self.drv, work, self.gh)
        self.assertEqual(rc, 1)
        self.assertTrue(any("no KIND cluster dev-cluster is left" in line and line.endswith("FAIL") for line in cat(ctx.path("checks.tsv")).splitlines()))
        self.tearDown()
        self.setUp()
        ctx, work = self.build()
        ctx.keep = True
        self.drv.clusters_left = True
        self.assertEqual(scenarios.run(ctx, self.drv, work, self.gh), 0)
        self.assertNotIn("no_clusters", self.drv.calls)

    def test_the_abort_after_the_revert_does_not_revert_again(self):
        ctx, work, rc, before = self.run_scenario()
        ctx.save(CHANGE_SHA="deadbeef", REVERT_SHA="cafe")
        head = self.origin.head()
        scenarios.abort(ctx, self.drv, work, self.gh)
        self.assertEqual(self.origin.head(), head)
        self.assertIn("abort", self.drv.calls)

    def test_the_abort_without_a_clone_only_removes_what_the_run_created(self):
        ctx, work = self.build()
        ctx.save(CHANGE_SHA="deadbeef")
        head = self.origin.head()
        scenarios.abort(ctx, self.drv, work, self.gh)
        self.assertEqual(self.origin.head(), head)
        self.assertEqual(self.drv.calls, ["abort"])

    def test_an_application_outside_the_change_that_restarts_is_a_failed_check(self):
        ctx, work = self.build()
        orig = self.drv.collect

        def collect_and_restart(*a, **k):
            orig(*a, **k)
            self.uid["uid"] = "u2"

        self.drv.collect = collect_and_restart
        with self.assertRaises(RuntimeError):
            scenarios.run(ctx, self.drv, work, self.gh)
        self.assertTrue(any("were not restarted" in line and line.endswith("FAIL") for line in cat(ctx.path("checks.tsv")).splitlines()))

    def test_a_revert_that_leaves_the_wrong_tag_is_a_failed_check(self):
        ctx, work = self.build()
        orig = self.gh.wait_run

        def wrong_tag(run_id, limit=2700):
            r = orig(run_id, limit)
            if len(self.gh.waited) == 2:
                self.origin.bot("sha-9999999")
            return r

        self.gh.wait_run = wrong_tag
        ctx2, work2, rc, before = None, work, None, None
        rc = scenarios.run(ctx, self.drv, work, self.gh)
        self.assertEqual(rc, 1)
        self.assertTrue(any("names the baseline dev tag" in line and line.endswith("FAIL") for line in cat(ctx.path("checks.tsv")).splitlines()))

    def test_the_scenario_never_changes_the_users_kubeconfig_check(self):
        ctx, work, rc, before = self.run_scenario()
        self.assertTrue(any("byte-identical" in line and line.endswith("ok") for line in cat(ctx.path("checks.tsv")).splitlines()))


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "push"))
        os.makedirs(os.path.join(self.tmp, "pull"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def ctx(self, treatment, routes=()):
        ctx = make_ctx(self.tmp, FakeSh(routes), treatment=treatment, push_repo=os.path.join(self.tmp, "push"))
        ctx.step("test")
        return ctx

    def work(self):
        class W:
            dir = os.path.join(self.tmp, "clone")

            def overlay_tag(self, app, env="dev"):
                return BASE_TAG

        return W()

    def test_the_push_driver_brings_the_environment_up_in_the_order_of_the_real_run(self):
        push = os.path.join(self.tmp, "push")
        os.makedirs(os.path.join(push, "runner"))
        os.makedirs(os.path.join(self.tmp, "published"), exist_ok=True)
        pub = os.path.join(self.tmp, "published")
        old = drivers.PUBLISHED

        def publish(a, c, e):
            if "publish-kubeconfigs.sh" in " ".join(a):
                write(os.path.join(pub, "dev-cluster.kubeconfig"), "x")
                os.chmod(os.path.join(pub, "dev-cluster.kubeconfig"), 0o640)
            return None

        drivers.PUBLISHED = pub
        try:
            ctx = self.ctx("push", [publish, lambda a, c, e: Out(0, json.dumps({"spec": {"template": {"spec": {"containers": [{"image": f"ghcr.io/triplom/app1:{BASE_TAG}"}]}}}}), "") if "deployment" in a else None])
            drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), push)
            tag = drv.up(ctx, self.work(), "b" * 40)
        finally:
            drivers.PUBLISHED = old
        self.assertEqual(tag, BASE_TAG)
        sh = ctx.sh
        order = [sh.index("kind/setup-kind.sh"), sh.index("servicemonitor-crd.yaml"), sh.index("gateway-api-crds.sh"), sh.index("apply-env.sh"), sh.index("publish-kubeconfigs.sh")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)
        apply_call = sh.seen("apply-env.sh")[0]
        self.assertEqual(apply_call[1], self.work().dir)
        for flag in ("--env", "dev", "--all", "--kubeconfig", ctx.kubeconfig, "--verify-registry"):
            self.assertIn(flag, apply_call[0])
        self.assertTrue(apply_call[0][1].startswith(push))
        self.assertEqual(sh.seen("setup-kind.sh")[0][2]["KIND_KUBECONFIG_DIR"], ctx.kube_dir)
        self.assertEqual(ctx.failed, 0)

    def test_the_push_driver_publishes_nothing_when_the_cluster_cannot_be_created(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(1, "", "no cluster") if "setup-kind.sh" in " ".join(a) else None])
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
        with self.assertRaises(Refused):
            drv.up(ctx, self.work(), "b" * 40)
        self.assertEqual(ctx.sh.seen("publish-kubeconfigs.sh"), [])
        self.assertEqual(ctx.sh.seen("apply-env.sh"), [])

    def test_the_push_driver_removes_the_publication_and_the_cluster_on_down_and_on_abort(self):
        pub = os.path.join(self.tmp, "published")
        os.makedirs(pub)
        old = drivers.PUBLISHED
        drivers.PUBLISHED = pub
        try:
            for method in ("down", "abort"):
                ctx = self.ctx("push")
                drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
                getattr(drv, method)(ctx)
                self.assertTrue(ctx.sh.seen("publish-kubeconfigs.sh", "--remove", "dev"), method)
                self.assertTrue(ctx.sh.seen("teardown-kind.sh", "dev"), method)
                self.assertLess(ctx.sh.index("publish-kubeconfigs.sh"), ctx.sh.index("teardown-kind.sh"))
        finally:
            drivers.PUBLISHED = old

    def test_the_push_driver_reports_the_conclusion_of_the_run(self):
        drv = drivers.PushDriver(None, "/r", "/p")
        self.assertEqual(drv.reported(None, "success"), "success")
        self.assertEqual(drv.reported(None, "failure"), "failure")
        self.assertEqual(drv.reported(None, "cancelled"), "failure")

    def test_the_push_driver_redacts_the_name_of_the_runner(self):
        p = os.path.join(self.tmp, "job.log")
        write(p, "Runner name: 'my-host-runner'\nother\n")
        drivers.PushDriver(None, "/r", "/p").redact_log(p)
        self.assertEqual(cat(p), "Runner name: '<redacted>'\nother\n")

    def pull_ctx(self, variant, status):
        def route(a, c, e):
            cmd = " ".join(a)
            if "set-detection.sh --status" in cmd:
                return Out(0, json.dumps(status), "")
            if "get application" in cmd or "application" in a:
                return Out(0, json.dumps(application(rev="b" * 40)), "")
            if "deployment" in a:
                return Out(0, json.dumps({"spec": {"template": {"spec": {"containers": [{"image": f"ghcr.io/triplom/app1:{BASE_TAG}"}]}}}}), "")
            return None

        return self.ctx("pull-polling" if variant == "poll" else "pull-webhook", [route])

    def test_the_pull_driver_brings_ArgoCD_up_in_the_order_of_the_real_run(self):
        ctx = self.pull_ctx("poll", {"recorded_variant": "poll", "consistent": True})
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        tag = drv.up(ctx, self.work(), "b" * 40)
        self.assertEqual(tag, BASE_TAG)
        sh = ctx.sh
        order = [sh.index("setup-kind.sh"), sh.index("bootstrap.sh"), sh.index("no-platform.sh"), sh.index("root.sh"), sh.index("set-detection.sh", "poll")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)
        root = sh.seen("root.sh")[0][0]
        for flag in ("--revision", "main", "--values", "ci/order-values.yaml", "--no-grafana-secret"):
            self.assertIn(flag, root)
        self.assertEqual(sh.seen("set-detection.sh", "poll")[0][2].get("DETECTION_DNS_WAIT"), None)
        self.assertEqual(ctx.failed, 0)
        self.assertTrue(os.path.isfile(ctx.path("applications-before.json")))
        self.assertNotIn("managedFields", cat(ctx.path("applications-before.json")))

    def test_the_pull_webhook_driver_waits_for_the_name_of_the_tunnel_and_checks_the_hook(self):
        ctx = self.pull_ctx("webhook", {"recorded_variant": "webhook", "consistent": True, "github_hook_state": "active=true url_matches=true"})
        drv = drivers.PullHookDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.up(ctx, self.work(), "b" * 40)
        call = ctx.sh.seen("set-detection.sh", "webhook")[0]
        self.assertEqual(call[2]["DETECTION_DNS_WAIT"], "720")
        self.assertEqual(ctx.failed, 0)

    def test_the_pull_driver_fails_a_variant_that_the_cluster_does_not_record(self):
        ctx = self.pull_ctx("poll", {"recorded_variant": "webhook", "consistent": True})
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.up(ctx, self.work(), "b" * 40)
        self.assertGreaterEqual(ctx.failed, 1)

    def test_the_pull_driver_stops_when_ArgoCD_cannot_be_installed(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(1, "", "x") if "bootstrap.sh" in " ".join(a) else None])
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        with self.assertRaises(Refused):
            drv.up(ctx, self.work(), "b" * 40)
        self.assertEqual(ctx.sh.seen("root.sh"), [])

    def test_the_pull_driver_starts_a_watch_with_the_explicit_kubeconfig_and_stops_it(self):
        ctx = self.ctx("pull-polling")
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        write(ctx.path("watch.jsonl"), "".join(json.dumps({"app": f"{a}-dev"}) + "\n" for a in drivers.APPS))
        drv.begin(ctx)
        w = ctx.sh.seen("argocd_events.py", "watch")[0][0]
        self.assertEqual(w[w.index("--kubeconfig") + 1], ctx.kubeconfig)
        self.assertEqual(ctx.failed, 0)
        drv.stop_watch()
        self.assertEqual(ctx.sh.spawned[0].stopped, 1)
        drv.stop_watch()
        self.assertEqual(ctx.sh.spawned[0].stopped, 1)

    def test_the_pull_driver_fails_the_check_when_an_application_is_not_watched(self):
        ctx = self.ctx("pull-polling")
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        write(ctx.path("watch.jsonl"), json.dumps({"app": "app1-dev"}) + "\n")
        drv.begin(ctx)
        self.assertEqual(ctx.failed, 1)

    def test_the_pull_driver_reports_the_phase_of_the_operation(self):
        ctx = self.ctx("pull-polling")
        drv = drivers.PullPollDriver(None, "/r", "")
        for phase, want in (("Succeeded", "success"), ("Failed", "failure"), ("Error", "failure"), ("Running", "none"), (None, "none")):
            write(ctx.path("applications-after.json"), json.dumps({"status": {"operationState": {"phase": phase}} if phase else {}}))
            self.assertEqual(drv.reported(ctx, "success"), want)

    def test_the_webhook_is_removed_on_abort_and_after_the_run_and_the_polling_driver_leaves_none(self):
        ctx = self.ctx("pull-webhook")
        drv = drivers.PullHookDriver(drivers.Driver and None, os.path.join(self.tmp, "pull"), "")
        drv.gh = type("G", (), {"quick_tunnel_hooks": staticmethod(lambda: 0)})()
        drv.abort(ctx)
        self.assertTrue(ctx.sh.seen("set-detection.sh", "--cleanup-hooks", "--yes"))
        self.assertTrue(ctx.sh.seen("teardown-kind.sh", "dev"))
        ctx2 = self.ctx("pull-webhook")
        drv.post_checks(ctx2)
        self.assertTrue(ctx2.sh.seen("--cleanup-hooks"))
        ctx3 = self.ctx("pull-polling")
        drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "").post_checks(ctx3)
        self.assertEqual(ctx3.sh.seen("--cleanup-hooks"), [])

    def test_down_keeps_the_cluster_only_when_asked(self):
        ctx = self.ctx("pull-polling")
        ctx.keep = True
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.down(ctx)
        self.assertEqual(ctx.sh.seen("teardown-kind.sh"), [])
        ctx2 = self.ctx("pull-polling", [lambda a, c, e: Out(0, "", "") if a[:2] == ["kind", "get"] else None])
        drv.down(ctx2)
        self.assertTrue(ctx2.sh.seen("teardown-kind.sh", "dev"))

    def test_every_script_runs_with_the_tools_of_its_repository_and_the_runs_kubeconfig_directory(self):
        ctx = self.pull_ctx("poll", {"recorded_variant": "poll", "consistent": True})
        drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "").up(ctx, self.work(), "b" * 40)
        for args, cwd, env in ctx.sh.calls:
            if args[0] in ("bash",) or args[0].endswith(".sh"):
                self.assertTrue(env["PATH"].startswith(os.path.join(self.tmp, "pull", ".tools", "bin")), args)
                self.assertEqual(env["KIND_KUBECONFIG_DIR"], ctx.kube_dir, args)

    def test_the_push_collector_is_not_given_a_treatment_and_the_pull_collector_is(self):
        ctx = self.ctx("push")
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
        drv.collect(ctx, self.work(), "c" * 40, 7, "2026-01-01T00:00:00.000Z", NEW_TAG)
        call = ctx.sh.seen("push_events.py", "github")[0][0]
        self.assertNotIn("--treatment", call)
        for flag in ("--repo", "--commit", "--file", "--run-id", "--scenario", "--app", "--workflow-run"):
            self.assertIn(flag, call)
        self.assertIn("--treatment", ctx.args)

    def pull_collection(self):
        c2 = "d" * 40

        class W:
            def origin_main(self):
                return c2

        def route(a, c, e):
            if "argocd_events.py" in " ".join(a) and "github" in a:
                return Out(0, f"collected 3 events; tag_commit={c2}\n", "")
            if "application" in a:
                return Out(0, json.dumps(application(rev=c2)), "")
            return None

        ctx = self.ctx("pull-polling", [route])
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, "")
        drv.collect(ctx, W(), "c" * 40, 7, "2026-01-01T00:00:00.000Z", NEW_TAG)
        return ctx

    def parser_accepts(self, cmd):
        """The command goes through the real argument parser of the collector (a `gh` that always fails stands in for the network): a rejected flag prints the usage."""
        fake = os.path.join(self.tmp, "fakebin")
        write(os.path.join(fake, "gh"), "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(fake, "gh"), 0o755)
        r = subprocess.run(cmd, capture_output=True, text=True, env={"PATH": f"{fake}:/usr/bin:/bin"}, timeout=60)
        return "usage:" not in r.stderr, r.stderr[-300:]

    def test_the_commands_given_to_the_pull_collector_are_accepted_by_its_parser(self):
        ctx = self.pull_collection()
        calls = ctx.sh.seen("argocd_events.py")
        self.assertEqual([c[0][2] for c in calls], ["github", "events"])
        for call in calls:
            self.assertEqual(self.parser_accepts(call[0]), (True, self.parser_accepts(call[0])[1]), call[0])

    def test_the_command_given_to_the_push_collector_is_accepted_by_its_parser_when_the_push_repository_is_here(self):
        push = os.environ.get("PUSH_REPO") or os.path.abspath(os.path.join(SRC_ROOT, "..", "..", "push-based", "infrastructure-repo"))
        if not os.path.isfile(os.path.join(push, "scripts", "events", "push_events.py")):
            self.skipTest("the push repository is not next to this checkout")
        ctx = self.ctx("push")
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), push)
        drv.collect(ctx, self.work(), "c" * 40, 7, "2026-01-01T00:00:00.000Z", NEW_TAG)
        ok, err = self.parser_accepts(ctx.sh.seen("push_events.py")[0][0])
        self.assertTrue(ok, err)

    def test_the_drivers_are_the_three_treatments(self):
        self.assertEqual(sorted(drivers.DRIVERS), ["pull-polling", "pull-webhook", "push"])
        self.assertEqual({d.treatment for d in drivers.DRIVERS.values()}, set(drivers.DRIVERS))
        self.assertIn(drivers.DRIVERS["push"].treatment, E.TREATMENTS)


def result_file(path, **kw):
    r = results.make("run-1", "incremental-change", kw.pop("treatment", "pull-polling"), kw.pop("reported", "success"), kw.pop("reached", True), kw.pop("unchanged", False), kw.pop("service_kept", True),
                     kw.pop("manual_actions", []), kw.pop("files_touched", 1), kw.pop("lines_changed", 2))
    write(path, json.dumps(r))


def intervals_file(path, rows):
    write(path, "interval,seconds,plus_minus_seconds\n" + "".join(f"{n},{s},{u}\n" for n, s, u in rows))


class TableTests(unittest.TestCase):
    def test_two_values_agree_when_their_difference_is_within_the_sum_of_the_uncertainties(self):
        self.assertEqual(cell_tables.verdict(-2.0, 1.0, 1.5), "within")
        self.assertEqual(cell_tables.verdict(2.5, 1.0, 1.5), "within")
        self.assertEqual(cell_tables.verdict(2.6, 1.0, 1.5), "differs")
        self.assertEqual(cell_tables.verdict(-5.0, 1.0, 1.5), "differs")

    def test_the_result_row_says_yes_no_and_not_observed(self):
        with tempfile.TemporaryDirectory() as d:
            result_file(os.path.join(d, "r.json"), service_kept=None, manual_actions=[{"action": "dispatch", "ts": "x"}])
            row = cell_tables.result_row(read_json(os.path.join(d, "r.json")))
        self.assertEqual(row, ["pull-polling", "incremental-change", "needs-action", "success", "yes", "no", "not observed", "dispatch", 1, 2])

    def test_the_table_of_one_run_has_the_result_and_the_counted_checks(self):
        with tempfile.TemporaryDirectory() as d:
            result_file(os.path.join(d, "result.json"))
            write(os.path.join(d, "checks.tsv"), "step\tcheck\tresult\na\tb\tok\na\tc\tFAIL\na\td\tok\n")
            text = cat(cell_tables.run_tables(d))
        self.assertIn("| pull-polling | incremental-change | converged | success | yes | no | yes | none | 1 | 2 |", text)
        self.assertIn("| 3 | 2 | 1 |", text)

    def runs(self, d, polling=(("manifest_committed->change_detected", 163.4, 1.3), ("manifest_committed->all_ready", 177.6, 1.3)), earlier=None):
        for t in cell_tables.TREATMENTS:
            result_file(os.path.join(d, t, "result.json"), treatment=t)
            write(os.path.join(d, t, "checks.tsv"), "step\tcheck\tresult\na\tb\tok\n")
            intervals_file(os.path.join(d, t, "intervals.csv"), polling if t == "pull-polling" else (("manifest_committed->all_ready", 31.7, 1.25),))
        write(os.path.join(d, "earlier", "SOURCES.tsv"), "treatment\tspec\tpath\npush\t008\tx\npull-polling\t009\ty\npull-webhook\t009\tz\n")
        intervals_file(os.path.join(d, "earlier", "push.csv"), (("manifest_committed->all_ready", 31.7, 1.25),))
        intervals_file(os.path.join(d, "earlier", "pull-polling.csv"), earlier or (("manifest_committed->change_detected", 100.0, 1.3), ("manifest_committed->all_ready", 178.0, 1.3), ("extra->interval", 1.0, 1.0)))

    def test_the_comparison_names_a_difference_and_its_known_cause_only_for_a_difference(self):
        with tempfile.TemporaryDirectory() as d:
            self.runs(d)
            text = cat(cell_tables.compare_tables(d))
        self.assertIn("| manifest_committed->change_detected | 163.4 ± 1.3 | 100.0 ± 1.3 | +63.4 | differs | set by ArgoCD's refresh timers", text)
        self.assertIn("| manifest_committed->all_ready | 177.6 ± 1.3 | 178.0 ± 1.3 | -0.4 | within | - |", text)
        self.assertIn("not the variance from run to run", text)
        self.assertIn("| manifest_committed->all_ready | 31.7 ± 1.2 | 31.7 ± 1.2 | +0.0 | within | - |", text)

    def test_the_hosted_pipeline_is_named_as_the_cause_for_every_treatment_and_the_timers_only_for_polling(self):
        hosted = (("change_pushed->build_started", 20.0, 1.0), ("manifest_committed->change_detected", 163.4, 1.3))
        with tempfile.TemporaryDirectory() as d:
            self.runs(d, polling=hosted, earlier=(("change_pushed->build_started", 5.0, 1.0), ("manifest_committed->change_detected", 100.0, 1.3)))
            intervals_file(os.path.join(d, "push", "intervals.csv"), (("change_pushed->build_started", 20.0, 1.0), ("manifest_committed->change_detected", 163.4, 1.3)))
            intervals_file(os.path.join(d, "earlier", "push.csv"), (("change_pushed->build_started", 5.0, 1.0), ("manifest_committed->change_detected", 100.0, 1.3)))
            text = cat(cell_tables.compare_tables(d))
        self.assertEqual(text.count("| change_pushed->build_started | 20.0 ± 1.0 | 5.0 ± 1.0 | +15.0 | differs | the GitHub-hosted pipeline"), 2)
        self.assertEqual(text.count("set by ArgoCD's refresh timers"), 1)
        self.assertEqual(text.count("| manifest_committed->change_detected | 163.4 ± 1.3 | 100.0 ± 1.3 | +63.4 | differs | - |"), 1)

    def test_an_interval_that_the_earlier_run_did_not_measure_is_said_so(self):
        with tempfile.TemporaryDirectory() as d:
            self.runs(d, polling=(("only->now", 5.0, 1.0),))
            text = cat(cell_tables.compare_tables(d))
        self.assertIn("| only->now | 5.0 ± 1.0 | - | - | - | not measured by the earlier run |", text)

    def test_a_treatment_without_a_run_is_left_out_and_no_run_at_all_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.runs(d)
            os.remove(os.path.join(d, "pull-webhook", "result.json"))
            text = cat(cell_tables.compare_tables(d))
            self.assertNotIn("| pull-webhook |", text)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                cell_tables.compare_tables(d)

    def test_the_catalogue_table_is_generated_and_its_document_is_compared(self):
        data = matrix_tables.load()
        table = matrix_tables.table(data)
        self.assertEqual(len(table.splitlines()), len(data["scenarios"]) + 2)
        self.assertIn("`incremental-change`", table)
        doc = f"x\n{matrix_tables.BEGIN}\n{table}\n{matrix_tables.END}\ny\n"
        self.assertEqual(matrix_tables.document_table(doc), table)
        self.assertNotEqual(matrix_tables.document_table(doc.replace("incremental-change", "incremental")), table)
        with self.assertRaises(ValueError):
            matrix_tables.document_table("no markers")

    def test_the_document_of_the_repository_holds_the_generated_table(self):
        with open(matrix_tables.DOC) as f:
            self.assertEqual(matrix_tables.document_table(f.read()), matrix_tables.table(matrix_tables.load()))

    def test_the_matrix_names_every_scenario_once_with_a_sub_spec(self):
        data = matrix_tables.load()
        ids = [i for s in data["scenarios"] for i in s["ids"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("incremental-change", ids)
        self.assertTrue(all(s["sub_spec"] in ("013a", "013b", "013c", "013d", "013e") for s in data["scenarios"]))


class RunTests(unittest.TestCase):
    def test_the_runner_refuses_without_github_and_for_unknown_scenarios_and_a_push_without_its_repository(self):
        run = os.path.join(ROOT, "run.py")
        for args, text in ((["--treatment", "pull-polling", "--scenario", "incremental-change", "--evidence", "/tmp/opencode/x"], "--github"),
                           (["--treatment", "pull-polling", "--scenario", "nope", "--github", "--evidence", "/tmp/opencode/x"], "not implemented"),
                           (["--treatment", "push", "--scenario", "incremental-change", "--github", "--evidence", "/tmp/opencode/x"], "--push-repo")):
            r = subprocess.run([sys.executable, run, *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn(text, r.stderr)

    def test_the_leak_scan_finds_the_user_and_the_host_and_the_checksums_cover_every_file(self):
        sys.path.insert(0, ROOT)
        import importlib.util
        spec = importlib.util.spec_from_file_location("runner_main", os.path.join(ROOT, "run.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "a.txt"), "nothing here\n")
            write(os.path.join(d, "sub", "b.txt"), f"the user is {mod.getpass.getuser()}\n")
            with open(os.path.join(d, "bin.dat"), "wb") as f:
                f.write(b"\0" + mod.getpass.getuser().encode())
            self.assertEqual(mod.leak_scan(d), [os.path.join("sub", "b.txt")])
            mod.write_sums(d)
            sums = cat(os.path.join(d, "SHA256SUMS")).splitlines()
            self.assertEqual(sorted(line.split("  ")[1] for line in sums), ["./a.txt", "./bin.dat", "./sub/b.txt"])
            r = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=d, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual([k for k in mod.redactions("/p/push")][0], ("/p/push", "<push-repo>"))


DEFECTS = [
    ("two values that agree within the sum of the uncertainties differ", "cell_tables.py", "return \"within\" if abs(difference) <= u_a + u_b else \"differs\"", "return \"within\" if abs(difference) <= u_a else \"differs\""),
    ("a difference beyond the uncertainties is within", "cell_tables.py", "return \"within\" if abs(difference) <= u_a + u_b else \"differs\"", "return \"within\""),
    ("the known cause is given for a value that is within", "cell_tables.py", 'KNOWN_SPREAD.get((t, name), "-") if v == "differs" else "-"', 'KNOWN_SPREAD.get((t, name), "-")'),
    ("the hosted pipeline is not named as the cause", "cell_tables.py", '    ("*", "change_pushed->build_started"): HOSTED,\n', ""),
    ("the timers are named as the cause for every treatment", "cell_tables.py", 'return KNOWN_SPREAD.get((treatment, name)) or KNOWN_SPREAD.get(("*", name)) or "-"', 'return KNOWN_SPREAD.get(("pull-polling", name)) or KNOWN_SPREAD.get((treatment, name)) or KNOWN_SPREAD.get(("*", name)) or "-"'),
    ("a service that was not observed is reported kept", "cell_tables.py", 'None: "not observed"', 'None: "yes"'),
    ("the failed checks are counted as passed", "cell_tables.py", "return [len(rows), ok, len(rows) - ok]", "return [len(rows), len(rows), 0]"),
    ("an interval the earlier run did not measure is compared", "cell_tables.py", "            if name not in before:", "            if False:"),
    ("the table of the document is not compared", "matrix_tables.py", "return text.split(BEGIN, 1)[1].split(END, 1)[0].strip(\"\\n\")", "return table(load())"),
    ("a scenario is left out of the generated table", "matrix_tables.py", '    for s in data["scenarios"]:\n        ids', '    for s in data["scenarios"][:-1]:\n        ids'),
    ("a reached change with a manual action is converged", "results.py", 'return "needs-action" if r["manual_actions"] else "converged"', 'return "converged"'),
    ("a reported success that was not reached is not a false success", "results.py", 'if r["reported"] == "success":\n        return "false-success"', 'if False:\n        return "false-success"'),
    ("a failure with a lost service is contained", "results.py", '(r["unchanged"] and r["service_kept"] is True)', '(r["unchanged"])'),
    ("a failure that changed the cluster is contained", "results.py", '(r["unchanged"] and r["service_kept"] is True)', "True"),
    ("a malformed result is classified", "results.py", "    bad = problems(r)\n    if bad:\n        raise ValueError", "    bad = []\n    if bad:\n        raise ValueError"),
    ("an unknown reported value is accepted", "results.py", 'if r["reported"] not in REPORTED:', "if False:"),
    ("a remote API server is accepted", "core.py", 'if not re.match(r"^https://(127\\.0\\.0\\.1|localhost|\\[::1\\]):\\d+$", s):', "if False:"),
    ("a kubeconfig without a server is accepted", "core.py", "    if not servers:\n        raise Refused", "    if False:\n        raise Refused"),
    ("the host is quiet with little memory", "core.py", "return mem >= MIN_MEM_MIB and int(load) < MAX_LOAD", "return int(load) < MAX_LOAD"),
    ("the host is quiet under any load", "core.py", "return mem >= MIN_MEM_MIB and int(load) < MAX_LOAD", "return mem >= MIN_MEM_MIB"),
    ("a modified tree is clean", "core.py", 'return r.rc == 0 and r.out.strip() == ""', "return True"),
    ("a failed check is not counted", "core.py", "        if not result:\n            self.failed += 1", "        if not result:\n            pass"),
    ("an exception in a check stops the run", "core.py", "        except Exception as x:  # noqa: BLE001  (a check never stops the run by raising: it fails)", "        except ZeroDivisionError as x:"),
    ("a wait never gives up", "core.py", "if clock.now() - t0 >= limit:", "if clock.now() - t0 >= limit * 1000:"),
    ("the revert is forced", "gitops.py", 'if self.run("push", "-q", "origin", "main").rc == 0:', 'if self.run("push", "-q", "--force", "origin", "main").rc == 0:'),
    ("the revert is not rebased when main moved", "gitops.py", '            self.git("pull", "-q", "--rebase", "origin", "main")', "            pass"),
    ("the revert does not fetch before it reverts", "gitops.py", '        self.git("fetch", "-q", "origin", "main")\n        self.git("checkout", "-q", "-B", "main", "origin/main")', '        self.git("checkout", "-q", "-B", "main")'),
    ("the author of the commits is a person", "gitops.py", 'AUTHOR = ("experiment-runner", "experiment-runner@users.noreply.github.com")', 'AUTHOR = ("Some Person", "person@example.com")'),
    ("a change to an application without sources is made", "gitops.py", '        if not os.path.isfile(target):\n            raise Refused', '        if False:\n            raise Refused'),
    ("the overlay tag is read from the local checkout", "gitops.py", 'text = self.git("show", f"origin/main:apps/{app}/overlays/{env}/kustomization.yaml")', 'text = open(os.path.join(self.dir, "apps", app, "overlays", env, "kustomization.yaml")).read()'),
    ("the gh calls are not retried", "gitops.py", "        for _ in range(4):\n            last = self.sh.run", "        for _ in range(1):\n            last = self.sh.run"),
    ("the run of another event is taken", "gitops.py", '"--event", "push", ', ""),
    ("a Deployment that is not Synced is converged", "observe.py", 's.get("sync", {}).get("status") == "Synced" and ', ""),
    ("an operation pending is converged", "observe.py", ' and app.get("operation") is None', ""),
    ("the wrong revision is converged", "observe.py", ' and s.get("sync", {}).get("revision") == revision', ""),
    ("the pods are not sorted", "observe.py", 'return ",".join(sorted(p["metadata"]["uid"] for p in items))', 'return ",".join(p["metadata"]["uid"] for p in items)'),
    ("the validation output names the absolute path of the evidence", "scenarios.py", 'ctx.events_py("validate", "events.jsonl", "--complete", cwd=ctx.evid)', 'ctx.events_py("validate", ctx.events, "--complete")'),
    ("the push collector is given a treatment", "drivers.py", '"--commit", change_sha, *ctx.base_args, "--app", "app1"', '"--commit", change_sha, *ctx.args, "--app", "app1"'),
    ("the pull collector is given a flag it does not know", "drivers.py", '"--since", ts_push, *ctx.args, "--app", "app1"', '"--sincee", ts_push, *ctx.args, "--app", "app1"'),
    ("the pull collector is not given a treatment", "drivers.py", '"--commit", change_sha, *ctx.args, "--workflow-run"', '"--commit", change_sha, *ctx.base_args, "--workflow-run"'),
    ("the pre-flight failure does not stop the run", "scenarios.py", '    if ctx.failed:\n        raise Refused("pre-flight failed: nothing was changed")', "    if False:\n        raise Refused"),
    ("the observation starts after the change", "scenarios.py", '    drv.begin(ctx)\n    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))', '    r = ctx.events_py("clock-offset", *ctx.args, "--raw", ctx.path("clock.csv"))'),
    ("the abort does not revert the change", "scenarios.py", 'if st.get("CHANGE_SHA") and not st.get("REVERT_SHA")', 'if False and st.get("CHANGE_SHA")'),
    ("the abort reverts a change that was reverted already", "scenarios.py", 'and not st.get("REVERT_SHA")', ""),
    ("the abort does not remove what the run created", "scenarios.py", "    drv.abort(ctx)\n    if os.path.isfile(ctx.state_file):", "    if os.path.isfile(ctx.state_file):"),
    ("a restarted application is not noticed", "scenarios.py", "    kept = after == uids", "    kept = True"),
    ("the count of commits is not checked", "scenarios.py", "work.commits_since(base_sha) == 4", "True"),
    ("the baseline tag is not checked after the revert", "scenarios.py", 'work.overlay_tag("app1") == base_tag)', "True)"),
    ("the revert may build an image", "scenarios.py", '"run-revert")["state"] == "reused"', '"run-revert")["state"] != "x"'),
    ("a run that did not succeed is accepted", "scenarios.py", 'ctx.check("the run ended with the conclusion success", conclusion == "success")', 'ctx.check("the run ended with the conclusion success", True)'),
    ("the change is not reverted", "scenarios.py", "    revert_sha = work.revert(change_sha)", '    revert_sha = work.head()'),
    ("the kubeconfig of the user is not compared", "scenarios.py", "real_kube_sha() == kube_before)", "True)"),
    ("a cluster that is left is not noticed", "scenarios.py", 'ctx.check("no KIND cluster dev-cluster is left", lambda: drv.no_clusters(ctx))', 'ctx.check("no KIND cluster dev-cluster is left", True)'),
    ("a kept cluster is looked for", "scenarios.py", "    if not ctx.keep:\n        ctx.check(\"no KIND cluster", "    if True:\n        ctx.check(\"no KIND cluster"),
    ("the cluster is not removed at the end", "scenarios.py", "    drv.down(ctx)\n    drv.post_checks(ctx)", "    drv.post_checks(ctx)"),
    ("the push apply does not verify the registry", "drivers.py", '"--rollout-timeout", "240", "--verify-registry"]', '"--rollout-timeout", "240"]'),
    ("the push apply runs outside the clone", "drivers.py", "                         cwd=work.dir, timeout=900)", "                         timeout=900)"),
    ("the kubeconfig is published before the baseline", "drivers.py", '        rc = self.logged(ctx, "apply-baseline"', '        self.logged(ctx, "publish0", ["bash", "runner/publish-kubeconfigs.sh", "--src-dir", ctx.kube_dir, "dev"])\n        rc = self.logged(ctx, "apply-baseline"'),
    ("the push abort leaves the kubeconfig published", "drivers.py", "    def abort(self, ctx):\n        self.unpublish(ctx)\n        self.teardown_cluster(ctx)", "    def abort(self, ctx):\n        self.teardown_cluster(ctx)"),
    ("the webhook does not wait for the name of the tunnel", "drivers.py", 'env={"DETECTION_DNS_WAIT": "720"}, ', ""),
    ("the polling variant is recorded as the webhook", "drivers.py", '"argocd/set-detection.sh", "poll", "dev"]', '"argocd/set-detection.sh", "webhook", "dev"]'),
    ("the recorded variant is not compared", "drivers.py", 'status.get("recorded_variant") == self.variant and status.get("consistent") is True', "True"),
    ("the pull abort leaves the webhook", "drivers.py", "        self.stop_watch()\n        self.remove_hooks(ctx)\n        self.teardown_cluster(ctx)", "        self.stop_watch()\n        self.teardown_cluster(ctx)"),
    ("the watch is not stopped", "drivers.py", "    def stop_watch(self):\n        if self.watch is not None:\n            self.watch.stop()", "    def stop_watch(self):\n        if self.watch is not None:\n            pass"),
    ("the watch ignores the explicit kubeconfig", "drivers.py", '"watch", "--kubeconfig", ctx.kubeconfig,', '"watch", "--kubeconfig", "/nonexistent",'),
    ("an operation that is running is a success", "drivers.py", '{"Succeeded": "success", "Failed": "failure", "Error": "failure"}', '{"Succeeded": "success", "Running": "success", "Failed": "failure", "Error": "failure"}'),
    ("the scripts run with the tools of the user", "drivers.py", 'return {"PATH": f"{repo}/.tools/bin:{os.environ.get(\'PATH\', \'\')}", "KIND_KUBECONFIG_DIR": ctx.kube_dir}', 'return {"PATH": os.environ.get("PATH", "")}'),
    ("the cluster is kept without --keep", "drivers.py", "        if ctx.keep:\n            ctx.out", "        if True:\n            ctx.out"),
    ("the runner name is not redacted", "drivers.py", 'f.write(re.sub(r"(Runner name: \')[^\']*(\')", r"\\1<redacted>\\2", text))', "f.write(text)"),
    ("the runner runs without --github", "run.py", "    if not a.github:", "    if False:"),
    ("a leak of the user name is not found", "run.py", "            if any(x.encode() in data for x in needles if x):", "            if False:"),
    ("the checksums leave a file out", "run.py", '            if n != "SHA256SUMS":\n                with open(p, "rb") as h:', '            if n != "SHA256SUMS" and not n.endswith(".dat"):\n                with open(p, "rb") as h:'),
]


def run_self_test():
    ok = True
    base = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ))
    if base.returncode != 0:
        print("FAIL self-test: the tests fail on the unmodified code, so no defect could be told apart\n" + base.stderr[-800:])
        return 1
    for name, fname, old, new in DEFECTS:
        d = tempfile.mkdtemp()
        try:
            shutil.copytree(os.path.join(SRC_ROOT, "experiments"), os.path.join(d, "experiments"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
            os.symlink(os.path.join(SRC_ROOT, "scripts"), os.path.join(d, "scripts"))
            os.symlink(os.path.join(SRC_ROOT, "argocd"), os.path.join(d, "argocd"))
            os.symlink(os.path.join(SRC_ROOT, "docs"), os.path.join(d, "docs"))
            path = os.path.join(d, "experiments", fname if fname in ("run.py", "cell_tables.py", "matrix_tables.py") else os.path.join("xp", fname))
            src = cat(path)
            if src.count(old) < 1:
                print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found in {fname})")
                ok = False
                continue
            write(path, src.replace(old, new, 1))
            r = subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ, XP_ROOT=os.path.join(d, "experiments")), timeout=600)
            if r.returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                ok = False
            elif any(x in r.stderr for x in ("ModuleNotFoundError", "ImportError", "SyntaxError", "IndentationError")):
                print(f"FAIL self-test: the defect '{name}' breaks the code instead of failing a test")
                ok = False
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    return 0 if ok else 1


def report(path):
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    with open(path, "w") as f:
        f.write("class\tcase\n")
        for group in suite:
            for t in group:
                c, n = t.id().split(".", 1)[1].split(".", 1)
                f.write(f"{c}\t{n[5:] if n.startswith('test_') else n}\n")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(run_self_test())
    if "--report" in sys.argv:
        report(sys.argv[sys.argv.index("--report") + 1])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
