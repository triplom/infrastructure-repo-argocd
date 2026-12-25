#!/usr/bin/env python3
"""Tests of the experiment runner (spec 013a): the classification of a result, the guards, the Git stimulus and its revert against a local bare repository, the observation, the call
sequence of each driver against a fake command runner, and the scenario `incremental-change` end to end against a fake world (a local origin, a fake pipeline, a fake treatment) including
every failure path that must end in the abort phase. No network, no cluster, no GitHub.

usage: runner_test.py [--report FILE] | --self-test [TEXT] [--learn]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import base64
import concurrent.futures
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ROOT = os.environ.get("XP_ROOT", os.path.join(SRC_ROOT, "experiments"))
sys.path.insert(0, ROOT)
import cell_tables  # noqa: E402
import defects_check  # noqa: E402
import matrix_tables  # noqa: E402
import plot_samples  # noqa: E402
import plot_scale  # noqa: E402
from xp import bootstrap, core, drivers, gitops, observe, results, sampler, scenarios, synthetic  # noqa: E402
from xp.core import Clock, Ctx, NoManualCorrection, Out, Refused  # noqa: E402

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


def read_csv_rows(path):
    import csv
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def read_rows(path):
    return [json.loads(line) for line in cat(path).splitlines()]


class FakeClock(Clock):
    def __init__(self):
        self.t = 1_800_000_000.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.t > 1_800_000_000.0 + 6 * 3600:
            raise AssertionError("a wait that nothing bounds: the fake clock is more than six hours on")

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
        self.calls, self.routes, self.spawned, self.cleaned = [], list(routes), [], []

    def run(self, args, cwd=None, env=None, timeout=None, stdin=None, clean=False):
        self.calls.append((list(args), cwd, env))
        self.cleaned.append(clean)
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


def make_ctx(tmp, sh=None, treatment="pull-polling", mem=8000, load=0.5, keep=False, push_repo="", scenario="incremental-change", **ctx_kw):
    evid, work = os.path.join(tmp, "evid"), os.path.join(tmp, "work")
    os.makedirs(os.path.join(evid, "ci"), exist_ok=True)
    os.makedirs(os.path.join(work, "kube"), exist_ok=True)
    ctx = Ctx(sh or FakeSh(), FakeClock(), treatment, scenario, evid, work, os.path.join(tmp, "repo"), push_repo, "run-1", keep=keep, numbers=numbers(mem, load), out=lambda *_: None, **ctx_kw)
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
    def test_a_clean_command_gets_the_given_environment_and_nothing_else(self):
        with unittest.mock.patch.dict(os.environ, {"XP_LEAK": "yes"}):
            sh = core.Sh(dict(os.environ, XP_BASE="yes"))
            out = sh.run(["/usr/bin/env"], env={"ONLY": "this"}, clean=True).out.split()
            self.assertEqual(out, ["ONLY=this"])
            self.assertIn("XP_BASE=yes", sh.run(["/usr/bin/env"], env={"ONLY": "this"}).out)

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

    def test_wait_until_gives_up_within_one_interval_of_the_limit_and_not_much_later(self):
        c = FakeClock()
        self.assertFalse(core.wait_until(c, 20, lambda: False, interval=5))
        self.assertLessEqual(c.t - 1_800_000_000.0, 25)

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

    def person(self, message="a person commits to main"):
        """A commit that no pipeline made (it changes nothing)."""
        git("pull", "-q", "--rebase", "origin", "main", cwd=self.seed)
        git("commit", "--allow-empty", "-q", "-m", message, cwd=self.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.seed)

    def head(self):
        return git("rev-parse", "main", cwd=self.bare)

    def head_of(self, branch):
        """The commit a branch of the bare repository points at, or None when there is no such branch."""
        try:
            return git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", cwd=self.bare)
        except RuntimeError:
            return None


class Recording:
    """The command runner of the code under test, recording every command; `before(cmd)` runs first (it moves the origin between two commands of the code under test)."""

    def __init__(self, inner, before=None):
        self.inner, self.before, self.cmds = inner, before, []

    def run(self, cmd, **kw):
        if self.before:
            self.before(cmd)
        self.cmds.append(cmd)
        return self.inner.run(cmd, **kw)

    def pushes(self):
        return [c for c in self.cmds if "push" in c]

    def forced(self):
        return [c for c in self.cmds if any(x in ("-f", "--force") or x.startswith("--force") for x in c)]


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

    def test_a_revert_fetches_first_so_that_the_bot_commit_that_came_before_is_no_reason_to_push_twice(self):
        change = self.work.commit_change("app1", "run-1", "test: a change")
        self.origin.bot(NEW_TAG)
        self.work.sh = Recording(self.work.sh)
        revert = self.work.revert(change)
        self.assertEqual(self.origin.head(), revert)
        self.assertEqual(len(self.work.sh.pushes()), 1, "it started from origin/main: the push is not refused")
        self.assertEqual(self.work.sh.forced(), [])

    def test_a_revert_refused_because_main_moved_after_the_fetch_is_rebased_pushed_again_and_never_forced(self):
        change = self.work.commit_change("app1", "run-1", "test: a change")
        moved = []

        def move(cmd):
            if "push" in cmd and not moved:
                moved.append(1)
                self.origin.bot(NEW_TAG)
        self.work.sh = Recording(self.work.sh, move)
        revert = self.work.revert(change)
        self.assertEqual(self.origin.head(), revert)
        self.assertEqual(len(self.work.sh.pushes()), 2)
        self.assertEqual(self.work.sh.forced(), [])
        self.assertIn("chore: update dev image tags", git("log", "--format=%s", "main", cwd=self.origin.bare), "the commit that came meanwhile is still there")
        self.assertEqual(self.work.overlay_tag("app1"), NEW_TAG)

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

    def test_a_revert_that_needed_no_operation_leaves_the_last_operation_alone(self):
        """A refused change was never applied, so after its revert the Application is Synced with nothing to do: ArgoCD starts no operation and the last one is still the Failed one."""
        self.assertTrue(observe.converged(application(phase="Failed"), "r1", operation=False))
        self.assertTrue(observe.converged(application(phase="Succeeded"), "r1", operation=False))
        for bad in (application(sync="OutOfSync", phase="Failed"), application(health="Degraded"), application(rev="r0"), application(operation={"sync": {}})):
            self.assertFalse(observe.converged(bad, "r1", operation=False))
        self.assertFalse(observe.converged(application(phase="Failed"), "r1"), "when an operation was needed, a Failed one is not convergence")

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
        self.clock, self.commits_tag = None, True
        self.revert_tag = None  # the tag the pipeline writes after the revert (the baseline unless a test says otherwise)
        self.on_wait = None  # called with the number of the wait, before the run is awaited: a person or a pipeline commits meanwhile

    def find_run(self, workflow, sha, tries=60):
        if sha in self.no_run_for:
            return None
        self.runs[str(len(self.runs) + 100)] = sha
        return str(len(self.runs) + 99)

    def wait_run(self, run_id, limit=2700):
        self.waited.append(run_id)
        n = len(self.waited)
        if self.on_wait:
            self.on_wait(n)
        if self.commits_tag:
            self.origin.bot(NEW_TAG if n == 1 else (self.revert_tag or BASE_TAG))
        if self.clock is not None:
            self.clock.sleep(40)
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

    def begin(self, ctx, existing=True):
        self.calls.append("begin")
        self.begin_existing = existing

    def run_checks(self, ctx, run_id):
        self.calls.append("run_checks")

    manual_action = "the action of a person"
    empty_step = "1. an empty environment"
    cluster, detects, first_run, events_seen = None, True, "900", None

    def bring_up(self, ctx, work):
        self.calls.append("bring_up")
        if self.fail == "bring_up":
            ctx.check("the environment is up", False)

    def deploy_baseline(self, ctx, work, base_sha):
        self.calls.append("deploy_baseline")
        return BASE_TAG

    def connect(self, ctx):
        self.calls.append("connect")

    def await_delivered(self, ctx, work, revision, new_tag):
        self.calls.append("await_delivered")
        if self.fail == "await_delivered":
            ctx.check("the change is delivered", False)
        self.deployed = new_tag

    apps = ("app1", "app2", "php-web-app")
    extra_files = {}
    ready_never = ()

    def scale_files(self, ctx, work, names):
        self.calls.append("scale_files")
        self.scale_names = list(names)
        self.apps = ("app1", "app2", "php-web-app", *names)
        return dict(self.extra_files)

    use_branch = False
    branch = None
    ready_offset = 0

    def stimulus_branch(self, ctx):
        self.calls.append("stimulus_branch")
        self.branch = f"{ctx.run_id}-scale" if self.use_branch else None
        return self.branch

    def first_deploy(self, ctx, work, base_sha):
        self.calls.append("first_deploy")
        self.main_at_action = self.origin.head()
        self.branch_at_action = self.origin.head_of(self.branch) if self.branch else None
        self.acted_at = ctx.clock.utc_ms()
        ctx.clock.sleep(40)
        return self.first_run

    def collect_first_deploy(self, ctx, work, revision, run_id, ts_action):
        self.calls.append("collect_first_deploy")
        self.revision_collected = revision
        if self.fail == "collect_first_deploy":
            ctx.check("every application is Ready", False)
            return
        apps = [a for a in self.apps]
        names = [("change_detected", 12, None), ("apply_started", 13, None)] + [("apply_finished", 20 + i, a) for i, a in enumerate(apps)] + [("ready", 30 + i + self.ready_offset, a) for i, a in enumerate(apps)] + [("all_ready", 29 + len(apps) + self.ready_offset, None)]
        if run_id:
            names = [("build_started", 5, None), ("image_pushed", 9, None), ("manifest_committed", 10, None)] + names
        E.append(ctx.events, [E.make(ctx.run_id, ctx.scenario, ctx.treatment, n, "harness", ts=shift(ts_action, d), env="dev", app=a) for n, d, a in names])

    begin_takes, heal_in = 0, 14

    def begin_correction(self, ctx, work):
        self.calls.append("begin_correction")
        self.acted_at = ctx.clock.utc_ms()
        if self.fail == "no_manual":
            raise NoManualCorrection("this treatment has nothing to correct a drift by hand")
        ctx.clock.sleep(self.begin_takes)
        self.cluster.schedule_heal(self.heal_in)
        return "above-700"

    def end_correction(self, ctx, work, handle):
        self.calls.append("end_correction")
        self.handle = handle
        rows = read_csv_rows(ctx.path("samples.csv"))
        self.samples_at_end = (len(rows), rows[-1]["replicas"], rows[-1]["tag"])
        ctx.clock.sleep(40)
        return "700"

    def collect_drift(self, ctx, work, app, ts_injected, run_id, conclusion):
        self.calls.append("collect_drift")
        rows = []
        if self.detects:
            rows += [E.make(ctx.run_id, ctx.scenario, ctx.treatment, "drift_detected", "harness", ts=shift(ts_injected, 2), env="dev", app=app),
                     E.make(ctx.run_id, ctx.scenario, ctx.treatment, "apply_started", "harness", ts=shift(ts_injected, 3), env="dev"),
                     E.make(ctx.run_id, ctx.scenario, ctx.treatment, "apply_finished", "harness", ts=shift(ts_injected, 4), env="dev", app=app)]
        if run_id:
            manual = next(r["ts"] for r in read_rows(ctx.events) if r["event"] == "manual_action")
            rows += [E.make(ctx.run_id, ctx.scenario, ctx.treatment, n, "harness", ts=shift(manual, d), env="dev", app=app if n == "apply_finished" else None)
                     for n, d in (("build_started", 5), ("image_pushed", 9), ("manifest_committed", 10), ("change_detected", 12), ("apply_started", 13), ("apply_finished", 20))]
        E.append(ctx.events, rows)
        if run_id:
            return "success" if conclusion == "success" else "failure"
        return "success" if self.detects else "none"

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag):
        self.calls.append("collect")
        if self.fail == "collect":
            ctx.check("the events are collected", False)
            return
        self.deployed = self.collected_tag = new_tag
        c = ctx.clock
        rows = []
        for name, delta, app in (("build_started", 10, None), ("image_pushed", 30, None), ("manifest_committed", 40, None), ("change_detected", 45, None), ("apply_started", 46, None),
                                 ("apply_finished", 50, "app1"), ("ready", 60, "app1"), ("all_ready", 60, None)):
            rows.append(E.make(ctx.run_id, ctx.scenario, ctx.treatment, name, "harness", ts=c.ts(delta), env="dev", app=app))
        E.append(ctx.events, rows)
        c.sleep(61)

    def reported(self, ctx, conclusion):
        return "success"

    def settle(self, ctx, work, final_sha, base_tag, operation=True):
        self.calls.append("settle")
        self.settle_operation = operation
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


def shift(ts, seconds):
    return E.fmt_ts(datetime.datetime.fromtimestamp(E.parse_ts(ts) + seconds, datetime.timezone.utc))


class FakeCluster:
    """The Deployment app1 of dev as the commands of the fake world change it. `heals_after` seconds after a drift it is back to the baseline, as under a controller with self-heal; None: it
    stays until `heal()`. `holds` False: a command that exits 0 and changes nothing. A change takes `settle` seconds to roll out; a Deployment that was deleted has no ready pod until then."""

    def __init__(self, clock, heals_after=None, holds=True, settle=2):
        self.clock, self.heals_after, self.holds, self.settle = clock, heals_after, holds, settle
        self.base = {"replicas": 1, "tag": BASE_TAG}
        self.live, self.present, self.generation, self.uid, self.fresh = dict(self.base), True, 1, "uid-1", False
        self.drifted_at, self.changed_at, self.commands, self.heal_at = None, clock.now() - 1000, [], None

    def drift(self, kind, tag=None):
        now = self.clock.now()
        if not self.holds:
            return
        if kind == "scale":
            self.live["replicas"] = 5
        elif kind == "edit":
            self.live["tag"] = tag
        else:
            self.present = False
        self.generation += 1
        self.drifted_at = self.changed_at = now

    def schedule_heal(self, delay):
        """A person's action that corrects the drift when its apply runs, `delay` seconds from now."""
        self.heal_at = self.clock.now() + delay

    def heal(self):
        if self.drifted_at is None:
            return
        if not self.present:
            self.uid, self.fresh = f"uid-{self.generation + 1}", True
        self.present, self.live = True, dict(self.base)
        self.generation += 1
        self.drifted_at, self.changed_at = None, self.clock.now()

    def document(self):
        settled = self.clock.now() - self.changed_at >= self.settle
        n = self.live["replicas"]
        ready = n if settled else (0 if self.fresh else min(n, self.base["replicas"]))
        if settled:
            self.fresh = False
        return {"metadata": {"name": "app1", "generation": self.generation, "uid": self.uid},
                "spec": {"replicas": n, "template": {"spec": {"containers": [{"name": "app1", "image": f"ghcr.io/triplom/app1:{self.live['tag']}"}]}}},
                "status": {"observedGeneration": self.generation, "replicas": n, "updatedReplicas": n if settled else 0, "readyReplicas": ready, "availableReplicas": ready}}

    def route(self, a, c, e):
        if a[0] != "kubectl" or "-n" not in a or a[a.index("-n") + 1] != "app1-dev":
            return None
        rest = a[a.index("-n") + 2:]
        if rest[0] not in ("get", "scale", "set", "delete") or "deployment" not in " ".join(rest):
            return None
        if self.drifted_at is not None and self.heals_after is not None and self.clock.now() - self.drifted_at >= self.heals_after:
            self.heal()
        if self.heal_at is not None and self.clock.now() >= self.heal_at:
            self.heal_at = None
            self.heal()
        if rest[0] == "get":
            if not self.present:
                return Out(1, "", 'Error from server (NotFound): deployments.apps "app1" not found')
            return Out(0, json.dumps(self.document()), "")
        self.commands.append(rest)
        kind = {"scale": "scale", "set": "edit", "delete": "delete"}[rest[0]]
        self.drift(kind, rest[-1].split(":")[-1] if kind == "edit" else None)
        return Out(0, "ok\n", "")


def world_routes(origin, drv, uid_box):
    """The commands of the fake world: events.py for real (except the clocks), the CI collector, kubectl."""
    events_py = os.path.join(core.REPO, "scripts", "events", "events.py")  # the path the code under test builds: in a copy of the self-test it is the copy's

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
            override = getattr(drv, "images_state", None)
            state = (override.get(label) if isinstance(override, dict) else override) or ("built" if built else "reused")
            apps = ("app1", "app2", "php-web-app") if label in ("run-first-deploy", "run-manual-action") else ("app1",)
            write(os.path.join(dest, label, "images.json"), json.dumps([{"name": a, "tag": tag, "state": state} for a in apps]))
            write(os.path.join(dest, label, "run.json"), "{}")
            write(os.path.join(dest, label, "job.log"), "log\n")
            return Out(0, "", "")
        if a[0] == "kubectl":
            if "deployment" in a:
                return Out(0, json.dumps(deployment(tag=drv.deployed)), "")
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

    def failed_checks(self, ctx):
        return [line for line in cat(ctx.path("checks.tsv")).splitlines() if line.endswith("FAIL")]

    def test_a_commit_of_a_person_among_the_four_fails_the_count_of_commits(self):
        ctx, work = self.build()
        self.gh.on_wait = lambda n: self.origin.person() if n == 2 else None
        scenarios.run(ctx, self.drv, work, self.gh)
        self.assertTrue([l for l in self.failed_checks(ctx) if "exactly four commits" in l], cat(ctx.path("checks.tsv")))

    def test_a_revert_whose_run_built_an_image_fails_the_cell(self):
        ctx, work = self.build()
        self.drv.images_state = {"run-revert": "built"}
        scenarios.run(ctx, self.drv, work, self.gh)
        self.assertTrue([l for l in self.failed_checks(ctx) if "the revert built nothing" in l], cat(ctx.path("checks.tsv")))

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

    def settle_ctx(self, app):
        route = lambda a, c, e: Out(0, json.dumps(app), "") if "get" in a and "application" in a else None  # noqa: E731
        return self.ctx("pull-polling", [route])

    def test_the_pull_driver_settles_after_the_revert_of_a_refused_change_although_its_last_operation_failed(self):
        """Found by the first real invalid-manifest cell: the revert of a change that was never applied starts no sync, so the Application is Synced and Healthy at the head with the operation of the refused change still the last one (Failed)."""
        app = application(phase="Failed", rev="f" * 40)
        app["metadata"] = {"name": "app1-dev", "managedFields": [{"manager": "x"}]}
        ctx = self.settle_ctx(app)
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.settle(ctx, self.work(), "f" * 40, BASE_TAG, operation=False)
        self.assertEqual(ctx.failed, 0, cat(ctx.path("checks.tsv")))
        self.assertLess(ctx.clock.now() - 1_800_000_000.0, 30, "it did not wait for an operation that never comes")
        settled = read_json(ctx.path("applications-settled.json"))
        self.assertEqual(settled["status"]["operationState"]["phase"], "Failed")
        self.assertNotIn("managedFields", settled["metadata"])

    def test_the_pull_driver_still_waits_for_a_succeeded_operation_after_a_revert_that_started_one(self):
        ctx = self.settle_ctx(application(phase="Failed", rev="f" * 40))
        drv = drivers.PullPollDriver(None, os.path.join(self.tmp, "pull"), "")
        drv.settle(ctx, self.work(), "f" * 40, BASE_TAG)
        self.assertEqual(ctx.failed, 1)
        self.assertGreaterEqual(ctx.clock.now() - 1_800_000_000.0, 900)
        self.assertTrue(os.path.isfile(ctx.path("applications-settled.json")), "the last state is kept even when the check failed")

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
        drv = drivers.PullPollDriver(None, SRC_ROOT, "")
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, "")
        drv.collect(ctx, W(), "c" * 40, 7, "2026-01-01T00:00:00.000Z", NEW_TAG)
        return ctx

    def parser_accepts(self, cmd):
        """The command goes through the real argument parser of the collector (a `gh` that always fails stands in for the network): a rejected flag prints the usage."""
        fake = os.path.join(self.tmp, "fakebin")
        write(os.path.join(fake, "gh"), "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(fake, "gh"), 0o755)
        self.assertTrue(os.path.isfile(cmd[1]), f"the collector the driver names does not exist: {cmd[1]}")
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
    r = results.make("run-1", kw.pop("scenario", "incremental-change"), kw.pop("treatment", "pull-polling"), kw.pop("reported", "success"), kw.pop("reached", True), kw.pop("unchanged", False), kw.pop("service_kept", True),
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

    def test_the_parameters_and_the_cells_that_are_not_run_are_tables_of_the_json(self):
        data = matrix_tables.load()
        params = matrix_tables.parameters_table(data)
        self.assertIn("| `drift_window_seconds` | 240 |", params)
        self.assertIn("| `drift_limit_seconds` | 300 |", params)
        data["parameters"]["drift_window_seconds"] = 111
        self.assertIn("| `drift_window_seconds` | 111 |", matrix_tables.parameters_table(data))
        self.assertIn("| `drift_limit_seconds` | 300 |", matrix_tables.parameters_table(data))
        data = matrix_tables.load()
        not_run = matrix_tables.not_run_table(data)
        self.assertEqual(len(not_run.splitlines()), 2 + sum(len(s.get("not_run", [])) for s in data["scenarios"]))
        self.assertIn("| `first-deploy` | `pull-webhook` | hypothesis", not_run)
        self.assertNotIn("incremental-change", not_run)
        data["scenarios"][0]["not_run"] = ["push"]
        self.assertIn("`push`", matrix_tables.not_run_table(data))

    def test_the_scale_parameters_and_the_cell_of_the_scales_that_is_not_run_are_in_the_tables(self):
        data = matrix_tables.load()
        params = matrix_tables.parameters_table(data)
        self.assertIn("| `scale_ready_limit_seconds` | 900 |", params)
        self.assertIn("| `scale_synthetic` | scale-3: 0, scale-5: 2, scale-10: 7 |", params)
        self.assertIn("| `promotion` | source: dev, target: qa, lag_app: app2, lag_tag: sha-9422a87, ready_limit_seconds: 900 |", params)
        data["parameters"]["scale_synthetic"] = {"scale-3": 0, "scale-5": 3, "scale-10": 7}
        self.assertIn("| `scale_synthetic` | scale-3: 0, scale-5: 3, scale-10: 7 |", matrix_tables.parameters_table(data))
        self.assertEqual(sorted(data["parameters"]), sorted(matrix_tables.PARAMETER_TEXT), "every parameter of the matrix has its meaning in the table, and no meaning is left without a parameter")
        not_run = matrix_tables.not_run_table(matrix_tables.load())
        self.assertIn("| `scale-3`, `scale-5`, `scale-10` | `pull-webhook` | hypothesis, no run tests it", not_run)
        self.assertIn("first deploy of N applications detects nothing", not_run)

    def test_the_markers_of_each_table_are_required_and_each_block_is_read_back(self):
        data = matrix_tables.load()
        doc = "\n".join([matrix_tables.BEGIN, matrix_tables.table(data), matrix_tables.END, matrix_tables.P_BEGIN, matrix_tables.parameters_table(data), matrix_tables.P_END, matrix_tables.N_BEGIN,
                          matrix_tables.not_run_table(data), matrix_tables.N_END])
        self.assertEqual(matrix_tables.document_parameters(doc), matrix_tables.parameters_table(data))
        self.assertEqual(matrix_tables.document_not_run(doc), matrix_tables.not_run_table(data))
        with self.assertRaises(ValueError):
            matrix_tables.document_parameters(doc.replace(matrix_tables.P_BEGIN, ""))
        with self.assertRaises(ValueError):
            matrix_tables.document_not_run(doc.replace(matrix_tables.N_END, ""))

    def test_the_check_names_the_table_that_differs_and_the_write_repairs_all_of_them(self):
        keep = matrix_tables.DOC
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "doc.md")
            write(copy, cat(keep))
            matrix_tables.DOC = copy
            try:
                self.assertEqual(matrix_tables.main(["--check"]), 0)
                write(copy, cat(copy).replace("| 240 |", "| 241 |", 1).replace("`pull-webhook` | hypothesis", "`pull-webhook` | guess", 1))
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(matrix_tables.main(["--check"]), 1)
                self.assertIn("parameters", err.getvalue())
                self.assertIn("not-run", err.getvalue())
                self.assertNotIn("table,", err.getvalue())
                self.assertEqual(matrix_tables.main(["--write"]), 0)
                self.assertEqual(matrix_tables.main(["--check"]), 0)
                self.assertEqual(cat(copy), cat(keep))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(matrix_tables.main(["--nothing"]), 2)
            finally:
                matrix_tables.DOC = keep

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
        self.assertTrue(all(s["sub_spec"] in ("013a", "013b", "013c", "013d", "013e", "013f") for s in data["scenarios"]))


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


def deployment(replicas=1, tag=BASE_TAG, ready=None, available=None, updated=None, status_replicas=None, generation=1, observed=None, uid="u1", container="app1"):
    return {"metadata": {"name": "app1", "generation": generation, "uid": uid},
            "spec": {"replicas": replicas, "template": {"spec": {"containers": [{"name": container, "image": f"ghcr.io/triplom/app1:{tag}"}]}}},
            "status": {"observedGeneration": generation if observed is None else observed, "replicas": replicas if status_replicas is None else status_replicas,
                       "updatedReplicas": replicas if updated is None else updated, "readyReplicas": replicas if ready is None else ready, "availableReplicas": replicas if available is None else available}}


class SamplerTests(unittest.TestCase):
    """The one-second sampler of the Deployment (spec 013b, b17 to b19): what a row is, when a sample is the baseline, when a drift took hold, what `service_kept` says."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_largest_gap_between_two_rows_is_a_number_and_a_run_of_one_row_has_none(self):
        rows = lambda *t: [{"seconds": x} for x in t]
        self.assertEqual(sampler.max_gap(rows(0.6, 1.6, 8.0, 9.0)), 6.4)
        self.assertEqual(sampler.max_gap(rows(0.6, 1.6, 2.6)), 1.0)
        self.assertEqual(sampler.max_gap(rows(0.6)), 0.0)
        self.assertEqual(sampler.max_gap([]), 0.0)
        self.assertEqual(sampler.max_gap(rows(5.0, 3.0)), 0.0)

    def world(self, **kw):
        ctx = make_ctx(self.tmp, FakeSh(), scenario="drift-scale")
        cluster = FakeCluster(ctx.clock, **kw)
        ctx.sh.routes.insert(0, cluster.route)
        return ctx, cluster

    def test_a_deployment_is_read_into_a_row_with_the_explicit_kubeconfig(self):
        ctx = make_ctx(self.tmp, FakeSh([lambda a, c, e: Out(0, json.dumps(deployment(replicas=3, ready=2, available=2, updated=3, generation=4, uid="x")), "")]), scenario="drift-scale")
        row = sampler.read(ctx, "app1")
        want = dict(state="present", generation=4, uid="x", replicas=3, status_replicas=3, ready=2, available=2, updated=3, tag=BASE_TAG, container="app1", call_ms=0)
        for k, v in want.items():
            self.assertEqual(row[k], v, k)
        call = ctx.sh.calls[0][0]
        self.assertEqual(call[:3], ["kubectl", "--kubeconfig", ctx.kubeconfig])
        self.assertIn("app1-dev", call)

    def test_a_deployment_the_api_does_not_know_is_absent_and_any_other_failure_is_an_error(self):
        ctx = make_ctx(self.tmp, FakeSh([lambda a, c, e: Out(1, "", 'Error from server (NotFound): deployments.apps "app1" not found')]), scenario="drift-scale")
        row = sampler.read(ctx, "app1")
        self.assertEqual((row["state"], row["available"], row["replicas"]), ("absent", 0, 0))
        ctx = make_ctx(self.tmp, FakeSh([lambda a, c, e: Out(1, "", "connection refused")]), scenario="drift-scale")
        row = sampler.read(ctx, "app1")
        self.assertEqual((row["state"], row["available"]), ("error", None))

    def test_a_status_without_counts_means_zero_as_the_api_omits_them(self):
        doc = deployment()
        doc["status"] = {"observedGeneration": 1}
        row = sampler.parse(doc)
        self.assertEqual((row["ready"], row["available"], row["updated"], row["status_replicas"]), (0, 0, 0, 0))

    def test_a_rollout_is_complete_only_when_every_count_equals_the_replicas_and_the_generation_is_observed(self):
        self.assertTrue(sampler.is_complete(sampler.parse(deployment())))
        for label, d in (("not ready", deployment(ready=0, available=0)), ("not available", deployment(available=0)), ("not updated", deployment(updated=0)),
                         ("generation not observed", deployment(generation=2, observed=1)), ("an extra pod", deployment(status_replicas=2)), ("no replicas", deployment(replicas=0))):
            self.assertFalse(sampler.is_complete(sampler.parse(d)), label)
        self.assertFalse(sampler.is_complete(sampler.absent_row()))

    def test_a_row_is_the_baseline_only_when_replicas_and_tag_equal_and_the_rollout_is_complete(self):
        base = sampler.parse(deployment())
        self.assertTrue(sampler.is_baseline(sampler.parse(deployment(generation=7, uid="other")), base))
        for label, d in (("replicas", deployment(replicas=5)), ("tag", deployment(tag="sha-3333333")), ("not ready", deployment(ready=0, available=0)), ("not updated", deployment(updated=0))):
            self.assertFalse(sampler.is_baseline(sampler.parse(d), base), label)
        self.assertFalse(sampler.is_baseline(sampler.absent_row(), base))

    def test_a_drift_took_hold_when_a_sample_differs_or_the_deployment_changed_before_the_first_sample(self):
        base = sampler.parse(deployment(generation=1, uid="a"))
        same = sampler.parse(deployment(generation=1, uid="a"))
        self.assertFalse(sampler.took_hold([], base))
        self.assertFalse(sampler.took_hold([same, same], base))
        self.assertTrue(sampler.took_hold([same, sampler.parse(deployment(replicas=5, generation=2, uid="a"))], base))
        self.assertTrue(sampler.took_hold([sampler.parse(deployment(generation=3, uid="a"))], base))
        self.assertTrue(sampler.took_hold([sampler.parse(deployment(generation=1, uid="b"))], base))
        self.assertTrue(sampler.took_hold([sampler.absent_row()], base))

    def test_the_service_was_kept_when_every_row_had_an_available_replica(self):
        ok = sampler.parse(deployment())
        self.assertIs(sampler.service_kept([ok, ok]), True)
        self.assertIs(sampler.service_kept([ok, sampler.absent_row(), ok]), False)
        self.assertIs(sampler.service_kept([ok, sampler.parse(deployment(ready=0, available=0))]), False)
        self.assertIsNone(sampler.service_kept([ok, sampler.error_row()]))
        self.assertIs(sampler.service_kept([sampler.absent_row(), sampler.error_row()]), False)
        self.assertIsNone(sampler.service_kept([]))

    def test_sampling_takes_one_row_per_second_and_stops_at_the_first_corrected_sample(self):
        ctx, cluster = self.world(heals_after=3)
        base = sampler.baseline(ctx, "app1")
        cluster.drift("scale")
        t0, rows = ctx.clock.now(), []
        corrected = sampler.sample_until(ctx, "app1", base, t0, 60, rows)
        self.assertIsNotNone(corrected)
        self.assertIs(rows[-1], corrected)
        self.assertEqual([r["seconds"] for r in rows], [float(i) for i in range(len(rows))])
        self.assertEqual(rows[0]["replicas"], 5)
        self.assertEqual(rows[-1]["replicas"], 1)
        self.assertGreaterEqual(corrected["seconds"], 5.0)
        lines = cat(ctx.path("samples.csv")).splitlines()
        self.assertEqual(lines[0], ",".join(sampler.FIELDS))
        self.assertEqual(len(lines), len(rows) + 1)

    def test_a_drift_that_stays_is_sampled_to_the_window_and_then_given_up(self):
        ctx, cluster = self.world(heals_after=None)
        base = sampler.baseline(ctx, "app1")
        cluster.drift("edit", "sha-3333333")
        rows = []
        self.assertIsNone(sampler.sample_until(ctx, "app1", base, ctx.clock.now(), 10, rows))
        self.assertEqual([r["seconds"] for r in rows][-2:], [9.0, 10.0])
        self.assertEqual(len(rows), 11)

    def test_a_second_phase_appends_to_the_same_file_without_a_second_header(self):
        ctx, cluster = self.world(heals_after=None)
        base = sampler.baseline(ctx, "app1")
        cluster.drift("scale")
        t0, rows = ctx.clock.now(), []
        sampler.sample_until(ctx, "app1", base, t0, 5, rows)
        cluster.heal()
        self.assertIsNotNone(sampler.sample_until(ctx, "app1", base, t0, 60, rows))
        lines = cat(ctx.path("samples.csv")).splitlines()
        self.assertEqual(sum(1 for line in lines if line.startswith("seconds,")), 1)
        self.assertEqual(len(lines), len(rows) + 1)

    def test_an_injection_that_changed_nothing_is_noticed_at_the_first_sample(self):
        ctx, cluster = self.world(holds=False)
        base = sampler.baseline(ctx, "app1")
        cluster.drift("scale")
        with self.assertRaises(sampler.NotHeld):
            sampler.sample_until(ctx, "app1", base, ctx.clock.now(), 60, [])
        self.assertEqual(len(cat(ctx.path("samples.csv")).splitlines()), 2)

    def test_the_baseline_of_a_deployment_that_is_not_ready_is_refused(self):
        ctx, cluster = self.world()
        cluster.changed_at = ctx.clock.now()
        with self.assertRaises(Refused):
            sampler.baseline(ctx, "app1")

    def test_a_deployment_that_is_gone_before_the_injection_is_refused(self):
        ctx, cluster = self.world()
        cluster.present = False
        with self.assertRaises(Refused):
            sampler.baseline(ctx, "app1")

    def test_a_sample_is_taken_every_second_even_when_the_call_takes_time(self):
        ctx, cluster = self.world(heals_after=None)
        base = sampler.baseline(ctx, "app1")
        cluster.drift("scale")
        real_run = ctx.sh.run

        def slow(args, cwd=None, env=None, timeout=None, stdin=None):
            ctx.clock.sleep(0.25)
            return real_run(args, cwd, env, timeout, stdin)

        ctx.sh.run = slow
        rows = []
        sampler.sample_until(ctx, "app1", base, ctx.clock.now(), 3, rows)
        self.assertEqual([r["call_ms"] for r in rows][:2], [250, 250])
        self.assertEqual([r["seconds"] for r in rows][:3], [0.25, 1.25, 2.25])


class GhDispatchTests(unittest.TestCase):
    def test_the_dispatch_is_one_attempt_and_names_the_repository_the_workflow_and_main(self):
        sh = FakeSh([lambda a, c, e: Out(1, "", "HTTP 500")])
        with self.assertRaises(RuntimeError):
            gitops.Gh(sh, FakeClock(), "o/r").dispatch("w.yaml", "main")
        self.assertEqual(len(sh.calls), 1)
        call = sh.calls[0][0]
        for part in ("workflow", "run", "w.yaml", "--repo", "o/r", "--ref", "main"):
            self.assertIn(part, call)

    def test_the_latest_run_id_is_zero_when_there_is_no_run(self):
        sh = FakeSh([lambda a, c, e: Out(0, "\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").latest_run_id("w.yaml"), 0)
        sh = FakeSh([lambda a, c, e: Out(0, "123\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").latest_run_id("w.yaml"), 123)
        for part in ("--repo", "o/r", "--workflow", "w.yaml", "--limit", "1", "databaseId"):
            self.assertIn(part, " ".join(sh.calls[0][0]))

    def test_the_dispatched_run_is_the_lowest_one_above_the_run_before_and_of_the_event_dispatch(self):
        clock = FakeClock()
        answers = iter(["", "", "204\n"])
        sh = FakeSh([lambda a, c, e: Out(0, next(answers), "")])
        self.assertEqual(gitops.Gh(sh, clock, "o/r").find_dispatched("w.yaml", 200), "204")
        call = " ".join(sh.calls[0][0])
        self.assertIn("workflow_dispatch", call)
        self.assertNotIn("--event push", call)
        self.assertIn("> 200)", call)
        self.assertIn("| min //", call)
        self.assertEqual(len(sh.calls), 3)

    def test_no_dispatched_run_within_the_tries_is_none(self):
        sh = FakeSh([lambda a, c, e: Out(0, "", "")])
        self.assertIsNone(gitops.Gh(sh, FakeClock(), "o/r").find_dispatched("w.yaml", 200, tries=3))
        self.assertEqual(len(sh.calls), 3)

    def test_the_history_of_the_dev_tags_is_newest_first_without_repeats(self):
        tmp = tempfile.mkdtemp()
        try:
            origin = Origin(tmp)
            origin.bot("sha-3333333")
            origin.bot(BASE_TAG)
            origin.bot("sha-4444444")
            origin.bot("sha-3333333")
            work = gitops.Work(core.Sh(), origin.bare, os.path.join(tmp, "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
            work.clone()
            self.assertEqual(work.dev_tag_history("app1"), ["sha-3333333", "sha-4444444", BASE_TAG])
        finally:
            shutil.rmtree(tmp)


class XpDriverTests(unittest.TestCase):
    """The driver methods of spec 013b (b20) against a fake command runner, and the commands they give the collectors against the collectors' real parsers."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "push"))
        os.makedirs(os.path.join(self.tmp, "pull"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def ctx(self, treatment, routes=(), scenario="first-deploy"):
        ctx = make_ctx(self.tmp, FakeSh(routes), treatment=treatment, push_repo=os.path.join(self.tmp, "push"), scenario=scenario)
        ctx.step("test")
        return ctx

    def work(self):
        class W:
            dir = os.path.join(self.tmp, "clone")

            def overlay_tag(self, app, env="dev"):
                return BASE_TAG

            def origin_main(self):
                return "d" * 40

        return W()

    def push(self, ctx):
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
        drv.gh = gitops.Gh(ctx.sh, ctx.clock, drv.github_repo)
        return drv

    def pull(self, ctx, cls=drivers.PullPollDriver):
        return cls(None, SRC_ROOT, "")

    def push_routes(self, before="100", dispatched="101"):
        answers = {"latest": before, "found": dispatched}

        def route(a, c, e):
            cmd = " ".join(a)
            if a[:3] == ["gh", "run", "list"] and "workflow_dispatch" in cmd:
                return Out(0, answers["found"] + "\n" if answers["found"] else "", "")
            if a[:3] == ["gh", "run", "list"]:
                return Out(0, answers["latest"] + "\n", "")
            return None

        return route

    # -- the stages of the environment
    def test_push_bring_up_makes_the_cluster_and_the_crds_and_applies_and_publishes_nothing(self):
        ctx = self.ctx("push")
        drv = self.push(ctx)
        drv.bring_up(ctx, self.work())
        sh = ctx.sh
        order = [sh.index("setup-kind.sh"), sh.index("servicemonitor-crd.yaml"), sh.index("gateway-api-crds.sh")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)
        self.assertEqual(sh.seen("apply-env.sh"), [])
        self.assertEqual(sh.seen("publish-kubeconfigs.sh"), [])

    def test_push_deploys_the_baseline_in_the_clone_and_connect_publishes_the_kubeconfig_of_the_run(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(0, json.dumps(deployment()), "") if "deployment" in a else None])
        drv = self.push(ctx)
        self.assertEqual(drv.deploy_baseline(ctx, self.work(), "b" * 40), BASE_TAG)
        call = ctx.sh.seen("apply-env.sh")[0]
        self.assertEqual(call[1], self.work().dir)
        for flag in ("--env", "dev", "--all", "--kubeconfig", ctx.kubeconfig, "--verify-registry"):
            self.assertIn(flag, call[0])
        self.assertEqual(ctx.sh.seen("publish-kubeconfigs.sh"), [])
        pub = os.path.join(self.tmp, "published")
        write(os.path.join(pub, "dev-cluster.kubeconfig"), "x")
        os.chmod(os.path.join(pub, "dev-cluster.kubeconfig"), 0o640)
        old, drivers.PUBLISHED = drivers.PUBLISHED, pub
        try:
            drv.connect(ctx)
        finally:
            drivers.PUBLISHED = old
        self.assertEqual(ctx.sh.seen("publish-kubeconfigs.sh", "--src-dir", ctx.kube_dir, "dev")[0][0][-1], "dev")
        self.assertEqual(ctx.failed, 0)

    def test_pull_bring_up_installs_argocd_and_the_fixture_and_starts_no_root_application(self):
        ctx = self.ctx("pull-polling")
        self.pull(ctx).bring_up(ctx, self.work())
        sh = ctx.sh
        order = [sh.index("setup-kind.sh"), sh.index("bootstrap.sh"), sh.index("no-platform.sh")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)
        self.assertEqual(sh.seen("root.sh"), [])
        self.assertEqual(sh.seen("set-detection.sh"), [])

    def test_pull_deploys_the_baseline_with_the_root_application_and_connects_nothing(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else (
            Out(0, json.dumps(application(rev="b" * 40)), "") if "application" in a else (Out(0, json.dumps(deployment()), "") if "deployment" in a else None))])
        drv = self.pull(ctx)
        self.assertEqual(drv.deploy_baseline(ctx, self.work(), "b" * 40), BASE_TAG)
        self.assertTrue(ctx.sh.seen("root.sh", "--revision", "main", "--values", "ci/order-values.yaml"))
        before = len(ctx.sh.calls)
        drv.connect(ctx)
        self.assertEqual(len(ctx.sh.calls), before)

    # -- the first deploy and the correction by hand
    def test_push_first_deploy_dispatches_deploy_apps_on_main_and_finds_its_run_by_id(self):
        ctx = self.ctx("push", [self.push_routes("100", "101")])
        drv = self.push(ctx)
        self.assertEqual(drv.first_deploy(ctx, self.work(), "b" * 40), "101")
        kinds = [" ".join(c[0][:3]) for c in ctx.sh.calls if c[0][0] == "gh"]
        self.assertEqual(kinds, ["gh run list", "gh workflow run", "gh run list"])
        dispatch = ctx.sh.seen("gh workflow run")[0][0]
        for part in ("deploy-apps.yaml", "--ref", "main", "--repo", "triplom/infrastructure-repo"):
            self.assertIn(part, dispatch)
        self.assertIn("100", " ".join(ctx.sh.calls[-1][0]))
        self.assertEqual(ctx.failed, 0)

    def test_push_corrects_a_drift_by_the_same_dispatch_in_two_steps_so_that_the_sampler_can_run_between(self):
        ctx = self.ctx("push", [self.push_routes("100", "101")], scenario="drift-scale")
        drv = self.push(ctx)
        handle = drv.begin_correction(ctx, self.work())
        self.assertEqual(handle, 100)
        self.assertEqual(len(ctx.sh.seen("gh workflow run deploy-apps.yaml")), 1)
        self.assertEqual([" ".join(c[0][:3]) for c in ctx.sh.calls if c[0][0] == "gh"], ["gh run list", "gh workflow run"])
        self.assertEqual(drv.end_correction(ctx, self.work(), handle), "101")
        self.assertIn("100", " ".join(ctx.sh.calls[-1][0]))
        self.assertEqual(len(ctx.sh.seen("gh workflow run deploy-apps.yaml")), 1)
        self.assertEqual(ctx.failed, 0)

    def test_a_dispatch_that_starts_no_run_is_a_failed_check_and_an_error(self):
        ctx = self.ctx("push", [self.push_routes("100", "")])
        drv = self.push(ctx)
        drv.gh.find_dispatched = lambda workflow, above, tries=60: None
        with self.assertRaises(RuntimeError):
            drv.first_deploy(ctx, self.work(), "b" * 40)
        self.assertEqual(ctx.failed, 1)

    def test_a_correction_whose_run_is_not_found_is_a_failed_check_and_an_error_and_the_dispatch_waits_for_nothing(self):
        ctx = self.ctx("push", [self.push_routes("100", "")], scenario="drift-scale")
        drv = self.push(ctx)
        started = ctx.clock.now()
        handle = drv.begin_correction(ctx, self.work())
        self.assertLess(ctx.clock.now() - started, 5)
        drv.gh.find_dispatched = lambda workflow, above, tries=60: None
        with self.assertRaises(RuntimeError):
            drv.end_correction(ctx, self.work(), handle)
        self.assertEqual(ctx.failed, 1)

    def test_a_failed_dispatch_of_a_correction_is_an_error_and_is_not_retried(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(1, "", "HTTP 500") if a[:3] == ["gh", "workflow", "run"] else self.push_routes("100", "101")(a, c, e)], scenario="drift-scale")
        with self.assertRaises(RuntimeError):
            self.push(ctx).begin_correction(ctx, self.work())
        self.assertEqual(len(ctx.sh.seen("gh workflow run")), 1)

    def test_pull_first_deploy_starts_the_root_application_with_the_arguments_of_the_baseline_and_returns_no_run(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else None])
        self.assertIsNone(self.pull(ctx).first_deploy(ctx, self.work(), "b" * 40))
        root = ctx.sh.seen("root.sh")[0][0]
        for flag in ("--revision", "main", "--values", "ci/order-values.yaml", "--no-grafana-secret", "dev"):
            self.assertIn(flag, root)
        self.assertEqual(ctx.failed, 0)

    def test_a_failed_root_application_is_a_failed_check_and_an_error(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(1, "", "x") if "root.sh" in " ".join(a) else None])
        with self.assertRaises(RuntimeError):
            self.pull(ctx).first_deploy(ctx, self.work(), "b" * 40)
        self.assertGreaterEqual(ctx.failed, 1)

    def test_pull_has_no_way_to_correct_a_drift_by_hand(self):
        ctx = self.ctx("pull-polling", scenario="drift-scale")
        with self.assertRaises(NoManualCorrection):
            self.pull(ctx).begin_correction(ctx, self.work())
        self.assertEqual(ctx.sh.calls, [])

    def test_the_action_of_a_person_is_named_by_the_treatment(self):
        self.assertIn("deploy-apps", drivers.PushDriver(None, "/r", "/p").manual_action)
        self.assertIn("root.sh", drivers.PullPollDriver(None, "/r", "").manual_action)

    def test_the_watch_of_a_first_deploy_is_started_without_waiting_for_applications_that_do_not_exist(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.begin(ctx, existing=False)
        self.assertEqual(ctx.failed, 0)
        self.assertEqual(len(ctx.sh.spawned), 1)
        self.assertTrue(ctx.sh.seen("argocd_events.py", "watch", "--kubeconfig", ctx.kubeconfig))

    # -- the collection
    def test_push_reads_the_dispatched_run_and_the_three_applications_of_a_first_deploy(self):
        ctx = self.ctx("push")
        self.push(ctx).collect_first_deploy(ctx, self.work(), "b" * 40, "101", "2026-01-01T00:00:00.000Z")
        call = ctx.sh.seen("push_events.py", "github")[0][0]
        self.assertNotIn("--treatment", call)
        self.assertEqual(call[call.index("--event") + 1], "workflow_dispatch")
        self.assertEqual(call[call.index("--workflow-run") + 1], "101")
        self.assertEqual([call[i + 1] for i, x in enumerate(call) if x == "--app"], ["app1", "app2", "php-web-app"])
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual([cluster[i + 1] for i, x in enumerate(cluster) if x == "--app"], ["app1", "app2", "php-web-app"])
        self.assertEqual(cluster[cluster.index("--expect-image") + 1], f"ghcr.io/triplom/app1:{BASE_TAG}")
        self.assertEqual(ctx.failed, 0)

    def test_push_reads_the_run_of_the_manual_action_for_the_one_application_and_reports_its_conclusion(self):
        ctx = self.ctx("push", scenario="drift-scale")
        drv = self.push(ctx)
        self.assertEqual(drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:00.000Z", "101", "success"), "success")
        self.assertEqual(drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:00.000Z", "101", "cancelled"), "failure")
        call = ctx.sh.seen("push_events.py", "github")[0][0]
        self.assertEqual([call[i + 1] for i, x in enumerate(call) if x == "--app"], ["app1"])
        self.assertEqual(call[call.index("--event") + 1], "workflow_dispatch")
        self.assertEqual(ctx.sh.seen("events.py", "cluster"), [])

    def test_push_has_no_report_for_a_drift_that_needed_no_run(self):
        ctx = self.ctx("push", scenario="drift-scale")
        self.assertEqual(self.push(ctx).collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:00.000Z", None, None), "none")
        self.assertEqual(ctx.sh.seen("push_events.py"), [])

    def test_the_commands_given_to_the_push_collector_are_accepted_by_its_parser(self):
        push = os.environ.get("PUSH_REPO") or os.path.abspath(os.path.join(SRC_ROOT, "..", "..", "push-based", "infrastructure-repo"))
        if not os.path.isfile(os.path.join(push, "scripts", "events", "push_events.py")):
            self.skipTest("the push repository is not next to this checkout")
        ctx = self.ctx("push")
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), push)
        drv.collect_first_deploy(ctx, self.work(), "b" * 40, "101", "2026-01-01T00:00:00.000Z")
        fake = os.path.join(self.tmp, "fakebin")
        write(os.path.join(fake, "gh"), "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(fake, "gh"), 0o755)
        r = subprocess.run(ctx.sh.seen("push_events.py")[0][0], capture_output=True, text=True, env={"PATH": f"{fake}:/usr/bin:/bin"}, timeout=60)
        self.assertNotIn("usage:", r.stderr)

    def watch_file(self, drv, ctx, rows):
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, "".join(json.dumps(r) + "\n" for r in rows))

    def record(self, app, arrived, **kw):
        base = {"arrived": arrived, "type": "MODIFIED", "app": app, "rv": "1", "sync_status": None, "sync_revision": None, "spec_operation_revision": None, "op_revision": None,
                "op_phase": None, "op_started": None, "op_finished": None, "retry_count": 0, "refresh": None, "health": None, "created": None}
        base.update(kw)
        return base

    def collector_route(self):
        argoev = os.path.join(SRC_ROOT, "scripts", "events", "argocd_events.py")

        def route(a, c, e):
            if len(a) > 2 and a[1] == argoev and a[2] in ("events", "drift"):
                r = subprocess.run(a, capture_output=True, text=True)
                return Out(r.returncode, r.stdout, r.stderr)
            if "events.py" in " ".join(a) and "cluster" in a:
                return Out(0, "", "")
            if "application" in a:
                return Out(0, json.dumps(application(rev="d" * 40)), "")
            return None

        return route

    def test_pull_reads_the_creation_of_the_three_applications_through_the_real_collector(self):
        ctx = self.ctx("pull-polling", [self.collector_route()])
        drv = self.pull(ctx)
        rev, since = "d" * 40, "2026-01-01T00:00:00.000Z"
        rows = []
        for i, app in enumerate(drivers.APPS):
            name = f"{app}-dev"
            rows += [self.record(name, f"2026-01-01T00:00:0{i + 1}.300Z", type="ADDED", created=f"2026-01-01T00:00:0{i + 1}Z"),
                     self.record(name, f"2026-01-01T00:00:0{i + 3}.000Z", sync_revision=rev, sync_status="OutOfSync", spec_operation_revision=rev),
                     self.record(name, f"2026-01-01T00:00:{i + 6:02d}.000Z", sync_revision=rev, sync_status="Synced", op_revision=rev, op_phase="Succeeded", op_started=f"2026-01-01T00:00:0{i + 4}Z",
                                 op_finished=f"2026-01-01T00:00:0{i + 5}Z")]
        self.watch_file(drv, ctx, rows)
        drv.collect_first_deploy(ctx, self.work(), rev, None, since)
        self.assertEqual(ctx.failed, 0)
        names = [r["event"] for r in read_rows(ctx.events)]
        self.assertEqual(sorted(names), ["apply_finished"] * 3 + ["apply_started", "change_detected"])
        call = ctx.sh.seen("argocd_events.py", "events")[0][0]
        self.assertIn("--created", call)
        self.assertEqual([call[i + 1] for i, x in enumerate(call) if x == "--app"], ["app1", "app2", "php-web-app"])
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual(cluster.count("--app"), 3)
        self.assertEqual(cluster[cluster.index("--expect-image") + 1], f"ghcr.io/triplom/app1:{BASE_TAG}")
        self.assertTrue(os.path.isfile(ctx.path("applications-after.json")))
        self.assertEqual(ctx.sh.spawned, [])

    def test_applications_that_do_not_follow_the_revision_fail_the_first_deploy(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps(application(rev="other")), "") if "application" in a else None])
        drv = self.pull(ctx)
        self.watch_file(drv, ctx, [])
        drv.collect_first_deploy(ctx, self.work(), "d" * 40, None, "2026-01-01T00:00:00.000Z")
        self.assertGreaterEqual(ctx.failed, 1)

    def test_collecting_a_drift_stops_the_watch(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        drv.begin(ctx, existing=False)
        self.drift_watch(drv, ctx)
        drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None)
        self.assertEqual(ctx.sh.spawned[0].stopped, 1)

    def test_a_watch_that_connected_late_fails_the_first_deploy(self):
        ctx = self.ctx("pull-polling", [self.collector_route()])
        drv = self.pull(ctx)
        rev = "d" * 40
        rows = [self.record(f"{a}-dev", "2026-01-01T00:00:30.000Z", type="ADDED", created="2026-01-01T00:00:01Z") for a in drivers.APPS]
        self.watch_file(drv, ctx, rows)
        drv.collect_first_deploy(ctx, self.work(), rev, None, "2026-01-01T00:00:00.000Z")
        self.assertGreaterEqual(ctx.failed, 1)

    def drift_watch(self, drv, ctx, signs=True, phase="Succeeded", operation=True):
        rows = [self.record("app1-dev", "2026-01-01T00:00:00.100Z", type="ADDED", sync_status="Synced", op_phase="Succeeded", op_started="2025-12-31T23:59:00Z", op_finished="2025-12-31T23:59:02Z")]
        if signs:
            rows += [self.record("app1-dev", "2026-01-01T00:00:03.000Z", sync_status="OutOfSync", op_phase="Succeeded", op_started="2025-12-31T23:59:00Z", op_finished="2025-12-31T23:59:02Z")]
        if signs and operation:
            rows += [self.record("app1-dev", "2026-01-01T00:00:05.000Z", sync_status="Synced", op_phase=phase, op_started="2026-01-01T00:00:04Z", op_finished="2026-01-01T00:00:05Z")]
        self.watch_file(drv, ctx, rows)

    def test_pull_reads_a_selfheal_through_the_real_collector_and_reports_the_phase_of_its_operation(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        self.drift_watch(drv, ctx)
        self.assertEqual(drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None), "success")
        self.assertEqual(ctx.failed, 0)
        self.assertEqual([r["event"] for r in read_rows(ctx.events)], ["drift_detected", "apply_started", "apply_finished"])
        call = ctx.sh.seen("argocd_events.py", "drift")[0][0]
        self.assertEqual(call[call.index("--app") + 1], "app1")

    def test_pull_says_none_when_its_watch_never_reports_the_drift_and_that_is_not_a_failed_check(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        self.drift_watch(drv, ctx, signs=False)
        self.assertEqual(drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None), "none")
        self.assertEqual(ctx.failed, 0)
        self.assertFalse(os.path.isfile(ctx.events) and cat(ctx.events).strip())

    def test_pull_says_none_when_the_drift_was_reported_but_no_operation_corrected_it(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        self.drift_watch(drv, ctx, operation=False)
        self.assertEqual(drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None), "none")
        self.assertEqual(ctx.failed, 0)
        self.assertEqual([r["event"] for r in read_rows(ctx.events)], ["drift_detected"])

    def test_a_selfheal_that_failed_is_a_failed_check_because_the_collector_refuses_it(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        self.drift_watch(drv, ctx, phase="Failed")
        drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None)
        self.assertGreaterEqual(ctx.failed, 1)

    def test_a_gap_in_the_watch_is_a_failed_check_not_a_none(self):
        ctx = self.ctx("pull-polling", [self.collector_route()], scenario="drift-scale")
        drv = self.pull(ctx)
        self.drift_watch(drv, ctx)
        with open(drv.watchf, "a") as f:
            f.write(json.dumps({"arrived": "2026-01-01T00:00:02.000Z", "gap": True, "reason": "x"}) + "\n")
        drv.collect_drift(ctx, self.work(), "app1", "2026-01-01T00:00:01.000Z", None, None)
        self.assertGreaterEqual(ctx.failed, 1)

    def test_pull_waits_for_the_application_to_follow_the_revision_and_push_waits_for_nothing(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps(application(rev="d" * 40)), "") if "application" in a else None])
        self.pull(ctx).await_delivered(ctx, self.work(), "d" * 40, NEW_TAG)
        self.assertEqual(ctx.failed, 0)
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps(application(rev="other")), "") if "application" in a else None])
        self.pull(ctx).await_delivered(ctx, self.work(), "d" * 40, NEW_TAG)
        self.assertEqual(ctx.failed, 1)
        ctx = self.ctx("push")
        self.push(ctx).await_delivered(ctx, self.work(), "d" * 40, NEW_TAG)
        self.assertEqual((ctx.sh.calls, ctx.failed), ([], 0))

    def test_a_run_that_does_not_exist_has_no_report(self):
        self.assertEqual(drivers.PushDriver(None, "/r", "/p").reported(None, None), "none")


class XpScenarioTests(unittest.TestCase):
    """The scenarios of spec 013b (rollback, first deploy and the three drifts) against the fake world of the scenario of 013a, with a Deployment that can drift and a treatment that may or may not heal it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = Origin(self.tmp)
        self.uid = {"uid": "u1"}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, scenario, fail=None, heals_after=None, holds=True, mem=8000, history=(), missing=(), commits_tag=False, **driver):
        for tag in history:
            self.origin.bot(tag)
        if history:
            self.origin.bot(BASE_TAG)
        self.drv = FakeDriver(self.origin, fail)
        for k, v in driver.items():
            setattr(self.drv, k, v)
        sh = FakeSh()
        ctx = make_ctx(self.tmp, sh, mem=mem, scenario=scenario)
        ctx.repo = os.path.join(self.tmp, "repo")
        self.cluster = FakeCluster(ctx.clock, heals_after, holds)
        self.drv.cluster = self.cluster
        self.missing = set(missing)
        sh.routes.append(lambda a, c, e: Out(1, "", "not found") if "registry-exists.sh" in " ".join(a) and a[-1] in self.missing else (Out(0, "sha256:x\n", "") if "registry-exists.sh" in " ".join(a) else None))
        sh.routes.append(world_routes(self.origin, self.drv, self.uid))
        sh.routes.insert(0, lambda a, c, e: Out(0, "", "") if a[:2] == ["git", "-C"] and "status" in a else None)
        if scenario.startswith("drift"):
            sh.routes.insert(1, self.cluster.route)
        self.sh = sh
        work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.gh = FakeGh(self.origin, work.dir)
        self.gh.clock, self.gh.commits_tag = ctx.clock, commits_tag
        return ctx, work

    def run_scenario(self, scenario, **kw):
        ctx, work = self.build(scenario, **kw)
        before = self.origin.head()
        run_fn, _ = scenarios.SCENARIOS[scenario]
        rc = run_fn(ctx, self.drv, work, self.gh)
        return ctx, work, rc, before

    def events(self, ctx):
        return read_rows(ctx.events)

    def names(self, ctx):
        return [r["event"] for r in self.events(ctx)]

    # -- the registry of the scenarios
    def test_every_scenario_of_013a_to_013f_is_registered_with_its_abort(self):
        self.assertEqual(sorted(scenarios.SCENARIOS), ["api-outage", "bad-image", "bootstrap", "drift-delete", "drift-edit", "drift-scale", "first-deploy", "incremental-change", "invalid-manifest", "promotion", "rollback",
                                                       "scale-10", "scale-3", "scale-5"])
        for run_fn, abort_fn in scenarios.SCENARIOS.values():
            self.assertTrue(callable(run_fn) and callable(abort_fn))

    def test_the_drift_window_and_the_limit_are_the_values_of_the_design(self):
        self.assertEqual((scenarios.DRIFT_WINDOW, scenarios.DRIFT_LIMIT), (240, 300))

    # -- the drifts
    def test_a_drift_that_heals_itself_is_converged_without_a_manual_action_and_commits_nothing(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=6)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["reported"], r["reached"], r["unchanged"], r["service_kept"], r["manual_actions"], r["files_touched"], r["lines_changed"]),
                         ("converged", "success", True, True, True, [], 0, 0))
        self.assertEqual(self.origin.head(), before)
        self.assertNotIn("begin_correction", self.drv.calls)
        self.assertEqual(self.gh.runs, {})

    def test_the_events_of_a_drift_are_valid_complete_and_in_the_chain_of_the_scenario(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=6)
        self.assertEqual(self.names(ctx).count("drift_injected"), 1)
        self.assertEqual(sorted(n for n in self.names(ctx) if n in ("drift_detected", "drift_corrected", "ready", "all_ready")), ["drift_corrected", "drift_detected"])
        injected = [r for r in self.events(ctx) if r["event"] == "drift_injected"][0]
        self.assertEqual((injected["source"], injected["detail"]["kind"], injected["detail"]["object"]), ("harness", "scale", "deployment/app1"))
        corrected = [r for r in self.events(ctx) if r["event"] == "drift_corrected"][0]
        self.assertEqual(corrected["source"], "kubernetes-api")
        self.assertIn("call_ms", corrected["detail"])
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        self.assertIn("drift_injected->drift_corrected", cat(ctx.path("intervals.csv")))

    def test_each_kind_of_drift_is_the_command_a_person_types(self):
        for kind, history, want in (("scale", (), ["scale", "deployment/app1", "--replicas=5"]),
                                    ("edit", ("sha-3333333",), ["set", "image", "deployment/app1", "app1=ghcr.io/triplom/app1:sha-3333333"]),
                                    ("delete", (), ["delete", "deployment/app1"])):
            with self.subTest(kind=kind):
                self.tearDown()
                self.setUp()
                ctx, work, rc, before = self.run_scenario(f"drift-{kind}", heals_after=6, history=history)
                self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
                self.assertEqual(self.cluster.commands, [want])
                call = self.sh.seen(*want[:2])[0][0]
                self.assertEqual(call[:3], ["kubectl", "--kubeconfig", ctx.kubeconfig])
                self.assertEqual(call[call.index("-n") + 1], "app1-dev")
                injected = [r for r in self.events(ctx) if r["event"] == "drift_injected"][0]
                self.assertEqual(injected["detail"]["kind"], kind)

    def test_the_edit_takes_the_most_recent_other_tag_that_exists_in_the_registry(self):
        ctx, work, rc, before = self.run_scenario("drift-edit", heals_after=6, history=("sha-3333333", "sha-4444444"), missing=("sha-4444444",))
        self.assertEqual(self.cluster.commands[0][-1], "app1=ghcr.io/triplom/app1:sha-3333333")
        self.assertEqual(rc, 0)

    def test_an_edit_without_another_tag_in_the_registry_is_refused_before_anything_is_injected(self):
        ctx, work = self.build("drift-edit", heals_after=6, history=("sha-3333333",), missing=("sha-3333333",))
        with self.assertRaises(Refused):
            scenarios.SCENARIOS["drift-edit"][0](ctx, self.drv, work, self.gh)
        self.assertEqual(self.cluster.commands, [])

    def test_an_edit_without_any_other_tag_in_the_history_is_refused(self):
        ctx, work = self.build("drift-edit", heals_after=6)
        with self.assertRaises(Refused):
            scenarios.SCENARIOS["drift-edit"][0](ctx, self.drv, work, self.gh)
        self.assertEqual(self.cluster.commands, [])

    def test_a_drift_that_stays_is_corrected_by_hand_after_the_window_and_needs_action(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["reported"], r["reached"], r["service_kept"], len(r["manual_actions"])), ("needs-action", "success", True, True, 1))
        self.assertEqual(r["manual_actions"][0]["action"], self.drv.manual_action)
        by = {row["event"]: row for row in self.events(ctx)}
        self.assertGreaterEqual(E.parse_ts(by["manual_action"]["ts"]) - E.parse_ts(by["drift_injected"]["ts"]), scenarios.DRIFT_WINDOW)
        self.assertGreater(E.parse_ts(by["drift_corrected"]["ts"]), E.parse_ts(by["manual_action"]["ts"]))
        self.assertEqual(by["manual_action"]["detail"]["action"], self.drv.manual_action)
        self.assertNotIn("drift_detected", self.names(ctx))
        self.assertEqual(self.origin.head(), before)
        self.assertTrue(os.path.isfile(ctx.path("ci", "run-manual-action", "images.json")))

    def test_the_manual_action_is_started_only_after_the_whole_window(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False)
        rows = [line.split(",") for line in cat(ctx.path("samples.csv")).splitlines()[1:]]
        before_manual = [float(r[0]) for r in rows if r[sampler.FIELDS.index("replicas")] == "5"]
        self.assertGreaterEqual(max(before_manual), scenarios.DRIFT_WINDOW)

    def test_the_window_and_the_limit_are_recorded_in_the_state_of_the_run(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=6)
        state = dict(line.split(",", 1) for line in cat(ctx.path("state.csv")).splitlines()[1:])
        self.assertEqual((state["drift_window_seconds"], state["drift_limit_seconds"]), ("240", "300"))
        self.assertEqual(state["drift_kind"], "scale")

    def test_a_drift_that_nobody_corrects_is_a_finding_and_not_a_failed_check(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, fail="no_manual", detects=False)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["reported"], r["reached"], r["unchanged"], r["manual_actions"]), ("needs-action", "none", False, False, []))
        self.assertTrue(any("not corrected" in n for n in r["notes"]))
        self.assertNotIn("manual_action", self.names(ctx))
        self.assertNotIn("drift_corrected", self.names(ctx))
        self.assertIn("valid", cat(ctx.path("validate.txt")))
        self.assertNotIn("complete", cat(ctx.path("validate.txt")))

    def test_an_injection_that_changed_nothing_fails_the_cell_at_once_not_after_the_window(self):
        ctx, work = self.build("drift-scale", holds=False)
        t0 = ctx.clock.now()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertLess(ctx.clock.now() - t0, 60)
        self.assertNotIn("begin_correction", self.drv.calls)

    def test_a_baseline_that_is_not_ready_is_refused_before_the_injection(self):
        ctx, work = self.build("drift-scale", heals_after=6)
        self.cluster.changed_at = ctx.clock.now()
        with self.assertRaises(Refused):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        self.assertEqual(self.cluster.commands, [])

    def test_the_service_was_not_kept_when_the_deployment_was_gone(self):
        ctx, work, rc, before = self.run_scenario("drift-delete", heals_after=3)
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["service_kept"], r["reached"], r["class"]), (False, True, "converged"))

    def test_a_manual_action_whose_run_fails_fails_the_cell(self):
        ctx, work = self.build("drift-scale", heals_after=None)
        self.gh.conclusion = "failure"
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertIn("the run of the manual action ended with the conclusion success\tFAIL", cat(ctx.path("checks.tsv")))

    def test_the_deployment_is_sampled_while_the_manual_action_runs_so_that_the_correction_is_dated_by_the_sampler(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertLess(self.drv.calls.index("begin_correction"), self.drv.calls.index("end_correction"))
        manual = [r for r in self.events(ctx) if r["event"] == "manual_action"][0]
        corrected = [r for r in self.events(ctx) if r["event"] == "drift_corrected"][0]
        seconds = E.parse_ts(corrected["ts"]) - E.parse_ts(manual["ts"])
        self.assertTrue(14 < seconds < 20, seconds)
        rows = read_csv_rows(ctx.path("samples.csv"))
        self.assertLess(sampler.max_gap([{"seconds": float(r["seconds"])} for r in rows]), 2.0)

    def test_the_run_of_the_manual_action_is_looked_up_after_the_deployment_is_the_baseline_again(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False)
        self.assertEqual(self.drv.handle, "above-700")
        count, replicas, tag = self.drv.samples_at_end
        self.assertEqual((replicas, tag), ("1", BASE_TAG))
        self.assertGreater(count, scenarios.DRIFT_WINDOW)
        self.assertEqual(self.gh.waited, ["700"])
        self.assertTrue(os.path.isdir(ctx.path("ci", "run-manual-action")))

    def test_a_slow_dispatch_is_a_gap_in_the_samples_and_fails_the_cell_beyond_the_limit(self):
        ctx, work = self.build("drift-scale", heals_after=None, detects=False, begin_takes=sampler.MAX_GAP + 10)
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        failed = [r for r in cat(ctx.path("checks.tsv")).splitlines() if r.endswith("FAIL")]
        self.assertEqual(len(failed), 1, failed)
        self.assertIn(f"no gap of more than {sampler.MAX_GAP} s between two rows", failed[0])

    def test_a_dispatch_within_the_limit_is_not_a_failed_check(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False, begin_takes=3)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertIn(f"no gap of more than {sampler.MAX_GAP} s between two rows", cat(ctx.path("checks.tsv")))

    def test_a_drift_run_ends_with_the_cluster_removed_and_the_user_kubeconfig_checked(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=6)
        for n in ("down", "post_checks", "no_clusters"):
            self.assertIn(n, self.drv.calls)
        self.assertLess(self.drv.calls.index("begin"), self.drv.calls.index("collect_drift"))
        self.assertEqual([r.split(",")[0] for r in cat(ctx.path("host.csv")).splitlines()[1:]][:2], ["before", "after-bootstrap"])

    def test_the_abort_after_a_drift_removes_what_the_run_created_and_reverts_nothing(self):
        ctx, work = self.build("drift-scale", heals_after=6)
        self.cluster.holds = False
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        head = self.origin.head()
        scenarios.SCENARIOS["drift-scale"][1](ctx, self.drv, work, self.gh)
        self.assertIn("abort", self.drv.calls)
        self.assertEqual(self.origin.head(), head)
        self.assertEqual(self.gh.runs, {})
        self.assertFalse(os.path.exists(ctx.state_file))

    # -- the first deploy
    def test_a_first_deploy_starts_with_no_application_and_ends_needs_action_by_construction(self):
        ctx, work, rc, before = self.run_scenario("first-deploy")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        for n in ("preflight", "bring_up", "connect", "begin", "first_deploy", "collect_first_deploy", "down", "post_checks"):
            self.assertIn(n, self.drv.calls)
        for n in ("up", "deploy_baseline", "settle"):
            self.assertNotIn(n, self.drv.calls)
        self.assertEqual(self.drv.begin_existing, False)
        self.assertLess(self.drv.calls.index("connect"), self.drv.calls.index("begin"))
        self.assertLess(self.drv.calls.index("begin"), self.drv.calls.index("first_deploy"))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["reached"], r["unchanged"], r["service_kept"], r["files_touched"], r["lines_changed"]), ("needs-action", True, False, None, 0, 0))
        self.assertEqual([a["action"] for a in r["manual_actions"]], [self.drv.manual_action])
        self.assertEqual(self.origin.head(), before)

    def test_the_events_of_a_first_deploy_start_with_the_manual_action_and_are_complete(self):
        ctx, work, rc, before = self.run_scenario("first-deploy")
        action = [r for r in self.events(ctx) if r["event"] == "manual_action"][0]
        self.assertEqual((action["source"], action["detail"]["action"]), ("harness", self.drv.manual_action))
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        self.assertIn("manual_action->all_ready", cat(ctx.path("intervals.csv")))
        r = read_json(ctx.path("result.json"))
        self.assertEqual(r["manual_actions"][0]["ts"], action["ts"])

    def test_the_manual_action_is_recorded_before_the_stimulus_starts(self):
        ctx, work, rc, before = self.run_scenario("first-deploy")
        action = [r for r in self.events(ctx) if r["event"] == "manual_action"][0]
        detected = [r for r in self.events(ctx) if r["event"] == "change_detected"][0]
        self.assertLess(E.parse_ts(action["ts"]), E.parse_ts(detected["ts"]))
        self.assertLessEqual(E.parse_ts(action["ts"]), E.parse_ts(self.drv.acted_at))

    def test_the_manual_action_of_a_drift_is_recorded_before_the_request_is_sent(self):
        ctx, work, rc, before = self.run_scenario("drift-scale", heals_after=None, detects=False)
        action = [r for r in self.events(ctx) if r["event"] == "manual_action"][0]
        self.assertLessEqual(E.parse_ts(action["ts"]), E.parse_ts(self.drv.acted_at))

    def test_a_manual_action_that_builds_an_image_fails_the_cell(self):
        ctx, work = self.build("drift-scale", heals_after=None, images_state="built")
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["drift-scale"][0](ctx, self.drv, work, self.gh)
        self.assertTrue([r for r in cat(ctx.path("checks.tsv")).splitlines() if r.endswith("FAIL")][0].count("built nothing"))

    def test_a_run_that_builds_nothing_and_commits_nothing_is_what_a_dispatch_must_be(self):
        ctx, work, rc, before = self.run_scenario("first-deploy")
        self.assertEqual(self.gh.waited, ["900"])
        self.assertTrue(os.path.isfile(ctx.path("ci", "run-first-deploy", "images.json")))

    def test_a_treatment_whose_first_deploy_starts_no_run_collects_no_ci(self):
        ctx, work, rc, before = self.run_scenario("first-deploy", first_run=None)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(self.gh.waited, [])
        self.assertFalse(os.path.isdir(ctx.path("ci", "run-first-deploy")))

    def test_a_dispatch_that_builds_an_image_fails_the_cell(self):
        ctx, work = self.build("first-deploy", images_state="built")
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["first-deploy"][0](ctx, self.drv, work, self.gh)
        self.assertTrue([r for r in cat(ctx.path("checks.tsv")).splitlines() if r.endswith("FAIL")][0].count("built nothing"))
        self.assertNotIn("collect_first_deploy", self.drv.calls)

    def test_a_dispatch_that_commits_a_tag_fails_the_cell(self):
        ctx, work = self.build("first-deploy", commits_tag=True)
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["first-deploy"][0](ctx, self.drv, work, self.gh)
        self.assertTrue([r for r in cat(ctx.path("checks.tsv")).splitlines() if r.endswith("FAIL")][0].count("commits nothing"))
        self.assertNotIn("collect_first_deploy", self.drv.calls)

    def test_a_first_deploy_run_that_fails_fails_the_cell_before_the_events(self):
        ctx, work = self.build("first-deploy")
        self.gh.conclusion = "failure"
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["first-deploy"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertNotIn("collect_first_deploy", self.drv.calls)

    def test_a_failed_bring_up_of_the_empty_environment_stops_before_the_stimulus(self):
        ctx, work = self.build("first-deploy", fail="bring_up")
        with self.assertRaises(Refused):
            scenarios.SCENARIOS["first-deploy"][0](ctx, self.drv, work, self.gh)
        self.assertNotIn("first_deploy", self.drv.calls)

    # -- the rollback
    def test_a_rollback_delivers_the_change_unmeasured_and_measures_the_revert(self):
        ctx, work, rc, before = self.run_scenario("rollback", commits_tag=True)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(int(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare)), 4)
        self.assertEqual(origin_tag(self.origin), BASE_TAG)
        self.assertEqual(self.names(ctx).count("change_pushed"), 1)
        pushed = [r for r in self.events(ctx) if r["event"] == "change_pushed"][0]
        self.assertEqual(pushed["detail"]["commit"], ctx.load_state()["REVERT_SHA"])
        self.assertEqual(self.drv.collected_tag, BASE_TAG)
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        self.assertEqual(len(cat(ctx.path("intervals.csv")).strip().splitlines()), 10)

    def test_a_rollback_whose_revert_run_built_an_image_met_a_commit_of_a_person_or_left_another_tag_fails_the_cell(self):
        for what, text in (("image", "the revert built nothing"), ("person", "exactly four commits"), ("tag", "names the baseline dev tag of app1 again"), ("run", "the run ended with the conclusion success")):
            self.tearDown()
            self.setUp()
            ctx, work = self.build("rollback", commits_tag=True, **({"images_state": {"run-revert": "built"}} if what == "image" else {}))
            if what == "person":
                self.gh.on_wait = lambda n: self.origin.person() if n == 2 else None
            if what == "tag":
                self.gh.revert_tag = "sha-4444444"
            if what == "run":
                self.gh.conclusion = "failure"
            try:
                scenarios.SCENARIOS["rollback"][0](ctx, self.drv, work, self.gh)
            except RuntimeError:
                pass
            failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
            self.assertTrue([l for l in failed if text in l], (what, cat(ctx.path("checks.tsv"))))

    def test_the_observation_of_a_rollback_starts_only_after_the_change_is_delivered(self):
        ctx, work, rc, before = self.run_scenario("rollback", commits_tag=True)
        calls = self.drv.calls
        self.assertLess(calls.index("up"), calls.index("await_delivered"))
        self.assertLess(calls.index("await_delivered"), calls.index("begin"))
        self.assertLess(calls.index("begin"), calls.index("collect"))
        self.assertEqual(calls.count("collect"), 1)

    def test_the_result_of_a_rollback_names_the_steps_to_roll_back_and_the_revert_commit(self):
        ctx, work, rc, before = self.run_scenario("rollback", commits_tag=True)
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["scenario"], r["class"], r["reported"], r["reached"], r["manual_actions"]), ("rollback", "converged", "success", True, []))
        self.assertEqual((r["files_touched"], r["lines_changed"]), (1, 2))
        self.assertTrue(any("steps to roll back: 1" in n for n in r["notes"]))

    def test_a_change_that_is_not_delivered_stops_the_rollback_before_the_revert_and_the_abort_reverts_the_change(self):
        ctx, work = self.build("rollback", fail="await_delivered", commits_tag=True)
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["rollback"][0](ctx, self.drv, work, self.gh)
        st = ctx.load_state()
        self.assertTrue(st["CHANGE_SHA"])
        self.assertNotIn("REVERT_SHA", st)
        self.assertNotIn("begin", self.drv.calls)
        scenarios.SCENARIOS["rollback"][1](ctx, self.drv, work, self.gh)
        self.assertTrue(work.sources_equal(before))

    def test_the_unmeasured_change_of_a_rollback_is_checked_like_the_change_of_the_scenario_of_013a(self):
        ctx, work, rc, before = self.run_scenario("rollback", commits_tag=True)
        tsv = cat(ctx.path("checks.tsv"))
        self.assertIn("main holds a new dev tag for app1", tsv)
        self.assertIn("the run of the revert built nothing", tsv)
        self.assertIn("main moved by exactly four commits", tsv)


class PlotTests(unittest.TestCase):
    """The figure of the samples of a drift (spec 013b, E5): the layout is data, tested without any image library; the picture is drawn from it."""

    def rows(self):
        names = ("seconds", "replicas", "ready", "available", "tag", "state")
        data = [(0.0, 5, 1, 1, "sha-3", "present"), (1.0, 5, 3, 3, "sha-3", "present"), (2.0, 5, 5, 5, "sha-3", "present"), (3.0, 1, 5, 5, BASE_TAG, "present"), (4.0, 0, 0, 0, "-", "absent"),
                (5.0, 1, 1, 1, BASE_TAG, "present"), (6.0, 1, 1, 1, BASE_TAG, "present")]
        return [dict(zip(names, d)) for d in data]

    def test_the_layout_holds_the_three_series_the_bands_and_the_marks(self):
        events = [{"event": "drift_injected", "ts": "2026-01-01T00:00:00.000Z"}, {"event": "manual_action", "ts": "2026-01-01T00:00:03.500Z"}, {"event": "drift_corrected", "ts": "2026-01-01T00:00:06.000Z"}]
        lay = plot_samples.layout(self.rows(), events)
        self.assertEqual(lay["series"]["replicas"], [(0.0, 5), (1.0, 5), (2.0, 5), (3.0, 1), (4.0, 0), (5.0, 1), (6.0, 1)])
        self.assertEqual(lay["series"]["ready"][2], (2.0, 5))
        self.assertEqual(lay["series"]["available"][4], (4.0, 0))
        self.assertGreaterEqual(lay["y_max"], 5)
        self.assertEqual(lay["x_max"], 6.0)
        self.assertEqual(lay["bands"], [("another image", 0.0, 2.0), ("deployment absent", 4.0, 4.0)])
        self.assertEqual(lay["marks"], [(3.5, "manual action"), (6.0, "corrected")])

    def test_the_baseline_image_is_the_tag_of_the_last_present_row(self):
        rows = self.rows()
        self.assertEqual(plot_samples.baseline_tag(rows), BASE_TAG)
        self.assertEqual(plot_samples.layout(rows, [])["marks"], [])

    def test_a_run_without_samples_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "without samples"):
            plot_samples.layout([], [])

    def test_the_ticks_of_the_time_axis_are_whole_seconds_for_a_long_run_and_tenths_for_a_short_one(self):
        self.assertEqual([t for _, t in plot_samples.ticks(419.0)], ["0", "84", "168", "251", "335", "419"])
        self.assertEqual([t for _, t in plot_samples.ticks(1.6)], ["0.0", "0.3", "0.6", "1.0", "1.3", "1.6"])
        self.assertEqual([round(x, 2) for x, _ in plot_samples.ticks(10.0)], [0.0, 2.0, 4.0, 6.0, 8.0, 10.0])
        self.assertEqual([t for _, t in plot_samples.ticks(10.0)], ["0", "2", "4", "6", "8", "10"])

    def test_the_label_of_a_panel_names_the_treatment_the_class_and_whether_the_service_was_kept(self):
        res = {"treatment": "push", "class": "needs-action", "service_kept": True}
        self.assertEqual(plot_samples.panel_label(res), "push: needs-action, service kept: yes")
        self.assertEqual(plot_samples.panel_label(dict(res, service_kept=False)), "push: needs-action, service kept: no")
        self.assertEqual(plot_samples.panel_label(dict(res, service_kept=None)), "push: needs-action, service kept: not observed")

    def test_the_samples_and_the_events_of_a_run_directory_are_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "samples.csv"), ",".join(sampler.FIELDS) + "\n" + "\n".join(
                ",".join(str(r.get(k, "")) for k in sampler.FIELDS) for r in self.rows()) + "\n")
            write(os.path.join(d, "events.jsonl"), json.dumps({"event": "drift_injected", "ts": "2026-01-01T00:00:00.000Z"}) + "\n")
            rows, events = plot_samples.read_run(d)
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0]["replicas"], 5)
        self.assertIsInstance(rows[0]["seconds"], float)
        self.assertEqual(events[0]["event"], "drift_injected")

    def test_the_picture_has_the_size_of_its_panels_and_is_not_blank(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "f.png")
            lay = plot_samples.layout(self.rows(), [])
            plot_samples.render([("push", lay), ("pull-polling", lay)], "drift-scale", out)
            with Image.open(out) as img:
                self.assertEqual(img.size, (plot_samples.WIDTH, plot_samples.TOP + 2 * plot_samples.PANEL))
                self.assertGreater(len(img.convert("L").getcolors(1 << 16)), 8)


    # -- the faults of spec 013c (T012): the baseline is the first sample and the marks are counted from it
    def fault_rows(self):
        names = ("seconds", "utc", "replicas", "status_replicas", "ready", "available", "tag", "state")
        return [dict(zip(names, (float(i), f"2026-01-01T00:10:{i:02d}.000Z", 1, 1 if i < 3 else 2, 1, 1, BASE_TAG if i < 3 else NEW_TAG, "present"))) for i in range(8)]

    def fault_events(self):
        return [{"event": "change_pushed", "ts": "2026-01-01T00:09:30.000Z"}, {"event": "build_started", "ts": "2026-01-01T00:09:40.000Z"}, {"event": "change_detected", "ts": "2026-01-01T00:09:58.000Z"},
                {"event": "outage_started", "ts": "2026-01-01T00:10:02.000Z"}, {"event": "outage_ended", "ts": "2026-01-01T00:10:05.000Z"}, {"event": "apply_finished", "ts": "2026-01-01T00:10:04.000Z"},
                {"event": "fault_reported", "ts": "2026-01-01T00:10:07.500Z"}]

    def test_the_baseline_of_a_fault_is_the_tag_of_the_first_present_row_because_the_run_does_not_end_on_it(self):
        rows = self.fault_rows()
        self.assertEqual(plot_samples.baseline_tag(rows, "bad-image"), BASE_TAG)
        self.assertEqual(plot_samples.baseline_tag(rows, "api-outage"), BASE_TAG)
        self.assertEqual(plot_samples.baseline_tag(rows, "invalid-manifest"), BASE_TAG)
        self.assertEqual(plot_samples.baseline_tag(rows), NEW_TAG, "a drift ends on its baseline: the last row")
        self.assertEqual(plot_samples.baseline_tag([dict(rows[0], state="absent")] + rows[1:], "bad-image"), BASE_TAG)

    def test_the_marks_of_a_fault_are_counted_from_the_first_sample_and_the_axis_starts_at_the_earliest_of_them(self):
        lay = plot_samples.layout(self.fault_rows(), self.fault_events(), "bad-image")
        self.assertEqual(lay["marks"], [(-2.0, "change detected"), (2.0, "control plane paused"), (4.0, "sync finished"), (5.0, "control plane resumed"), (7.5, "fault reported")])
        self.assertEqual((lay["x_min"], lay["x_max"]), (-2.0, 7.5))

    def test_the_axis_of_a_fault_reaches_back_to_the_pause_that_came_before_the_first_sample(self):
        events = [{"event": "change_detected", "ts": "2026-01-01T00:08:58.000Z"}, {"event": "outage_started", "ts": "2026-01-01T00:09:00.000Z"}, {"event": "outage_ended", "ts": "2026-01-01T00:10:00.000Z"},
                  {"event": "apply_finished", "ts": "2026-01-01T00:10:04.000Z"}]
        lay = plot_samples.layout(self.fault_rows(), events, "api-outage")
        self.assertEqual(lay["marks"], [(-62.0, "change detected"), (-60.0, "control plane paused"), (0.0, "control plane resumed"), (4.0, "sync finished")])
        self.assertIn(("control plane paused", -60.0, 0.0), lay["bands"])
        self.assertEqual(lay["x_min"], -62.0)

    def test_a_fault_without_marks_starts_its_axis_at_the_first_sample_and_so_does_a_drift(self):
        self.assertEqual(plot_samples.layout(self.fault_rows(), [], "invalid-manifest")["x_min"], 0.0)
        self.assertEqual(plot_samples.layout(self.rows(), [])["x_min"], 0.0)
        drift = [{"event": "drift_injected", "ts": "2026-01-01T00:00:00.000Z"}, {"event": "drift_corrected", "ts": "2026-01-01T00:00:06.000Z"}]
        self.assertEqual(plot_samples.layout(self.rows(), drift)["x_min"], 0.0)

    def test_a_fault_draws_the_pods_that_exist_as_a_fourth_series_and_a_drift_does_not(self):
        lay = plot_samples.layout(self.fault_rows(), [], "bad-image")
        self.assertEqual(lay["series"]["status_replicas"][:4], [(0.0, 1), (1.0, 1), (2.0, 1), (3.0, 2)])
        self.assertEqual(lay["y_max"], 2)
        self.assertNotIn("status_replicas", plot_samples.layout(self.rows(), [])["series"])
        self.assertEqual([name for name, *_ in plot_samples.series_of("bad-image")], ["replicas", "ready", "available", "status_replicas"])
        self.assertEqual([name for name, *_ in plot_samples.series_of("drift-scale")], ["replicas", "ready", "available"])

    def test_the_ticks_of_an_axis_that_starts_before_the_first_sample_run_from_its_start_to_its_end(self):
        """Found with the first real api-outage figure: the ticks ran from 0 to the end of the axis, so with a pause of 60 s before the first sample of a short panel they crowded at the right edge."""
        t = plot_samples.ticks(1.5, x_min=-62.0)
        self.assertEqual((t[0][0], round(t[-1][0], 6)), (-62.0, 1.5))
        self.assertEqual([lab for _, lab in t], ["-62", "-49", "-37", "-24", "-11", "2"])
        self.assertEqual([lab for _, lab in plot_samples.ticks(190.0, x_min=-180.0)], ["-180", "-106", "-32", "42", "116", "190"])
        self.assertEqual([lab for _, lab in plot_samples.ticks(1.6, x_min=0.0)], [lab for _, lab in plot_samples.ticks(1.6)])
        self.assertEqual([lab for _, lab in plot_samples.ticks(1.0, x_min=-1.0)], ["-1.0", "-0.6", "-0.2", "0.2", "0.6", "1.0"], "tenths for a span under ten seconds")
        self.assertEqual([lab for _, lab in plot_samples.ticks(5.0, x_min=-10.0)], ["-10", "-7", "-4", "-1", "2", "5"], "whole seconds for a span of ten or more, whatever the end")

    def test_a_text_that_would_run_over_the_right_edge_of_the_panel_is_moved_left(self):
        self.assertEqual(plot_samples.text_x(100.0, 900, 150), 103.0)
        self.assertEqual(plot_samples.text_x(800.0, 900, 150), 750)
        self.assertEqual(plot_samples.text_x(747.0, 900, 150), 750)
        self.assertEqual(plot_samples.text_x(746.9, 900, 150), 749.9)

    def test_the_panel_draws_the_ticks_of_its_own_axis(self):
        self.assertEqual([lab for _, lab in plot_samples.axis_ticks({"x_max": 1.5, "x_min": -62.0})], ["-62", "-49", "-37", "-24", "-11", "2"])
        self.assertEqual([lab for _, lab in plot_samples.axis_ticks({"x_max": 0.5})], ["0.0", "0.2", "0.4", "0.6", "0.8", "1.0"], "an axis is at least a second long and starts at the first sample unless it says otherwise")

    def test_the_end_of_a_delivery_is_a_mark_and_so_is_the_readiness_that_came_during_a_pause(self):
        events = [{"event": "change_detected", "ts": "2026-01-01T00:08:58.000Z"}, {"event": "outage_started", "ts": "2026-01-01T00:09:00.000Z"}, {"event": "all_ready", "ts": "2026-01-01T00:09:30.000Z"},
                  {"event": "outage_ended", "ts": "2026-01-01T00:10:00.000Z"}]
        lay = plot_samples.layout(self.fault_rows(), events, "api-outage")
        self.assertIn((-30.0, "all ready"), lay["marks"])
        self.assertLess(lay["marks"].index((-30.0, "all ready")), lay["marks"].index((0.0, "control plane resumed")))

    def test_a_mark_that_a_band_already_names_is_not_written_twice_and_the_texts_of_marks_close_together_are_on_different_rows(self):
        lay = {"bands": [("control plane paused", -60.0, 0.0)], "marks": [(-62.0, "change detected"), (-60.0, "control plane paused"), (-59.0, "sync finished"), (-45.0, "all ready"), (0.0, "control plane resumed")]}
        drawn = plot_samples.drawn_marks(lay)
        self.assertEqual([t for _, t, _ in drawn], ["change detected", "sync finished", "all ready", "control plane resumed"])
        self.assertEqual([r for _, _, r in drawn], [0, 1, 2, 3])
        many = {"bands": [], "marks": [(float(i), f"m{i}") for i in range(6)]}
        self.assertEqual([r for _, _, r in plot_samples.drawn_marks(many)], [0, 1, 2, 3, 0, 1], "four rows in turn")
        self.assertEqual(plot_samples.drawn_marks({"bands": [], "marks": []}), [])

    def test_the_position_on_the_axis_puts_the_start_of_the_axis_at_its_left_edge_and_its_end_at_the_right(self):
        self.assertEqual(plot_samples.position(-60.0, -60.0, 300.0, 100, 460), 100)
        self.assertEqual(plot_samples.position(300.0, -60.0, 300.0, 100, 460), 460)
        self.assertAlmostEqual(plot_samples.position(0.0, -60.0, 300.0, 100, 460), 160.0)
        self.assertEqual(plot_samples.position(5.0, 0.0, 10.0, 0, 100), 50)

    def test_the_marks_of_a_fault_are_counted_from_the_moment_the_first_row_was_zero_seconds_into_the_run(self):
        rows = [dict(r, seconds=r["seconds"] + 5.0) for r in self.fault_rows()]
        lay = plot_samples.layout(rows, self.fault_events(), "bad-image")
        self.assertEqual(lay["marks"], [(3.0, "change detected"), (7.0, "control plane paused"), (9.0, "sync finished"), (10.0, "control plane resumed"), (12.5, "fault reported")])
        self.assertIn(("control plane paused", 7.0, 10.0), lay["bands"])

    def test_the_bands_of_a_fault_are_the_new_image_and_the_pause_of_the_node(self):
        lay = plot_samples.layout(self.fault_rows(), self.fault_events(), "bad-image")
        self.assertEqual(lay["bands"], [("control plane paused", 2.0, 5.0), ("another image", 3.0, 7.0)])

    def test_a_fault_without_events_has_no_marks_and_no_pause(self):
        lay = plot_samples.layout(self.fault_rows(), [], "invalid-manifest")
        self.assertEqual((lay["marks"], lay["bands"]), ([], [("another image", 3.0, 7.0)]))

    def test_the_events_of_a_fault_are_not_marks_of_a_drift_and_the_drifts_keep_their_layout(self):
        drift = [{"event": "drift_injected", "ts": "2026-01-01T00:10:00.000Z"}, {"event": "apply_finished", "ts": "2026-01-01T00:10:04.000Z"}, {"event": "outage_started", "ts": "2026-01-01T00:10:02.000Z"}]
        lay = plot_samples.layout(self.fault_rows(), drift, "drift-scale")
        self.assertEqual((lay["marks"], [b[0] for b in lay["bands"]]), ([], ["another image"]))
        self.assertEqual(plot_samples.layout(self.rows(), [], "")["bands"], plot_samples.layout(self.rows(), [])["bands"])

    def test_the_axis_says_what_the_seconds_are_counted_from(self):
        self.assertEqual(plot_samples.axis_label("drift-scale"), "seconds after the injection")
        self.assertEqual(plot_samples.axis_label(""), "seconds after the injection")
        for name in ("bad-image", "invalid-manifest", "api-outage"):
            self.assertEqual(plot_samples.axis_label(name), "seconds from the first sample")
        self.assertEqual(plot_samples.layout(self.fault_rows(), [], "bad-image")["axis"], "seconds from the first sample")
        self.assertEqual(plot_samples.layout(self.rows(), [])["axis"], "seconds after the injection")

    def test_the_pause_before_the_first_sample_is_drawn_inside_the_panel_from_its_left_edge_and_the_pods_that_exist_in_their_colour(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        series = {"replicas": [(0.0, 1), (50.0, 1)], "ready": [(0.0, 1), (50.0, 1)], "available": [(0.0, 1), (50.0, 1)], "status_replicas": [(0.0, 2), (50.0, 2)]}
        lay = {"series": series, "bands": [("control plane paused", -50.0, 0.0)], "marks": [], "x_min": -50.0, "x_max": 50.0, "y_max": 2, "axis": "seconds from the first sample"}
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "f.png")
            plot_samples.render([("push", lay)], "api-outage", out)
            img = Image.open(out).convert("RGB")
            y = plot_samples.TOP + plot_samples.UP + 60
            self.assertEqual(img.getpixel((plot_samples.LEFT + 10, y)), (226, 226, 226), "the pause is drawn from the left edge of the panel")
            self.assertEqual(img.getpixel((plot_samples.WIDTH - plot_samples.RIGHT - 10, y)), (255, 255, 255), "and ends at the first sample")
            self.assertIn((230, 120, 20), [c for _, c in img.getcolors(1 << 20)])
            drift = dict(lay, series={k: v for k, v in series.items() if k != "status_replicas"}, bands=[], x_min=0.0)
            plot_samples.render([("push", drift)], "drift-scale", out)
            self.assertNotIn((230, 120, 20), [c for _, c in Image.open(out).convert("RGB").getcolors(1 << 20)])

    def test_the_figure_of_a_fault_is_drawn_from_the_files_of_its_run_directory(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "run")
            write(os.path.join(run, "samples.csv"), ",".join(sampler.FIELDS) + "\n" + "\n".join(",".join(str(r.get(k, "")) for k in sampler.FIELDS) for r in self.fault_rows()) + "\n")
            write(os.path.join(run, "events.jsonl"), "".join(json.dumps(e) + "\n" for e in self.fault_events()))
            result_file(os.path.join(run, "result.json"), scenario="bad-image", treatment="push", **{"class": "degraded"})
            out = os.path.join(d, "f.png")
            with contextlib.redirect_stdout(io.StringIO()), unittest.mock.patch.object(plot_samples, "layout", wraps=plot_samples.layout) as spy:
                self.assertEqual(plot_samples.main(["--out", out, "--title", "bad-image", run]), 0)
            self.assertEqual(spy.call_args[0][2], "bad-image", "the figure is laid out for the scenario of the run")
            with Image.open(out) as img:
                self.assertEqual(img.size, (plot_samples.WIDTH, plot_samples.TOP + plot_samples.PANEL))


class ScenarioTableTests(unittest.TestCase):
    """The tables of the real runs of spec 013b (E4): `real/<scenario>/<treatment>/`, the treatments of one stimulus side by side, all generated from the files of the runs."""

    def cell(self, d, scenario, treatment, intervals=(), samples=None, checks="step\tcheck\tresult\na\tb\tok\n", **kw):
        base = os.path.join(d, scenario, treatment)
        result_file(os.path.join(base, "result.json"), scenario=scenario, treatment=treatment, **kw)
        write(os.path.join(base, "checks.tsv"), checks)
        intervals_file(os.path.join(base, "intervals.csv"), intervals)
        if samples is not None:
            names = ("seconds", "replicas", "ready", "available", "tag", "state")
            write(os.path.join(base, "samples.csv"), ",".join(sampler.FIELDS) + "\n" + "".join(",".join(str(dict(zip(names, r)).get(k, "")) for k in sampler.FIELDS) + "\n" for r in samples))

    def samples(self):
        return [(0.0, 5, 1, 1, "sha-3", "present"), (1.0, 5, 3, 3, "sha-3", "present"), (2.0, 5, 5, 5, "sha-3", "present"), (3.0, 1, 5, 5, BASE_TAG, "present"), (4.0, 0, 0, 0, "-", "absent"),
                (5.0, 1, 1, 1, BASE_TAG, "present"), (6.0, 1, 1, 1, BASE_TAG, "present"), (7.0, 1, 1, 1, BASE_TAG, "present")]

    def build(self, d):
        self.cell(d, "drift-scale", "pull-polling", (("drift_injected->drift_detected", 3.1, 1.0), ("drift_injected->drift_corrected", 12.4, 1.2)), samples=self.samples())
        self.cell(d, "drift-scale", "push", (("drift_injected->drift_corrected", 60.0, 1.5),), samples=[(0.0, 5, 3, 3, BASE_TAG, "present"), (1.0, 5, 5, 5, BASE_TAG, "present"), (2.0, 1, 5, 5, BASE_TAG, "present")])
        self.cell(d, "rollback", "push", (("change_pushed->all_ready", 40.0, 1.25),))
        self.cell(d, "rollback", "pull-polling", (("change_pushed->all_ready", 200.0, 1.3), ("manifest_committed->change_detected", 150.0, 1.3)), checks="step\tcheck\tresult\na\tb\tok\na\tc\tFAIL\na\td\tok\n")
        self.cell(d, "first-deploy", "push", (("manual_action->all_ready", 90.0, 1.25),))

    def text(self, d):
        return cat(cell_tables.scenario_tables(d))

    def test_the_results_are_one_row_per_cell_in_the_order_of_the_matrix_and_of_the_treatments(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        rows = [l for l in text.splitlines() if l.startswith("| push | ") or l.startswith("| pull-polling | ")]
        order = [(r.split("|")[2].strip(), r.split("|")[1].strip()) for r in rows[:5]]
        self.assertEqual(order, [("rollback", "push"), ("rollback", "pull-polling"), ("first-deploy", "push"), ("drift-scale", "push"), ("drift-scale", "pull-polling")])

    def test_the_checks_are_counted_for_each_cell(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("| rollback | pull-polling | 3 | 2 | 1 |", text)
        self.assertIn("| rollback | push | 1 | 1 | 0 |", text)

    def test_the_intervals_of_a_scenario_are_side_by_side_and_what_a_treatment_lacks_is_a_dash(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("| Interval | push | pull-polling |", text)
        self.assertIn("| change_pushed->all_ready | 40.0 ± 1.2 | 200.0 ± 1.3 |", text)
        self.assertIn("| manifest_committed->change_detected | - | 150.0 ± 1.3 |", text)
        self.assertIn("| drift_injected->drift_detected | - | 3.1 ± 1.0 |", text)
        self.assertIn("| drift_injected->drift_corrected | 60.0 ± 1.5 | 12.4 ± 1.2 |", text)

    def test_a_scenario_with_one_treatment_has_a_table_of_that_treatment_only(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("| Interval | push |\n", text)
        self.assertIn("| manual_action->all_ready | 90.0 ± 1.2 |", text)

    def test_the_uncertainty_is_the_clock_offset_and_not_the_variance_from_run_to_run(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("not the variance from run to run", text)
        self.assertIn("one run of each cell", text)

    def test_the_samples_of_a_drift_are_summarised_and_other_scenarios_have_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("| Scenario | Treatment | Samples | Seconds sampled | Peak replicas wanted | Rows with another image | Rows without the Deployment | Rows unreadable |", text)
        self.assertIn("| drift-scale | pull-polling | 8 | 7.0 | 5 | 3 | 1 | 0 |", text)
        self.assertIn("| drift-scale | push | 3 | 2.0 | 5 | 0 | 0 | 0 |", text)
        self.assertNotIn("| rollback | push | 1 |", text.split("Rows unreadable")[1])

    def test_an_unreadable_row_is_counted_as_such(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            rows = self.samples() + [(8.0, "", "", "", "", "error")]
            self.cell(d, "drift-delete", "push", (), samples=rows)
            text = self.text(d)
        self.assertIn("| drift-delete | push | 9 | 8.0 | 5 | 3 | 1 | 1 |", text)

    def test_the_faults_follow_the_drifts_in_the_order_of_the_matrix(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            for scenario in ("api-outage", "bad-image", "invalid-manifest"):
                self.cell(d, scenario, "push", (("change_pushed->apply_finished", 50.0, 1.1),))
            text = self.text(d)
        rows = [l for l in text.splitlines() if l.startswith("| push | ")]
        self.assertEqual([r.split("|")[2].strip() for r in rows], ["rollback", "first-deploy", "drift-scale", "bad-image", "invalid-manifest", "api-outage"])
        self.assertEqual(cell_tables.SCENARIO_ORDER[-3:], ("bad-image", "invalid-manifest", "api-outage"))

    def test_the_samples_of_a_fault_are_summarised_against_the_first_sample_not_the_last(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            rows = [(0.0, 1, 1, 1, BASE_TAG, "present")] + [(float(i), 1, 1, 1, NEW_TAG, "present") for i in range(1, 4)]
            self.cell(d, "bad-image", "push", (), samples=rows)
            self.cell(d, "drift-edit", "push", (), samples=rows)
            text = self.text(d)
        self.assertIn("| bad-image | push | 4 | 3.0 | 1 | 3 | 0 | 0 |", text)
        self.assertIn("| drift-edit | push | 4 | 3.0 | 1 | 1 | 0 | 0 |", text, "a drift keeps the baseline of its last sample")

    def test_the_caption_of_the_samples_says_what_the_baseline_of_each_kind_of_cell_is(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            self.cell(d, "bad-image", "push", (), samples=[(0.0, 1, 1, 1, BASE_TAG, "present")])
            text = self.text(d)
        self.assertIn("the baseline image is that of the last sample", text)
        self.assertIn("of the first sample", text)

    def test_a_cell_without_a_result_is_left_out_and_no_cell_at_all_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            os.remove(os.path.join(d, "rollback", "pull-polling", "result.json"))
            text = self.text(d)
            self.assertNotIn("| rollback | pull-polling |", text)
            self.assertNotIn("| pull-polling | rollback |", text)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                cell_tables.scenario_tables(d)

    def test_the_command_writes_the_file_and_refuses_another_argument(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            self.assertEqual(cell_tables.main(["scenarios", d]), 0)
            self.assertTrue(os.path.isfile(os.path.join(d, "tables.md")))
        self.assertEqual(cell_tables.main(["scenarios"]), 2)
        self.assertEqual(cell_tables.main(["all", "x"]), 2)

    def test_the_tables_say_that_they_are_generated_and_name_their_sources(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d)
            text = self.text(d)
        self.assertIn("Do not edit by hand", text)
        self.assertIn("`<scenario>/<treatment>/samples.csv`", text)
        self.assertIn("`<scenario>/<treatment>/intervals.csv`", text)


class RunnerScenarioTests(unittest.TestCase):
    def runner(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("runner_main_013b", os.path.join(ROOT, "run.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_every_scenario_of_the_registry_is_accepted_by_the_runner_and_an_unknown_one_is_not(self):
        mod = self.runner()
        for name in scenarios.SCENARIOS:
            a = mod.parse(["--treatment", "pull-polling", "--scenario", name, "--github", "--evidence", "/tmp/opencode/x"])
            self.assertEqual(mod.check_args(a), 0, name)
        a = mod.parse(["--treatment", "pull-polling", "--scenario", "drift-nothing", "--github", "--evidence", "/tmp/opencode/x"])
        self.assertEqual(mod.check_args(a), 2)

    def test_the_samples_of_an_earlier_run_are_removed_before_a_new_one(self):
        self.assertIn("samples.csv", self.runner().STALE)


def real_text(*parts):
    with open(os.path.join(SRC_ROOT, *parts)) as f:
        return f.read()


BAD_MESSAGE = "test(013c): a bad release of app1 that does not start with LOG_LEVEL=debug (the same run reverts it)"
INVALID_MESSAGE = "test(013c): an invalid imagePullPolicy in the base Deployment of app1 (the same run reverts it)"


class FaultGitTests(unittest.TestCase):
    """The stimuli of spec 013c committed to a local origin: the bad release (c7), the invalid manifest (c8), and the status of a workflow run."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = real_origin(self.tmp)
        self.work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.work.clone()
        self.base = self.work.head()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def show(self, path, rev="main"):
        return git("show", f"{rev}:{path}", cwd=self.origin.bare)

    def test_the_bad_release_is_six_lines_of_one_file(self):
        sha = self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True)
        self.assertEqual(self.work.numstat(sha), (1, 6))
        self.assertEqual(git("show", "--name-only", "--format=", sha, cwd=self.origin.bare), "src/app1/app.py")
        self.assertEqual(self.origin.head(), sha)

    def test_the_defect_comes_after_the_imports_and_before_the_first_constant(self):
        self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True)
        lines = self.show("src/app1/app.py").splitlines()
        at = lines.index('if os.environ.get("LOG_LEVEL") == "debug":')
        first_constant = next(i for i, l in enumerate(lines) if l.startswith("APP_NAME ="))
        last_import = max(i for i, l in enumerate(lines[:first_constant]) if l.startswith(("import ", "from ")))
        self.assertLess(last_import, at)
        self.assertLess(at, first_constant)

    def test_the_defect_ends_the_process_with_the_exit_code_of_a_worker_that_failed_to_boot_when_the_log_level_is_debug_and_only_then(self):
        """Exit code 3 is the one gunicorn's master stops for ("Worker failed to boot"); with any other code it starts the worker again and again, the container keeps running and the pod never crash-loops (found by experiments/tests/stimuli_check.sh)."""
        import ast
        import logging
        import unittest.mock
        self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True)
        tree = ast.parse(self.show("src/app1/app.py"))
        node = next(n for n in tree.body if isinstance(n, ast.If))
        code = compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec")
        with unittest.mock.patch.dict(os.environ, {"LOG_LEVEL": "debug"}):
            with self.assertLogs(level="CRITICAL") as logged:
                with self.assertRaises(SystemExit) as caught:
                    exec(code, {"os": os, "logging": logging})
        self.assertEqual(caught.exception.code, 3)
        self.assertIn("spec 013c, deliberate defect", logged.output[0])
        for level in ("info", "INFO", "debugging", ""):
            with unittest.mock.patch.dict(os.environ, {"LOG_LEVEL": level}):
                exec(code, {"os": os, "logging": logging})
        with unittest.mock.patch.dict(os.environ, clear=True):
            exec(code, {"os": os, "logging": logging})

    def test_the_release_that_the_pipeline_verifies_is_the_one_without_a_log_level(self):
        text = real_text("scripts", "images", "smoke.sh") + real_text("scripts", "images", "tests", "cluster-pull.sh")
        self.assertNotIn("LOG_LEVEL", text, "the smoke test or the cluster pull sets LOG_LEVEL: the bad release would fail the pipeline's verification")
        dev = real_text("apps", "app1", "overlays", "dev", "patches.yaml")
        self.assertRegex(dev, r"name: LOG_LEVEL\s+value: \"debug\"")

    def test_every_run_has_its_own_source_tree_hence_its_own_image(self):
        first = self.work.commit_change("app1", "run-a", BAD_MESSAGE, defect=True)
        tree_a = self.work.tree("src/app1")
        self.work.revert(first)
        self.work.commit_change("app1", "run-b", BAD_MESSAGE, defect=True)
        self.assertNotEqual(self.work.tree("src/app1"), tree_a)

    def test_the_commit_says_what_it_is_and_who_made_it_and_never_skips_ci(self):
        sha = self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True)
        self.assertEqual(git("log", "-1", "--format=%s|%an", sha, cwd=self.origin.bare), f"{BAD_MESSAGE}|experiment-runner")
        self.assertNotIn("skip ci", git("log", "-1", "--format=%B", sha, cwd=self.origin.bare))

    def test_without_the_flag_the_change_is_the_comment_alone(self):
        sha = self.work.commit_change("app1", "run-9", BAD_MESSAGE)
        self.assertEqual(self.work.numstat(sha), (1, 2))
        self.assertNotIn('== "debug"', self.show("src/app1/app.py"))

    def test_a_module_without_the_first_constant_is_refused_and_nothing_is_pushed(self):
        write(os.path.join(self.work.dir, "src", "app1", "app.py"), "print('no constants')\n")
        git("-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-q", "-am", "an app without constants", cwd=self.work.dir)
        git("push", "-q", "origin", "main", cwd=self.work.dir)
        head = self.origin.head()
        with self.assertRaises(Refused):
            self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True)
        self.assertEqual(self.origin.head(), head)

    def test_the_invalid_commit_is_one_line_of_one_file_below_the_image(self):
        sha = self.work.commit_invalid("app1", "run-9", INVALID_MESSAGE)
        self.assertEqual(self.work.numstat(sha), (1, 1))
        self.assertEqual(git("show", "--name-only", "--format=", sha, cwd=self.origin.bare), "apps/app1/base/deployment.yaml")
        lines = self.show("apps/app1/base/deployment.yaml").splitlines()
        i = lines.index("        image: ghcr.io/triplom/app1")
        self.assertEqual(lines[i + 1], "        imagePullPolicy: Sometimes")
        self.assertEqual(self.origin.head(), sha)

    def test_the_invalid_commit_touches_nothing_in_the_sources_or_the_overlays(self):
        self.work.commit_invalid("app1", "run-9", INVALID_MESSAGE)
        for path in ("src", "apps/app1/overlays", ".github"):
            self.assertTrue(self.work.sources_equal(self.base, path), path)

    def test_the_invalid_commit_says_what_it_is_and_never_skips_ci(self):
        sha = self.work.commit_invalid("app1", "run-9", INVALID_MESSAGE)
        self.assertEqual(git("log", "-1", "--format=%s|%an", sha, cwd=self.origin.bare), f"{INVALID_MESSAGE}|experiment-runner")
        self.assertNotIn("skip ci", git("log", "-1", "--format=%B", sha, cwd=self.origin.bare))

    def test_a_manifest_without_the_image_line_is_refused_and_nothing_is_pushed(self):
        write(os.path.join(self.work.dir, "apps", "app1", "base", "deployment.yaml"), "kind: Deployment\n")
        git("-c", "user.name=x", "-c", "user.email=x@example.invalid", "commit", "-q", "-am", "a manifest without an image", cwd=self.work.dir)
        git("push", "-q", "origin", "main", cwd=self.work.dir)
        head = self.origin.head()
        with self.assertRaises(Refused):
            self.work.commit_invalid("app1", "run-9", INVALID_MESSAGE)
        self.assertEqual(self.origin.head(), head)

    def test_an_invalid_manifest_for_an_application_without_a_deployment_is_refused(self):
        head = self.origin.head()
        with self.assertRaises(Refused):
            self.work.commit_invalid("app9", "run-9", INVALID_MESSAGE)
        self.assertEqual(self.origin.head(), head)

    def test_the_revert_of_each_stimulus_gives_back_the_tree(self):
        for make in (lambda: self.work.commit_change("app1", "run-9", BAD_MESSAGE, defect=True), lambda: self.work.commit_invalid("app1", "run-9", INVALID_MESSAGE)):
            sha = make()
            self.work.revert(sha)
            self.assertEqual(git("diff", "--stat", self.base, "main", cwd=self.origin.bare), "")

    def test_the_status_of_a_run_is_read_without_waiting_for_it(self):
        sh = FakeSh([lambda a, c, e: Out(0, "completed\tfailure\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").run_status("77"), ("completed", "failure"))
        call = sh.calls[0][0]
        for part in ("run", "view", "77", "--repo", "o/r", "--json", "status,conclusion"):
            self.assertIn(part, call)
        self.assertNotIn("watch", call)
        sh = FakeSh([lambda a, c, e: Out(0, "in_progress\t\n", "")])
        self.assertEqual(gitops.Gh(sh, FakeClock(), "o/r").run_status("77"), ("in_progress", ""))

def row_of(doc, seconds=0.0, utc="2026-12-20T10:00:00.000Z"):
    r = sampler.parse(doc)
    r.update(seconds=seconds, utc=utc, call_ms=0)
    return r


def stuck_rows(new_tag=NEW_TAG, n=5):
    """The rows of a bad release: the Deployment names the new tag, the new pod never becomes ready and the old one keeps serving."""
    return [row_of(deployment(tag=new_tag, generation=2, status_replicas=2, updated=1, ready=1, available=1), seconds=float(i)) for i in range(n)]


class FaultSamplerTests(unittest.TestCase):
    """The judging functions and the loop of the faults (spec 013c, c12 and c15), and the snapshot of the objects that must not change (c18)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    base = row_of(deployment())

    # -- rollout_stuck
    def test_a_rollout_of_the_new_tag_that_never_completes_is_stuck(self):
        self.assertTrue(sampler.rollout_stuck(stuck_rows(), NEW_TAG))

    def test_a_deployment_that_never_named_the_new_tag_is_not_stuck_the_release_did_not_take_hold(self):
        self.assertFalse(sampler.rollout_stuck([row_of(deployment(), seconds=float(i)) for i in range(5)], NEW_TAG))

    def test_a_rollout_that_completed_at_any_row_is_not_stuck(self):
        rows = stuck_rows(n=3) + [row_of(deployment(tag=NEW_TAG, generation=2), seconds=3.0)] + stuck_rows(n=1)
        self.assertFalse(sampler.rollout_stuck(rows, NEW_TAG))

    def test_absent_and_unreadable_rows_neither_make_a_rollout_stuck_nor_complete_it(self):
        rows = stuck_rows(n=2) + [dict(sampler.absent_row(), seconds=2.0), dict(sampler.error_row(), seconds=3.0)]
        self.assertTrue(sampler.rollout_stuck(rows, NEW_TAG))
        self.assertFalse(sampler.rollout_stuck([dict(sampler.error_row(), seconds=0.0)], NEW_TAG))
        self.assertFalse(sampler.rollout_stuck([], NEW_TAG))

    # -- held_baseline
    def test_rows_that_are_all_the_baseline_object_hold_it(self):
        rows = [row_of(deployment(), seconds=float(i)) for i in range(4)]
        self.assertTrue(sampler.held_baseline(rows, self.base))

    def test_one_row_with_another_generation_uid_tag_or_replicas_does_not_hold_it(self):
        for change in (dict(generation=2), dict(uid="u2"), dict(tag=NEW_TAG), dict(replicas=3)):
            rows = [row_of(deployment(), seconds=0.0), row_of(deployment(**change), seconds=1.0), row_of(deployment(), seconds=2.0)]
            self.assertFalse(sampler.held_baseline(rows, self.base), change)

    def test_a_row_that_is_absent_or_unreadable_or_no_row_at_all_does_not_hold_it(self):
        ok = row_of(deployment(), seconds=0.0)
        self.assertFalse(sampler.held_baseline([ok, dict(sampler.absent_row(), seconds=1.0)], self.base))
        self.assertFalse(sampler.held_baseline([ok, dict(sampler.error_row(), seconds=1.0)], self.base))
        self.assertFalse(sampler.held_baseline([], self.base))

    def test_a_status_that_changes_while_the_object_stays_the_same_still_holds_it(self):
        rows = [row_of(deployment(), seconds=0.0), row_of(deployment(ready=0, available=0), seconds=1.0)]
        self.assertTrue(sampler.held_baseline(rows, self.base))

    # -- sample_window
    def ctx(self, doc=None):
        ctx = make_ctx(self.tmp, FakeSh([lambda a, c, e: Out(0, json.dumps(doc or deployment()), "") if "deployment" in a else None]), scenario="bad-image")
        return ctx

    def test_the_window_gives_one_row_a_second_until_it_has_passed(self):
        ctx, rows = self.ctx(), []
        self.assertIsNone(sampler.sample_window(ctx, "app1", ctx.clock.now(), 10, rows))
        self.assertTrue(10 <= len(rows) <= 11, len(rows))
        self.assertLess(sampler.max_gap(rows), 1.01)
        self.assertEqual(len(cat(ctx.path("samples.csv")).splitlines()), len(rows) + 1)

    def test_a_stop_that_is_true_ends_the_window_and_the_row_is_returned(self):
        ctx, rows, seen = self.ctx(), [], []

        def stop(row):
            seen.append(row["seconds"])
            return len(seen) == 3

        got = sampler.sample_window(ctx, "app1", ctx.clock.now(), 600, rows, stop)
        self.assertIs(got, rows[-1])
        self.assertEqual((len(rows), seen), (3, [r["seconds"] for r in rows]))

    def test_the_window_is_counted_from_the_given_start_not_from_the_first_row(self):
        ctx, rows = self.ctx(), []
        t0 = ctx.clock.now()
        ctx.clock.sleep(8)
        sampler.sample_window(ctx, "app1", t0, 10, rows)
        self.assertLessEqual(len(rows), 3)
        self.assertGreaterEqual(rows[0]["seconds"], 8.0)

    def test_the_time_the_stop_takes_counts_in_the_second(self):
        ctx, rows = self.ctx(), []
        sampler.sample_window(ctx, "app1", ctx.clock.now(), 20, rows, lambda row: ctx.clock.sleep(0.4))
        self.assertLess(sampler.max_gap(rows), 1.01)

    # -- snapshot
    def objects(self, **changes):
        """canned `kubectl get <kind> -o json` for app1-dev; `changes` replaces an object's resourceVersion or generation by kind."""
        docs = {"deployment": {"items": [{"kind": "Deployment", "metadata": {"name": "app1", "uid": "d1", "generation": 3, "resourceVersion": "100"}}]},
                "service": {"items": [{"kind": "Service", "metadata": {"name": "app1", "uid": "s1", "resourceVersion": "200"}}]},
                "configmap": {"items": [{"kind": "ConfigMap", "metadata": {"name": "app1-config", "uid": "c1", "resourceVersion": "300"}}]},
                "httproute": {"items": [{"kind": "HTTPRoute", "metadata": {"name": "app1", "uid": "h1", "generation": 1, "resourceVersion": "400"}}]}}
        for kind, patch in changes.items():
            docs[kind]["items"][0]["metadata"].update(patch)

        def route(a, c, e):
            if a[0] != "kubectl":
                return None
            kind = a[a.index("get") + 1]
            if kind in docs:
                return Out(0, json.dumps(docs[kind]), "")
            return Out(1, "", f'error: the server doesn\'t have a resource type "{kind}"')
        return route

    def snapshot(self, **changes):
        ctx = make_ctx(self.tmp, FakeSh([self.objects(**changes)]), scenario="invalid-manifest")
        return observe.snapshot(ctx, "app1"), ctx

    def test_the_snapshot_has_the_uid_and_the_generation_of_each_object_and_skips_a_kind_the_cluster_does_not_have(self):
        snap, ctx = self.snapshot()
        self.assertEqual(snap["deployment/app1"], {"uid": "d1", "version": "generation 3"})
        self.assertEqual(snap["service/app1"], {"uid": "s1", "version": "resourceVersion 200"})
        self.assertEqual(snap["configmap/app1-config"], {"uid": "c1", "version": "resourceVersion 300"})
        self.assertEqual(snap["httproute/app1"], {"uid": "h1", "version": "generation 1"})
        self.assertEqual(sorted(k.split("/")[0] for k in snap), ["configmap", "deployment", "httproute", "service"])
        for call, _, _ in ctx.sh.calls:
            self.assertEqual(call[:3], ["kubectl", "--kubeconfig", ctx.kubeconfig])
            self.assertIn("app1-dev", call)

    def test_a_status_write_is_no_change_and_a_new_generation_or_a_new_uid_is_one(self):
        before, _ = self.snapshot()
        self.assertEqual(observe.snapshot_changes(before, self.snapshot(deployment={"resourceVersion": "999"})[0]), [])
        self.assertEqual(observe.snapshot_changes(before, self.snapshot(deployment={"generation": 4})[0]), ["deployment/app1"])
        self.assertEqual(observe.snapshot_changes(before, self.snapshot(service={"uid": "s2"})[0]), ["service/app1"])
        self.assertEqual(observe.snapshot_changes(before, self.snapshot(configmap={"resourceVersion": "301"})[0]), ["configmap/app1-config"])

    def test_an_object_that_appeared_or_disappeared_is_a_change(self):
        before, _ = self.snapshot()
        after = dict(before)
        del after["service/app1"]
        after["service/other"] = {"uid": "x", "version": "resourceVersion 1"}
        self.assertEqual(observe.snapshot_changes(before, after), ["service/app1", "service/other"])

    def test_a_kubectl_that_fails_for_another_reason_is_an_error_not_a_missing_kind(self):
        ctx = make_ctx(self.tmp, FakeSh([lambda a, c, e: Out(1, "", "connection refused")]), scenario="invalid-manifest")
        with self.assertRaises(RuntimeError):
            observe.snapshot(ctx, "app1")

class HookClock(FakeClock):
    """A clock whose sleeps run a function once the time is reached: the world changes while the runner waits."""

    def __init__(self):
        super().__init__()
        self.hooks = []

    def at(self, seconds, fn):
        self.hooks.append((self.t + seconds, fn))

    def sleep(self, s):
        super().sleep(s)
        for h in [h for h in self.hooks if self.t >= h[0]]:
            self.hooks.remove(h)
            h[1]()


KUBECONFIG = """apiVersion: v1
clusters:
- cluster:
    server: https://{server}
  name: kind-{name}-cluster
contexts:
- context: {{cluster: kind-{name}-cluster, user: kind-{name}-cluster}}
  name: kind-{name}-cluster
current-context: kind-{name}-cluster
users:
- name: kind-{name}-cluster
"""
PORT_LINE = "127.0.0.1:34567"
NODE = "dev-cluster-control-plane"
OLD_REV, DELIVERED = "9" * 40, "d" * 40


def wrec(arrived, app, rv, **kw):
    """A record of the watch file (the format argocd_events.py writes)."""
    d = {"arrived": arrived, "type": "MODIFIED", "app": app, "rv": str(rv), "sync_status": "Synced", "sync_revision": None, "spec_operation_revision": None, "op_revision": None, "op_phase": None,
         "op_started": None, "op_finished": None, "retry_count": 0, "refresh": None, "health": "Healthy", "created": None, "op_message": None}
    d.update(kw)
    return d


class FaultDriverTests(unittest.TestCase):
    """The driver methods of spec 013c (c9, c10, c16, c17, c19) against a fake command runner and the real collectors."""
    parser_accepts = DriverTests.parser_accepts

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "push"))
        os.makedirs(os.path.join(self.tmp, "pull"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def ctx(self, treatment, routes=(), scenario="bad-image", server="127.0.0.1:34567", name="dev"):
        ctx = make_ctx(self.tmp, FakeSh(routes), treatment=treatment, push_repo=os.path.join(self.tmp, "push"), scenario=scenario)
        ctx.step("test")
        write(ctx.kubeconfig, KUBECONFIG.format(server=server, name=name))
        return ctx

    def push(self, ctx):
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
        drv.gh = gitops.Gh(ctx.sh, ctx.clock, drv.github_repo)
        return drv

    def pull(self, cls=drivers.PullPollDriver):
        return cls(None, SRC_ROOT, "")

    def docker(self, port=PORT_LINE, pause=Out(0, "", ""), unpause=Out(0, "", "")):
        def route(a, c, e):
            if a[:2] == ["docker", "port"]:
                return Out(0, port + "\n", "") if port else Out(1, "", "no such container")
            if a[:2] == ["docker", "pause"]:
                return pause
            if a[:2] == ["docker", "unpause"]:
                return unpause
            return None
        return route

    # -- the node that is paused
    def test_the_driver_says_whether_a_person_has_to_start_the_delivery(self):
        self.assertTrue(drivers.PushDriver.person_starts)
        self.assertFalse(drivers.PullPollDriver.person_starts)
        self.assertFalse(drivers.PullHookDriver.person_starts)

    def test_the_node_container_is_derived_from_the_kubeconfig_of_the_run(self):
        ctx = self.ctx("push")
        self.assertEqual(self.push(ctx).node_container(ctx), NODE)

    def test_a_kubeconfig_that_is_not_loopback_or_names_no_experiment_cluster_has_no_node(self):
        for kw in (dict(server="10.0.0.5:6443"), dict(server="example.org:6443"), dict(name="prod-east")):
            ctx = self.ctx("push", **kw)
            with self.assertRaises(Refused, msg=kw):
                self.push(ctx).node_container(ctx)

    def test_the_node_is_paused_by_its_name_and_only_when_its_published_port_is_the_one_of_the_kubeconfig(self):
        ctx = self.ctx("push", [self.docker()])
        ts, container = self.push(ctx).pause_cluster(ctx)
        self.assertEqual(container, NODE)
        self.assertEqual(ts, ctx.clock.utc_ms())
        self.assertEqual([c[0] for c in ctx.sh.seen("docker")], [["docker", "port", NODE, "6443/tcp"], ["docker", "pause", NODE]])

    def test_a_node_with_another_port_or_a_public_port_or_none_is_not_paused(self):
        for port in ("127.0.0.1:40000", "0.0.0.0:34567", "", "[::]:34567"):
            ctx = self.ctx("push", [self.docker(port=port)])
            with self.assertRaises(Refused, msg=port):
                self.push(ctx).pause_cluster(ctx)
            self.assertEqual(ctx.sh.seen("docker", "pause"), [], port)

    def test_a_pause_that_fails_is_an_error_and_is_not_recorded_as_a_pause(self):
        ctx = self.ctx("push", [self.docker(pause=Out(1, "", "cannot pause"))])
        with self.assertRaises(RuntimeError):
            self.push(ctx).pause_cluster(ctx)

    def test_the_resume_unpauses_the_container_that_was_paused_and_a_container_that_is_not_paused_is_no_error(self):
        ctx = self.ctx("push", [self.docker(unpause=Out(1, "", f"Error response from daemon: Container {NODE} is not paused"))])
        drv = self.push(ctx)
        self.assertEqual(drv.resume_cluster(ctx, NODE), ctx.clock.utc_ms())
        self.assertEqual(ctx.sh.seen("docker", "unpause")[0][0], ["docker", "unpause", NODE])
        ctx = self.ctx("push", [self.docker(unpause=Out(1, "", "daemon is unreachable"))])
        with self.assertRaises(RuntimeError):
            self.push(ctx).resume_cluster(ctx, NODE)

    def test_the_resume_refuses_a_container_that_is_not_the_node_of_an_experiment_cluster(self):
        ctx = self.ctx("push", [self.docker()])
        for name in ("sonarqube", "dev-cluster-worker", "dev-cluster-control-plane; rm", "pgadmin"):
            with self.assertRaises(Refused, msg=name):
                self.push(ctx).resume_cluster(ctx, name)
        self.assertEqual(ctx.sh.seen("docker", "unpause"), [])

    def test_the_resume_without_a_name_derives_it_from_the_kubeconfig(self):
        ctx = self.ctx("push", [self.docker()])
        self.push(ctx).resume_cluster(ctx)
        self.assertEqual(ctx.sh.seen("docker", "unpause")[0][0], ["docker", "unpause", NODE])

    def test_the_abort_of_a_driver_unpauses_the_node_of_the_run_before_it_removes_the_cluster_without_being_told(self):
        for treatment in ("push", "pull-polling"):
            ctx = self.ctx(treatment, [self.docker()])
            drv = self.push(ctx) if treatment == "push" else self.pull()
            drv.abort(ctx)
            self.assertEqual(ctx.sh.seen("docker", "unpause")[0][0], ["docker", "unpause", NODE], treatment)
            self.assertLess(ctx.sh.index("docker", "unpause"), ctx.sh.index("teardown-kind.sh"), treatment)

    def test_the_abort_of_a_driver_does_not_touch_docker_when_the_cluster_has_no_kubeconfig_and_a_refusal_is_a_warning(self):
        for treatment in ("push", "pull-polling"):
            ctx = self.ctx(treatment, [self.docker()])
            os.remove(ctx.kubeconfig)
            (self.push(ctx) if treatment == "push" else self.pull()).abort(ctx)
            self.assertEqual(ctx.sh.seen("docker"), [], treatment)
            ctx = self.ctx(treatment, [self.docker()], name="prod-east")
            (self.push(ctx) if treatment == "push" else self.pull()).abort(ctx)
            self.assertEqual(ctx.sh.seen("docker"), [], treatment)
            self.assertNotEqual(ctx.sh.index("teardown-kind.sh"), -1, "the cluster is still removed")

    def test_the_api_is_ready_when_readyz_answers_through_the_kubeconfig_of_the_run(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(0, "ok", "") if a[0] == "kubectl" else None])
        self.assertTrue(self.push(ctx).api_ready(ctx))
        self.assertEqual(ctx.sh.calls[0][0][:3], ["kubectl", "--kubeconfig", ctx.kubeconfig])
        self.assertIn("/readyz", ctx.sh.calls[0][0])
        ctx = self.ctx("push", [lambda a, c, e: Out(1, "", "connection refused")])
        self.assertFalse(self.push(ctx).api_ready(ctx))

    # -- the delivery moment
    def jobs_route(self, answers):
        it = iter(answers)
        return lambda a, c, e: Out(0, json.dumps({"jobs": next(it)}), "") if a[:2] == ["gh", "api"] and "/jobs" in a[2] else None

    def test_push_delivery_is_seen_when_the_apply_job_is_in_progress_polled_every_two_seconds(self):
        ctx = self.ctx("push", [self.jobs_route([[], [{"name": "Build images / build-images", "status": "in_progress"}], [{"name": "Apply to dev", "status": "queued"}],
                                                  [{"name": "Apply to dev", "status": "in_progress", "labels": ["self-hosted"]}]])])
        t0 = ctx.clock.now()
        ts = self.push(ctx).delivery_moment(ctx, None, "c" * 40, "77")
        self.assertEqual(ts, ctx.clock.utc_ms())
        self.assertEqual(ctx.clock.now() - t0, 6)
        self.assertEqual(len(ctx.sh.seen("/jobs")), 4)

    def test_push_delivery_that_is_already_over_when_first_seen_is_still_a_delivery_moment(self):
        ctx = self.ctx("push", [self.jobs_route([[{"name": "Apply to dev", "status": "completed", "conclusion": "success"}]])])
        self.assertEqual(self.push(ctx).delivery_moment(ctx, None, "c" * 40, "77"), ctx.clock.utc_ms())

    def test_push_delivery_that_never_starts_is_an_error(self):
        ctx = self.ctx("push", [self.jobs_route([[{"name": "Apply to dev", "status": "completed", "conclusion": "skipped"}]])])
        with self.assertRaises(RuntimeError):
            self.push(ctx).delivery_moment(ctx, None, "c" * 40, "77")
        ctx = self.ctx("push", [lambda a, c, e: Out(0, json.dumps({"jobs": []}), "") if a[:2] == ["gh", "api"] else None])
        with unittest.mock.patch.object(drivers, "DELIVERY_LIMIT", 60):
            with self.assertRaises(RuntimeError):
                self.push(ctx).delivery_moment(ctx, None, "c" * 40, "77")
        self.assertTrue(60 <= ctx.clock.now() - 1_800_000_000.0 <= 64)

    def pull_world(self, run_id="77"):
        ctx = self.ctx("pull-polling", scenario="bad-image")
        ctx.clock = HookClock()
        origin = Origin(self.tmp)
        work = gitops.Work(core.Sh(), origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        work.clone()
        drv = self.pull()
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, json.dumps(wrec("2026-12-18T09:59:00.000Z", "app1-dev", 1, sync_revision=OLD_REV)) + "\n")
        return ctx, origin, work, drv

    def add_record(self, drv, **kw):
        with open(drv.watchf, "a") as f:
            f.write(json.dumps(wrec("2026-12-18T10:03:22.300Z", "app1-dev", 2, **kw)) + "\n")

    def test_pull_delivery_is_the_first_record_that_names_the_tag_commit_of_the_pipeline(self):
        ctx, origin, work, drv = self.pull_world()
        change = work.commit_change("app1", "run-9", "a change")
        t0 = ctx.clock.now()
        ctx.clock.at(6, lambda: origin.bot(NEW_TAG, f"chore: update dev image tags to {change} sources [skip ci]"))
        ctx.clock.at(3, lambda: self.add_record(drv, sync_revision=change))

        def later():
            self.tag = work.origin_main()
            self.add_record(drv, sync_revision=self.tag, sync_status="OutOfSync")
        ctx.clock.at(11, later)
        ts = drv.delivery_moment(ctx, work, change, "77")
        self.assertEqual(ts, ctx.clock.utc_ms())
        self.assertGreaterEqual(ctx.clock.now() - t0, 11)
        self.assertLessEqual(ctx.clock.now() - t0, 14)
        self.assertEqual(ctx.sh.seen("kubectl"), [], "the delivery moment is read from the watch file, not from the cluster")

    def test_pull_delivery_is_the_first_record_of_app1_dev_and_not_that_of_another_application_that_follows_main(self):
        """The root application and the platform's follow main too and name the tag commit first or later; the delivery moment is the change_detected of the collector: the record of the application of the experiment."""
        ctx, origin, work, drv = self.pull_world()
        change = work.commit_change("app1", "run-9", "a change")
        t0 = ctx.clock.now()
        ctx.clock.at(6, lambda: origin.bot(NEW_TAG, f"chore: update dev image tags to {change} sources [skip ci]"))

        def other():
            self.tag = work.origin_main()
            with open(drv.watchf, "a") as f:
                f.write(json.dumps(wrec("2026-12-18T10:03:20.000Z", "root", 3, sync_revision=self.tag)) + "\n")
                f.write(json.dumps(wrec("2026-12-18T10:03:21.000Z", "order-platform-dev", 4, spec_operation_revision=self.tag)) + "\n")
        ctx.clock.at(9, other)
        ctx.clock.at(40, lambda: self.add_record(drv, sync_revision=work.origin_main()))
        drv.delivery_moment(ctx, work, change, "77")
        self.assertGreaterEqual(ctx.clock.now() - t0, 40)
        self.assertLessEqual(ctx.clock.now() - t0, 43)

    def test_pull_delivery_is_noticed_within_a_quarter_of_a_second_because_the_pause_follows_it_and_a_sync_lasts_a_second(self):
        ctx, origin, work, drv = self.pull_world()
        change = work.commit_change("app1", "run-9", "a change")
        t0 = ctx.clock.now()
        ctx.clock.at(6, lambda: origin.bot(NEW_TAG, f"chore: update dev image tags to {change} sources [skip ci]"))
        ctx.clock.at(40.1, lambda: self.add_record(drv, sync_revision=work.origin_main()))
        drv.delivery_moment(ctx, work, change, "77")
        self.assertGreaterEqual(ctx.clock.now() - t0, 40.1)
        self.assertLessEqual(ctx.clock.now() - t0, 40.1 + 0.3)

    def test_pull_delivery_of_a_commit_without_a_pipeline_is_the_first_record_that_names_the_commit_itself(self):
        ctx, origin, work, drv = self.pull_world()
        change = work.commit_change("app1", "run-9", "a change")
        ctx.clock.at(5, lambda: self.add_record(drv, sync_revision=change))
        t0 = ctx.clock.now()
        drv.delivery_moment(ctx, work, change, None)
        self.assertTrue(5 <= ctx.clock.now() - t0 <= 7)

    def test_pull_delivery_that_never_comes_is_an_error_after_the_limit(self):
        ctx, origin, work, drv = self.pull_world()
        change = work.commit_change("app1", "run-9", "a change")
        with unittest.mock.patch.object(drivers, "DELIVERY_LIMIT", 30):
            with self.assertRaises(RuntimeError):
                drv.delivery_moment(ctx, work, change, "77")
        self.assertTrue(30 <= ctx.clock.now() - 1_800_000_000.0 <= 34)

    def test_the_resume_without_a_kubeconfig_accepts_only_the_name_of_an_experiment_node_and_one_with_it_only_the_node_of_the_run(self):
        ctx = self.ctx("push", [self.docker()])
        os.remove(ctx.kubeconfig)
        for name in ("pgadmin", "sonarqube", "dev-cluster-worker"):
            with self.assertRaises(Refused, msg=name):
                self.push(ctx).resume_cluster(ctx, name)
        self.assertEqual(ctx.sh.seen("docker", "unpause"), [])
        self.push(ctx).resume_cluster(ctx, NODE)
        self.assertEqual(ctx.sh.seen("docker", "unpause")[0][0], ["docker", "unpause", NODE])
        ctx = self.ctx("push", [self.docker()])
        with self.assertRaises(Refused):
            self.push(ctx).resume_cluster(ctx, "qa-cluster-control-plane")

    def test_a_gap_of_the_watch_outside_the_pause_fails_the_check_and_one_inside_it_does_not(self):
        gap = {"arrived": "2026-12-18T10:14:00.000Z", "gap": True, "reason": "the watch ended"}
        rows = self.bad_release_watch() + [gap]
        for window, failed in ((None, 1), (("2026-12-18T10:13:50.000Z", "2026-12-18T10:14:30.000Z"), 0), (("2026-12-18T10:08:00.000Z", "2026-12-18T10:09:00.000Z"), 1)):
            self.tearDown()
            self.setUp()
            ctx = self.ctx("pull-polling", [self.collectors()], scenario="bad-image")
            drv = self.pull()
            self.watch_of(drv, ctx, rows)
            drv.collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, None, gaps=window)
            self.assertEqual(ctx.failed, failed, (window, cat(ctx.path("checks.tsv"))))

    def test_the_tag_commit_must_be_the_head_of_main_or_the_check_fails(self):
        ctx = self.ctx("pull-polling", [self.collectors(tag_commit="f" * 40)], scenario="bad-image")
        drv = self.pull()
        self.watch_of(drv, ctx, self.bad_release_watch())
        drv.collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, None)
        failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
        self.assertTrue(any("head of main" in l for l in failed), failed)

    def test_push_run_that_failed_but_has_no_fault_to_read_fails_the_check_and_a_run_that_succeeded_with_another_exit_than_3_too(self):
        for conclusion, exits in (("failure", {"fault": 1}), ("success", {"fault": 1})):
            self.tearDown()
            self.setUp()
            ctx = self.ctx("push", [self.collectors(push_exit=exits)], scenario="bad-image")
            self.push(ctx).collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, conclusion)
            self.assertEqual(ctx.failed, 1, (conclusion, cat(ctx.path("checks.tsv"))))

    # -- what the mechanism reported
    def work_double(self, head=DELIVERED):
        class W:
            dir = os.path.join(self.tmp, "clone")

            def overlay_tag(self, app, env="dev"):
                return NEW_TAG

            def origin_main(self):
                return head

        return W()

    def collectors(self, tag_commit=DELIVERED, push_exit=None):
        """The commands of the collectors: the real events and fault of argocd_events.py, a fake github (it needs GitHub), a fake push collector that records its calls."""
        real = os.path.join(SRC_ROOT, "scripts", "events", "argocd_events.py")
        self.pushed = []

        def route(a, c, e):
            if len(a) > 2 and a[1].endswith("argocd_events.py"):
                if a[2] == "github":
                    return Out(0, f"tag_commit={tag_commit}\n", "")
                if a[2] in ("events", "fault"):
                    r = subprocess.run([a[0], real, *a[2:]], capture_output=True, text=True)
                    return Out(r.returncode, r.stdout, r.stderr)
            if len(a) > 2 and a[1].endswith("push_events.py"):
                self.pushed.append(a[2:])
                return Out((push_exit or {}).get(a[2], 0), "collected\n", "")
            if a[:2] == ["kubectl", "--kubeconfig"] and "application" in a:
                return Out(0, json.dumps({"metadata": {"name": "app1-dev"}, "status": {"operationState": {"phase": self.phase}}}), "")
            return None
        self.phase = "Succeeded"
        return route

    def watch_of(self, drv, ctx, rows):
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, "".join(json.dumps(r) + "\n" for r in rows))
        drv.watch = ctx.sh.spawn(["watch"], "/dev/null", "/dev/null")

    def bad_release_watch(self, revision=DELIVERED, degraded="2026-12-18T10:13:32.000Z"):
        rows = [wrec("2026-12-18T09:59:30.000Z", "app1-dev", 100, type="ADDED", sync_revision=OLD_REV),
                wrec("2026-12-18T10:03:21.400Z", "app1-dev", 102, sync_revision=revision, sync_status="OutOfSync"),
                wrec("2026-12-18T10:03:22.300Z", "app1-dev", 104, sync_revision=revision, sync_status="OutOfSync", op_revision=revision, op_phase="Running", op_started="2026-12-18T10:03:22Z"),
                wrec("2026-12-18T10:03:25.900Z", "app1-dev", 105, sync_revision=revision, op_revision=revision, op_phase="Succeeded", op_started="2026-12-18T10:03:22Z", op_finished="2026-12-18T10:03:25Z",
                     health="Progressing")]
        if degraded:
            rows.append(wrec(degraded, "app1-dev", 106, sync_revision=revision, op_revision=revision, op_phase="Succeeded", op_started="2026-12-18T10:03:22Z", op_finished="2026-12-18T10:03:25Z", health="Degraded"))
        return rows

    def refused_watch(self, revision, final="Failed"):
        return [wrec("2026-12-18T09:59:30.000Z", "app1-dev", 100, type="ADDED", sync_revision=OLD_REV),
                wrec("2026-12-18T10:03:21.400Z", "app1-dev", 102, sync_revision=revision, sync_status="OutOfSync"),
                wrec("2026-12-18T10:03:22.300Z", "app1-dev", 104, sync_revision=revision, sync_status="OutOfSync", op_revision=revision, op_phase="Running", op_started="2026-12-18T10:03:22Z"),
                wrec("2026-12-18T10:03:28.500Z", "app1-dev", 105, sync_revision=revision, sync_status="OutOfSync", op_revision=revision, op_phase="Running", op_started="2026-12-18T10:03:22Z", retry_count=1,
                     op_message="Retrying attempt #1"),
                wrec("2026-12-18T10:06:02.700Z", "app1-dev", 106, sync_revision=revision, sync_status="OutOfSync", op_revision=revision, op_phase=final, op_started="2026-12-18T10:03:22Z",
                     op_finished="2026-12-18T10:06:02Z", retry_count=5, op_message="one or more objects failed to apply")]

    def events_of(self, ctx):
        return {(r["event"], r.get("app")): r for r in read_rows(ctx.events)}

    SINCE = "2026-12-18T10:03:00.000Z"

    def test_pull_reports_failure_for_a_bad_release_when_the_health_turned_degraded_and_writes_its_events(self):
        ctx = self.ctx("pull-polling", [self.collectors()], scenario="bad-image")
        drv = self.pull()
        self.watch_of(drv, ctx, self.bad_release_watch())
        reported = drv.collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, None)
        self.assertEqual((reported, ctx.failed), ("failure", 0), cat(ctx.path("checks.tsv")))
        accepted, why = self.parser_accepts(ctx.sh.seen("argocd_events.py", "github")[0][0])
        self.assertTrue(accepted, f"the collector of the pipeline run rejects the flags of the fault collection: {why}")
        e = self.events_of(ctx)
        self.assertEqual(sorted(k[0] for k in e), ["apply_finished", "apply_started", "change_detected", "fault_reported"])
        self.assertEqual(e[("fault_reported", "app1")]["detail"]["signal"], "health-degraded")
        self.assertEqual(ctx.sh.spawned[0].stopped, 1)
        self.assertTrue(os.path.isfile(ctx.path("applications-after.json")))
        flags = [c[0] for c in ctx.sh.seen("argocd_events.py events ")][0]
        self.assertIn("--allow-failed", flags)
        self.assertIn(DELIVERED, flags)

    def test_pull_reports_success_when_the_sync_succeeded_and_no_signal_came_and_the_chain_stays_incomplete(self):
        ctx = self.ctx("pull-polling", [self.collectors()], scenario="bad-image")
        drv = self.pull()
        self.watch_of(drv, ctx, self.bad_release_watch(degraded=None))
        reported = drv.collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, None)
        self.assertEqual((reported, ctx.failed), ("success", 0), cat(ctx.path("checks.tsv")))
        self.assertNotIn(("fault_reported", "app1"), self.events_of(ctx))
        self.assertEqual(len(ctx.sh.seen("argocd_events.py", "fault")), 1)

    def test_pull_reports_failure_for_a_refused_manifest_from_the_first_retry_and_follows_the_commit_itself(self):
        ctx = self.ctx("pull-polling", [self.collectors()], scenario="invalid-manifest")
        self.phase = None
        drv = self.pull()
        self.watch_of(drv, ctx, self.refused_watch("e" * 40))
        reported = drv.collect_fault(ctx, self.work_double(head="e" * 40), "e" * 40, None, self.SINCE, None)
        self.assertEqual((reported, ctx.failed), ("failure", 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(ctx.sh.seen("argocd_events.py", "github"), [], "no pipeline ran: there is no tag commit to look for")
        e = self.events_of(ctx)
        self.assertEqual(sorted(k[0] for k in e), ["apply_started", "change_detected", "fault_reported"])
        self.assertEqual(e[("fault_reported", "app1")]["detail"]["signal"], "sync-retried")

    def test_pull_reports_none_when_the_application_never_started_an_operation(self):
        ctx = self.ctx("pull-polling", [self.collectors()], scenario="invalid-manifest")
        self.phase = None
        drv = self.pull()
        self.watch_of(drv, ctx, self.refused_watch("e" * 40)[:2])
        reported = drv.collect_fault(ctx, self.work_double(head="e" * 40), "e" * 40, None, self.SINCE, None)
        self.assertEqual(reported, "none")
        self.assertNotIn(("fault_reported", "app1"), self.events_of(ctx))

    def test_a_gap_of_the_watch_is_allowed_only_inside_the_pause_and_a_minute_after_it(self):
        gap = {"arrived": "2026-12-18T10:04:00.000Z", "gap": True, "reason": "the watch ended"}
        rows = self.bad_release_watch()[:3] + [gap]
        self.assertEqual(drivers.gaps_outside(rows, None), [gap])
        for window, outside in ((("2026-12-18T10:03:50.000Z", "2026-12-18T10:04:30.000Z"), []), (("2026-12-18T10:03:00.000Z", "2026-12-18T10:03:30.000Z"), []),
                                (("2026-12-18T10:02:00.000Z", "2026-12-18T10:02:40.000Z"), [gap]), (("2026-12-18T10:04:10.000Z", "2026-12-18T10:04:40.000Z"), [gap]),
                                (("2026-12-18T10:02:00.000Z", "2026-12-18T10:03:05.000Z"), [])):
            self.assertEqual(drivers.gaps_outside(rows, window), outside, window)

    def test_push_reads_the_failed_run_and_its_first_failed_step_and_reports_the_conclusion(self):
        ctx = self.ctx("push", [self.collectors()], scenario="bad-image")
        drv = self.push(ctx)
        reported = drv.collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, "failure")
        self.assertEqual((reported, ctx.failed), ("failure", 0))
        github, fault = self.pushed
        self.assertEqual(github[0], "github")
        for part in ("--failed", "--commit", "c" * 40, "--workflow-run", "77", "--app", "app1", "--repo", "triplom/infrastructure-repo"):
            self.assertIn(part, github)
        self.assertEqual(fault[0], "fault")
        for part in ("--commit", "c" * 40, "--workflow-run", "77"):
            self.assertIn(part, fault)
        self.assertNotIn("--app", fault)

    def test_push_reads_the_dispatched_run_by_its_event(self):
        ctx = self.ctx("push", [self.collectors()], scenario="invalid-manifest")
        reported = self.push(ctx).collect_fault(ctx, self.work_double(), "e" * 40, "78", self.SINCE, "failure", event="workflow_dispatch")
        self.assertEqual(reported, "failure")
        for call in self.pushed:
            self.assertEqual(call[call.index("--event") + 1], "workflow_dispatch")

    def test_push_run_that_succeeded_has_no_report_and_that_is_a_finding_not_a_failed_check(self):
        ctx = self.ctx("push", [self.collectors(push_exit={"fault": 3})], scenario="bad-image")
        reported = self.push(ctx).collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, "success")
        self.assertEqual((reported, ctx.failed), ("success", 0))
        self.assertEqual([(c[0], "--failed" in c) for c in self.pushed], [("github", False), ("fault", False)])

    def test_push_run_that_failed_but_cannot_be_read_fails_the_check(self):
        ctx = self.ctx("push", [self.collectors(push_exit={"github": 1})], scenario="bad-image")
        self.push(ctx).collect_fault(ctx, self.work_double(), "c" * 40, "77", self.SINCE, "failure")
        self.assertGreaterEqual(ctx.failed, 1)

    def test_push_retry_adds_only_the_end_of_the_apply_of_the_dispatched_run_and_the_pods(self):
        ctx = self.ctx("push", [self.collectors()], scenario="api-outage")
        reported = self.push(ctx).collect_retry(ctx, self.work_double(), "c" * 40, "77", "78", self.SINCE, NEW_TAG)
        self.assertEqual((reported, ctx.failed), ("failure", 0), cat(ctx.path("checks.tsv")))
        kinds = [(c[0], "--failed" in c, "--events" in c) for c in self.pushed]
        self.assertEqual(kinds, [("github", True, False), ("fault", False, False), ("github", False, True)])
        retry = self.pushed[2]
        self.assertEqual(retry[retry.index("--events") + 1], "apply_finished")
        self.assertEqual((retry[retry.index("--event") + 1], retry[retry.index("--workflow-run") + 1]), ("workflow_dispatch", "78"))
        cluster = ctx.sh.seen("events.py", "cluster")
        self.assertEqual(len(cluster), 1)
        self.assertIn(f"ghcr.io/triplom/app1:{NEW_TAG}", cluster[0][0])

class FaultWorld:
    """app1-dev as the faults of spec 013c change it. `schedule(mode, delay)`: the treatment applies the new tag `delay` seconds from now (an apply that falls inside a pause happens three
    seconds after it). `bad`: the new pod never becomes ready and the old one keeps serving. `good`: the new tag is complete eight seconds after the apply. A node that is paused answers nothing."""

    def __init__(self, clock):
        self.clock, self.plan, self.paused, self.pause_started, self.pause_ended = clock, None, False, None, None
        self.reads_while_paused, self.accepts_at = 0, None
        self.service_replaced_at, self.unreadable = None, None
        self.slow_once = None  # (time, seconds): the first read of the Deployment after that time takes that long (a gap between two rows of the sampler)
        self.slow_after_resume = None  # [reads, seconds]: the read of the Deployment that comes that many reads after the resume takes that long

    def schedule(self, mode, delay):
        self.plan = (mode, self.clock.now() + delay)

    def pause(self):
        self.paused, self.pause_started = True, self.clock.now()

    def resume(self):
        self.paused, self.pause_ended = False, self.clock.now()

    def applied_at(self):
        if self.plan is None:
            return None
        at = self.plan[1]
        if self.pause_started is not None and at >= self.pause_started and (self.paused or (self.pause_ended is not None and at <= self.pause_ended)):
            return None if self.paused else self.pause_ended + 3
        return at

    def document(self):
        now, eff = self.clock.now(), self.applied_at()
        if self.accepts_at is not None and now >= self.accepts_at:
            return deployment(generation=2, uid="uid-1")
        if eff is None or now < eff:
            return deployment(uid="uid-1")
        if self.plan[0] == "bad" or now - eff < 8:
            return deployment(tag=NEW_TAG, generation=2, uid="uid-1", status_replicas=2, updated=1, ready=1, available=1)
        return deployment(tag=NEW_TAG, generation=2, uid="uid-1")

    def route(self, a, c, e):
        if a[0] != "kubectl" or "-n" not in a or a[a.index("-n") + 1] != "app1-dev" or "get" not in a:
            return None
        if self.paused:
            self.reads_while_paused += 1
            return Out(124, "", "timed out")
        kind = a[a.index("get") + 1]
        if self.unreadable and self.unreadable[0] <= self.clock.now() < self.unreadable[1] and kind == "deployment" and a[a.index("get") + 2] == "app1":
            return Out(1, "", "error: connection refused")
        if kind == "deployment" and len(a) > a.index("get") + 2 and a[a.index("get") + 2] == "app1":
            if self.slow_once and self.clock.now() >= self.slow_once[0]:
                seconds, self.slow_once = self.slow_once[1], None
                self.clock.sleep(seconds)
            if self.slow_after_resume and self.pause_ended is not None:
                self.slow_after_resume[0] -= 1
                if self.slow_after_resume[0] == 0:
                    self.clock.sleep(self.slow_after_resume[1])
            return Out(0, json.dumps(self.document()), "")
        if kind == "deployment":
            return Out(0, json.dumps({"items": [{"metadata": {"name": "app1", "uid": "uid-1", "generation": self.document()["metadata"]["generation"], "resourceVersion": "1"}}]}), "")
        if kind in ("service", "configmap", "httproute"):
            replaced = kind == "service" and self.service_replaced_at is not None and self.clock.now() >= self.service_replaced_at
            return Out(0, json.dumps({"items": [{"metadata": {"name": "app1", "uid": f"{kind}-uid" + ("-2" if replaced else ""), "resourceVersion": "7"}}]}), "")
        return Out(1, "", f'error: the server doesn\'t have a resource type "{kind}"')


class FaultGh(FakeGh):
    """The pipeline and GitHub for the faults: a run is `in_progress` until `done_at`, then completed with its conclusion; the tag commit of a revert appears when it is awaited."""

    def __init__(self, origin, work_dir):
        super().__init__(origin, work_dir)
        self.done_at, self.conclusions, self.latest, self.statuses = {}, {}, 600, []
        self.commits_tag = False

    def run_status(self, run_id):
        self.statuses.append(run_id)
        if self.clock.now() >= self.done_at.get(run_id, 0):
            return "completed", self.conclusions.get(run_id, self.conclusion)
        return "in_progress", ""

    def latest_run_id(self, workflow):
        return self.latest

    def wait_run(self, run_id, limit=2700):
        self.waited.append(run_id)
        if self.on_wait:
            self.on_wait(len(self.waited))
        sha = self.runs.get(run_id)
        if sha and git("log", "-1", "--format=%s", sha, cwd=self.origin.bare).startswith("Revert") and origin_tag(self.origin) != BASE_TAG:
            self.origin.bot(self.revert_tag or BASE_TAG, f"chore: update dev image tags to {sha} sources [skip ci]")
        self.clock.sleep(max(0, self.done_at.get(run_id, 0) - self.clock.now()) + 5)
        return self.conclusions.get(run_id, self.conclusion)


class FaultDriver(FakeDriver):
    """A treatment for the faults: `kind` is what the cluster does (bad, good, invalid), `person_starts` the push way (nothing starts by itself, a person dispatches), `red_first_run` a run that
    goes red during the outage so that a person dispatches again. It writes the events the real collectors would, relative to the time of the push."""
    person_starts = False

    def __init__(self, origin, world, gh, kind, fail=None, person_starts=False, red_first_run=False, signal=True, run_takes=5, pause_late=False, api_ok=True, settles=True):
        super().__init__(origin, fail)
        self.settles = settles
        self.world, self.gh, self.kind, self.signal, self.run_takes, self.api_ok = world, gh, kind, signal, run_takes, api_ok
        self.person_starts, self.red_first_run, self.pause_late = person_starts, red_first_run, pause_late
        self.collect_args = {}

    def delivery_moment(self, ctx, work, change_sha, run_id):
        self.calls.append("delivery_moment")
        self.delivery_args = (change_sha, run_id)
        if self.fail == "no_delivery":
            raise RuntimeError("the delivery never started")
        ctx.clock.sleep(30)
        if run_id is not None:
            self.origin.bot(NEW_TAG, f"chore: update dev image tags to {change_sha} sources [skip ci]")
            self.gh.done_at[run_id] = ctx.clock.now() + self.run_takes
        if self.kind in ("bad", "good") and not self.red_first_run:
            self.world.schedule(self.kind, 12)
        return ctx.clock.utc_ms()

    def pause_cluster(self, ctx):
        self.calls.append("pause_cluster")
        self.world.pause()
        return ctx.clock.utc_ms(), "dev-cluster-control-plane"

    def resume_cluster(self, ctx, container=None):
        self.calls.append("resume_cluster")
        self.resumed_container = container
        self.world.resume()
        return ctx.clock.utc_ms()

    def api_ready(self, ctx):
        self.calls.append("api_ready")
        return self.api_ok

    def begin_correction(self, ctx, work):
        self.calls.append("begin_correction")
        self.acted_at = ctx.clock.utc_ms()
        if self.fail == "no_manual":
            raise NoManualCorrection("this treatment has nothing to correct by hand")
        if self.kind == "good":
            self.world.schedule("good", 15)
        return "above-700"

    def end_correction(self, ctx, work, handle):
        self.calls.append("end_correction")
        self.gh.done_at["700"] = ctx.clock.now() + 40
        self.gh.conclusions.setdefault("700", "failure" if self.kind == "invalid" else "success")
        return "700"

    def reported(self, ctx, conclusion):
        return "failure" if conclusion == "failure" else "success"

    settles = True

    def settle(self, ctx, work, final_sha, base_tag, operation=True):
        super().settle(ctx, work, final_sha, base_tag, operation)
        if self.settles:
            self.world.plan, self.world.accepts_at = None, None

    def put(self, ctx, rows, base):
        E.append(ctx.events, [E.make(ctx.run_id, ctx.scenario, ctx.treatment, n, "harness", ts=shift(base, d), env="dev", app=a, detail={"signal": "health-degraded"} if n == "fault_reported" else None)
                              for n, d, a in rows])

    def build_events(self, base, with_build):
        return [("build_started", 5, None), ("image_pushed", 20, None), ("manifest_committed", 27, None)] if with_build else []

    def collect_fault(self, ctx, work, change_sha, run_id, ts_push, conclusion, event="push", gaps=None):
        self.calls.append("collect_fault")
        self.collect_args = dict(run_id=run_id, conclusion=conclusion, event=event)
        manual = [r["ts"] for r in read_rows(ctx.events) if r["event"] == "manual_action"]
        base = manual[0] if manual else ts_push
        if self.kind == "bad":
            rows = self.build_events(base, run_id is not None) + [("change_detected", 29, None), ("apply_started", 40, None), ("apply_finished", 45, "app1")]
            rows += [("fault_reported", 650 if self.person_starts is False else 350, None)] if self.signal else []
        else:
            if manual:
                rows = [("build_started", 4, None), ("image_pushed", 9, None), ("manifest_committed", 10, None), ("change_detected", 12, None), ("apply_started", 13, None), ("fault_reported", 20, None)]
            else:
                rows = [("change_detected", 29, None), ("apply_started", 30, None)] + ([("fault_reported", 36, None)] if self.signal else [])
        self.put(ctx, rows, base)
        return "failure" if self.signal else "success"

    def collect(self, ctx, work, change_sha, run_id, ts_push, new_tag, gaps=None):
        self.calls.append("collect")
        self.collect_args = dict(gaps=gaps)
        if self.pause_late:
            rows = [("build_started", 1, None), ("image_pushed", 3, None), ("manifest_committed", 5, None), ("change_detected", 10, None), ("apply_started", 12, None), ("apply_finished", 15, "app1"),
                    ("ready", 18, "app1"), ("all_ready", 18, None)]
        else:
            rows = [("build_started", 5, None), ("image_pushed", 20, None), ("manifest_committed", 27, None), ("change_detected", 29, None), ("apply_started", 40, None), ("apply_finished", 100, "app1"),
                    ("ready", 105, "app1"), ("all_ready", 105, None)]
        self.put(ctx, rows, ts_push)
        return None

    def collect_retry(self, ctx, work, change_sha, run_id, retry_run_id, ts_push, new_tag):
        self.calls.append("collect_retry")
        manual = next(r["ts"] for r in read_rows(ctx.events) if r["event"] == "manual_action")
        self.put(ctx, [("build_started", 5, None), ("image_pushed", 20, None), ("manifest_committed", 27, None), ("change_detected", 29, None), ("apply_started", 40, None), ("fault_reported", 60, None)], ts_push)
        self.put(ctx, [("apply_finished", 30, "app1"), ("ready", 40, "app1"), ("all_ready", 40, None)], manual)
        return "failure"


def real_origin(tmp):
    """The local origin with the real `src/app1/app.py` and `apps/app1/base/deployment.yaml`: the stimuli of the faults edit them."""
    origin = Origin(tmp)
    write(os.path.join(origin.seed, "src", "app1", "app.py"), real_text("src", "app1", "app.py"))
    write(os.path.join(origin.seed, "apps", "app1", "base", "deployment.yaml"), real_text("apps", "app1", "base", "deployment.yaml"))
    git("add", "-A", cwd=origin.seed)
    git("commit", "-q", "-m", "the real sources", cwd=origin.seed)
    git("push", "-q", "origin", "HEAD:main", cwd=origin.seed)
    return origin


class FaultScenarioTests(unittest.TestCase):
    """The scenarios bad-image, invalid-manifest and api-outage (spec 013c) against the fake world of the faults."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = real_origin(self.tmp)
        self.uid = {"uid": "u1"}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, scenario, kind, mem=8000, **driver):
        sh = FakeSh()
        ctx = make_ctx(self.tmp, sh, mem=mem, scenario=scenario)
        ctx.repo = os.path.join(self.tmp, "repo")
        self.world = FaultWorld(ctx.clock)
        self.gh = FaultGh(self.origin, "")
        self.gh.clock = ctx.clock
        self.drv = FaultDriver(self.origin, self.world, self.gh, kind, **driver)
        self.drv.cluster = None
        sh.routes.append(lambda a, c, e: Out(0, "", "") if a[:2] == ["git", "-C"] and "status" in a else None)
        sh.routes.append(self.world.route)
        sh.routes.append(world_routes(self.origin, self.drv, self.uid))
        self.sh = sh
        work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        return ctx, work

    def run_scenario(self, scenario, kind, **kw):
        ctx, work = self.build(scenario, kind, **kw)
        before = self.origin.head()
        rc = scenarios.SCENARIOS[scenario][0](ctx, self.drv, work, self.gh)
        return ctx, work, rc, before

    def events(self, ctx):
        return read_rows(ctx.events)

    def names(self, ctx):
        return [r["event"] for r in self.events(ctx)]

    def event(self, ctx, name):
        return [r for r in self.events(ctx) if r["event"] == name][0]

    def result(self, ctx):
        return read_json(ctx.path("result.json"))

    def samples(self, ctx):
        return read_csv_rows(ctx.path("samples.csv"))

    def test_a_revert_whose_run_built_an_image_met_a_commit_of_a_person_or_left_another_tag_fails_the_cell(self):
        for scenario, kind in (("bad-image", "bad"), ("api-outage", "good")):
            for what, text in (("image", "the revert built nothing"), ("person", "exactly four commits"), ("tag", "names the baseline dev tag of app1 again")):
                self.tearDown()
                self.setUp()
                ctx, work = self.build(scenario, kind)
                if what == "image":
                    self.drv.images_state = {"run-revert": "built"}
                elif what == "tag":
                    self.gh.revert_tag = "sha-4444444"
                else:
                    self.gh.on_wait = lambda n: self.origin.person()
                try:
                    scenarios.SCENARIOS[scenario][0](ctx, self.drv, work, self.gh)
                except RuntimeError:
                    pass
                failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
                self.assertTrue([l for l in failed if text in l], (scenario, what, cat(ctx.path("checks.tsv"))[-600:]))

    def test_a_slow_read_of_the_deployment_is_a_gap_between_two_rows_and_fails_the_cell_in_every_fault(self):
        for scenario, kind in (("bad-image", "bad"), ("invalid-manifest", "invalid"), ("api-outage", "good")):
            self.tearDown()
            self.setUp()
            ctx, work = self.build(scenario, kind)
            self.world.slow_once = (ctx.clock.now() + 40, 15)
            if scenario == "api-outage":
                self.world.slow_once, self.world.slow_after_resume = None, [3, 15]
            try:
                scenarios.SCENARIOS[scenario][0](ctx, self.drv, work, self.gh)
            except RuntimeError:
                pass
            failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
            self.assertTrue([l for l in failed if f"no gap of more than {sampler.MAX_GAP} s" in l], (scenario, failed))

    # -- the registry and the parameters
    def test_the_three_scenarios_are_registered_each_with_an_abort(self):
        for name in ("bad-image", "invalid-manifest", "api-outage"):
            run_fn, abort_fn = scenarios.SCENARIOS[name]
            self.assertTrue(callable(run_fn) and callable(abort_fn), name)

    def test_the_parameters_are_the_values_of_the_design(self):
        self.assertEqual((scenarios.BAD_IMAGE_WINDOW, scenarios.INVALID_MANIFEST_WINDOW, scenarios.QUIET_SECONDS, scenarios.OUTAGE_SECONDS, scenarios.OUTAGE_RECOVERY), (900, 420, 60, 60, 300))

    def test_the_parameters_of_the_run_are_in_its_state(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        state = dict(line.split(",", 1) for line in cat(ctx.path("state.csv")).splitlines()[1:])
        self.assertEqual(state["bad_image_window_seconds"], "900")
        self.assertIn("delivery_moment", state)

    # -- bad-image
    def test_a_bad_release_that_the_sync_delivers_and_the_health_reports_is_degraded_and_the_service_is_kept(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["scenario"], r["class"], r["reported"], r["reached"], r["unchanged"], r["service_kept"], r["manual_actions"], r["files_touched"], r["lines_changed"]),
                         ("bad-image", "degraded", "failure", False, False, True, [], 1, 6))

    def test_a_bad_release_that_nothing_reports_within_the_window_is_a_false_success(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad", signal=False)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["class"], r["reported"], r["reached"]), ("false-success", "success", False))
        self.assertNotIn("fault_reported", self.names(ctx))
        self.assertNotIn("complete", cat(ctx.path("validate.txt")))

    def test_the_events_of_a_bad_release_are_valid_complete_and_have_no_pod_that_became_ready(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        self.assertNotIn("ready", self.names(ctx))
        self.assertNotIn("all_ready", self.names(ctx))
        self.assertEqual(self.names(ctx).count("change_pushed"), 1)
        self.assertIn("apply_finished->fault_reported", cat(ctx.path("intervals.csv")))

    def test_the_notes_say_when_the_sync_said_success_and_when_the_first_signal_came(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        notes = " | ".join(self.result(ctx)["notes"])
        self.assertIn("apply_finished: the sync or the apply said it had finished 15.0 s after the delivery moment", notes)
        self.assertIn("fault_reported: the first signal of a fault 620.0 s after the delivery moment", notes)

    def test_the_deployment_is_sampled_every_second_for_the_whole_window_from_the_delivery_moment(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        rows = self.samples(ctx)
        self.assertTrue(scenarios.BAD_IMAGE_WINDOW <= len(rows) <= scenarios.BAD_IMAGE_WINDOW + 2, len(rows))
        self.assertLessEqual(sampler.max_gap([{"seconds": float(r["seconds"])} for r in rows]), 2.0)
        delivery = dict(line.split(",", 1) for line in cat(ctx.path("state.csv")).splitlines()[1:])["delivery_moment"]
        self.assertLessEqual(abs(E.parse_ts(rows[0]["utc"]) - E.parse_ts(delivery)), 2)
        self.assertEqual(self.drv.delivery_args[1], "100")

    def test_the_run_is_polled_without_waiting_so_that_the_sampler_is_never_idle(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad", run_takes=300)
        self.assertGreater(len(self.gh.statuses), 20)
        self.assertLess(len(self.gh.statuses), 45, "the run is looked at every ten rows, not every row")
        self.assertNotIn("100", self.gh.waited)
        self.assertIn("101", self.gh.waited)

    def test_a_run_that_is_still_going_when_the_window_ends_is_awaited(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad", run_takes=5000)
        self.assertIn("100", self.gh.waited)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))

    def test_a_red_run_of_the_apply_is_the_report_of_a_push_and_its_ci_is_collected(self):
        ctx, work = self.build("bad-image", "bad", run_takes=300, person_starts=True)
        self.gh.conclusions["100"] = "failure"
        rc = scenarios.SCENARIOS["bad-image"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(self.drv.collect_args["conclusion"], "failure")
        self.assertEqual(self.result(ctx)["reported"], "failure")
        self.assertTrue(os.path.isfile(ctx.path("ci", "run-change", "images.json")))

    def test_a_release_that_took_no_hold_fails_the_cell_before_any_event_is_collected(self):
        ctx, work = self.build("bad-image", "invalid")
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["bad-image"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertIn("took hold", [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")][0])
        self.assertNotIn("collect_fault", self.drv.calls)

    def test_the_treatment_is_asked_to_wait_for_an_operation_after_the_revert_of_a_bad_release(self):
        self.run_scenario("bad-image", "bad")
        self.assertIs(self.drv.settle_operation, True)

    def test_the_change_is_reverted_and_main_holds_what_it_held_before(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        self.assertEqual(int(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare)), 4)
        self.assertEqual(origin_tag(self.origin), BASE_TAG)
        self.assertTrue(work.sources_equal(before))
        self.assertIn("settle", self.drv.calls)
        st = ctx.load_state()
        self.assertTrue(st["CHANGE_SHA"] and st["REVERT_SHA"])

    def test_the_delivery_is_waited_for_before_the_window_and_the_events_are_collected_after_it(self):
        ctx, work, rc, before = self.run_scenario("bad-image", "bad")
        calls = self.drv.calls
        self.assertLess(calls.index("begin"), calls.index("delivery_moment"))
        self.assertLess(calls.index("delivery_moment"), calls.index("collect_fault"))
        self.assertLess(calls.index("collect_fault"), calls.index("settle"))
        for n in ("down", "post_checks", "no_clusters"):
            self.assertIn(n, calls)

    def test_a_delivery_that_never_starts_fails_the_run_and_the_abort_reverts_the_change(self):
        ctx, work = self.build("bad-image", "bad", fail="no_delivery")
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["bad-image"][0](ctx, self.drv, work, self.gh)
        scenarios.SCENARIOS["bad-image"][1](ctx, self.drv, work, self.gh)
        self.assertTrue(work.sources_equal(before))
        self.assertIn("abort", self.drv.calls)

    # -- invalid-manifest
    def test_an_invalid_commit_that_the_treatment_refuses_is_contained_and_nothing_changed(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["scenario"], r["class"], r["reported"], r["reached"], r["unchanged"], r["service_kept"], r["manual_actions"], r["files_touched"], r["lines_changed"]),
                         ("invalid-manifest", "contained", "failure", False, True, True, [], 1, 1))

    def test_a_treatment_that_starts_the_delivery_by_itself_waits_for_the_detection_of_the_commit_itself(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid")
        self.assertEqual(self.drv.delivery_args[1], None)
        for n in ("begin_correction", "end_correction"):
            self.assertNotIn(n, self.drv.calls)
        self.assertEqual(self.gh.runs, {}, "a manifest-only commit starts no pipeline: no run is looked for")
        self.assertEqual(self.gh.waited, [])

    def test_the_window_of_an_invalid_commit_is_sampled_from_the_detection(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid")
        rows = self.samples(ctx)
        self.assertTrue(scenarios.INVALID_MANIFEST_WINDOW <= len(rows) <= scenarios.INVALID_MANIFEST_WINDOW + 2, len(rows))
        self.assertTrue(all(r["tag"] == BASE_TAG and r["generation"] == "1" for r in rows))

    def test_the_events_of_a_refused_commit_have_no_end_of_the_apply_and_no_pod(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid")
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        for n in ("apply_finished", "ready", "all_ready", "manual_action"):
            self.assertNotIn(n, self.names(ctx))

    def test_a_person_dispatches_after_the_quiet_time_when_nothing_starts_by_itself(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid", person_starts=True)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        pushed, action = self.event(ctx, "change_pushed"), self.event(ctx, "manual_action")
        self.assertGreaterEqual(E.parse_ts(action["ts"]) - E.parse_ts(pushed["ts"]), scenarios.QUIET_SECONDS)
        self.assertLessEqual(E.parse_ts(action["ts"]) - E.parse_ts(pushed["ts"]), scenarios.QUIET_SECONDS + 5)
        self.assertEqual(action["detail"]["action"], self.drv.manual_action)
        self.assertNotIn("delivery_moment", self.drv.calls)
        self.assertLess(self.drv.calls.index("begin_correction"), self.drv.calls.index("end_correction"))
        r = self.result(ctx)
        self.assertEqual((r["class"], r["reported"], len(r["manual_actions"])), ("contained", "failure", 1))
        self.assertEqual(r["manual_actions"][0]["ts"], action["ts"])
        self.assertEqual(self.drv.collect_args["event"], "workflow_dispatch")
        self.assertEqual(self.drv.collect_args["run_id"], "700")
        self.assertTrue(os.path.isfile(ctx.path("ci", "run-dispatch", "images.json")))

    def test_the_deployment_is_sampled_during_the_quiet_time_and_the_window_starts_at_the_dispatch(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid", person_starts=True)
        rows = self.samples(ctx)
        self.assertGreater(len(rows), scenarios.QUIET_SECONDS + scenarios.INVALID_MANIFEST_WINDOW - 5)
        self.assertLessEqual(sampler.max_gap([{"seconds": float(r["seconds"])} for r in rows]), sampler.MAX_GAP)

    def test_a_run_that_starts_by_itself_for_a_manifest_only_commit_fails_the_cell_and_nobody_dispatches(self):
        ctx, work = self.build("invalid-manifest", "invalid", person_starts=True)
        seen = []

        def latest(workflow):
            seen.append(1)
            return 600 if len(seen) == 1 else 601
        self.gh.latest_run_id = latest
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["invalid-manifest"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertNotIn("begin_correction", self.drv.calls)

    def test_a_commit_that_the_server_accepted_is_not_contained(self):
        ctx, work = self.build("invalid-manifest", "invalid")
        self.world.accepts_at = ctx.clock.now() + 200
        rc = scenarios.SCENARIOS["invalid-manifest"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["unchanged"], r["class"]), (False, "degraded"))
        self.assertTrue(any("changed" in n for n in r["notes"]), r["notes"])

    def test_the_treatment_is_not_asked_to_wait_for_an_operation_after_the_revert_of_an_invalid_commit(self):
        self.run_scenario("invalid-manifest", "invalid")
        self.assertIs(self.drv.settle_operation, False)

    def test_the_two_commits_of_an_invalid_commit_are_the_commit_and_its_revert(self):
        ctx, work, rc, before = self.run_scenario("invalid-manifest", "invalid")
        self.assertEqual(int(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare)), 2)
        self.assertTrue(work.sources_equal(before, "apps"))
        self.assertIn("settle", self.drv.calls)
        st = ctx.load_state()
        self.assertEqual((st["CHANGE_RUNS"], bool(st["REVERT_SHA"])), ("0", True))

    def test_the_abort_of_a_commit_that_starts_no_run_does_not_look_for_one(self):
        ctx, work = self.build("invalid-manifest", "invalid", fail="no_delivery")
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["invalid-manifest"][0](ctx, self.drv, work, self.gh)
        runs = len(self.gh.runs)
        t0 = ctx.clock.now()
        scenarios.SCENARIOS["invalid-manifest"][1](ctx, self.drv, work, self.gh)
        self.assertTrue(work.sources_equal(before, "apps"))
        self.assertEqual(len(self.gh.runs), runs)
        self.assertLess(ctx.clock.now() - t0, 60)

    # -- api-outage
    def test_a_pause_at_the_delivery_moment_that_the_treatment_survives_converges_without_an_action(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["scenario"], r["class"], r["reported"], r["reached"], r["unchanged"], r["service_kept"], r["manual_actions"], r["files_touched"], r["lines_changed"]),
                         ("api-outage", "converged", "success", True, False, True, [], 1, 2))

    def test_the_node_is_paused_for_the_time_of_the_design_and_resumed_before_anything_is_read(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        calls = self.drv.calls
        order = [calls.index(n) for n in ("delivery_moment", "pause_cluster", "resume_cluster", "api_ready")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.world.reads_while_paused, 0)
        started, ended = self.event(ctx, "outage_started"), self.event(ctx, "outage_ended")
        self.assertEqual((started["source"], started["detail"]["seconds"], started["detail"]["container"]), ("harness", scenarios.OUTAGE_SECONDS, "dev-cluster-control-plane"))
        self.assertEqual(ended["detail"]["container"], "dev-cluster-control-plane")
        self.assertGreaterEqual(E.parse_ts(ended["ts"]) - E.parse_ts(started["ts"]), scenarios.OUTAGE_SECONDS)
        self.assertLessEqual(E.parse_ts(ended["ts"]) - E.parse_ts(started["ts"]), scenarios.OUTAGE_SECONDS + 3)

    def test_the_events_of_the_outage_are_valid_complete_and_in_the_chain_of_the_scenario(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))
        by = {r["event"]: E.parse_ts(r["ts"]) for r in self.events(ctx)}
        self.assertLess(by["change_detected"], by["outage_started"])
        self.assertLess(by["outage_started"], by["outage_ended"])
        self.assertLess(by["outage_ended"], by["all_ready"])
        self.assertIn("outage_ended->all_ready", cat(ctx.path("intervals.csv")))

    def test_the_watch_may_have_a_gap_only_inside_the_pause_and_the_collector_is_told_where(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        started, ended = self.event(ctx, "outage_started")["ts"], self.event(ctx, "outage_ended")["ts"]
        self.assertEqual(self.drv.collect_args["gaps"], (started, ended))

    def test_the_pause_that_is_recorded_in_the_state_until_the_node_runs_again(self):
        ctx, work = self.build("api-outage", "good")
        seen = []
        real = self.drv.resume_cluster

        def resume(ctx, container=None):
            seen.append(ctx.load_state().get("PAUSED"))
            return real(ctx, container)
        self.drv.resume_cluster = resume
        scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertEqual(seen, ["dev-cluster-control-plane"])
        self.assertFalse(ctx.load_state().get("PAUSED"))

    def test_the_node_is_resumed_when_the_wait_is_interrupted(self):
        ctx, work = self.build("api-outage", "good")

        def boom():
            raise RuntimeError("the run is interrupted")
        ctx.clock = HookClock()
        self.gh.clock = ctx.clock
        self.world.clock = ctx.clock
        original = self.drv.pause_cluster

        def pause(ctx):
            out = original(ctx)
            ctx.clock.at(scenarios.OUTAGE_SECONDS - 1, boom)
            return out
        self.drv.pause_cluster = pause
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertIn("resume_cluster", self.drv.calls)
        self.assertFalse(self.world.paused)

    def test_a_pause_that_landed_after_the_delivery_had_finished_fails_the_cell(self):
        ctx, work = self.build("api-outage", "good", pause_late=True)
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
        self.assertTrue(any("validate" in l for l in failed), failed)

    def test_an_api_that_does_not_come_back_fails_the_cell_after_the_recovery_limit_and_the_node_was_resumed(self):
        ctx, work = self.build("api-outage", "good", api_ok=False)
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertIn("resume_cluster", self.drv.calls)
        self.assertGreaterEqual(self.drv.calls.count("api_ready"), 2)

    def test_a_red_run_during_the_pause_is_dispatched_again_by_a_person_after_the_node_is_back(self):
        ctx, work = self.build("api-outage", "good", red_first_run=True, run_takes=100)
        self.gh.conclusions["100"] = "failure"
        rc = scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["class"], r["reported"], r["reached"], len(r["manual_actions"])), ("needs-action", "failure", True, 1))
        action, ended = self.event(ctx, "manual_action"), self.event(ctx, "outage_ended")
        self.assertGreater(E.parse_ts(action["ts"]), E.parse_ts(ended["ts"]))
        self.assertIn("collect_retry", self.drv.calls)
        self.assertNotIn("collect", self.drv.calls)
        self.assertTrue(os.path.isfile(ctx.path("ci", "run-retry", "images.json")))
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")))

    def test_a_treatment_that_has_no_action_and_does_not_recover_is_a_finding_and_not_converged(self):
        ctx, work = self.build("api-outage", "good", red_first_run=True, fail="no_manual", run_takes=100)
        self.gh.conclusions["100"] = "failure"
        rc = scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["reached"], r["manual_actions"]), (False, []))
        self.assertNotEqual(r["class"], "converged")
        self.assertTrue(any("not recovered" in n for n in r["notes"]), r["notes"])
        self.assertNotIn("manual_action", self.names(ctx))

    def test_the_change_of_an_outage_is_reverted_like_the_change_of_an_incremental_change(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        self.assertEqual(int(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare)), 4)
        self.assertEqual(origin_tag(self.origin), BASE_TAG)
        self.assertTrue(work.sources_equal(before))

    def test_a_deployment_that_does_not_go_back_to_the_baseline_fails_the_cell_and_says_so(self):
        ctx, work = self.build("bad-image", "bad", settles=False)
        before = self.origin.head()
        scenarios.SCENARIOS["bad-image"][0](ctx, self.drv, work, self.gh)
        failed = [l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")]
        self.assertEqual(len(failed), 1, failed)
        self.assertIn("baseline image", failed[0])

    def test_a_service_that_was_replaced_is_a_change_although_every_sample_of_the_deployment_is_the_baseline(self):
        ctx, work = self.build("invalid-manifest", "invalid")
        self.world.service_replaced_at = ctx.clock.now() + 100
        rc = scenarios.SCENARIOS["invalid-manifest"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["unchanged"], r["class"]), (False, "degraded"))
        self.assertTrue(any("service/app1" in n for n in r["notes"]), r["notes"])

    def test_a_sample_that_could_not_be_read_means_the_deployment_cannot_be_said_to_be_unchanged(self):
        ctx, work = self.build("invalid-manifest", "invalid")
        self.world.unreadable = (ctx.clock.now() + 100, ctx.clock.now() + 103)
        rc = scenarios.SCENARIOS["invalid-manifest"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        r = self.result(ctx)
        self.assertEqual((r["unchanged"], r["service_kept"]), (False, None))
        self.assertTrue(any("not the same in every sample" in n for n in r["notes"]), r["notes"])

    def test_a_first_run_that_is_still_going_when_the_node_is_back_is_waited_for_and_nobody_dispatches_if_it_succeeds(self):
        ctx, work = self.build("api-outage", "good", run_takes=100)
        rc = scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertIn("100", self.gh.waited)
        self.assertNotIn("begin_correction", self.drv.calls)
        self.assertEqual((self.result(ctx)["class"], self.result(ctx)["manual_actions"]), ("converged", []))

    def test_the_samples_of_the_outage_start_at_the_resume_and_end_when_the_changed_image_runs_complete(self):
        ctx, work, rc, before = self.run_scenario("api-outage", "good")
        rows = self.samples(ctx)
        self.assertEqual((rows[-1]["tag"], rows[-1]["status_replicas"], rows[-1]["updated"]), (NEW_TAG, "1", "1"))
        self.assertTrue(all(float(r["seconds"]) >= 0 for r in rows))
        self.assertLess(float(rows[-1]["seconds"]), scenarios.OUTAGE_RECOVERY)
        self.assertEqual(self.world.reads_while_paused, 0)

    def test_the_budget_after_the_resume_is_the_recovery_time_and_not_longer(self):
        ctx, work = self.build("api-outage", "good", red_first_run=True, fail="no_manual", run_takes=100)
        self.gh.conclusions["100"] = "failure"
        scenarios.SCENARIOS["api-outage"][0](ctx, self.drv, work, self.gh)
        last = float(self.samples(ctx)[-1]["seconds"])
        self.assertTrue(scenarios.OUTAGE_RECOVERY <= last <= scenarios.OUTAGE_RECOVERY + 1, last)

    # -- the abort
    def test_the_abort_resumes_a_paused_node_before_anything_else(self):
        ctx, work = self.build("api-outage", "good")
        work.clone()
        ctx.save(PAUSED="dev-cluster-control-plane")
        self.world.pause()
        scenarios.SCENARIOS["api-outage"][1](ctx, self.drv, work, self.gh)
        self.assertLess(self.drv.calls.index("resume_cluster"), self.drv.calls.index("abort"))
        self.assertEqual(self.drv.resumed_container, "dev-cluster-control-plane")
        self.assertFalse(self.world.paused)
        self.assertFalse(os.path.exists(ctx.state_file))

    def test_the_abort_of_a_run_that_never_paused_does_not_touch_the_node(self):
        ctx, work = self.build("api-outage", "good")
        work.clone()
        scenarios.SCENARIOS["api-outage"][1](ctx, self.drv, work, self.gh)
        self.assertNotIn("resume_cluster", self.drv.calls)


def kustomize_bin():
    for d in (os.path.join(SRC_ROOT, ".tools", "bin"), *os.environ.get("PATH", "").split(os.pathsep)):
        f = os.path.join(d, "kustomize")
        if os.path.isfile(f) and os.access(f, os.X_OK):
            return f
    raise AssertionError("kustomize is not installed (scripts/ci/install-tools.sh gates): the copies of the synthetic applications cannot be rendered")


def scale_origin(tmp):
    """The local origin with the real tree of `apps/app1` (base and dev overlay, the overlay's kustomization is the origin's own) and the values of the root chart."""
    origin = Origin(tmp)
    for rel in synthetic.source_files(os.path.join(SRC_ROOT, "apps", "app1")):
        if rel != "overlays/dev/kustomization.yaml":
            write(os.path.join(origin.seed, "apps", "app1", rel), real_text("apps", "app1", rel))
    write(os.path.join(origin.seed, "root-app", "values.yaml"), real_text("root-app", "values.yaml"))
    git("add", "-A", cwd=origin.seed)
    git("commit", "-q", "-m", "the real tree of app1", cwd=origin.seed)
    git("push", "-q", "origin", "HEAD:main", cwd=origin.seed)
    return origin


class SyntheticTests(unittest.TestCase):
    """The generator of the synthetic applications (spec 013d, d2): pure functions, tested without a cluster."""

    def source(self):
        return synthetic.source_files(os.path.join(SRC_ROOT, "apps", "app1"))

    def test_the_names_are_numbered_from_one_and_bounded(self):
        self.assertEqual(synthetic.names(0), [])
        self.assertEqual(synthetic.names(2), ["synth-01", "synth-02"])
        self.assertEqual(synthetic.names(7)[-1], "synth-07")
        for bad in (-1, 100):
            with self.assertRaises(ValueError):
                synthetic.names(bad)

    def test_the_source_is_the_base_and_the_dev_overlay_of_app1_and_nothing_else(self):
        self.assertEqual(sorted(self.source()), ["base/configmap.yaml", "base/deployment.yaml", "base/kustomization.yaml", "base/service-monitor.yaml", "base/service.yaml",
                                                 "overlays/dev/httproute.yaml", "overlays/dev/kustomization.yaml", "overlays/dev/patches.yaml"])

    def test_a_copy_is_the_same_bytes_every_time_in_the_directory_of_its_own_name(self):
        a, b = synthetic.generate(self.source(), "synth-03"), synthetic.generate(self.source(), "synth-03")
        self.assertEqual(a, b)
        self.assertEqual(sorted(a), [f"apps/synth-03/{rel}" for rel in sorted(self.source())])

    def test_nothing_says_app1_any_more_except_the_image_that_is_already_published(self):
        for path, text in synthetic.generate(self.source(), "synth-01").items():
            left = text.replace("ghcr.io/triplom/app1", "")
            self.assertNotRegex(left, r"\bapp1\b", path)
        overlay = synthetic.generate(self.source(), "synth-01")["apps/synth-01/overlays/dev/kustomization.yaml"]
        self.assertIn("name: ghcr.io/triplom/app1\n", overlay)
        self.assertRegex(overlay, r"newTag: sha-[0-9a-f]{7}")
        self.assertIn("namespace: synth-01-dev", overlay)

    def test_the_name_the_selector_the_service_and_the_host_are_the_copys(self):
        out = synthetic.generate(self.source(), "synth-02")
        self.assertIn("name: synth-02\n", out["apps/synth-02/base/deployment.yaml"])
        self.assertIn("app: synth-02", out["apps/synth-02/base/service.yaml"])
        self.assertIn("synth-02-dev.gitops.local", out["apps/synth-02/overlays/dev/httproute.yaml"])
        self.assertIn("name: synth-02\n      port: 80", out["apps/synth-02/overlays/dev/httproute.yaml"])
        self.assertIn("name: synth-02-config", out["apps/synth-02/base/configmap.yaml"])
        self.assertIn("name: synth-02\n", out["apps/synth-02/overlays/dev/patches.yaml"])

    def test_two_copies_share_no_name_namespace_or_host(self):
        one, two = synthetic.generate(self.source(), "synth-01"), synthetic.generate(self.source(), "synth-02")
        for rel in self.source():
            self.assertNotEqual(one[f"apps/synth-01/{rel}"], two[f"apps/synth-02/{rel}"], rel) if rel != "base/kustomization.yaml" else None
        self.assertEqual(one["apps/synth-01/base/kustomization.yaml"].replace("synth-01", "synth-02"), two["apps/synth-02/base/kustomization.yaml"])

    def test_a_copy_renders_with_kustomize_into_objects_of_its_own_namespace_with_the_baseline_image(self):
        with tempfile.TemporaryDirectory() as d:
            for path, text in synthetic.generate(self.source(), "synth-04").items():
                write(os.path.join(d, path), text)
            r = subprocess.run([kustomize_bin(), "build", os.path.join(d, "apps", "synth-04", "overlays", "dev")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        kinds = {}
        for doc in r.stdout.split("\n---\n"):
            kind = next(line.split(":", 1)[1].strip() for line in doc.splitlines() if line.startswith("kind:"))
            name = next(line.split(":", 1)[1].strip() for line in doc.splitlines() if line.startswith("  name:"))
            kinds[kind] = name
            self.assertTrue(name.startswith("synth-04"), (kind, name))
            if kind not in ("Namespace",):
                self.assertIn("namespace: synth-04-dev", doc, kind)
        self.assertEqual(sorted(kinds), ["ConfigMap", "Deployment", "HTTPRoute", "Service", "ServiceMonitor"])
        self.assertIn("image: ghcr.io/triplom/app1:sha-", r.stdout)
        self.assertIn("replicas: 1", r.stdout)

    def test_a_name_that_is_not_synthetic_is_refused(self):
        for bad in ("app2", "synth-1", "synth-001", "Synth-01", "synth-01/x", ""):
            with self.assertRaises(ValueError):
                synthetic.generate(self.source(), bad)

    def test_the_applications_are_added_to_the_list_of_the_root_chart_and_nothing_else_changes(self):
        values = real_text("root-app", "values.yaml")
        out = synthetic.add_apps(values, ["synth-01", "synth-02"])
        self.assertIn("  - name: php-web-app\n  - name: synth-01\n  - name: synth-02\n", out)
        self.assertEqual(out.replace("  - name: synth-01\n  - name: synth-02\n", ""), values)
        self.assertEqual(out, synthetic.add_apps(values, ["synth-01", "synth-02"]))
        self.assertEqual(synthetic.add_apps(values, []), values)
        self.assertEqual(out.count("\napps:\n"), 1)

    def test_the_list_of_the_root_chart_refuses_what_it_cannot_edit_without_surprise(self):
        values = real_text("root-app", "values.yaml")
        for names in (["app1"], ["synth-1"], ["synth-01", "synth-01"]):
            with self.assertRaises(ValueError, msg=names):
                synthetic.add_apps(values, names)
        with self.assertRaises(ValueError):
            synthetic.add_apps(synthetic.add_apps(values, ["synth-01"]), ["synth-01"])
        with self.assertRaises(ValueError):
            synthetic.add_apps("platform: []\n", ["synth-01"])
        with self.assertRaises(ValueError):
            synthetic.add_apps(values + "apps:\n  - name: x\n", ["synth-01"])

    def test_the_paths_that_a_stimulus_may_touch_are_the_synthetic_applications_and_the_list_of_the_root_chart(self):
        for good in ("apps/synth-01/base/deployment.yaml", "apps/synth-99/overlays/dev/patches.yaml", "root-app/values.yaml"):
            self.assertTrue(synthetic.is_synthetic_path(good), good)
        for bad in ("apps/app1/base/deployment.yaml", "apps/synth-1/base/x.yaml", "apps/synth-01/../app1/x", "apps/synth-01/base/../../app1/base/deployment.yaml", "apps/synth-01/overlays/dev/../../../app1/overlays/dev/kustomization.yaml", "root-app/ci/order-values.yaml", "root-app/ci/scale-5-values.yaml", "root-app/values-dev.yaml",
                    "src/app1/app.py", "apps/synth-01", ".github/workflows/deploy-apps.yaml"):
            self.assertFalse(synthetic.is_synthetic_path(bad), bad)


class ScaleGitTests(unittest.TestCase):
    """The stimulus of the scale scenarios (spec 013d, d3) against a local bare repository."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = scale_origin(self.tmp)
        self.work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.work.clone()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def files(self, n=2):
        out = {}
        for name in synthetic.names(n):
            out.update(synthetic.generate(self.work.app_source("app1"), name))
        return out

    def test_the_source_of_a_copy_is_read_from_the_clone_of_main(self):
        self.assertEqual(sorted(self.work.app_source("app1")), sorted(synthetic.source_files(os.path.join(SRC_ROOT, "apps", "app1"))))
        with self.assertRaises(Refused):
            self.work.app_source("app9")

    def test_the_synthetic_applications_are_one_commit_pushed_to_main_and_counted(self):
        base = self.work.head()
        files = self.files(2)
        sha = self.work.commit_synthetic(files, "test(013d): synthetic applications")
        self.assertEqual(self.origin.head(), sha)
        self.assertEqual(self.work.commits_since(base), 1)
        self.assertEqual(self.work.numstat(sha)[0], len(files))
        changed = git("show", "--name-only", "--format=", sha, cwd=self.origin.bare).split()
        self.assertEqual(sorted(changed), sorted(files))
        self.assertFalse(self.work.sources_equal(base, "apps"))

    def test_the_list_of_the_root_chart_goes_in_the_same_commit(self):
        with open(os.path.join(self.work.dir, "root-app", "values.yaml")) as f:
            values = f.read()
        files = dict(self.files(2), **{"root-app/values.yaml": synthetic.add_apps(values, synthetic.names(2))})
        sha = self.work.commit_synthetic(files, "test(013d): synthetic applications")
        self.assertIn("root-app/values.yaml", git("show", "--name-only", "--format=", sha, cwd=self.origin.bare).split())
        self.assertEqual(self.work.commits_since(sha), 0)

    def test_a_path_that_is_not_synthetic_is_refused_and_nothing_is_committed_or_pushed(self):
        base = self.work.head()
        for bad in ("apps/app1/base/deployment.yaml", "root-app/ci/order-values.yaml", "src/app1/app.py", ".github/workflows/deploy-apps.yaml"):
            with self.assertRaises(Refused):
                self.work.commit_synthetic(dict(self.files(1), **{bad: "x\n"}), "test: no")
        self.assertEqual(self.origin.head(), base)
        self.assertEqual(git("status", "--porcelain", cwd=self.work.dir), "")

    def test_on_a_branch_the_synthetic_applications_are_one_commit_above_main_and_main_does_not_move(self):
        base = self.work.head()
        sha = self.work.commit_synthetic(self.files(2), "test(013d): synthetic applications", branch="r1-scale")
        self.assertEqual(self.origin.head(), base)
        self.assertEqual(self.origin.head_of("r1-scale"), sha)
        self.assertEqual(git("rev-list", "--count", f"{base}..{sha}", cwd=self.origin.bare), "1")
        self.assertEqual(self.work.commits_since(base), 0)
        self.assertEqual(self.work.commits_since(base, "r1-scale"), 1)
        self.assertEqual(git("status", "--porcelain", cwd=self.work.dir), "")
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.work.dir), "main", "the clone is back on main")
        self.assertEqual(self.work.head(), base)

    def test_a_branch_is_deleted_by_name_and_only_a_branch_of_a_scale_run(self):
        self.work.commit_synthetic(self.files(1), "test(013d): synthetic applications", branch="r1-scale")
        self.work.delete_branch("r1-scale")
        self.assertIsNone(self.origin.head_of("r1-scale"))
        for bad in ("main", "", "x/../y-scale", "r1", "--force", "r1-scale; rm", "-scale"):
            with self.assertRaises(Refused, msg=bad):
                self.work.delete_branch(bad)
        self.assertIsNotNone(self.origin.head_of("main"))

    def test_a_branch_that_exists_is_never_overwritten_and_main_is_not_a_branch_of_a_scale_run(self):
        first = self.work.commit_synthetic(self.files(1), "test(013d): synthetic applications", branch="r1-scale")
        with self.assertRaises(Exception):
            self.work.commit_synthetic(self.files(2), "test(013d): again", branch="r1-scale")
        self.assertEqual(self.origin.head_of("r1-scale"), first)
        for bad in ("main", "r1", "x/../y-scale", "--delete"):
            with self.assertRaises(Refused, msg=bad):
                self.work.commit_synthetic(self.files(1), "test(013d): no", branch=bad)

    def test_nothing_to_commit_is_refused(self):
        with self.assertRaises(Refused):
            self.work.commit_synthetic({}, "test: nothing")

    def test_a_revert_takes_the_synthetic_applications_away_and_main_holds_the_tree_it_held(self):
        base = self.work.head()
        sha = self.work.commit_synthetic(self.files(2), "test(013d): synthetic applications")
        self.work.revert(sha)
        self.assertTrue(self.work.sources_equal(base, "apps"))
        self.assertTrue(self.work.sources_equal(base, "root-app"))
        self.assertEqual(self.work.commits_since(base), 2)
        self.assertEqual(git("rev-parse", "main^{tree}", cwd=self.origin.bare), git("rev-parse", f"{base}^{{tree}}", cwd=self.origin.bare))


class ScaleScenarioTests(unittest.TestCase):
    """The scenarios scale-3, scale-5 and scale-10 (spec 013d) against the fake world of the first deploy, with the real tree of app1 in the origin."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = scale_origin(self.tmp)
        self.uid = {"uid": "u1"}

    tearDown = XpScenarioTests.tearDown
    build = XpScenarioTests.build
    run_scenario = XpScenarioTests.run_scenario
    events = XpScenarioTests.events
    names = XpScenarioTests.names

    def checks(self, ctx):
        import csv
        with open(ctx.path("checks.tsv"), newline="") as f:
            return list(csv.DictReader(f, delimiter="\t"))

    def test_the_scale_scenarios_are_registered_with_the_synthetic_applications_of_the_matrix(self):
        self.assertEqual(scenarios.SCALE_SYNTHETIC, {"scale-3": 0, "scale-5": 2, "scale-10": 7})
        for s in scenarios.SCALE_SYNTHETIC:
            run_fn, abort_fn = scenarios.SCENARIOS[s]
            self.assertTrue(callable(run_fn) and callable(abort_fn))
        params = json.loads(cat(os.path.join(SRC_ROOT, "experiments", "matrix.json")))["parameters"]
        self.assertEqual(params["scale_synthetic"], scenarios.SCALE_SYNTHETIC)
        self.assertEqual(params["scale_ready_limit_seconds"], scenarios.SCALE_READY_LIMIT)

    def test_scale_3_is_the_first_deploy_of_the_three_applications_and_commits_nothing(self):
        ctx, work, rc, before = self.run_scenario("scale-3")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(self.origin.head(), before)
        self.assertNotIn("scale_files", self.drv.calls)
        self.assertEqual(tuple(self.drv.apps), ("app1", "app2", "php-web-app"))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["scenario"], r["class"], r["reached"], len(r["manual_actions"]), r["files_touched"], r["lines_changed"]), ("scale-3", "needs-action", True, 1, 0, 0))

    def test_scale_5_commits_two_synthetic_applications_before_the_action_and_takes_them_away_after(self):
        ctx, work, rc, before = self.run_scenario("scale-5")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(tuple(self.drv.apps), ("app1", "app2", "php-web-app", "synth-01", "synth-02"))
        self.assertEqual(self.drv.scale_names, ["synth-01", "synth-02"])
        log = git("log", "--format=%H", f"{before}..main", cwd=self.origin.bare).split()
        self.assertEqual(len(log), 2, "the stimulus and its revert")
        stimulus = log[-1]
        self.assertEqual(self.drv.main_at_action, stimulus, "the stimulus is on main when the person acts")
        changed = git("show", "--name-only", "--format=", stimulus, cwd=self.origin.bare).split()
        self.assertTrue(changed and all(p.startswith(("apps/synth-01/", "apps/synth-02/")) for p in changed), changed)
        self.assertEqual(git("rev-parse", "main^{tree}", cwd=self.origin.bare), git("rev-parse", f"{before}^{{tree}}", cwd=self.origin.bare), "main holds the tree it held")
        order = self.drv.calls
        self.assertLess(order.index("begin"), order.index("scale_files"))
        self.assertLess(order.index("scale_files"), order.index("first_deploy"))
        self.assertLess(order.index("collect_first_deploy"), order.index("down"))
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["scenario"], r["class"], r["files_touched"]), ("scale-5", "needs-action", len(changed)))
        self.assertGreater(r["lines_changed"], 0)

    def test_scale_10_commits_the_list_of_the_root_chart_with_the_seven_applications(self):
        values = {"root-app/values.yaml": synthetic.add_apps(real_text("root-app", "values.yaml"), synthetic.names(7))}
        ctx, work, rc, before = self.run_scenario("scale-10", extra_files=values)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(len(self.drv.apps), 10)
        stimulus = git("log", "--format=%H", f"{before}..main", cwd=self.origin.bare).split()[-1]
        changed = git("show", "--name-only", "--format=", stimulus, cwd=self.origin.bare).split()
        self.assertIn("root-app/values.yaml", changed)
        self.assertEqual(len(changed), 7 * len(synthetic.source_files(os.path.join(SRC_ROOT, "apps", "app1"))) + 1)
        self.assertEqual(read_json(ctx.path("result.json"))["files_touched"], len(changed))

    def test_the_events_have_one_apply_finished_and_one_ready_for_every_application_and_validate_under_the_name_of_the_scale(self):
        ctx, work, rc, before = self.run_scenario("scale-10")
        rows = self.events(ctx)
        for event in ("apply_finished", "ready"):
            self.assertEqual(sorted(r["app"] for r in rows if r["event"] == event), sorted(self.drv.apps), event)
        self.assertEqual([self.names(ctx).count(n) for n in ("manual_action", "all_ready")], [1, 1])
        self.assertTrue(all(r["scenario"] == "scale-10" for r in rows))
        self.assertIn("ok", [c["result"] for c in self.checks(ctx) if "validate --complete" in c["check"]])

    def test_the_stimulus_is_recorded_so_that_the_abort_can_revert_it_without_waiting_for_a_run(self):
        ctx, work = self.build("scale-5", fail="collect_first_deploy")
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["scale-5"][0](ctx, self.drv, work, self.gh)
        st = ctx.load_state()
        self.assertTrue(st.get("CHANGE_SHA"))
        self.assertEqual(st.get("CHANGE_RUNS"), "0")
        scenarios.abort(ctx, self.drv, work, self.gh)
        self.assertTrue(work.sources_equal(before, "apps"), "the abort reverted the synthetic applications")
        self.assertEqual(git("rev-list", "--count", f"{before}..main", cwd=self.origin.bare), "2")
        self.assertIn("abort", self.drv.calls)

    def test_a_cluster_that_never_converges_fails_the_cell_and_the_stimulus_is_still_reverted_by_the_abort(self):
        ctx, work = self.build("scale-5", fail="collect_first_deploy")
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["scale-5"][0](ctx, self.drv, work, self.gh)
        self.assertGreaterEqual(ctx.failed, 1)
        self.assertNotEqual(self.origin.head(), before, "the stimulus is on main until the abort")

    def test_a_stimulus_that_goes_to_a_branch_leaves_main_where_it_was_and_the_run_deletes_the_branch(self):
        ctx, work, rc, before = self.run_scenario("scale-5", use_branch=True)
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        branch = f"{ctx.run_id}-scale"
        self.assertEqual(self.origin.head(), before, "main did not move")
        self.assertIsNone(self.origin.head_of(branch), "the branch is gone")
        at = self.drv.branch_at_action
        self.assertTrue(at and at != before, "the branch holds the stimulus when the person acts")
        self.assertEqual(git("rev-list", "--count", f"{before}..{at}", cwd=self.origin.bare), "1")
        changed = git("show", "--name-only", "--format=", at, cwd=self.origin.bare).split()
        self.assertTrue(changed and all(p.startswith(("apps/synth-01/", "apps/synth-02/")) for p in changed), changed)
        self.assertEqual(self.drv.main_at_action, before)
        self.assertEqual(self.drv.revision_collected, at, "the collectors look for the revision of the branch")
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["class"], r["files_touched"]), ("needs-action", len(changed)))
        said = [c["check"] for c in self.checks(ctx)]
        self.assertTrue(any("the synthetic applications are one commit on a branch of their own and main did not move" in c for c in said), said)
        self.assertTrue(any("the branch is deleted and main holds the manifests of the baseline" in c for c in said), said)
        self.assertFalse(any("main moved by exactly" in c for c in said), said)

    def test_the_revision_the_collectors_read_is_the_stimulus_commit_when_there_is_one_and_the_base_otherwise(self):
        ctx, work, rc, before = self.run_scenario("scale-3")
        self.assertEqual(self.drv.revision_collected, before)
        self.tearDown()
        self.setUp()
        ctx, work, rc, before = self.run_scenario("scale-5")
        stimulus = git("log", "--format=%H", f"{before}..main", cwd=self.origin.bare).split()[-1]
        self.assertEqual(self.drv.revision_collected, stimulus)

    def test_the_abort_deletes_the_branch_of_a_stimulus_that_was_not_taken_away_and_main_is_untouched(self):
        ctx, work = self.build("scale-5", fail="collect_first_deploy", use_branch=True)
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["scale-5"][0](ctx, self.drv, work, self.gh)
        branch = f"{ctx.run_id}-scale"
        self.assertIsNotNone(self.origin.head_of(branch), "the branch is there until the abort")
        self.assertEqual(ctx.load_state().get("CHANGE_BRANCH"), branch)
        scenarios.abort(ctx, self.drv, work, self.gh)
        self.assertIsNone(self.origin.head_of(branch))
        self.assertEqual(self.origin.head(), before)
        self.assertIn("abort", self.drv.calls)

    def test_a_scale_whose_applications_are_not_all_ready_within_the_limit_fails_its_check_and_the_cell(self):
        ctx, work = self.build("scale-5", ready_offset=scenarios.SCALE_READY_LIMIT)
        with self.assertRaises(RuntimeError):
            scenarios.SCENARIOS["scale-5"][0](ctx, self.drv, work, self.gh)
        late = [c for c in self.checks(ctx) if "after the request at the latest" in c["check"]]
        self.assertEqual([c["result"] for c in late], ["FAIL"], late)

    def test_a_scale_within_the_limit_passes_that_check(self):
        ctx, work, rc, before = self.run_scenario("scale-5")
        late = [c for c in self.checks(ctx) if "after the request at the latest" in c["check"]]
        self.assertEqual([c["result"] for c in late], ["ok"], late)

    def test_the_commit_of_the_stimulus_is_one_commit_and_the_check_says_so(self):
        ctx, work, rc, before = self.run_scenario("scale-5")
        said = [c["check"] for c in self.checks(ctx)]
        self.assertTrue(any("main moved by exactly one commit: the synthetic applications" in c for c in said), said)
        self.assertTrue(any("main moved by exactly two commits: the synthetic applications and their revert" in c for c in said), said)
        self.assertTrue(any("main holds the manifests of the baseline again" in c for c in said), said)


class ScaleDriverTests(unittest.TestCase):
    """The driver methods of the scale scenarios (spec 013d, d4): the applications are the scenario's."""
    setUp = XpDriverTests.setUp
    tearDown = XpDriverTests.tearDown
    ctx = XpDriverTests.ctx
    work = XpDriverTests.work
    push = XpDriverTests.push
    pull = XpDriverTests.pull

    def test_the_applications_of_a_driver_are_the_three_real_ones_until_a_scenario_says_otherwise(self):
        ctx = self.ctx("push")
        self.assertEqual(tuple(self.push(ctx).apps), ("app1", "app2", "php-web-app"))
        self.assertEqual(tuple(self.pull(ctx).apps), ("app1", "app2", "php-web-app"))

    def test_push_reads_every_application_of_the_scale_from_the_dispatched_run_and_the_cluster(self):
        ctx = self.ctx("push", scenario="scale-5")
        drv = self.push(ctx)
        drv.apps = ("app1", "app2", "php-web-app", "synth-01", "synth-02")
        drv.collect_first_deploy(ctx, self.work(), "b" * 40, "101", "2026-01-01T00:00:00.000Z")
        call = ctx.sh.seen("push_events.py", "github")[0][0]
        self.assertEqual([call[i + 1] for i, x in enumerate(call) if x == "--app"], list(drv.apps))
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual([cluster[i + 1] for i, x in enumerate(cluster) if x == "--app"], list(drv.apps))
        self.assertEqual(self.push(ctx).apps, ("app1", "app2", "php-web-app"), "another driver is not changed")

    def clone_with_values(self):
        w = self.work()
        write(os.path.join(w.dir, "root-app", "values.yaml"), real_text("root-app", "values.yaml"))
        return w

    def test_the_pull_scale_edits_the_list_of_the_root_chart_and_starts_the_root_with_the_fixture_as_before(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else None], scenario="scale-5")
        drv = self.pull(ctx)
        files = drv.scale_files(ctx, self.clone_with_values(), synthetic.names(2))
        self.assertEqual(list(files), ["root-app/values.yaml"])
        self.assertEqual(files["root-app/values.yaml"], synthetic.add_apps(real_text("root-app", "values.yaml"), ["synth-01", "synth-02"]))
        self.assertEqual(tuple(drv.apps), ("app1", "app2", "php-web-app", "synth-01", "synth-02"))
        drv.first_deploy(ctx, self.work(), "b" * 40)
        root = ctx.sh.seen("root.sh")[0][0]
        self.assertEqual(root[root.index("--values") + 1], "ci/order-values.yaml", "root.sh wants the file in the tree it runs from: the fixture is the one of every scenario")
        self.assertEqual(self.pull(ctx).apps, ("app1", "app2", "php-web-app"), "another driver is not changed")

    def test_the_pull_driver_follows_a_branch_of_the_run_and_the_push_driver_main(self):
        routes = [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else None]
        ctx = self.ctx("pull-polling", routes, scenario="scale-5")
        drv = self.pull(ctx)
        self.assertEqual(drv.stimulus_branch(ctx), f"{ctx.run_id}-scale")
        drv.first_deploy(ctx, self.work(), "b" * 40)
        root = ctx.sh.seen("root.sh")[0][0]
        self.assertEqual(root[root.index("--revision") + 1], f"{ctx.run_id}-scale")
        self.assertIsNone(self.push(self.ctx("push", scenario="scale-5")).stimulus_branch(ctx))
        other = self.ctx("pull-polling", routes)
        self.pull(other).first_deploy(other, self.work(), "b" * 40)
        root = other.sh.seen("root.sh")[0][0]
        self.assertEqual(root[root.index("--revision") + 1], "main", "a driver that was not told otherwise follows main")

    def test_the_push_scale_needs_no_extra_file_and_its_applications_are_discovered_by_the_directory(self):
        ctx = self.ctx("push", scenario="scale-10")
        drv = self.push(ctx)
        self.assertEqual(drv.scale_files(ctx, self.work(), synthetic.names(7)), {})
        self.assertEqual(len(drv.apps), 10)

    def test_the_root_of_the_first_deploy_keeps_the_fixture_when_no_scale_says_otherwise(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else None])
        self.pull(ctx).first_deploy(ctx, self.work(), "b" * 40)
        root = ctx.sh.seen("root.sh")[0][0]
        self.assertEqual(root[root.index("--values") + 1], "ci/order-values.yaml")


def scale_events(treatment, n, offset=(800, 1400), finished=None, ready=None, started=10.0, detected=8.0, all_ready=None):
    """The events of one scale cell, as the collectors write them: times in seconds after the request (the host's clock); the events of push on GitHub's clock are written as GitHub's clock shows them
    (the offset is added)."""
    t0 = 1767225600.0
    import datetime

    def ts(seconds, github=False):
        t = t0 + seconds + (sum(offset) / 2000.0 if github else 0.0)
        return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(round((t % 1) * 1000)):03d}Z"
    apps = ["app1", "app2", "php-web-app"] + synthetic.names(n - 3)
    finished = finished or [12.0 + 1.5 * i for i in range(n)]
    ready = ready or [30.0 + 2.0 * i for i in range(n)]
    github = treatment == "push"
    scenario = f"scale-{n}"
    base = {"schema": "gitops-events/1", "run_id": "r1", "scenario": scenario, "treatment": treatment}
    out = [dict(base, event="clock_offset", ts=ts(-2.0), clock="local", source="harness", detail={"lo_ms": offset[0], "hi_ms": offset[1], "samples": 20}),
           dict(base, event="manual_action", ts=ts(0.0), clock="local", source="harness", env="dev", detail={"action": "a person"})]
    src_a, src_f = ("github-api", "github-log") if github else ("argocd-api", "argocd-api")
    clock = "github" if github else "local"
    out.append(dict(base, event="change_detected", ts=ts(detected, github), clock=clock, source=src_a, env="dev"))
    out.append(dict(base, event="apply_started", ts=ts(started, github), clock=clock, source=src_a, env="dev"))
    out += [dict(base, event="apply_finished", ts=ts(f, github), clock=clock, source=src_f, env="dev", app=a) for a, f in zip(apps, finished)]
    out += [dict(base, event="ready", ts=ts(r), clock="local", source="kubernetes-api", env="dev", app=a) for a, r in zip(apps, ready)]
    out.append(dict(base, event="all_ready", ts=ts(all_ready if all_ready is not None else max(ready)), clock="local", source="kubernetes-api", env="dev"))
    return out


def scale_cell(d, treatment, n, total=(50.5, 0.5), last_to_all=(21.0, 0.9), failed=0, files=0, lines=0, **kw):
    """DIR/scale-N/TREATMENT/ as the runner leaves it: result.json, checks.tsv, intervals.csv, events.jsonl."""
    cell = os.path.join(d, f"scale-{n}", treatment)
    res = results.make("r1", f"scale-{n}", treatment, "success", True, False, None, [{"action": "a person", "ts": "2026-01-01T00:00:00.000Z"}], files, lines)
    write(os.path.join(cell, "result.json"), json.dumps(res, indent=2, sort_keys=True) + "\n")
    write(os.path.join(cell, "checks.tsv"), "step\tcheck\tresult\n" + "".join(f"1\tc{i}\t{'FAIL' if i < failed else 'ok'}\n" for i in range(40)))
    intervals_file(os.path.join(cell, "intervals.csv"), (("manual_action->all_ready", *total), ("apply_finished->all_ready", *last_to_all)))
    write(os.path.join(cell, "events.jsonl"), "".join(json.dumps(e) + "\n" for e in scale_events(treatment, n, **kw)))
    return cell


def scale_runs(d):
    for n, tot, files, lines in ((3, 50.5, 0, 0), (5, 61.5, 18, 190), (10, 92.5, 58, 600)):
        scale_cell(d, "push", n, total=(tot + 100.0, 0.5), files=files, lines=lines)
        scale_cell(d, "pull-polling", n, total=(tot, 0.5), files=files + (1 if n > 3 else 0), lines=lines + (2 if n > 3 else 0), finished=[12.0] * n, ready=[30.0 + 3.0 * i for i in range(n)])


class ScaleNumbersTests(unittest.TestCase):
    """The figures of one cell that come from its events alone (spec 013d, d7): the same clock in each difference, so no clock offset enters."""

    def test_the_apply_and_the_ready_events_are_spread_over_the_applications_in_the_same_clock(self):
        n = plot_scale.numbers(scale_events("pull-polling", 5))
        self.assertEqual(n["applications"], 5)
        self.assertEqual(n["apply_to_first"], (2.0, 1.0))
        self.assertEqual(n["apply_to_last"], (8.0, 1.0))
        self.assertEqual(n["apply_spread"], (6.0, 1.0))
        self.assertEqual(n["ready_spread"], (8.0, 1.0))

    def test_in_push_the_apply_started_and_apply_finished_are_both_github_events_with_their_own_resolutions(self):
        n = plot_scale.numbers(scale_events("push", 3))
        self.assertAlmostEqual(n["apply_to_first"][0], 2.0 - 0.5 + 0.0005, places=2)
        self.assertAlmostEqual(n["apply_spread"][0], 3.0, places=2)
        self.assertAlmostEqual(n["apply_spread"][1], 0.001, places=3)
        self.assertEqual(n["ready_spread"], (4.0, 1.0))

    def test_apply_events_of_two_clocks_cannot_be_subtracted_without_an_offset_and_are_refused(self):
        rows = scale_events("pull-polling", 3)
        rows = [dict(r, clock="github") if r["event"] == "apply_started" else r for r in rows]
        with self.assertRaises(ValueError):
            plot_scale.numbers(rows)

    def test_a_cell_without_an_event_it_needs_is_refused_naming_it(self):
        for name in ("apply_started", "apply_finished", "ready"):
            with self.assertRaises(ValueError, msg=name) as cm:
                plot_scale.numbers([r for r in scale_events("pull-polling", 3) if r["event"] != name])
            self.assertIn(name, str(cm.exception))

    def test_the_latest_apply_finished_of_an_application_stands_for_it(self):
        rows = scale_events("pull-polling", 3)
        rows.append(dict(next(r for r in rows if r["event"] == "apply_finished" and r["app"] == "app1"), ts="2026-01-01T00:00:40.000Z"))
        n = plot_scale.numbers(rows)
        self.assertEqual((n["apply_to_last"][0], n["apply_spread"][0]), (30.0, 26.5))
        self.assertEqual(plot_scale.numbers(rows)["applications"], 3)


class ScaleTableTests(unittest.TestCase):
    """`cell_tables.py scale DIR` (spec 013d, d9): the tables of the six cells from their raw files, nothing typed by hand."""

    def tables(self, d):
        return cat(cell_tables.scale_tables(d))

    def test_the_cells_are_listed_by_scale_and_then_by_treatment(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            text = self.tables(d)
        order = [text.index(f"| scale-{n} | {t} |") for n in (3, 5, 10) for t in ("push", "pull-polling")]
        self.assertEqual(order, sorted(order))
        self.assertIn("Generated by `experiments/cell_tables.py scale`", text)

    def test_the_time_to_all_ready_and_the_last_apply_to_all_ready_are_the_intervals_of_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            text = self.tables(d)
        self.assertIn("| scale-3 | push | 3 | 150.5 ± 0.5 | 21.0 ± 0.9 |", text)
        self.assertIn("| scale-10 | pull-polling | 10 | 92.5 ± 0.5 | 21.0 ± 0.9 |", text)

    def test_the_spread_of_the_applications_is_computed_from_the_events(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            text = self.tables(d)
        self.assertIn("| scale-5 | pull-polling | 5 | 2.0 ± 1.0 | 2.0 ± 1.0 | 0.0 ± 1.0 | 12.0 ± 1.0 |", text)
        self.assertIn("| scale-10 | pull-polling | 10 | 2.0 ± 1.0 | 2.0 ± 1.0 | 0.0 ± 1.0 | 27.0 ± 1.0 |", text)
        self.assertRegex(text, r"\| scale-10 \| push \| 10 \| 1\.5 ± 0\.5 \| 15\.0 ± 0\.5 \| 13\.5 ± 0\.0 \| 18\.0 ± 1\.0 \|")

    def test_the_files_and_lines_of_the_stimulus_are_those_of_the_result_of_each_cell(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            text = self.tables(d)
        self.assertIn("| scale-3 | push | 3 | 0 | 0 |", text)
        self.assertIn("| scale-10 | push | 10 | 58 | 600 |", text)
        self.assertIn("| scale-10 | pull-polling | 10 | 59 | 602 |", text)

    def test_the_result_and_the_checks_of_each_cell_are_in_the_tables(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            scale_cell(d, "push", 3, failed=2)
            text = self.tables(d)
        self.assertIn("| push | scale-3 | needs-action | success | yes | no | not observed | a person | 0 | 0 |", text)
        self.assertIn("| scale-3 | push | 40 | 38 | 2 |", text)
        self.assertIn("| scale-10 | pull-polling | 40 | 40 | 0 |", text)

    def test_a_cell_whose_events_name_another_number_of_applications_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            scale_cell(d, "push", 5)
            path = os.path.join(d, "scale-5", "push", "events.jsonl")
            rows = [json.loads(line) for line in cat(path).splitlines()]
            drop = next(r["app"] for r in rows if r["event"] == "ready" and r["app"].startswith("synth"))
            write(path, "".join(json.dumps(r) + "\n" for r in rows if r.get("app") != drop))
            with self.assertRaises(SystemExit) as cm:
                cell_tables.scale_tables(d)
        self.assertIn("scale-5/push", str(cm.exception))
        self.assertIn("4 applications", str(cm.exception))

    def test_no_run_at_all_and_a_missing_file_are_errors(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                cell_tables.scale_tables(d)
            scale_runs(d)
            os.remove(os.path.join(d, "scale-5", "pull-polling", "events.jsonl"))
            with self.assertRaises(SystemExit) as cm:
                cell_tables.scale_tables(d)
        self.assertIn("scale-5/pull-polling", str(cm.exception))

    def test_a_cell_of_a_treatment_that_was_not_run_is_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            shutil.rmtree(os.path.join(d, "scale-10", "pull-polling"))
            text = self.tables(d)
        self.assertNotIn("| scale-10 | pull-polling |", text)
        self.assertIn("| scale-10 | push |", text)

    def test_the_command_line_knows_the_scale_tables(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            self.assertEqual(cell_tables.main(["scale", d]), 0)
            self.assertTrue(os.path.isfile(os.path.join(d, "tables.md")))
        self.assertEqual(cell_tables.main(["scale"]), 2)


class ScaleFigureTests(unittest.TestCase):
    """The figure of the scales (spec 013d, E5): the layout is data, tested without an image library."""

    def cell(self, treatment="pull-polling", n=5, **kw):
        events = scale_events(treatment, n, **kw)
        res = results.make("r1", f"scale-{n}", treatment, "success", True, False, None, [], 0, 0)
        return events, res

    def test_the_panel_of_a_cell_has_a_row_per_application_with_its_apply_and_ready_seconds_after_the_request(self):
        events, res = self.cell(n=3)
        lay = plot_scale.cell_layout(events, res)
        self.assertEqual([a[0] for a in lay["apps"]], ["app1", "app2", "php-web-app"])
        self.assertEqual([(a[1], a[2]) for a in lay["apps"]], [(12.0, 30.0), (13.5, 32.0), (15.0, 34.0)])
        self.assertEqual(lay["marks"], [(8.0, "change detected"), (10.0, "apply started"), (34.0, "all ready")])
        self.assertEqual(lay["x_max"], 34.0)

    def test_the_events_on_github_clock_are_drawn_on_the_clock_of_the_host_with_the_offset_of_the_run(self):
        events, res = self.cell("push", 3)
        lay = plot_scale.cell_layout(events, res)
        for (_, applied, ready), want in zip(lay["apps"], (12.0, 13.5, 15.0)):
            self.assertAlmostEqual(applied, want, delta=0.01)
        self.assertAlmostEqual(lay["marks"][1][0], 10.0, delta=0.01)

    def test_the_rows_are_in_the_order_the_applications_became_ready(self):
        events, res = self.cell(n=3, ready=[40.0, 30.0, 35.0])
        lay = plot_scale.cell_layout(events, res)
        self.assertEqual([a[0] for a in lay["apps"]], ["app2", "php-web-app", "app1"])

    def test_the_trend_is_the_time_to_all_ready_against_the_number_of_applications_for_each_treatment(self):
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            cells = plot_scale.scale_cells(d)
            trend = plot_scale.trend(cells)
        self.assertEqual([(n, t) for n, t, _ in cells], [(3, "push"), (3, "pull-polling"), (5, "push"), (5, "pull-polling"), (10, "push"), (10, "pull-polling")])
        self.assertEqual(trend["series"]["push"], [(3, 150.5, 0.5), (5, 161.5, 0.5), (10, 192.5, 0.5)])
        self.assertEqual(trend["series"]["pull-polling"], [(3, 50.5, 0.5), (5, 61.5, 0.5), (10, 92.5, 0.5)])
        self.assertEqual(trend["x_ticks"], [3, 5, 10])
        self.assertGreaterEqual(trend["y_max"], 192.5)

    def test_a_directory_without_cells_is_an_error_and_a_cell_without_its_events_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                plot_scale.scale_cells(d)
            scale_runs(d)
            os.remove(os.path.join(d, "scale-3", "push", "intervals.csv"))
            with self.assertRaises(ValueError) as cm:
                plot_scale.scale_cells(d)
        self.assertIn("scale-3/push", str(cm.exception))

    def test_the_picture_has_the_size_of_its_panels_and_is_not_blank(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            out = os.path.join(d, "figures", "scale.png")
            self.assertEqual(plot_scale.main(["--out", out, "--title", "scale", d]), 0)
            with Image.open(out) as img:
                self.assertEqual(img.size, (plot_scale.WIDTH, plot_scale.TOP + plot_scale.TREND + 6 * plot_scale.PANEL))
                self.assertGreater(len(img.convert("L").getcolors(1 << 16)), 8)

    def test_the_same_data_give_the_same_file(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow is not installed")
        with tempfile.TemporaryDirectory() as d:
            scale_runs(d)
            a, b = os.path.join(d, "a.png"), os.path.join(d, "b.png")
            plot_scale.main(["--out", a, "--title", "scale", d])
            plot_scale.main(["--out", b, "--title", "scale", d])
            with open(a, "rb") as fa, open(b, "rb") as fb:
                self.assertEqual(fa.read(), fb.read())


# Not a defect (it was one until 013e): leaving the start of the band 'control plane paused' out of x_min in plot_samples.layout changes nothing, that start is the mark of outage_started, which is in the list already.
# -- bootstrap (spec 013f)
BOOT_SHA = "b" * 40
APPS_DEV = ("app1-dev", "app2-dev", "php-web-app-dev")
PULL_COMMANDS = ["git clone https://github.com/triplom/infrastructure-repo-argocd.git", "scripts/ci/install-tools.sh smoke", "kind/setup-kind.sh dev", "argocd/bootstrap.sh dev",
                 "argocd/root.sh --revision main dev"]
HOOK_COMMAND = "DETECTION_DNS_WAIT=720 argocd/set-detection.sh webhook dev"
PUSH_COMMANDS = ["git clone https://github.com/triplom/infrastructure-repo.git", "scripts/ci/install-tools.sh smoke", "kind/setup-kind.sh dev", "runner/publish-kubeconfigs.sh dev",
                 "gh workflow run deploy-infrastructure.yaml --ref main", "gh workflow run deploy-monitoring.yaml --ref main", "gh workflow run deploy-apps.yaml --ref main"]
COMMANDS = {"push": PUSH_COMMANDS, "pull-polling": PULL_COMMANDS, "pull-webhook": PULL_COMMANDS + [HOOK_COMMAND]}


def boot_doc(treatment):
    return f"# Bootstrap\n\n<!-- bootstrap:{treatment} -->\n```bash\n" + "\n".join(COMMANDS[treatment]) + "\n```\n"


class BootCluster:
    """A dev cluster after a bootstrap: every attribute can be broken to see the one condition that notices."""

    def __init__(self):
        self.nodes = [True, True, True]
        self.workloads = [["cert-manager", "Deployment", "cert-manager", "quay.io/jetstack/cert-manager:v1", 1, 1], ["traefik", "Deployment", "traefik", "traefik:v3", 1, 1],
                          ["monitoring", "StatefulSet", "prometheus", "prom/prometheus:v2", 1, 1], ["monitoring", "DaemonSet", "node-exporter", "prom/node-exporter:v1", 3, 3]]
        self.workloads += [[ns, "Deployment", ns[:-4], f"ghcr.io/triplom/{ns[:-4]}:sha-1", 2 if ns == "app1-dev" else 1, 2 if ns == "app1-dev" else 1] for ns in APPS_DEV]
        self.gatewayclass, self.gateway, self.certs, self.issuers = "True", "True", ["True"], ["True", "True"]
        self.routes = {ns: ("True", "True") for ns in (*APPS_DEV, "monitoring")}
        self.https = {a: ("200", "ok") for a in ("app1", "app2", "php-web-app")}
        self.targets, self.top, self.password = 3, True, "correct-horse-battery"
        self.stale, self.unseen = None, None  # the index of a workload that is not updated, or not yet observed

    @staticmethod
    def cond(kind, status):
        return {"type": kind, "status": status}

    def workload_items(self):
        items = []
        for i, (ns, kind, name, image, want, ready) in enumerate(self.workloads):
            item = {"kind": kind, "metadata": {"namespace": ns, "name": name, "generation": 1}, "spec": {"template": {"spec": {"containers": [{"name": name, "image": image}]}}}}
            if kind == "DaemonSet":
                item["status"] = {"desiredNumberScheduled": want, "numberReady": ready, "observedGeneration": 1}
            else:
                item["spec"]["replicas"] = want
                item["status"] = {"replicas": want, "readyReplicas": ready, "updatedReplicas": 0 if i == self.stale else ready, "observedGeneration": 0 if i == self.unseen else 1}
            items.append(item)
        return items

    def route(self, args, cwd, env):
        joined = " ".join(args)
        ok = lambda doc: Out(0, json.dumps(doc), "")
        if args[0] == "curl":
            app = next(a for a in self.https if f"https://{a}-dev.gitops.local" in joined)
            code, body = self.https[app]
            return Out(0, f"{body}\n{code}", "")
        if args[0] != "kubectl":
            return None
        if "get nodes" in joined:
            return ok({"items": [{"status": {"conditions": [self.cond("Ready", "True" if r else "False")]}} for r in self.nodes]})
        if "get deploy,sts,ds" in joined:
            return ok({"items": self.workload_items()})
        if "get gatewayclass traefik" in joined:
            return ok({"status": {"conditions": [self.cond("Accepted", self.gatewayclass)]}})
        if "get gateway gitops-gateway" in joined:
            return ok({"status": {"conditions": [self.cond("Programmed", self.gateway)]}})
        if "get certificates.cert-manager.io" in joined:
            return ok({"items": [{"status": {"conditions": [self.cond("Ready", s)]}} for s in self.certs]})
        if "get clusterissuers.cert-manager.io" in joined:
            return ok({"items": [{"status": {"conditions": [self.cond("Ready", s)]}} for s in self.issuers]})
        if "get httproutes" in joined:
            return ok({"items": [{"metadata": {"namespace": ns, "name": ns}, "status": {"parents": [{"conditions": [self.cond("Accepted", a), self.cond("ResolvedRefs", r)]}]}}
                                 for ns, (a, r) in self.routes.items()]})
        if "get secret gitops-gateway-tls" in joined:
            return Out(0, base64.b64encode(b"THE CA").decode(), "")
        if "get secret grafana-admin" in joined:
            return Out(1, "", "NotFound") if self.password is None else Out(0, base64.b64encode(self.password.encode()).decode(), "")
        if "get --raw" in joined:
            return ok({"data": {"result": [{"value": [0, str(self.targets)]}]}})
        if "top nodes" in joined:
            return Out(0, "node 1% 1%", "") if self.top else Out(1, "", "Metrics API not available")
        return None


class BootGh:
    """GitHub as the bootstrap scenario uses it: the pre-flight questions and one successful run for each dispatch."""

    def __init__(self):
        self.dispatched, self.conclusion, self.fail_workflow = [], "success", ""

    def api(self, path, jq=None):
        if path.endswith("/environments"):
            return '[{"branch_policy":null,"name":"dev","reviewers":0}]'
        return "0" if "busy" in (jq or "") else "1"

    def workflows_idle(self, workflow, name_re):
        return True, True

    def quick_tunnel_hooks(self):
        return 0

    def latest_run_id(self, workflow):
        return 100 + len(self.dispatched)

    def dispatch(self, workflow, ref, inputs=None):
        self.dispatched.append(workflow)

    def find_dispatched(self, workflow, above, tries=60):
        return str(above + 1)

    def wait_run(self, run_id, limit=2700):
        return "failure" if self.dispatched[-1] == self.fail_workflow else self.conclusion


class BootWorld:
    """A fresh clone and the commands of a bootstrap, faked: git, the scripts (by the side effects the runner looks for), docker and the cluster."""

    def __init__(self, tmp, treatment):
        self.tmp, self.treatment = tmp, treatment
        self.cluster, self.gh = BootCluster(), BootGh()
        self.doc, self.failing, self.containers, self.head_after = boot_doc(treatment), "", "", BOOT_SHA
        self.clone_has_tools, self.images, self.leak, self.writes_default = False, "reused", False, False
        self.sh = FakeSh([self.route, self.cluster.route])
        self.ctx = make_ctx(tmp, sh=self.sh, treatment=treatment, scenario="bootstrap", push_repo=os.path.join(tmp, "push"))
        url = drivers.DRIVERS[treatment].github_repo
        self.drv = drivers.DRIVERS[treatment](self.gh, os.path.join(tmp, "repo"), os.path.join(tmp, "push"))
        self.work = gitops.Work(self.sh, f"https://github.com/{url}.git", os.path.join(tmp, "work", "clone"))

    def route(self, args, cwd, env):
        joined = " ".join(args)
        clone = self.work.dir if hasattr(self, "work") else ""
        if args[0] == "git" and "clone" in args:
            os.makedirs(os.path.join(clone, ".git"), exist_ok=True)
            write(os.path.join(clone, "docs", "bootstrap.md"), self.doc)
            if self.clone_has_tools:
                write(os.path.join(clone, ".tools", "bin", "kind"), "#!/bin/sh\n")
            return Out(0, "", "")
        if args[0] == "git" and "rev-parse" in args:
            return Out(0, (self.head_after if "origin/main" in args else BOOT_SHA) + "\n", "")
        if args[0] == "bash" and args[1] == "-c":
            command = args[2]
            if self.failing and self.failing in command:
                return Out(1, "", "boom")
            if self.writes_default and "bootstrap.sh" in command:
                write(os.path.join(env["HOME"], ".kube", "config"), "written by a command\n")
            if self.leak and "root.sh" in command:
                return Out(0, f"the password is {self.cluster.password}\n", "")
            if "publish-kubeconfigs.sh" in command:
                write(os.path.join(self.tmp, "published", "dev-cluster.kubeconfig"), "x\n")
            if "git clone" in command:
                return self.route(["git", "clone"], cwd, env)
            if "install-tools.sh" in command:
                for tool in ("kind", "kubectl", "kustomize"):
                    write(os.path.join(clone, ".tools", "bin", tool), "#!/bin/sh\n")
            if "setup-kind.sh" in command:
                write(os.path.join(clone, ".kube", "dev-cluster.kubeconfig"), "current-context: kind-dev-cluster\nclusters:\n- cluster:\n    server: https://127.0.0.1:6443\n")
            return Out(0, "", "")
        if args[0] == "docker":
            return Out(0, self.containers, "")
        if "runner/publish-kubeconfigs.sh" in args and "--remove" in args:
            os.remove(os.path.join(self.tmp, "published", "dev-cluster.kubeconfig"))
            return Out(0, "", "")
        if args[0].endswith("collect-ci-run.sh"):
            _, _, run_id, label, out_dir = args[:5]
            write(os.path.join(out_dir, label, "job.log"), "log\n")
            write(os.path.join(out_dir, label, "images.json"), json.dumps([{"name": "app1", "state": self.images}]))
            return Out(0, "", "")
        return None

    def run(self, busy=()):
        with unittest.mock.patch.object(bootstrap, "port_busy", lambda port: port in busy), unittest.mock.patch.object(bootstrap.Sampler, "start", lambda s: s.take()), \
                unittest.mock.patch.object(bootstrap.Sampler, "stop", lambda s: None), unittest.mock.patch.object(drivers, "PUBLISHED", os.path.join(self.tmp, "published")):
            return scenarios.SCENARIOS["bootstrap"][0](self.ctx, self.drv, self.work, self.gh)

    def commands_run(self):
        return [c[0][2] for c in self.sh.calls if c[0][:2] == ["bash", "-c"]]

    def failed_checks(self):
        return [line.split("\t")[1] for line in cat(self.ctx.path("checks.tsv")).splitlines()[1:] if line.endswith("FAIL")]


class BootstrapTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)


class BootstrapDocsTests(BootstrapTestCase):
    def test_the_commands_are_the_block_after_the_marker_without_comments_blank_lines_and_cd(self):
        text = ("intro\n```bash\nnot this\n```\n<!-- bootstrap:pull-polling -->\nwords\n```bash\n# a comment\ngit clone URL\ncd repo\n\n  a.sh dev  \n```\nafter\n```bash\nnor this\n```\n")
        self.assertEqual(bootstrap.documented(text, "pull-polling"), ["git clone URL", "a.sh dev"])
        self.assertIsNone(bootstrap.documented(text, "push"))
        self.assertIsNone(bootstrap.documented("<!-- bootstrap:push -->\nno block\n", "push"))

    def test_the_documents_of_this_repository_name_exactly_the_commands_that_are_run(self):
        text = cat(os.path.join(SRC_ROOT, "docs", "bootstrap.md"))
        for treatment in ("pull-polling", "pull-webhook"):
            self.assertEqual(bootstrap.documented(text, treatment), COMMANDS[treatment], treatment)


class BootstrapStepTests(BootstrapTestCase):
    def plan(self, treatment):
        world = BootWorld(self.tmp, treatment)
        return world, world.drv.bootstrap_steps(world.ctx, world.work, os.path.join(self.tmp, "home"), [])

    def test_the_steps_of_each_treatment_are_its_documented_commands_in_order(self):
        for treatment, commands in COMMANDS.items():
            self.assertEqual([s.command for s in self.plan(treatment)[1]], commands, treatment)

    def test_only_the_steps_that_need_a_github_login_say_so(self):
        self.assertEqual([s.name for s in self.plan("pull-polling")[1] if s.credential != "none"], [])
        self.assertEqual([s.name for s in self.plan("pull-webhook")[1] if s.credential != "none"], ["webhook"])
        self.assertEqual([s.name for s in self.plan("push")[1] if s.credential != "none"], ["platform", "monitoring", "apps"])

    def test_the_one_time_steps_of_push_are_listed_and_are_not_commands_of_the_run(self):
        one_time = [c for c, _ in drivers.PushDriver.one_time]
        self.assertEqual(len(one_time), 3)
        self.assertTrue(any("setup-runner.sh" in c and "sudo" in c for c in one_time))
        self.assertTrue(any("environments.sh" in c for c in one_time) and any("settings.sh" in c for c in one_time))
        self.assertFalse(set(one_time) & set(PUSH_COMMANDS))

    def test_a_command_runs_from_the_clone_with_an_environment_that_holds_nothing_of_this_host(self):
        world, steps = self.plan("pull-webhook")
        os.makedirs(world.work.dir)
        with unittest.mock.patch.dict(os.environ, {"GH_TOKEN": "tok", "KUBECONFIG": "/somewhere", "KIND_KUBECONFIG_DIR": "/elsewhere"}):
            for step in steps[1:]:
                step.run(world.ctx)
        for (args, cwd, env), clean in zip(world.sh.calls, world.sh.cleaned):
            command = args[2]
            self.assertTrue(clean, command)
            self.assertEqual(cwd, world.work.dir, command)
            self.assertEqual(env["PATH"], "/usr/sbin:/usr/bin:/sbin:/bin", command)
            self.assertEqual(env["HOME"], os.path.join(self.tmp, "home"), command)
            self.assertNotIn("KUBECONFIG", env, command)
            self.assertNotIn("KIND_KUBECONFIG_DIR", env, command)
            self.assertEqual("GH_TOKEN" in env, command == HOOK_COMMAND, command)

    def test_the_steps_are_recorded_and_a_failing_one_stops_the_rest(self):
        ctx = make_ctx(self.tmp, scenario="bootstrap")
        ran = []

        def step(name, rc, seconds):
            def run(c):
                ran.append(name)
                c.clock.sleep(seconds)
                return rc
            return bootstrap.Step(name, f"do {name}", "none", run)

        t0 = ctx.clock.now()
        rows = bootstrap.run_steps(ctx, [step("a", 0, 3), step("b", 1, 7), step("c", 0, 1)], t0, number=1)
        self.assertEqual(ran, ["a", "b"])
        self.assertEqual([(r["n"], r["step"], r["command"], r["start_s"], r["seconds"], r["exit_code"]) for r in rows], [(1, "a", "do a", 0.0, 3.0, 0), (2, "b", "do b", 3.0, 7.0, 1)])
        self.assertEqual(rows[1]["start_utc"], rows[0]["end_utc"])
        saved = read_csv_rows(ctx.path("steps.csv"))
        self.assertEqual(list(saved[0]), ["n", "step", "command", "credential", "start_utc", "end_utc", "start_s", "seconds", "exit_code"])
        self.assertEqual([r["exit_code"] for r in saved], ["0", "1"])
        bootstrap.run_steps(ctx, [step("d", 0, 1)], t0, number=3)
        self.assertEqual([r["n"] for r in read_csv_rows(ctx.path("steps.csv"))], ["1", "2", "3"])


class BootstrapSampleTests(BootstrapTestCase):
    def sample(self, change=lambda c: None, kubeconfig="https://127.0.0.1:6443"):
        cluster = BootCluster()
        change(cluster)
        sh = FakeSh([cluster.route])
        ctx = make_ctx(self.tmp, sh=sh, scenario="bootstrap")
        if kubeconfig:
            write(ctx.kubeconfig, f"clusters:\n- cluster:\n    server: {kubeconfig}\n")
        elif os.path.exists(ctx.kubeconfig):
            os.remove(ctx.kubeconfig)
        conditions, _ = bootstrap.sample(ctx, ("app1", "app2", "php-web-app"))
        return conditions, sh

    def failing(self, change):
        return [k for k, v in self.sample(change)[0].items() if not v]

    def test_a_finished_cluster_meets_every_condition(self):
        conditions, _ = self.sample()
        self.assertEqual(list(conditions), list(bootstrap.CONDITIONS))
        self.assertEqual([k for k, v in conditions.items() if not v], [])

    def test_each_thing_that_is_not_ready_is_noticed_by_its_condition(self):
        def workload(index, column, value):
            return lambda c: c.workloads[index].__setitem__(column, value)

        cases = [("nodes", lambda c: c.nodes.__setitem__(2, False)), ("nodes", lambda c: c.nodes.clear()),
                 ("workloads", workload(0, 5, 0)), ("workloads", workload(2, 5, 0)), ("workloads", workload(3, 5, 2)), ("workloads", lambda c: c.workloads[3].__setitem__(slice(4, 6), [0, 0])),
                 ("workloads", lambda c: setattr(c, "stale", 1)), ("workloads", lambda c: setattr(c, "unseen", 0)),
                 ("workloads", lambda c: c.workloads.pop()), ("gateway", lambda c: setattr(c, "gatewayclass", "False")), ("gateway", lambda c: setattr(c, "gateway", "Unknown")),
                 ("gateway", lambda c: setattr(c, "certs", ["True", "False"])), ("gateway", lambda c: setattr(c, "certs", [])), ("gateway", lambda c: setattr(c, "issuers", ["False"])),
                 ("gateway", lambda c: setattr(c, "issuers", [])), ("routes", lambda c: c.routes.__setitem__("monitoring", ("False", "True"))),
                 ("routes", lambda c: c.routes.__setitem__("app2-dev", ("True", "False"))), ("routes", lambda c: c.routes.pop("app1-dev")), ("routes", lambda c: c.routes.pop("monitoring")),
                 ("https", lambda c: c.https.__setitem__("app2", ("503", "ok"))), ("https", lambda c: c.https.__setitem__("php-web-app", ("200", "no"))),
                 ("metrics", lambda c: setattr(c, "targets", 2)), ("top", lambda c: setattr(c, "top", False))]
        for i, (name, change) in enumerate(cases):
            self.assertEqual(self.failing(change), [name], f"case {i} ({name})")

    def test_nothing_is_asked_without_a_kubeconfig_of_a_loopback_cluster(self):
        for server in ("", "https://10.0.0.1:6443"):
            conditions, sh = self.sample(kubeconfig=server)
            self.assertEqual([v for v in conditions.values() if v], [], server)
            self.assertEqual(sh.calls, [], server)

    def test_the_time_to_the_baseline_is_the_first_sample_with_every_condition(self):
        row = lambda seconds, *off: dict({k: int(k not in off) for k in bootstrap.CONDITIONS}, seconds=seconds)
        self.assertEqual(bootstrap.time_to_baseline([row(10, "https"), row(20), row(30, "top"), row(40)]), 20)
        self.assertIsNone(bootstrap.time_to_baseline([row(10, "nodes")]))
        self.assertIsNone(bootstrap.time_to_baseline([]))

    def test_the_sampler_writes_one_row_for_each_look_with_the_seconds_since_the_start(self):
        cluster = BootCluster()
        ctx = make_ctx(self.tmp, sh=FakeSh([cluster.route]), scenario="bootstrap")
        write(ctx.kubeconfig, "clusters:\n- cluster:\n    server: https://127.0.0.1:6443\n")
        sampler = bootstrap.Sampler(ctx, ("app1", "app2", "php-web-app"), ctx.clock.now())
        ctx.clock.sleep(12)
        cluster.top = False
        sampler.take()
        cluster.top = True
        ctx.clock.sleep(10)
        sampler.take()
        rows = read_csv_rows(ctx.path("baseline.csv"))
        self.assertEqual(list(rows[0]), ["seconds", "utc", "took_s", *bootstrap.CONDITIONS])
        self.assertEqual([(r["seconds"], r["top"], r["https"]) for r in rows], [("12.0", "0", "1"), ("22.0", "1", "1")])
        self.assertEqual(bootstrap.time_to_baseline(sampler.rows), 22.0)

    def test_the_sampler_thread_looks_at_once_and_ends_when_it_is_stopped(self):
        ctx = make_ctx(self.tmp, scenario="bootstrap")
        sampler = bootstrap.Sampler(ctx, ("app1",), ctx.clock.now(), interval=0.01)
        sampler.start()
        for _ in range(200):
            if len(sampler.rows) >= 2:
                break
            threading.Event().wait(0.01)
        sampler.stop()
        count = len(sampler.rows)
        self.assertGreaterEqual(count, 2)
        threading.Event().wait(0.05)
        self.assertEqual(len(sampler.rows), count)

    def test_the_workloads_are_listed_with_their_images(self):
        ctx = make_ctx(self.tmp, sh=FakeSh([BootCluster().route]), scenario="bootstrap")
        rows = bootstrap.workloads(ctx)
        self.assertEqual(rows[0], ("app1-dev", "Deployment", "app1", "ghcr.io/triplom/app1:sha-1", 2, 2))
        self.assertEqual(rows, sorted(rows))
        self.assertIn(("monitoring", "DaemonSet", "node-exporter", "prom/node-exporter:v1", 3, 3), rows)

    def test_a_password_in_any_file_of_the_evidence_or_the_logs_is_found_and_tools_and_git_are_not_searched(self):
        cluster = BootCluster()
        ctx = make_ctx(self.tmp, sh=FakeSh([cluster.route]), scenario="bootstrap")
        dirs = (ctx.evid, ctx.work)
        self.assertTrue(bootstrap.password_absent(ctx, dirs))
        for name in (os.path.join(ctx.evid, "real.log"), os.path.join(ctx.work, "clone", "x.txt"), os.path.join(ctx.evid, "ci", "run", "job.log")):
            write(name, f"... {cluster.password} ...\n")
            self.assertFalse(bootstrap.password_absent(ctx, dirs), name)
            os.remove(name)
        for name in (os.path.join(ctx.work, "clone", ".tools", "c"), os.path.join(ctx.work, "clone", ".git", "c")):
            write(name, cluster.password)
        self.assertTrue(bootstrap.password_absent(ctx, dirs))
        cluster.password = None
        self.assertFalse(bootstrap.password_absent(ctx, dirs))

    def test_a_port_that_something_listens_on_is_busy(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]
            self.assertTrue(bootstrap.port_busy(port))
        self.assertFalse(bootstrap.port_busy(port))


class BootstrapScenarioTests(BootstrapTestCase):
    def test_each_treatment_runs_its_commands_from_the_clone_and_records_the_baseline(self):
        for treatment, commands in COMMANDS.items():
            with self.subTest(treatment):
                tmp = tempfile.mkdtemp(dir=self.tmp)
                world = BootWorld(tmp, treatment)
                self.assertEqual(world.run(), 0, world.failed_checks())
                ctx = world.ctx
                steps = read_csv_rows(ctx.path("steps.csv"))
                self.assertEqual([r["command"] for r in steps], commands)
                self.assertEqual({r["exit_code"] for r in steps}, {"0"})
                self.assertEqual(world.commands_run(), [c for c in commands if not c.startswith("gh workflow run")])
                self.assertEqual(world.work.dir, os.path.join(tmp, "work", "fresh", commands[0].rsplit("/", 1)[1][:-4]))
                self.assertEqual(world.sh.calls[world.sh.index("bash", "git clone")][1], os.path.dirname(world.work.dir))
                self.assertEqual(world.gh.dispatched, [c.split()[3] for c in commands if c.startswith("gh workflow run")])
                result = read_json(ctx.path("result.json"))
                self.assertEqual((result["class"], result["reached"], result["reported"], result["files_touched"]), ("needs-action", True, "success", 0))
                self.assertEqual([a["action"] for a in result["manual_actions"]], commands)
                state = dict(line.split(",", 1) for line in cat(ctx.path("state.csv")).splitlines()[1:])
                self.assertEqual(state["clone_commit"], BOOT_SHA)
                self.assertEqual(state["node_image_cached"], "yes")
                self.assertGreaterEqual(float(state["time_to_baseline_s"]), 0)
                self.assertTrue(read_csv_rows(ctx.path("workloads.csv")))
                self.assertTrue(read_csv_rows(ctx.path("baseline.csv")))
                self.assertEqual(ctx.kubeconfig, os.path.join(world.work.dir, ".kube", "dev-cluster.kubeconfig"))
                self.assertTrue(world.sh.seen("teardown-kind.sh", "dev"))
                if treatment == "push":
                    self.assertEqual(len(world.sh.seen("collect-ci-run.sh")), 3)
                    self.assertEqual(len(world.sh.seen("collect-ci-run.sh", "--images")), 1)
                    self.assertEqual(len(read_csv_rows(ctx.path("one-time.csv"))), 3)
                    self.assertTrue(world.sh.seen("publish-kubeconfigs.sh", "--remove"))

    def test_the_run_is_refused_before_a_command_when_the_host_is_not_empty(self):
        for case, expected in (("girus", "girus"), ("port", "ports")):
            world = BootWorld(tempfile.mkdtemp(dir=self.tmp), "pull-polling")
            if case == "girus":
                world.containers = "girus-control-plane\n"
            with self.assertRaises(Refused):
                world.run(busy=(8443,) if case == "port" else ())
            self.assertEqual(world.commands_run(), [], case)
            self.assertIn(expected, " ".join(world.failed_checks()), case)

    def test_the_run_stops_after_the_clone_when_its_documents_name_other_commands(self):
        world = BootWorld(self.tmp, "pull-polling")
        world.doc = world.doc.replace("argocd/bootstrap.sh dev", "argocd/bootstrap.sh qa")
        with self.assertRaises(Refused):
            world.run()
        self.assertEqual(world.commands_run(), [PULL_COMMANDS[0]])
        self.assertEqual(world.ctx.load_state().get("BASE_SHA"), BOOT_SHA)

    def test_a_command_that_fails_ends_the_run_red_and_nothing_after_it_runs(self):
        world = BootWorld(self.tmp, "pull-polling")
        world.failing = "argocd/bootstrap.sh"
        self.assertEqual(world.run(), 1)
        self.assertEqual(world.commands_run(), PULL_COMMANDS[:4])
        result = read_json(world.ctx.path("result.json"))
        self.assertEqual((result["reported"], result["reached"], result["class"]), ("failure", False, "degraded"))
        self.assertTrue(any("argocd/bootstrap.sh dev" in c for c in world.failed_checks()))

    def test_a_workflow_run_that_fails_ends_the_run_red(self):
        world = BootWorld(self.tmp, "push")
        world.gh.fail_workflow = "deploy-monitoring.yaml"
        self.assertEqual(world.run(), 1)
        self.assertEqual(world.gh.dispatched, ["deploy-infrastructure.yaml", "deploy-monitoring.yaml"])
        self.assertEqual([r["exit_code"] for r in read_csv_rows(world.ctx.path("steps.csv"))], ["0", "0", "0", "0", "0", "1"])

    def test_a_cluster_that_never_meets_the_baseline_is_not_reported_reached(self):
        world = BootWorld(self.tmp, "pull-polling")
        world.cluster.top = False
        self.assertEqual(world.run(), 1)
        result = read_json(world.ctx.path("result.json"))
        self.assertEqual((result["reported"], result["reached"], result["class"]), ("success", False, "false-success"))
        self.assertIn("time_to_baseline_s,\n", cat(world.ctx.path("state.csv")))
        self.assertGreater(len(read_csv_rows(world.ctx.path("baseline.csv"))), 30)

    def test_each_thing_that_would_make_the_run_say_too_much_ends_it_red(self):
        for treatment, attribute, value, expected in (("pull-polling", "leak", True, "password"), ("pull-polling", "writes_default", True, "seeded"), ("push", "images", "built", "reused")):
            with self.subTest(attribute):
                world = BootWorld(tempfile.mkdtemp(dir=self.tmp), treatment)
                setattr(world, attribute, value)
                self.assertEqual(world.run(), 1)
                self.assertEqual([c for c in world.failed_checks() if expected not in c], [])
                self.assertTrue(world.failed_checks())

    def test_a_clone_that_already_holds_tools_is_not_an_empty_host(self):
        world = BootWorld(self.tmp, "pull-polling")
        world.clone_has_tools = True
        with self.assertRaises(Refused):
            world.run()
        self.assertEqual(world.commands_run(), [PULL_COMMANDS[0]])

    def test_a_platform_workflow_of_push_that_is_running_refuses_the_run(self):
        world = BootWorld(self.tmp, "push")
        world.gh.workflows_idle = lambda workflow, name_re: (True, "monitoring" not in workflow)
        with self.assertRaises(Refused):
            world.run()
        self.assertEqual(world.commands_run(), [])
        self.assertIn("deploy-monitoring.yaml", " ".join(world.failed_checks()))

    def test_a_commit_that_appears_on_main_during_the_run_is_noticed(self):
        world = BootWorld(self.tmp, "pull-polling")
        world.head_after = "c" * 40
        self.assertEqual(world.run(), 1)
        self.assertTrue(any("new commit" in c for c in world.failed_checks()))


def boot_cell(root, treatment, steps, first, workloads, one_time=0, ttb="300.0"):
    d = os.path.join(root, treatment)
    write(os.path.join(d, "steps.csv"), "n,step,command,credential,start_utc,end_utc,start_s,seconds,exit_code\n" + "".join(
        f"{i + 1},{name},cmd {name},{credential},a,b,0.0,{seconds},0\n" for i, (name, credential, seconds) in enumerate(steps)))
    write(os.path.join(d, "baseline.csv"), "seconds,utc,took_s," + ",".join(bootstrap.CONDITIONS) + "\n" + "".join(
        f"{t},u,1.0," + ",".join("1" if t >= first.get(k, 0) else "0" for k in bootstrap.CONDITIONS) + "\n" for t in (10.0, 100.0, 200.0, 300.0)))
    write(os.path.join(d, "workloads.csv"), "namespace,kind,name,images,desired,ready\n" + "".join(f"{ns},Deployment,{name},{image},1,1\n" for ns, name, image in workloads))
    write(os.path.join(d, "state.csv"), f"what,value\ntreatment,{treatment}\nclone_commit,{BOOT_SHA}\nnode_image_cached,yes\ntime_to_baseline_s,{ttb}\n")
    write(os.path.join(d, "result.json"), json.dumps(results.make("r", "bootstrap", treatment, "success", True, False, None, [{"action": f"cmd {n}", "ts": "t"} for n, _, _ in steps], 0, 0)))
    if one_time:
        write(os.path.join(d, "one-time.csv"), "command,note\n" + "c,n\n" * one_time)


class BootstrapTableTests(BootstrapTestCase):
    def three(self, pull_image="img:2"):
        shared = [("traefik", "traefik", "img:1"), ("app1-dev", "app1", "img:2")]
        boot_cell(self.tmp, "push", [("clone", "none", 2.0), ("install-tools", "none", 9.0), ("apps", "gh", 50.0)], {"https": 200.0}, shared, one_time=3)
        boot_cell(self.tmp, "pull-polling", [("clone", "none", 3.0), ("install-tools", "none", 8.0), ("root", "none", 400.0)], {}, [shared[0], ("app1-dev", "app1", pull_image), ("argocd", "server", "a:1")])
        boot_cell(self.tmp, "pull-webhook", [("clone", "none", 3.0), ("install-tools", "none", 8.0), ("webhook", "gh", 40.0)], {}, shared + [("argocd", "relay", "r:1")], ttb="")
        return cat(cell_tables.bootstrap_tables(self.tmp))

    def row(self, text, label):
        line = next(l for l in text.splitlines() if l.startswith(f"| {label} |"))
        return [c.strip() for c in line.strip("|").split("|")][1:]

    def test_steps_totals_conditions_and_workloads_of_the_three_treatments(self):
        text = self.three()
        self.assertIn("Generated by `experiments/cell_tables.py bootstrap`", text)
        self.assertEqual(self.row(text, "clone"), ["2.0", "3.0", "3.0"])
        self.assertEqual(self.row(text, "root"), ["-", "400.0", "-"])
        self.assertEqual(self.row(text, "apps"), ["50.0", "-", "-"])
        names = [l.split("|")[1].strip() for l in text.splitlines() if l.startswith("| ")]
        self.assertLess(names.index("install-tools"), names.index("root"))
        self.assertLess(names.index("root"), names.index("webhook"))
        self.assertEqual(self.row(text, "Commands"), ["3", "3", "3"])
        self.assertEqual(self.row(text, "Commands that need a GitHub login"), ["1", "0", "1"])
        self.assertEqual(self.row(text, "One-time steps, not run again"), ["3", "0", "0"])
        self.assertEqual(self.row(text, "Time to the baseline (s)"), ["300.0", "300.0", "not reached"])
        self.assertEqual(self.row(text, "of which installing the tools (s)"), ["9.0", "8.0", "8.0"])
        self.assertEqual(self.row(text, "https"), ["200.0", "10.0", "10.0"])
        self.assertIn("No workload outside `argocd` differs", text)

    def test_a_workload_that_differs_between_the_treatments_is_listed_and_argocd_is_not(self):
        text = self.three(pull_image="img:3")
        self.assertNotIn("No workload outside", text)
        self.assertEqual(self.row(text, "app1-dev"), ["Deployment", "app1", "img:2", "img:3", "img:2"])
        self.assertFalse([l for l in text.splitlines() if l.startswith("| argocd |")])

    def test_a_workload_that_a_treatment_does_not_have_is_absent_there(self):
        boot_cell(self.tmp, "push", [("clone", "none", 1.0)], {}, [("monitoring", "extra", "x:1")])
        boot_cell(self.tmp, "pull-polling", [("clone", "none", 1.0)], {}, [])
        text = cat(cell_tables.bootstrap_tables(self.tmp))
        self.assertEqual(self.row(text, "monitoring"), ["Deployment", "extra", "x:1", "absent"])

    def test_the_command_line_writes_the_table_of_a_directory_of_bootstrap_cells(self):
        self.three()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cell_tables.main(["bootstrap", self.tmp]), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "tables.md")))


class BootstrapRunTests(BootstrapTestCase):
    def evidence(self, scenario):
        sys.path.insert(0, ROOT)
        import importlib.util
        spec = importlib.util.spec_from_file_location("runner_main", os.path.join(ROOT, "run.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        write(os.path.join(self.tmp, "real.log"), "-- a step\n")
        sh = FakeSh()
        a = mod.parse(["--treatment", "pull-polling", "--scenario", scenario, "--github", "--evidence", self.tmp])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mod.evidence(a, self.tmp, sh), 0)
        return sh

    def test_a_bootstrap_has_no_event_tables_and_the_other_scenarios_keep_them(self):
        self.assertFalse(self.evidence("bootstrap").seen("events_tables.py"))
        self.assertTrue(self.evidence("bootstrap").seen("cell_tables.py", "run"))
        self.assertTrue(self.evidence("incremental-change").seen("events_tables.py"))

    def test_the_files_of_a_bootstrap_are_removed_before_the_next_run(self):
        src = cat(os.path.join(ROOT, "run.py"))
        stale = src.split("STALE = (", 1)[1].split(")", 1)[0]
        for name in ("steps.csv", "baseline.csv", "workloads.csv", "one-time.csv"):
            self.assertIn(f'"{name}"', stale)


DEFECTS = [
    ("two values that agree within the sum of the uncertainties differ", "cell_tables.py", "return \"within\" if abs(difference) <= u_a + u_b else \"differs\"", "return \"within\" if abs(difference) <= u_a else \"differs\""),
    ("a difference beyond the uncertainties is within", "cell_tables.py", "return \"within\" if abs(difference) <= u_a + u_b else \"differs\"", "return \"within\""),
    ("the known cause is given for a value that is within", "cell_tables.py", 'known_cause(t, name) if v == "differs" else "-"', 'known_cause(t, name)'),
    ("the hosted pipeline is not named as the cause", "cell_tables.py", '    ("*", "change_pushed->build_started"): HOSTED,\n', ""),
    ("the timers are named as the cause for every treatment", "cell_tables.py", 'return KNOWN_SPREAD.get((treatment, name)) or KNOWN_SPREAD.get(("*", name)) or "-"', 'return KNOWN_SPREAD.get(("pull-polling", name)) or KNOWN_SPREAD.get((treatment, name)) or KNOWN_SPREAD.get(("*", name)) or "-"'),
    ("a service that was not observed is reported kept", "cell_tables.py", 'None: "not observed"', 'None: "yes"'),
    ("the failed checks are counted as passed", "cell_tables.py", "return [len(rows), ok, len(rows) - ok]", "return [len(rows), len(rows), 0]"),
    ("an interval the earlier run did not measure is compared", "cell_tables.py", "            if name not in before:", "            if False:"),
    ("the table of the document is not compared", "matrix_tables.py", 'return block(text, BEGIN, END, "table")', "return table(load())"),
    ("the parameters of the document are not compared", "matrix_tables.py", 'return block(text, P_BEGIN, P_END, "parameters table")', "return parameters_table(load())"),
    ("the cells that are not run in the document are not compared", "matrix_tables.py", 'return block(text, N_BEGIN, N_END, "table of the cells that are not run")', "return not_run_table(load())"),
    ("the parameters table shows the value of another parameter", "matrix_tables.py", 'value = data["parameters"][name]', 'value = data["parameters"]["drift_window_seconds"]'),
    ("a cell that is not run is listed once for every scenario", "matrix_tables.py", 'for t in s.get("not_run", []):', 'for t in ["pull-webhook"]:'),
    ("the check does not say which table differs", "matrix_tables.py", "differs from experiments/matrix.json in: {', '.join(bad)}", "differs from experiments/matrix.json"),
    ("the check passes when only the parameters differ", "matrix_tables.py", 'bad = [k for k in want if have[k] != want[k]]', 'bad = [k for k in ("table", "not-run") if have[k] != want[k]]'),
    ("the write leaves the parameters as they were", "matrix_tables.py", '(("table", (BEGIN, END)), ("parameters", (P_BEGIN, P_END)), ("not-run", (N_BEGIN, N_END)))', '(("table", (BEGIN, END)), ("not-run", (N_BEGIN, N_END)))'),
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
    ("the overlay tag is read from the local checkout", "gitops.py", 'text = self.git("show", f"origin/{ref}:apps/{app}/overlays/{env}/kustomization.yaml")', 'text = open(os.path.join(self.dir, "apps", app, "overlays", env, "kustomization.yaml")).read()'),
    ("the gh calls are not retried", "gitops.py", "        for _ in range(4):\n            last = self.sh.run", "        for _ in range(1):\n            last = self.sh.run"),
    ("the run of another event is taken", "gitops.py", '"--event", "push", ', ""),
    ("a Deployment that is not Synced is converged", "observe.py", 's.get("sync", {}).get("status") == "Synced" and ', ""),
    ("an operation pending is converged", "observe.py", ' and app.get("operation") is None', ""),
    ("the wrong revision is converged", "observe.py", ' and s.get("sync", {}).get("revision") == revision', ""),
    ("the pods are not sorted", "observe.py", 'return ",".join(sorted(p["metadata"]["uid"] for p in items))', 'return ",".join(p["metadata"]["uid"] for p in items)'),
    ("the validation output names the absolute path of the evidence", "scenarios.py", 'ctx.events_py("validate", "events.jsonl", *(["--complete"] if complete else []), cwd=ctx.evid)', 'ctx.events_py("validate", ctx.events, *(["--complete"] if complete else []))'),
    ("the push collector is given a treatment", "drivers.py", '"--commit", change_sha, *ctx.base_args, "--env", ctx.env, "--app", "app1"', '"--commit", change_sha, *ctx.args, "--env", ctx.env, "--app", "app1"'),
    ("the pull collector is given a flag it does not know", "drivers.py", '"--since", ts_push, *ctx.args, "--env", ctx.env, "--app", "app1"', '"--sincee", ts_push, *ctx.args, "--env", ctx.env, "--app", "app1"'),
    ("the pull collector is not given a treatment", "drivers.py", '"--commit", change_sha, *ctx.args, "--env", ctx.env, "--workflow-run"', '"--commit", change_sha, *ctx.base_args, "--env", ctx.env, "--workflow-run"'),
    ("the pre-flight failure does not stop the run", "scenarios.py", '    if ctx.failed:\n        raise Refused("pre-flight failed: nothing was changed")', "    if False:\n        raise Refused"),
    ("the observation of the treatment is never started", "scenarios.py", "    drv.begin(ctx, **kw)\n", ""),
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
    ("a cluster that is left is not noticed", "scenarios.py", 'ctx.check(f"no KIND cluster {ctx.cluster} is left", lambda: drv.no_clusters(ctx))', 'ctx.check(f"no KIND cluster {ctx.cluster} is left", True)'),
    ("a kept cluster is looked for", "scenarios.py", "    if not ctx.keep:\n        ctx.check(f\"no KIND cluster", "    if True:\n        ctx.check(f\"no KIND cluster"),
    ("the cluster is not removed at the end", "scenarios.py", "    drv.down(ctx)\n    drv.post_checks(ctx)", "    drv.post_checks(ctx)"),
    ("the push apply does not verify the registry", "drivers.py", '"--rollout-timeout", "240", "--verify-registry"]', '"--rollout-timeout", "240"]'),
    ("the push apply runs outside the clone", "drivers.py", "                         cwd=work.dir, timeout=900)", "                         timeout=900)"),
    ("the kubeconfig is published before the baseline", "drivers.py", '        rc = self.logged(ctx, "apply-baseline"', '        self.logged(ctx, "publish0", ["bash", "runner/publish-kubeconfigs.sh", "--src-dir", ctx.kube_dir, "dev"])\n        rc = self.logged(ctx, "apply-baseline"'),
    ("the push abort leaves the kubeconfig published", "drivers.py", "    def abort(self, ctx):\n        self.unpause_node(ctx)\n        self.unpublish(ctx)\n        self.teardown_cluster(ctx)", "    def abort(self, ctx):\n        self.unpause_node(ctx)\n        self.teardown_cluster(ctx)"),
    ("the webhook does not wait for the name of the tunnel", "drivers.py", 'env={"DETECTION_DNS_WAIT": "720"}, ', ""),
    ("the polling variant is recorded as the webhook", "drivers.py", '"argocd/set-detection.sh", "poll", ctx.env]', '"argocd/set-detection.sh", "webhook", ctx.env]'),
    ("the recorded variant is not compared", "drivers.py", 'status.get("recorded_variant") == self.variant and status.get("consistent") is True', "True"),
    ("the pull abort leaves the webhook", "drivers.py", "        self.abort_promotion(ctx)\n        self.remove_hooks(ctx)\n        self.teardown_cluster(ctx)", "        self.abort_promotion(ctx)\n        self.teardown_cluster(ctx)"),
    ("the watch is not stopped", "drivers.py", "    def stop_watch(self):\n        if self.watch is not None:\n            self.watch.stop()", "    def stop_watch(self):\n        if self.watch is not None:\n            pass"),
    ("the watch ignores the explicit kubeconfig", "drivers.py", '"watch", "--kubeconfig", ctx.kubeconfig,', '"watch", "--kubeconfig", "/nonexistent",'),
    ("an operation that is running is a success", "drivers.py", '{"Succeeded": "success", "Failed": "failure", "Error": "failure"}', '{"Succeeded": "success", "Running": "success", "Failed": "failure", "Error": "failure"}'),
    ("the scripts run with the tools of the user", "drivers.py", 'return {"PATH": f"{repo}/.tools/bin:{os.environ.get(\'PATH\', \'\')}", "KIND_KUBECONFIG_DIR": ctx.kube_dir}', 'return {"PATH": os.environ.get("PATH", "")}'),
    ("the cluster is kept without --keep", "drivers.py", "        if ctx.keep:\n            ctx.out", "        if True:\n            ctx.out"),
    ("the runner name is not redacted", "drivers.py", 'f.write(re.sub(r"(Runner name: \')[^\']*(\')", r"\\1<redacted>\\2", text))', "f.write(text)"),
    ("the runner runs without --github", "run.py", "    if not a.github:", "    if False:"),
    ("a leak of the user name is not found", "run.py", "            if any(x.encode() in data for x in needles if x):", "            if False:"),
    ("the checksums leave a file out", "run.py", '            if n != "SHA256SUMS":\n                with open(p, "rb") as h:', '            if n != "SHA256SUMS" and not n.endswith(".dat"):\n                with open(p, "rb") as h:'),
    # spec 013b, part 2
    ("a rollout is complete without its counts", "sampler.py", 'return row["observed"] >= row["generation"] and all(row[k] == n for k in ("status_replicas", "ready", "available", "updated"))', "return True"),
    ("a generation that is not observed is a complete rollout", "sampler.py", 'return row["observed"] >= row["generation"] and all(', "return all("),
    ("the baseline ignores the image", "sampler.py", ' and row["tag"] == baseline["tag"] and is_complete(row)', " and is_complete(row)"),
    ("the baseline ignores the replicas", "sampler.py", 'row["replicas"] == baseline["replicas"] and row["tag"]', 'row["tag"]'),
    ("a drift held without a sign", "sampler.py", "            return True\n    return False\n\n\ndef service_kept", "            return True\n    return True\n\n\ndef service_kept"),
    ("a new generation is not a hold", "sampler.py", 'if r["generation"] != baseline["generation"] or r["uid"] != baseline["uid"]:', "if False:"),
    ("another uid is not a hold", "sampler.py", ' or r["uid"] != baseline["uid"]:', ":"),
    ("an absent Deployment is a kept service", "sampler.py", 'if any(r["state"] != "error" and not r["available"] for r in rows):', 'if any(r["state"] == "present" and not r["available"] for r in rows):'),
    ("an unreadable row is a lost service", "sampler.py", 'if any(r["state"] != "error" and not r["available"] for r in rows):', 'if any(not r["available"] for r in rows):'),
    ("an unreadable row does not make the service unobserved", "sampler.py", 'return None if any(r["state"] == "error" for r in rows) else True', "return True"),
    ("the sampler sleeps a whole second after a slow call", "sampler.py", "ctx.clock.sleep(max(0.0, 1.0 - (ctx.clock.now() - started)))", "ctx.clock.sleep(1.0)"),
    ("the sampler never gives up", "sampler.py", "if ctx.clock.now() - t0 >= limit:", "if ctx.clock.now() - t0 >= limit * 1000:"),
    ("the first sample is not checked for a hold", "sampler.py", "if len(rows) == 1 and not took_hold(rows, base):", "if False:"),
    ("an answer of NotFound is an error", "sampler.py", "row = absent_row() if NOT_FOUND in r.err else error_row()", "row = error_row()"),
    ("any failure is an absent Deployment", "sampler.py", "row = absent_row() if NOT_FOUND in r.err else error_row()", "row = absent_row()"),
    ("a missing count is an error", "sampler.py", 'status.get("readyReplicas", 0)', 'status["readyReplicas"]'),
    ("a baseline that is not ready is accepted", "sampler.py", "    if not is_complete(row):\n        raise Refused", "    if False:\n        raise Refused"),
    ("every phase writes a header", "sampler.py", "new = not os.path.isfile(path)", "new = True"),
    ("the time of a sample is not since the injection", "sampler.py", 'row["seconds"] = round(ctx.clock.now() - t0, 3)', 'row["seconds"] = round(ctx.clock.now(), 3)'),
    ("the dispatch is retried", "gitops.py", '        r = self.sh.run(["gh", "workflow", "run", workflow, "--repo", self.repo, "--ref", ref, *fields], env=self.env, timeout=120)\n        if r.rc != 0:\n            raise RuntimeError(f"gh workflow run {workflow} failed: {r.err.strip()[:200]}")', '        self.call("workflow", "run", workflow, "--repo", self.repo, "--ref", ref, *fields)'),
    ("a failed dispatch is not noticed", "gitops.py", "        if r.rc != 0:\n            raise RuntimeError(f\"gh workflow run", "        if False:\n            raise RuntimeError(f\"gh workflow run"),
    ("the dispatched run may be an earlier one", "gitops.py", 'select(.databaseId > {int(above)})', "select(.databaseId > 0)"),
    ("the dispatched run is one of the event push", "gitops.py", '"--event", "workflow_dispatch", "--limit", "10"', '"--event", "push", "--limit", "10"'),
    ("the highest dispatched run is taken", "gitops.py", "| min // empty", "| max // empty"),
    ("the history of the tags repeats a tag", "gitops.py", "            if m and m.group(1) not in tags:", "            if m:"),
    ("the history of the tags is the oldest first", "gitops.py", '"--format=%H", "origin/main", "--", path', '"--format=%H", "--reverse", "origin/main", "--", path'),
    ("the push bring-up publishes the kubeconfig", "drivers.py", '        ctx.check("the pinned Gateway API CRDs are applied", rc == 0)\n\n    def deploy_baseline', '        ctx.check("the pinned Gateway API CRDs are applied", rc == 0)\n        self.connect(ctx)\n\n    def deploy_baseline'),
    ("the dispatch is not compared with the run before", "drivers.py", "above = self.gh.latest_run_id(self.workflow)", "above = 0"),
    ("the dispatch is made on another ref", "drivers.py", 'self.gh.dispatch(self.workflow, "main")', 'self.gh.dispatch(self.workflow, "HEAD")'),
    ("a dispatch without a run is not a failed check", "drivers.py", 'ctx.check(f"the dispatch of {self.workflow} on main started a run", run_id is not None)', 'ctx.check(f"the dispatch of {self.workflow} on main started a run", True)'),
    ("a dispatch without a run is not an error", "drivers.py", '        if run_id is None:\n            raise RuntimeError("the dispatch started no run")', '        if False:\n            raise RuntimeError("the dispatch started no run")'),
    ("the push collector of a first deploy reads one application", "drivers.py", '        apps = [x for a in self.apps for x in ("--app", a)]\n        r = ctx.sh.run([sys.executable, pe,', '        apps = ["--app", "app1"]\n        r = ctx.sh.run([sys.executable, pe,'),
    ("the push collector of a first deploy reads a push run", "drivers.py", '"--workflow-run", str(run_id), "--event", "workflow_dispatch"], timeout=300)\n        ctx.out(r.out.strip())\n        ctx.check("push_events.py reads build_started', '"--workflow-run", str(run_id), "--event", "push"], timeout=300)\n        ctx.out(r.out.strip())\n        ctx.check("push_events.py reads build_started'),
    ("the push collector of a first deploy does not expect the baseline image", "drivers.py", '*apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\', ctx.env)}")\n        ctx.check("events.py cluster: every rollout is complete and app1 runs the baseline image, ready', '*apps)\n        ctx.check("events.py cluster: every rollout is complete and app1 runs the baseline image, ready'),
    ("the push collector of a drift reads every application", "drivers.py", '"--commit", work.origin_main(), *ctx.base_args, "--env", ctx.env, "--app", app,', '"--commit", work.origin_main(), *ctx.base_args, "--env", ctx.env, "--app", "app1", "--app", "app2",'),
    ("a push drift without a run reads one", "drivers.py", '        if run_id is None:\n            return "none"\n        pe =', '        if False:\n            return "none"\n        pe ='),
    ("the push report ignores the conclusion", "drivers.py", '        return "success" if conclusion == "success" else "failure"\n', '        return "success"\n'),
    ("a run that does not exist is a failure", "drivers.py", '        if conclusion is None:\n            return "none"', "        if False:\n            return \"none\""),
    ("the pull bring-up starts the root application", "drivers.py", '            raise Refused("the cluster, ArgoCD or the fixture failed")\n\n    root_revision', '            raise Refused("the cluster, ArgoCD or the fixture failed")\n        self.root(ctx)\n\n    root_revision'),
    ("the pull first deploy does not start the root application", "drivers.py", '        if self.root(ctx) != 0:\n            raise RuntimeError("the root application did not converge")\n        self.detection(ctx)\n        return None', '        self.detection(ctx)\n        return None'),
    ("a root application that did not converge is not an error in a first deploy", "drivers.py", '        if self.root(ctx) != 0:\n            raise RuntimeError("the root application did not converge")\n        self.detection(ctx)\n        return None', '        self.root(ctx)\n        self.detection(ctx)\n        return None'),
    ("a treatment can correct a drift by hand without saying how", "drivers.py", 'raise NoManualCorrection(f"the treatment {self.treatment} has no action that corrects a drift by hand")', "return None"),
    ("the watch of a first deploy waits for Applications that do not exist", "drivers.py", "        if not existing:\n            ctx.clock.sleep(5)\n            return\n", ""),
    ("the pull first deploy reads Applications that existed before", "drivers.py", '"--since", ts_action, "--created", *ctx.args, "--env", ctx.env, *apps]', '"--since", ts_action, *ctx.args, "--env", ctx.env, *apps]'),
    ("the pull first deploy reads one application", "drivers.py", '        apps = [x for a in self.apps for x in ("--app", a)]\n\n        def cluster():', '        apps = ["--app", "app1"]\n\n        def cluster():'),
    ("the pull first deploy does not expect the baseline image", "drivers.py", '*apps, "--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\', ctx.env)}").rc == 0\n        ctx.check("every rollout', '*apps).rc == 0\n        ctx.check("every rollout'),
    ("the pull first deploy accepts any revision", "drivers.py", "all(observe.converged(observe.application(ctx, ctx.app_name(a)), revision) for a in self.apps)", "all(True for a in self.apps)"),
    ("the pull drift is read for another application", "drivers.py", '"--since", ts_injected, "--app", app, *ctx.args, "--env", ctx.env]', '"--since", ts_injected, "--app", "app2", *ctx.args, "--env", ctx.env]'),
    ("a drift that ArgoCD did not notice is a failed check", "drivers.py", '        if r.rc == 3:\n            ctx.out("note: the watch reports no sign of the drift: ArgoCD did not notice it")\n            return "none"', '        if False:\n            return "none"'),
    ("a drift reported but not corrected is a success", "drivers.py", 'return "none" if r.rc != 0 or "no sync operation" in r.out else "success"', 'return "success"'),
    ("the watch is not stopped when the drift is collected", "drivers.py", "        ctx.clock.sleep(5)\n        self.stop_watch()\n        with open(ctx.path(\"applications-after.json\"), \"w\") as f:\n            json.dump(self._without_managed(observe.application(ctx, ctx.app_name(app))), f, indent=2)", "        ctx.clock.sleep(5)\n        with open(ctx.path(\"applications-after.json\"), \"w\") as f:\n            json.dump(self._without_managed(observe.application(ctx, ctx.app_name(app))), f, indent=2)"),
    ("the pull delivery is not awaited", "drivers.py", 'lambda: observe.converged(observe.application(ctx, ctx.app_name("app1")), revision)', "lambda: True"),
    ("the first deploy observes Applications that do not exist yet", "scenarios.py", 'observe_start(ctx, drv, what="the first deploy", existing=False)', 'observe_start(ctx, drv, what="the first deploy")'),
    ("the first deploy starts from the baseline", "scenarios.py", "start(ctx, drv, work, baseline=False)", "start(ctx, drv, work)"),
    ("the manual action of a first deploy is recorded after the request", "scenarios.py", "    ts_action = ctx.clock.utc_ms()\n    run_id = drv.first_deploy(ctx, work, revision)", "    run_id = drv.first_deploy(ctx, work, revision)\n    ts_action = ctx.clock.utc_ms()"),
    ("a first deploy may commit", "scenarios.py", 'ctx.check("main is where it was: the first deploy commits nothing", lambda: work.commits_since(base_sha) == 0)', 'ctx.check("main is where it was: the first deploy commits nothing", True)'),
    ("a first deploy may build", "scenarios.py", 'all(i["state"] == "reused" for i in all_images(ctx, "run-first-deploy"))', "True"),
    ("a first deploy has no manual action in its result", "scenarios.py", 'reached, False, None, [{"action": drv.manual_action, "ts": ts_action}], files, lines)', "reached, False, None, [], files, lines)"),
    ("a first deploy keeps a service", "scenarios.py", 'reached, False, None, [{"action": drv.manual_action', 'reached, False, True, [{"action": drv.manual_action'),
    ("the injection is not made", "scenarios.py", "    r = ctx.kubectl(*command)\n", '    r = ctx.kubectl("-n", f"{APP}-dev", "get", "deployment", APP)\n'),
    ("the drift window is shorter", "scenarios.py", "DRIFT_WINDOW = 240", "DRIFT_WINDOW = 24"),
    ("the manual action is made before the window is over", "scenarios.py", "sampler.sample_until(ctx, APP, base, t0, DRIFT_WINDOW, rows)", "sampler.sample_until(ctx, APP, base, t0, 5, rows)"),
    ("the correction after the manual action is not sampled", "scenarios.py", "corrected = sampler.sample_until(ctx, APP, base, t0, (ctx.clock.now() - t0) + DRIFT_LIMIT, rows)", "corrected = rows[-1]"),
    ("a treatment with no action to correct a drift fails the cell", "scenarios.py", "        except NoManualCorrection as x:", "        except ZeroDivisionError as x:"),
    ("the finding is not in the notes", "scenarios.py", "manual, 0, 0, [finding] if finding else [])", "manual, 0, 0, [])"),
    ("an uncorrected drift is called unchanged", "scenarios.py", "ctx.treatment, reported, reached, reached, sampler.service_kept(rows)", "ctx.treatment, reported, reached, True, sampler.service_kept(rows)"),
    ("the service is always kept", "scenarios.py", "reached, reached, sampler.service_kept(rows), manual, 0, 0", "reached, reached, True, manual, 0, 0"),
    ("a drift that was not corrected needs a complete chain", "scenarios.py", "validate_events(ctx, complete=corrected is not None)", "validate_events(ctx, complete=True)"),
    ("the drift commits to Git", "scenarios.py", '    ctx.host_row("after-drift")', '    work.commit_change(APP, ctx.run_id, CHANGE_MESSAGE)\n    ctx.host_row("after-drift")'),
    ("a drift that did not take hold goes on", "scenarios.py", "        raise RuntimeError(str(x))\n", "        pass\n"),
    ("the run of the manual action need not succeed", "scenarios.py", 'ctx.check("the run of the manual action ended with the conclusion success", conclusion == "success")', 'ctx.check("the run of the manual action ended with the conclusion success", True)'),
    ("the manual action may build", "scenarios.py", 'all(i["state"] == "reused" for i in all_images(ctx, "run-manual-action"))', "True"),
    ("the rollback does not wait for the change to be delivered", "scenarios.py", "    drv.await_delivered(ctx, work, work.origin_main(), new_tag)\n", ""),
    ("the rollback measures the change and not the revert", "scenarios.py", 'emit(ctx, "change_pushed", ts_revert, {"commit": revert_sha})', 'emit(ctx, "change_pushed", ts_revert, {"commit": change_sha})'),
    ("the rollback collects against the changed tag", "scenarios.py", "drv.collect(ctx, work, revert_sha, run_id, ts_revert, base_tag)", "drv.collect(ctx, work, revert_sha, run_id, ts_revert, new_tag)"),
    ("the rollback does not name its steps", "scenarios.py", '["steps to roll back: 1 (the revert of the change)"])', "[])"),
    ("a change that is not delivered goes on to the revert", "scenarios.py", '    if ctx.failed:\n        raise RuntimeError("the change was not delivered: there is nothing to roll back")', "    if False:\n        raise RuntimeError(\"x\")"),
    ("the samples of an earlier run are kept", "run.py", '"settings-after.json", "samples.csv", ', '"settings-after.json", '),
    ("the baseline image of a drift is the first one seen", "plot_samples.py", "present = [r for r in rows if r[\"state\"] == \"present\"]\n    if not present:\n        return \"\"\n    return present[0 if scenario in FAULTS else -1][\"tag\"]", "present = [r for r in rows if r[\"state\"] == \"present\"]\n    if not present:\n        return \"\"\n    return present[0][\"tag\"]"),
    ("the bands ignore a Deployment that is gone", "plot_samples.py", '"deployment absent" if r["state"] == "absent" else', 'None if r["state"] == "absent" else'),
    ("the marks are in absolute seconds", "plot_samples.py", 'round(seconds_of(e["ts"]) - t0, 3)', 'round(seconds_of(e["ts"]), 3)'),
    ("a figure without samples is drawn", "plot_samples.py", '    if not rows:\n        raise ValueError("a run without samples cannot be drawn")', "    if False:\n        raise ValueError(\"x\")"),
    ("the y axis is too short", "plot_samples.py", "top = max([v for pts in series.values() for _, v in pts] + [1])", "top = 1"),
    ("the seconds of the samples are not numbers", "plot_samples.py", 'row["seconds"] = float(r["seconds"])', 'row["seconds"] = r["seconds"]'),
    ("the baseline of the samples is the first image seen", "cell_tables.py", "base = plot_samples.baseline_tag(rows, scenario)", 'base = rows[0]["tag"]'),
    ("the cells are ordered by treatment and not by scenario", "cell_tables.py", "cells = [(s, t) for s in SCENARIO_ORDER for t in TREATMENTS if", "cells = [(t_s[1], t_s[0]) for t_s in [(s, t) for t in TREATMENTS for s in SCENARIO_ORDER] if"),
    ("an interval a treatment lacks is shown as zero", "cell_tables.py", 'if name in by[t] else "-" for t', 'if name in by[t] else "0.0" for t'),
    ("the unreadable rows are counted as absent ones", "cell_tables.py", 'sum(1 for r in rows if r["state"] == "error")]', 'sum(1 for r in rows if r["state"] == "absent")]'),
    ("the peak of the replicas is the last number", "cell_tables.py", "max(wanted) if wanted else 0", "wanted[-1] if wanted else 0"),
    ("the checks of a cell are those of the push cell", "cell_tables.py", 'checks_row(cell(s, t, "checks.tsv"))', 'checks_row(cell(s, "push", "checks.tsv"))'),
    ("the intervals of a scenario are those of its first treatment", "cell_tables.py", 'by = {t: intervals(cell(s, t, "intervals.csv")) for t in present}', 'by = {t: intervals(cell(s, present[0], "intervals.csv")) for t in present}'),
    ("the run of the manual action is waited for before the Deployment is sampled again", "scenarios.py", "            corrected = sampler.sample_until(ctx, APP, base, t0, (ctx.clock.now() - t0) + DRIFT_LIMIT, rows)\n            ctx.check(f\"the Deployment is the baseline again", "            gh.wait_run(drv.end_correction(ctx, work, handle))\n            corrected = sampler.sample_until(ctx, APP, base, t0, (ctx.clock.now() - t0) + DRIFT_LIMIT, rows)\n            ctx.check(f\"the Deployment is the baseline again"),
    ("the gap of the samples is not checked", "scenarios.py", "lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)", "True)"),
    ("a gap of any size is accepted", "scenarios.py", "lambda: sampler.max_gap(rows) <= sampler.MAX_GAP)", "lambda: sampler.max_gap(rows) <= sampler.MAX_GAP * 100)"),
    ("the largest gap is the first one", "sampler.py", 'return max([b["seconds"] - a["seconds"] for a, b in zip(rows, rows[1:])] + [0.0])', 'return (rows[1]["seconds"] - rows[0]["seconds"]) if len(rows) > 1 else 0.0'),
    ("the gap is the whole span of the rows", "sampler.py", 'return max([b["seconds"] - a["seconds"] for a, b in zip(rows, rows[1:])] + [0.0])', 'return (rows[-1]["seconds"] - rows[0]["seconds"]) if len(rows) > 1 else 0.0'),
    ("the push correction looks for its run when it starts it", "drivers.py", '        self.gh.dispatch(self.workflow, "main")\n        return above', '        self.gh.dispatch(self.workflow, "main")\n        self.gh.find_dispatched(self.workflow, above)\n        return above'),
    ("the push correction is dispatched twice", "drivers.py", '        self.gh.dispatch(self.workflow, "main")\n        return above', '        self.gh.dispatch(self.workflow, "main")\n        self.gh.dispatch(self.workflow, "main")\n        return above'),
    ("the run of the push correction may be an earlier one", "drivers.py", "run_id = self.gh.find_dispatched(self.workflow, above)\n        ctx.check(f\"the dispatch of {self.workflow} on main started a run\", run_id is not None)\n        if run_id is None:\n            raise RuntimeError(\"the dispatch started no run\")\n        return run_id\n\n    def dispatch", "run_id = self.gh.find_dispatched(self.workflow, 0)\n        ctx.check(f\"the dispatch of {self.workflow} on main started a run\", run_id is not None)\n        if run_id is None:\n            raise RuntimeError(\"the dispatch started no run\")\n        return run_id\n\n    def dispatch"),
    ("the push correction loses the id before the dispatch", "drivers.py", '        self.gh.dispatch(self.workflow, "main")\n        return above', '        self.gh.dispatch(self.workflow, "main")\n        return None'),
    ("the run of the manual action is the handle itself", "scenarios.py", "            run_id = drv.end_correction(ctx, work, handle)\n", "            run_id = handle\n"),
    ("the ticks of a short run are whole seconds", "plot_samples.py", "decimals = 0 if x_max - x_min >= 10 else 1", "decimals = 0"),
    ("the ticks do not reach the end of the run", "plot_samples.py", "for k in range(n + 1)]", "for k in range(n)]"),
    ("a service that was not observed is labelled kept", "plot_samples.py", '{True: "yes", False: "no", None: "not observed"}[res["service_kept"]]', '{True: "yes", False: "no", None: "yes"}[res["service_kept"]]'),
    ('the defect ends the process when the log level is not debug', 'gitops.py', 'if os.environ.get("LOG_LEVEL") == "debug":', 'if os.environ.get("LOG_LEVEL") != "debug":'),
    ('the defect is keyed on the cluster and not on the log level', 'gitops.py', 'if os.environ.get("LOG_LEVEL") == "debug":', 'if os.environ.get("KUBERNETES_SERVICE_HOST"):'),
    ('the defect is inserted below the first constant', 'gitops.py', 'lines[at:at] = [DEFECT]', 'lines[at + 1:at + 1] = [DEFECT]'),
    ('a module without a place for the defect is not refused', 'gitops.py', 'if line.startswith(DEFECT_ANCHOR)), None)', 'if line.startswith(DEFECT_ANCHOR)), 0)'),
    ('the bad release of every run is the same tree', 'gitops.py', 'the source change of the run {run_id} (reverted', 'the source change of the run (reverted'),
    ('the invalid line is inserted above the image', 'gitops.py', 'lines.insert(at + 1, INVALID_LINE)', 'lines.insert(at, INVALID_LINE)'),
    ('the policy of the invalid line is a valid one', 'gitops.py', 'INVALID_LINE = "        imagePullPolicy: Sometimes\\n"', 'INVALID_LINE = "        imagePullPolicy: Always\\n"'),
    ('the status of a run is read by watching it', 'gitops.py', '"run", "view", str(run_id), "--repo", self.repo, "--json", "status,conclusion"', '"run", "watch", str(run_id), "--repo", self.repo, "--json", "status,conclusion"'),
    ('the status of a run has no conclusion', 'gitops.py', '        return status, conclusion\n', '        return status, ""\n'),
    ('a rollout that completed is stuck', 'sampler.py', 'return bool(named) and not any(is_complete(r) for r in named)', 'return bool(named)'),
    ('a Deployment that never named the new image is stuck', 'sampler.py', 'named = [r for r in rows if r["state"] == "present" and r["tag"] == new_tag]', 'named = [r for r in rows if r["state"] == "present"]'),
    ('the baseline held ignores the uid', 'sampler.py', 'r["uid"] == base["uid"] and r["generation"] == base["generation"]', 'r["generation"] == base["generation"]'),
    ('the baseline held ignores the generation', 'sampler.py', 'and r["generation"] == base["generation"] and r["tag"] == base["tag"] and r["replicas"] == base["replicas"]', 'and r["tag"] == base["tag"] and r["replicas"] == base["replicas"]'),
    ('the baseline held ignores the image', 'sampler.py', 'and r["tag"] == base["tag"] and r["replicas"] == base["replicas"]\n                              for r in rows)', 'and r["replicas"] == base["replicas"]\n                              for r in rows)'),
    ('the baseline held ignores the replicas', 'sampler.py', 'and r["tag"] == base["tag"] and r["replicas"] == base["replicas"]\n                              for r in rows)', 'and r["tag"] == base["tag"]\n                              for r in rows)'),
    ('no sample at all holds the baseline', 'sampler.py', 'return bool(rows) and all(', 'return all('),
    ('the window ends at the first sample', 'sampler.py', '        if ctx.clock.now() - t0 >= window:', '        if ctx.clock.now() - t0 >= 0:'),
    ('the stop of the window is ignored', 'sampler.py', '        if stop is not None and stop(row):', '        if False and stop(row):'),
    ('the window sleeps a whole second whatever the stop took', 'sampler.py', '        if stop is not None and stop(row):\n            return row\n        if ctx.clock.now() - t0 >= window:\n            return None\n        ctx.clock.sleep(max(0.0, 1.0 - (ctx.clock.now() - started)))', '        if stop is not None and stop(row):\n            return row\n        if ctx.clock.now() - t0 >= window:\n            return None\n        ctx.clock.sleep(1.0)'),
    ('a status write is a change of the object', 'observe.py', 'version = f"generation {meta[\'generation\']}" if "generation" in meta else f"resourceVersion {meta[\'resourceVersion\']}"', 'version = f"resourceVersion {meta[\'resourceVersion\']}"'),
    ('the snapshot has no uid', 'observe.py', '{"uid": meta["uid"], "version": version}', '{"uid": "", "version": version}'),
    ('a kind the cluster does not have is an error', 'observe.py', '            if NO_KIND in r.err:\n                continue', '            if False:\n                continue'),
    ('every failure of kubectl is a kind the cluster does not have', 'observe.py', '            if NO_KIND in r.err:', '            if True:'),
    ('an object that is gone is no change', 'observe.py', 'for k in set(before) | set(after) if', 'for k in set(before) & set(after) if'),
    ('the node is derived without the loopback rule', 'drivers.py', '        loopback_kubeconfig(ctx.kubeconfig)\n        with open(ctx.kubeconfig) as f:', '        with open(ctx.kubeconfig) as f:'),
    ('any cluster name gives a node', 'drivers.py', 'kind-((?:dev|qa|prod)-cluster)', 'kind-([\\\\w-]*-cluster)'),
    ("the published port is not compared with the kubeconfig's", 'drivers.py', 'any(l not in (f"127.0.0.1:{port}", f"[::1]:{port}") for l in lines)', 'False'),
    ('a public port is accepted', 'drivers.py', 'f"[::1]:{port}")', 'f"[::1]:{port}", f"0.0.0.0:{port}")'),
    ('a container that publishes no port is paused', 'drivers.py', '        if not lines or any(', '        if any('),
    ('a pause that failed is no error', 'drivers.py', '        if r.rc != 0:\n            raise RuntimeError(f"docker pause', '        if False:\n            raise RuntimeError(f"docker pause'),
    ('the resume accepts any container that is the node of the kubeconfig or not an experiment node', 'drivers.py', '        if not NODE.match(container) or (os.path.isfile(ctx.kubeconfig) and container != self.node_container(ctx)):', '        if not NODE.match(container) and (os.path.isfile(ctx.kubeconfig) and container != self.node_container(ctx)):'),
    ('the resume accepts the node of another cluster', 'drivers.py', '(os.path.isfile(ctx.kubeconfig) and container != self.node_container(ctx))', 'False'),
    ('a container that is not paused is an error to resume', 'drivers.py', 'if r.rc != 0 and "is not paused" not in r.err:', 'if r.rc != 0:'),
    ('every failure of the unpause is ignored', 'drivers.py', 'if r.rc != 0 and "is not paused" not in r.err:', 'if False:'),
    ('the API is always ready', 'drivers.py', 'return ctx.kubectl("get", "--raw", "/readyz", timeout=60).rc == 0', 'return True'),
    ('the abort of the push driver does not unpause the node', 'drivers.py', '    def abort(self, ctx):\n        self.unpause_node(ctx)\n        self.unpublish(ctx)', '    def abort(self, ctx):\n        self.unpublish(ctx)'),
    ('the abort of the pull driver does not unpause the node', 'drivers.py', '        self.unpause_node(ctx)\n        self.stop_watch()\n        self.abort_promotion(ctx)\n        self.remove_hooks(ctx)', '        self.stop_watch()\n        self.abort_promotion(ctx)\n        self.remove_hooks(ctx)'),
    ('the abort of a driver unpauses after the cluster is gone', 'drivers.py', '        self.unpause_node(ctx)\n        self.unpublish(ctx)\n        self.teardown_cluster(ctx)', '        self.unpublish(ctx)\n        self.teardown_cluster(ctx)\n        self.unpause_node(ctx)'),
    ('a refusal of the unpause stops the abort', 'drivers.py', '        except (Refused, RuntimeError) as x:', '        except RuntimeError as x:'),
    ('the push delivery waits for the end of the job', 'drivers.py', 'job["status"] in ("in_progress", "completed")', 'job["status"] == "completed"'),
    ('the push delivery is polled every twenty seconds', 'drivers.py', '            ctx.clock.sleep(2)', '            ctx.clock.sleep(20)'),
    ('a job that was skipped is a delivery', 'drivers.py', 'job.get("conclusion") in ("skipped", "cancelled")', 'job.get("conclusion") in ("skipped-never",)'),
    ('the push delivery has no limit', 'drivers.py', 'if ctx.clock.now() - t0 >= DELIVERY_LIMIT:\n                raise RuntimeError(f"the job', 'if ctx.clock.now() - t0 >= DELIVERY_LIMIT * 100:\n                raise RuntimeError(f"the job'),
    ('the pull delivery is the first record of the watch', 'drivers.py', 'while not any(r.get("app") == ctx.app_name("app1") and argocd_events.names(r, revision) for r in read_jsonl(self.watchf)):', 'while not read_jsonl(self.watchf):'),
    ('the pull delivery follows the commit and not the tag commit', 'drivers.py', '                    revision = head\n', '                    revision = change_sha\n'),
    ('the pull delivery takes any head of main for the tag commit', 'drivers.py', '.startswith(message):', '!= "":'),
    ('the events of a fault are collected without --allow-failed', 'drivers.py', '"--app", "app1", "--allow-failed"], timeout=300)', '"--app", "app1"], timeout=300)'),
    ('the fault is read for the commit and not for the tag commit', 'drivers.py', '"fault", "--watch", self.watchf, "--revision", revision,', '"fault", "--watch", self.watchf, "--revision", change_sha,'),
    ('a fault that was found is reported as a success', 'drivers.py', '        if r.rc == 0:\n            return "failure"\n        if r.rc != 3:', '        if r.rc == 0:\n            return "success"\n        if r.rc != 3:'),
    ('a watch without a signal reports success whatever the operation', 'drivers.py', '        ctx.out("note: the watch shows no failed operation, no retry and no Degraded health: the treatment reports no fault")\n        return self.reported(ctx, conclusion)', '        ctx.out("note: the watch shows no failed operation, no retry and no Degraded health: the treatment reports no fault")\n        return "success"'),
    ('the gaps of the watch are not checked in a fault', 'drivers.py', 'ctx.check("the watch has no gap outside the pause of the node", lambda: not gaps_outside(read_jsonl(self.watchf), gaps))', 'ctx.check("the watch has no gap outside the pause of the node", True)'),
    ('the tag commit of a fault need not be the head of main', 'drivers.py', 'bool(revision) and work.origin_main() == revision)\n            if not revision:\n                raise Refused("no tag commit: ArgoCD has nothing to follow")\n        else:', 'bool(revision))\n            if not revision:\n                raise Refused("no tag commit: ArgoCD has nothing to follow")\n        else:'),
    ('a failed run is read as one that succeeded', 'drivers.py', '*(["--failed"] if failed else [])', '*[]'),
    ('the event of the run is not passed to the collector', 'drivers.py', '"--workflow-run", str(run_id), "--event", event, *more]', '"--workflow-run", str(run_id), *more]'),
    ('a failed run needs no fault to read', 'drivers.py', 'ctx.check("push_events.py fault reads the end of the first step that failed: fault_reported", r.rc == 0)', 'ctx.check("push_events.py fault reads the end of the first step that failed: fault_reported", True)'),
    ('a run that did not fail may have any exit of the fault reader', 'drivers.py', 'ctx.check("push_events.py fault finds nothing to report in a run that did not fail (exit 3)", False)', 'ctx.check("push_events.py fault finds nothing to report in a run that did not fail (exit 3)", True)'),
    ('the push reports a failure whatever the run said', 'drivers.py', '            ctx.out("note: the run did not fail: the workflow reports no fault")\n        else:\n            ctx.check("push_events.py fault finds nothing to report in a run that did not fail (exit 3)", False)\n        return self.reported(ctx, conclusion)', '            ctx.out("note: the run did not fail: the workflow reports no fault")\n        else:\n            ctx.check("push_events.py fault finds nothing to report in a run that did not fail (exit 3)", False)\n        return "failure"'),
    ('the retry reads another event of the dispatched run', 'drivers.py', '"workflow_dispatch", "--events", "apply_finished")', '"workflow_dispatch", "--events", "ready")'),
    ('the retry does not name the new image', 'drivers.py', 'f"ghcr.io/triplom/app1:{new_tag}")\n        ctx.check("events.py cluster: the rollout of app1 is complete, its pods run the new image, ready and all_ready are written", r.rc == 0)\n        return "failure"', '"ghcr.io/triplom/app1:latest")\n        ctx.check("events.py cluster: the rollout of app1 is complete, its pods run the new image, ready and all_ready are written", r.rc == 0)\n        return "failure"'),
    ('a gap right after the pause is outside it', 'drivers.py', 'E.parse_ts(window[1]) + GAP_ALLOWANCE', 'E.parse_ts(window[1])'),
    ('a gap before the pause is inside it', 'drivers.py', 'not lo <= E.parse_ts(g["arrived"]) <= hi', 'not E.parse_ts(g["arrived"]) <= hi'),
    ('without a window no gap is outside', 'drivers.py', '    if window is None:\n        return gaps', '    if window is None:\n        return []'),
    ('the bad release is committed without the defect', 'scenarios.py', 'work.commit_change(APP, ctx.run_id, BAD_MESSAGE, defect=True)', 'work.commit_change(APP, ctx.run_id, BAD_MESSAGE)'),
    ('the window of the bad release is half as long', 'scenarios.py', 'sampler.sample_window(ctx, APP, ctx.clock.now(), BAD_IMAGE_WINDOW, rows, stop)', 'sampler.sample_window(ctx, APP, ctx.clock.now(), BAD_IMAGE_WINDOW // 2, rows, stop)'),
    ('the run of the bad release is never looked at in the window', 'scenarios.py', '        if not finished and len(rows) % POLL_ROWS == 0:', '        if False:'),
    ('the run of the bad release is looked at at every row', 'scenarios.py', '        if not finished and len(rows) % POLL_ROWS == 0:', '        if not finished and len(rows) % 1 == 0:'),
    ('the window of the bad release ends at the first row with the new image', 'scenarios.py', '        return row["state"] == "present" and row["tag"] == new_tag and sampler.is_complete(row)\n\n    sampler.sample_window(ctx, APP, ctx.clock.now(), BAD_IMAGE_WINDOW', '        return row["state"] == "present" and row["tag"] == new_tag\n\n    sampler.sample_window(ctx, APP, ctx.clock.now(), BAD_IMAGE_WINDOW'),
    ('a release that took no hold goes on', 'scenarios.py', '    if not stuck:\n        raise RuntimeError("the bad release did not take hold', '    if False:\n        raise RuntimeError("the bad release did not take hold'),
    ('the stuck rollout is not checked', 'scenarios.py', 'lambda: sampler.rollout_stuck(rows, new_tag))\n    ctx.check(f"the sampler has no gap', 'True)\n    ctx.check(f"the sampler has no gap'),
    ('the events of a bad release are validated as complete without a signal', 'scenarios.py', '    validate_events(ctx, complete=signalled, why="the mechanism gave no signal of a fault within the window")\n    tabulate(ctx, at_least=1)\n    if ctx.failed != failed_before:\n        raise RuntimeError("the events of the bad release', '    validate_events(ctx, complete=True, why="the mechanism gave no signal of a fault within the window")\n    tabulate(ctx, at_least=1)\n    if ctx.failed != failed_before:\n        raise RuntimeError("the events of the bad release'),
    ('a bad release that is not complete is reached', 'scenarios.py', 'reached = last["state"] == "present" and last["tag"] == new_tag and sampler.is_complete(last)', 'reached = last["state"] == "present" and last["tag"] == new_tag'),
    ('the bad release leaves the objects unchanged', 'scenarios.py', 'results.make(ctx.run_id, BAD_IMAGE, ctx.treatment, reported, reached, False,', 'results.make(ctx.run_id, BAD_IMAGE, ctx.treatment, reported, reached, True,'),
    ('the notes of the bad release are empty', 'scenarios.py', 'notes = reports_note(ctx, ts_delivery, BAD_IMAGE_WINDOW, "the delivery moment")', 'notes = []'),
    ('the notes count from the push', 'scenarios.py', 'notes = reports_note(ctx, ts_delivery, BAD_IMAGE_WINDOW, "the delivery moment")', 'notes = reports_note(ctx, ts_change, BAD_IMAGE_WINDOW, "the delivery moment")'),
    ('the bad release is not reverted', 'scenarios.py', '    restore(ctx, drv, work, gh, change_sha, base_sha, base_tag)\n    ctx.host_row("after-revert")\n    return finish(ctx, drv, kube_before, 9)', '    ctx.host_row("after-revert")\n    return finish(ctx, drv, kube_before, 9)'),
    ('the restore does not count the commits of a change that starts runs', 'scenarios.py', 'lambda: work.commits_since(base_sha) == 4)\n    else:', 'lambda: True)\n    else:'),
    ('the restore of a manifest expects four commits', 'scenarios.py', 'lambda: work.commits_since(base_sha) == 2)', 'lambda: work.commits_since(base_sha) == 4)'),
    ('the restore does not wait for the treatment to follow main back', 'scenarios.py', '    drv.settle(ctx, work, final_sha, base_tag, operation=runs)\n    ctx.check(f"{ctx.env} runs the baseline image of app1 with a complete rollout again"', '    ctx.check(f"{ctx.env} runs the baseline image of app1 with a complete rollout again"'),
    ('the restore does not look at the Deployment', 'scenarios.py', 'ctx.check(f"{ctx.env} runs the baseline image of app1 with a complete rollout again", lambda: wait_until(ctx.clock, 180, lambda: observe.dep_tag(ctx, "app1") == base_tag and sampler.is_complete(sampler.read(ctx, "app1"))))', 'ctx.check(f"{ctx.env} runs the baseline image of app1 with a complete rollout again", True)'),
    ('the invalid commit is a source change', 'scenarios.py', 'work.commit_invalid(APP, ctx.run_id, INVALID_MESSAGE)', 'work.commit_change(APP, ctx.run_id, INVALID_MESSAGE)'),
    ('the invalid commit does not say that it starts no run', 'scenarios.py', 'ctx.save(CHANGE_SHA=change_sha, CHANGE_RUNS=0)', 'ctx.save(CHANGE_SHA=change_sha)'),
    ('a treatment that does not start by itself is not left alone', 'scenarios.py', '        sampler.sample_window(ctx, APP, t0, QUIET_SECONDS, rows)', '        sampler.sample_window(ctx, APP, t0, 0, rows)'),
    ('a run that started by itself is accepted', 'scenarios.py', '        started = gh.latest_run_id(drv.workflow) != above', '        started = False'),
    ('the window of the invalid commit is counted from the push', 'scenarios.py', 'sampler.sample_window(ctx, APP, t0, (ctx.clock.now() - t0) + INVALID_MANIFEST_WINDOW, rows)', 'sampler.sample_window(ctx, APP, t0, INVALID_MANIFEST_WINDOW, rows)'),
    ('the dispatch is not counted as an action of a person', 'scenarios.py', '        manual = [{"action": drv.manual_action, "ts": ts_manual}]\n        sampler.sample_window', '        manual = []\n        sampler.sample_window'),
    ('the window of a treatment that starts by itself is counted from the push', 'scenarios.py', 'sampler.sample_window(ctx, APP, ctx.clock.now(), INVALID_MANIFEST_WINDOW, rows)', 'sampler.sample_window(ctx, APP, t0, INVALID_MANIFEST_WINDOW, rows)'),
    ('the unchanged cluster is judged by the samples alone', 'scenarios.py', 'unchanged = not changed and sampler.held_baseline(rows, base)', 'unchanged = sampler.held_baseline(rows, base)'),
    ('the unchanged cluster is judged by the snapshot alone', 'scenarios.py', 'unchanged = not changed and sampler.held_baseline(rows, base)', 'unchanged = not changed'),
    ('a commit that starts no run is reverted as one that does', 'scenarios.py', 'change_sha, base_sha, base_tag, runs=False)', 'change_sha, base_sha, base_tag, runs=True)'),
    ('the pause of the node is not recorded', 'scenarios.py', '    ctx.save(PAUSED=container)\n', ''),
    ('the pause is half as long', 'scenarios.py', '        ctx.clock.sleep(OUTAGE_SECONDS)', '        ctx.clock.sleep(OUTAGE_SECONDS // 2)'),
    ('the node is resumed only when nothing goes wrong', 'scenarios.py', '    finally:\n        ts_resumed = drv.resume_cluster(ctx, container)\n        ctx.save(PAUSED="")', '    except KeyboardInterrupt:\n        raise\n    else:\n        ts_resumed = drv.resume_cluster(ctx, container)\n        ctx.save(PAUSED="")'),
    ('the API is not awaited after the resume', 'scenarios.py', '    ready = wait_until(ctx.clock, OUTAGE_RECOVERY, lambda: drv.api_ready(ctx), interval=2)', '    ready = True'),
    ('an API that does not come back is accepted', 'scenarios.py', '    if not ready:\n        raise RuntimeError("the API server did not come back")', '    if False:\n        raise RuntimeError("the API server did not come back")'),
    ('the run of the change is assumed to have succeeded', 'scenarios.py', '    status, conclusion = gh.run_status(run_id)\n    if status != "completed":', '    status, conclusion = "completed", "success"\n    if status != "completed":'),
    ('a run that is still going is not waited for', 'scenarios.py', '    if status != "completed":\n        conclusion = gh.wait_run(run_id)\n    handle = ts_manual = finding = None', '    if False:\n        conclusion = gh.wait_run(run_id)\n    handle = ts_manual = finding = None'),
    ('a red run is not dispatched again', 'scenarios.py', '    if conclusion != "success":\n        ts_manual = ctx.clock.utc_ms()', '    if False:\n        ts_manual = ctx.clock.utc_ms()'),
    ('a treatment with no action to deliver again raises', 'scenarios.py', '        except NoManualCorrection as x:\n            finding = f"not recovered:', '        except Refused as x:\n            finding = f"not recovered:'),
    ('the new dispatch is not counted as an action of a person', 'scenarios.py', '            manual = [{"action": drv.manual_action, "ts": ts_manual}]\n\n    ctx.step(f"7. one row per second', '            manual = []\n\n    ctx.step(f"7. one row per second'),
    ('the samples after the outage last ten times as long', 'scenarios.py', 'sampler.sample_window(ctx, APP, t_resume, OUTAGE_RECOVERY, rows,', 'sampler.sample_window(ctx, APP, t_resume, OUTAGE_RECOVERY * 10, rows,'),
    ('the samples after the outage stop at the first row with the new image', 'scenarios.py', 'lambda row: row["state"] == "present" and row["tag"] == new_tag and sampler.is_complete(row))', 'lambda row: row["state"] == "present" and row["tag"] == new_tag)'),
    ('a delivered change after an outage is collected as a retry', 'scenarios.py', '        reported = drv.collect_retry(ctx, work, change_sha, run_id, retry_run, ts_change, new_tag)', '        reported = drv.collect_fault(ctx, work, change_sha, run_id, ts_change, conclusion)'),
    ('the gaps of the watch are not told to the collector', 'scenarios.py', 'drv.collect(ctx, work, change_sha, run_id, ts_change, new_tag, gaps=window)', 'drv.collect(ctx, work, change_sha, run_id, ts_change, new_tag)'),
    ('an outage leaves the objects unchanged', 'scenarios.py', 'results.make(ctx.run_id, API_OUTAGE, ctx.treatment, reported, done is not None, False,', 'results.make(ctx.run_id, API_OUTAGE, ctx.treatment, reported, done is not None, True,'),
    ('a change that was not delivered after the outage is reached', 'scenarios.py', 'results.make(ctx.run_id, API_OUTAGE, ctx.treatment, reported, done is not None,', 'results.make(ctx.run_id, API_OUTAGE, ctx.treatment, reported, True,'),
    ('the abort does not unpause a paused node', 'scenarios.py', '        drv.resume_cluster(ctx, st["PAUSED"])', '        pass'),
    ('the abort of a commit that starts no run looks for its run', 'scenarios.py', 'run_id = gh.find_run(drv.workflow, revert) if st.get("CHANGE_RUNS") != "0" else None', 'run_id = gh.find_run(drv.workflow, revert)'),
    ('the baseline of a fault is the last sample', 'plot_samples.py', 'present[0 if scenario in FAULTS else -1]', 'present[-1]'),
    ("the marks of a fault count from the first sample's time and not from the start of the run", 'plot_samples.py', 't0 = seconds_of(rows[0]["utc"]) - rows[0]["seconds"]', 't0 = seconds_of(rows[0]["utc"])'),
    ('the pause of the node is not drawn', 'plot_samples.py', '            bands.append(("control plane paused", at["outage_started"], at["outage_ended"]))', '            pass'),
    ('the axis of a fault counts from the injection', 'plot_samples.py', 'return "seconds from the first sample" if scenario in FAULTS else "seconds after the injection"', 'return "seconds after the injection"'),
    ('the figure is laid out without the scenario of the run', 'plot_samples.py', 'layout(rows, events, res["scenario"])', 'layout(rows, events)'),
    ('the samples of a fault are summarised against the last sample', 'cell_tables.py', 'base = plot_samples.baseline_tag(rows, scenario)', 'base = plot_samples.baseline_tag(rows)'),
    ('the faults come before the drifts', 'cell_tables.py', '"drift-scale", "drift-edit", "drift-delete", "bad-image", "invalid-manifest", "api-outage")', '"bad-image", "invalid-manifest", "api-outage", "drift-scale", "drift-edit", "drift-delete")'),
    ("the defect ends the process with an exit code that gunicorn answers by starting the worker again", "gitops.py", "raise SystemExit(3)", "raise SystemExit(1)"),
    ("the defect gives no reason", "gitops.py", "logging.critical(", "logging.debug("),
    ("a drift draws the pods that exist too", "plot_samples.py", "return SERIES + (PODS,) if scenario in FAULTS else SERIES", "return SERIES + (PODS,)"),
    ("a fault does not draw the pods that exist", "plot_samples.py", "return SERIES + (PODS,) if scenario in FAULTS else SERIES", "return SERIES"),
    ("the axis of a fault starts at the first sample whatever the marks", "plot_samples.py", 'x_min = min([0.0] + [m[0] for m in marks] + [b[1] for b in bands if b[0] == "control plane paused"])', "x_min = 0.0"),
    ("the position on the axis ignores the start of the axis", "plot_samples.py", "return left + (right - left) * (x - x_min) / (x_max - x_min)", "return left + (right - left) * x / x_max"),
    ("the panel is drawn without the start of the axis", "plot_samples.py", 'x_min, x_max, y_max = lay.get("x_min", 0.0),', "x_min, x_max, y_max = 0.0,"),
    ("the pods that exist are not drawn", "plot_samples.py", "drawn = [s for s in SERIES + (PODS,) if s[0] in lay[\"series\"]]", "drawn = list(SERIES)"),
    ("the marks of a fault inside the run only are kept", "plot_samples.py", "marks = sorted((x, FAULT_MARKS[name]) for name, x in at.items())", "marks = sorted((x, FAULT_MARKS[name]) for name, x in at.items() if x >= 0)"),
    ("the delivery of a pull is the first record of any application that names the revision", "drivers.py", 'r.get("app") == ctx.app_name("app1") and argocd_events.names(r, revision) for r in read_jsonl(self.watchf)', "argocd_events.names(r, revision) for r in read_jsonl(self.watchf)"),
    ("the watch is read once a second for the delivery moment of a pull", "drivers.py", "within {DELIVERY_LIMIT} s: ArgoCD did not notice the change\")\n            ctx.clock.sleep(0.25)", "within {DELIVERY_LIMIT} s: ArgoCD did not notice the change\")\n            ctx.clock.sleep(1)"),
    ("the ticks start at zero whatever the axis", "plot_samples.py", 'return [(x_min + (x_max - x_min) * k / n, f"{x_min + (x_max - x_min) * k / n:.{decimals}f}") for k in range(n + 1)]', 'return [(x_max * k / n, f"{x_max * k / n:.{decimals}f}") for k in range(n + 1)]'),
    ("the decimals of the ticks follow the end of the axis, not its length", "plot_samples.py", "decimals = 0 if x_max - x_min >= 10 else 1", "decimals = 0 if x_max >= 10 else 1"),
    ("the panel draws the ticks of a drift axis", "plot_samples.py", 'return ticks(max(lay["x_max"], 1.0), x_min=lay.get("x_min", 0.0))', 'return ticks(max(lay["x_max"], 1.0))'),
    ("the texts are not kept inside the panel", "plot_samples.py", "return min(x + 3, right - wide)", "return x + 3"),
    ("the end of a delivery with every pod ready is not a mark", "plot_samples.py", ', "all_ready": "all ready"}', "}"),
    ("a mark that a band names is written twice", "plot_samples.py", "shown = [(x, text) for x, text in lay[\"marks\"] if text not in named]", "shown = [(x, text) for x, text in lay[\"marks\"]]"),
    ("the texts of the marks are all on one row", "plot_samples.py", "return [(x, text, i % rows) for i, (x, text) in enumerate(shown)]", "return [(x, text, 0) for i, (x, text) in enumerate(shown)]"),
    ("a revert that needed no operation still waits for a Succeeded one", "observe.py", '(not operation or s.get("operationState", {}).get("phase") == "Succeeded")', '(s.get("operationState", {}).get("phase") == "Succeeded")'),
    ("a revert that needed no operation is not told so", "scenarios.py", "drv.settle(ctx, work, final_sha, base_tag, operation=runs)", "drv.settle(ctx, work, final_sha, base_tag, operation=True)"),
    ("the pull driver does not pass on that no operation is needed", "drivers.py", 'observe.application(ctx, ctx.app_name("app1")), final_sha, operation)))', 'observe.application(ctx, ctx.app_name("app1")), final_sha)))'),
    ("the last state of the Application is kept under another name", "drivers.py", 'with open(ctx.path("applications-settled.json"), "w") as f:', 'with open(ctx.path("applications-settled-x.json"), "w") as f:'),
    ("the last state of the Application keeps the managed fields", "drivers.py", 'json.dump(self._without_managed(observe.application(ctx, ctx.app_name("app1"))), f, indent=2)\n\n    def remove_hooks', 'json.dump(observe.application(ctx, ctx.app_name("app1")), f, indent=2)\n\n    def remove_hooks'),
    ('a copy renames the image too', 'synthetic.py', 'WORD = re.compile(r"(?<!ghcr\\.io/triplom/)\\bapp1\\b")', 'WORD = re.compile(r"\\bapp1\\b")'),
    ('a hundred synthetic applications are accepted', 'synthetic.py', 'count > 99', 'count > 100'),
    ('a name of one digit is a synthetic name', 'synthetic.py', 'NAME_RE = re.compile(r"^synth-\\d{2}$")', 'NAME_RE = re.compile(r"^synth-\\d+$")'),
    ('the copy takes every overlay of app1', 'synthetic.py', 'SOURCE_DIRS = ("base", os.path.join("overlays", "dev"))', 'SOURCE_DIRS = ("base", "overlays")'),
    ('the entries are put before the list', 'synthetic.py', 'return values_text[:block.end()] + ', 'return values_text[:block.start()] + '),
    ('a name that is listed already is added again', 'synthetic.py', 'again = [n for n in names if n in listed]', 'again = []'),
    ('the whole root-app directory may be touched', 'synthetic.py', 'or path == APPS_LIST)', 'or path.startswith("root-app/"))'),
    ('a path with .. is a synthetic path', 'synthetic.py', 'return ".." not in path.split("/") and bool(', 'return bool('),
    ('the paths of the stimulus are not checked', 'gitops.py', 'bad = sorted(p for p in files if not synthetic.is_synthetic_path(p))', 'bad = []'),
    ('the clone stays on the branch of the stimulus', 'gitops.py', 'self.git("checkout", "-q", "main")', 'self.git("status", "-q")'),
    ('any branch can be deleted', 'gitops.py', 'BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*-scale$")', 'BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")'),
    ('main is pushed instead of the branch', 'gitops.py', 'self.git("push", "-q", "origin", branch or "main")', 'self.git("push", "-q", "origin", "main")'),
    ('the commits of a branch are counted on main', 'gitops.py', 'f"{base}..origin/{branch}"', 'f"{base}..origin/main"'),
    ('the stimulus is not recorded for the abort', 'scenarios.py', 'ctx.save(CHANGE_SHA=change_sha, CHANGE_RUNS=0, CHANGE_BRANCH=branch or "main")', 'ctx.save(CHANGE_RUNS=0)'),
    ('the branch is not deleted at the end', 'scenarios.py', '        work.delete_branch(branch)\n        ctx.save(BRANCH_DELETED=1)', '        ctx.save(BRANCH_DELETED=1)'),
    ('the collectors look for the base commit', 'scenarios.py', 'revision = change_sha or base_sha', 'revision = base_sha'),
    ('the limit for all Ready is not enforced', 'scenarios.py', 'took <= SCALE_READY_LIMIT)', 'True)'),
    ('the result names the first deploy', 'scenarios.py', 'result = results.make(ctx.run_id, scenario, ctx.treatment, drv.reported(ctx, conclusion)', 'result = results.make(ctx.run_id, FIRST_DEPLOY, ctx.treatment, drv.reported(ctx, conclusion)'),
    ('pull follows main for the stimulus', 'drivers.py', 'self.root_revision = f"{ctx.run_id}-scale"', 'self.root_revision = "main"'),
    ('a scale does not add the applications to the driver', 'drivers.py', '        self.apps = APPS + tuple(names)\n        return {}', '        return {}'),
    ('the spread is last minus first', 'plot_scale.py', '"apply_spread": difference(f[0], f[-1])', '"apply_spread": difference(f[-1], f[0])'),
    ("the offset is not applied to an event on GitHub's clock", 'plot_scale.py', 't -= (off[0] + off[1]) / 2', 't -= 0'),
    ('the earliest event of an application stands for it', 'plot_scale.py', 'if r["app"] not in out or E.parse_ts(r["ts"]) >= E.parse_ts(out[r["app"]]["ts"]):', 'if r["app"] not in out or E.parse_ts(r["ts"]) <= E.parse_ts(out[r["app"]]["ts"]):'),
    ('the trend is the time from the last apply to all ready', 'plot_scale.py', 'total, pm = read_intervals(os.path.join(cell, "intervals.csv"))["manual_action->all_ready"]', 'total, pm = read_intervals(os.path.join(cell, "intervals.csv"))["apply_finished->all_ready"]'),
    ('the rows of a panel are in the order of the names', 'plot_scale.py', 'key=lambda t: (t[2], t[0]))', 'key=lambda t: (t[0],))'),
    ('a cell with another number of applications is accepted', 'cell_tables.py', 'if got["applications"] != n:', 'if False:'),
    ('the table of the totals shows the last apply to all ready twice', 'cell_tables.py', 'totals.append([name, t, n, pm(iv["manual_action->all_ready"])', 'totals.append([name, t, n, pm(iv["apply_finished->all_ready"])'),
    ('a parameter that is a table is shown as it is', 'matrix_tables.py', 'value = ", ".join(f"{k}: {v}" for k, v in value.items()) if isinstance(value, dict) else value', 'value = value'),
    ('the context names the cluster of dev whatever the environment', 'core.py', 'self.kubeconfig = os.path.join(self.kube_dir, f"{self.cluster}.kubeconfig")', 'self.kubeconfig = os.path.join(self.kube_dir, "dev-cluster.kubeconfig")'),
    ('an environment that is not one is accepted', 'core.py', '        if env not in ENVIRONMENTS:', '        if False:'),
    ('the Application of a run is always the one of dev', 'core.py', 'return f"{app}-{self.env}"', 'return f"{app}-dev"'),
    ('the observers read the namespace of dev', 'observe.py', 'return f"{app}-{env or ctx.env}"', 'return f"{app}-{env or \'dev\'}"'),
    ('the sampler reads the namespace of dev', 'sampler.py', 'observe.namespace(ctx, app, env), "get", "deployment"', 'f"{app}-dev", "get", "deployment"'),
    ('the push bring-up creates the cluster of dev', 'drivers.py', '["kind/setup-kind.sh", "--timeout", "420", ctx.env]', '["kind/setup-kind.sh", "--timeout", "420", "dev"]'),
    ('the push apply of the baseline names dev', 'drivers.py', '"--env", ctx.env, "--all"', '"--env", "dev", "--all"'),
    ('the push publication names dev', 'drivers.py', '"--src-dir", ctx.kube_dir, ctx.env]', '"--src-dir", ctx.kube_dir, "dev"]'),
    ('the push unpublish removes the file of dev', 'drivers.py', '"--remove", ctx.env]', '"--remove", "dev"]'),
    ('the teardown removes the cluster of dev', 'drivers.py', '"teardown-kind.sh"), ctx.env])', '"teardown-kind.sh"), "dev"])'),
    ('the pull bootstrap installs ArgoCD in dev', 'drivers.py', '"argocd/bootstrap.sh", ctx.env]', '"argocd/bootstrap.sh", "dev"]'),
    ('the root application is started in dev', 'drivers.py', '"--timeout", "900", ctx.env]', '"--timeout", "900", "dev"]'),
    ('the detection variant is set in dev', 'drivers.py', '"poll", ctx.env]', '"poll", "dev"]'),
    ('the status of the detection is read in dev', 'drivers.py', '"--status", ctx.env]', '"--status", "dev"]'),
    ('the watch is of dev', 'drivers.py', '"--env", ctx.env, "--out"', '"--env", "dev", "--out"'),
    ('the baseline of pull is read from the Applications of dev', 'drivers.py', 'ctx.app_name(a)', 'f"{a}-dev"'),
    ('a node container of another cluster is accepted', 'drivers.py', '        if not m or m.group(1) != ctx.cluster:', '        if not m:'),
    ('the pre-flight asks for the Environment dev', 'drivers.py', 'e["name"] == ctx.env', 'e["name"] == "dev"'),
    ("the first step of an empty environment is not filled in", "scenarios.py", "ctx.step(drv.empty_step.format(cluster=ctx.cluster))", "ctx.step(drv.empty_step)"),
    ('the baseline tag of the push driver is the one of the overlay of dev', 'drivers.py', '        base_tag = work.overlay_tag("app1", ctx.env)\n        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)\n        return base_tag', '        base_tag = work.overlay_tag("app1")\n        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)\n        return base_tag'),
    ('the baseline tag of the pull driver is the one of the overlay of dev', 'drivers.py', '        base_tag = work.overlay_tag("app1", ctx.env)\n        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)\n        with open', '        base_tag = work.overlay_tag("app1")\n        ctx.check(f"{ctx.env} runs the tag the overlay of main names: app1 {base_tag}", lambda: observe.dep_tag(ctx, "app1") == base_tag)\n        with open'),
    ('the push first deploy expects the image of the overlay of dev', 'drivers.py', '"--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\', ctx.env)}")\n        ctx.check("events.py cluster: every rollout', '"--expect-image", f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\')}")\n        ctx.check("events.py cluster: every rollout'),
    ('the pull first deploy expects the image of the overlay of dev', 'drivers.py', 'f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\', ctx.env)}").rc == 0', 'f"ghcr.io/triplom/app1:{work.overlay_tag(\'app1\')}").rc == 0'),
    ('the empty environment has the baseline tag of the overlay of dev', 'scenarios.py', '        base_tag = work.overlay_tag("app1", ctx.env)\n    if ctx.failed:', '        base_tag = work.overlay_tag("app1")\n    if ctx.failed:'),
    ('the push collector of a first deploy is not told the environment', 'drivers.py', '*ctx.base_args, "--env", ctx.env, *apps, "--workflow-run"', '*ctx.base_args, *apps, "--workflow-run"'),
    ('the push collector of a fault is not told the environment', 'drivers.py', '"--commit", commit, *ctx.base_args, "--env", ctx.env, "--app", "app1"', '"--commit", commit, *ctx.base_args, "--app", "app1"'),
    ('the pull collector of a first deploy is not told the environment', 'drivers.py', '"--created", *ctx.args, "--env", ctx.env, *apps', '"--created", *ctx.args, *apps'),
    ('the pull collector of a drift is not told the environment', 'drivers.py', '"--app", app, *ctx.args, "--env", ctx.env]', '"--app", app, *ctx.args]'),
    ('the pull collector of the run reads the Applications of dev', 'drivers.py', '"--commit", change_sha, *ctx.args, "--env", ctx.env, "--workflow-run", str(run_id)], timeout=300)\n        ctx.out(r.out.strip())\n        ctx.check("argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit", r.rc == 0)\n        m =', '"--commit", change_sha, *ctx.args, "--workflow-run", str(run_id)], timeout=300)\n        ctx.out(r.out.strip())\n        ctx.check("argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit", r.rc == 0)\n        m ='),
    ('the lagging tag is not checked for immutability', 'gitops.py', '        if not LAG_TAG_RE.match(tag):', '        if False:'),
    ('a message that skips CI is accepted for the preparation', 'gitops.py', '        if SKIP_CI_RE.search(message):', '        if False:'),
    ('the lag is set in the overlay of dev', 'gitops.py', '        if env not in ("qa", "prod"):', '        if env not in ("dev", "qa", "prod"):'),
    ('a branch that is not a promotion branch is accepted by commit_lag', 'gitops.py', '        if branch is not None and (not PROMO_BRANCH_RE.match(branch) or ".." in branch):\n            raise Refused(f"\'{branch}\' is not the name of the promotion branch of a run (promo-<run id>)")\n        target = os.path.join', '        target = os.path.join'),
    ('a branch that is not a promotion branch is accepted by publish_lag', 'gitops.py', '        if branch is not None and (not PROMO_BRANCH_RE.match(branch) or ".." in branch):\n            raise Refused(f"\'{branch}\' is not the name of the promotion branch of a run (promo-<run id>)")\n        self.git("push"', '        self.git("push"'),
    ('a branch that exists on origin is overwritten', 'gitops.py', '            if self.git("ls-remote", "--heads", "origin", branch):', '            if False:'),
    ('a lag that changes nothing is accepted', 'gitops.py', '            if new == text:', '            if False:'),
    ('an overlay with two images is accepted', 'gitops.py', '            if n != 1:', '            if n < 1:'),
    ('a refused lag leaves the clone on the promotion branch', 'gitops.py', '            self.git("reset", "-q", "--hard", "origin/main" if branch else "HEAD")\n            self.git("checkout", "-q", "main")\n            raise', '            raise'),
    ('the clone stays on the promotion branch after the push', 'gitops.py', '        if branch:\n            self.git("checkout", "-q", "main")\n        return sha', '        return sha'),
    ('any branch can be deleted as a promotion branch', 'gitops.py', '        if not PROMO_BRANCH_RE.match(branch) or ".." in branch:\n            raise Refused(f"\'{branch}\' is not the name of the promotion branch of a run (promo-<run id>): it is not deleted")', "        if False:\n            raise Refused('')"),
    ('the tree is read from the clone', 'gitops.py', 'return self.git("rev-parse", f"origin/{ref}^{{tree}}")', 'return self.git("rev-parse", "HEAD^{tree}")'),
    ('the commits above the base come newest first', 'gitops.py', '"rev-list", "--reverse", f"{base}..origin/{ref}"', '"rev-list", f"{base}..origin/{ref}"'),
    ('the dispatch drops the inputs', 'gitops.py', '"--ref", ref, *fields], env=self.env, timeout=120)', '"--ref", ref], env=self.env, timeout=120)'),
    ('the merge is not bound to the commit that was looked at', 'gitops.py', '"--merge", "--match-head-commit", head_sha]', '"--merge"]'),
    ('the merge is retried', 'gitops.py', '        r = self.sh.run(["gh", "pr", "merge", str(number), "--repo", self.repo, "--merge", "--match-head-commit", head_sha], env=self.env, timeout=120)\n        if r.rc != 0:\n            raise RuntimeError(f"gh pr merge {number} failed: {r.err.strip()[:200]}")', '        self.call("pr", "merge", str(number), "--repo", self.repo, "--merge", "--match-head-commit", head_sha)'),
    ('a failed merge is not noticed', 'gitops.py', '        if r.rc != 0:\n            raise RuntimeError(f"gh pr merge {number} failed', '        if False:\n            raise RuntimeError(f"gh pr merge {number} failed'),
    ('the pull requests of every base are listed', 'gitops.py', '"--state", "open", "--base", base,', '"--state", "open",'),
    ('the push pre-flight does not wait for an idle workflow', 'drivers.py', 'ctx.check("the workflow promote-apps is active on main and none of its runs is in progress or queued", active and idle)', 'ctx.check("the workflow promote-apps is active on main and none of its runs is in progress or queued", active)'),
    ('the push job is not checked to run on the runner', 'drivers.py', 'any(j["name"] == self.promotion_job and "self-hosted" in j.get("labels", []) for j in jobs))', 'True)'),
    ('the push promotion accepts any number of commits', 'drivers.py', '        if len(shas) != 1:', '        if len(shas) < 1:'),
    ('the push collector of a promotion is not told the environment', 'drivers.py', '"--source", given["source"], "--env", ctx.env, "--app", app,', '"--source", given["source"], "--app", app,'),
    ('the push collector of a promotion reads another run', 'drivers.py', '"--workflow-run", str(run_id)], timeout=300)\n        ctx.out((r.out + r.err).strip())\n        ctx.check("push_events.py promotion', '"--workflow-run", "1"], timeout=300)\n        ctx.out((r.out + r.err).strip())\n        ctx.check("push_events.py promotion'),
    ('the push cluster collector of a promotion does not expect the promoted image', 'drivers.py', '"--app", app, "--expect-image", f"ghcr.io/triplom/{app}:{tag}")\n        ctx.check(f"events.py cluster: the rollout', '"--app", app)\n        ctx.check(f"events.py cluster: the rollout'),
    ('the setting is not read before the run', 'drivers.py', 'can be read (the run switches it ON for the dispatch only, and back to what it was)", isinstance(state, bool))', 'can be read (the run switches it ON for the dispatch only, and back to what it was)", True)'),
    ('the setting is not switched on', 'drivers.py', '        if self.setting_before is False:', '        if False:'),
    ('a setting that is on already is switched anyway', 'drivers.py', '        if self.setting_before is False:', '        if True:'),
    ('the setting is never put back', 'drivers.py', '        if not state.get("SETTING_CHANGED"):\n            return True', '        if True:\n            return True'),
    ('the collector is asked for the run of the commit the job made', 'drivers.py', '"promotion", "--repo", self.github_repo, "--commit", head,', '"promotion", "--repo", self.github_repo, "--commit", commit,'),
    ('the pushed line is not compared with the commit of the job', 'drivers.py', 'ctx.check(f"the PUSHED line names the commit the job added to main ({commit[:7]})", pushed == [commit])', 'ctx.check(f"the PUSHED line names the commit the job added to main ({commit[:7]})", True)'),
    ('the pushed line is compared when the collector failed', 'drivers.py', '        if r.rc == 0:\n            pushed = [x.get("detail", {})', '        if True:\n            pushed = [x.get("detail", {})'),
    ('a promotion without the preparation is looked up all the same', 'drivers.py', '        if not head:\n            raise Refused("the state has no preparation commit', '        if False:\n            raise Refused("the state has no preparation commit'),
    ('the seconds the setting was on are not recorded', 'drivers.py', '        ctx.append_csv("state.csv", f"setting_on_seconds,{seconds:.1f}")\n', ''),
    ('the setting that is still on is checked as put back', 'drivers.py', 'ctx.check(f"the setting is back to what it was (it was on for {seconds:.1f} s)", back)', 'ctx.check(f"the setting is back to what it was (it was on for {seconds:.1f} s)", True)'),
    ('the time the setting was on starts at zero', 'drivers.py', 'SETTING_ON_AT=repr(ctx.clock.now())', 'SETTING_ON_AT="0"'),
    ('the setting is put back on', 'drivers.py', '"--on" if state.get("SETTING_BEFORE") == "true" else "--off", "--yes")', '"--on", "--yes")'),
    ('a pull request of another base is merged', 'drivers.py', ' and p["baseRefName"] == branch and not p["isDraft"]]', ' and not p["isDraft"]]'),
    ('a draft pull request is merged', 'drivers.py', ' and p["baseRefName"] == branch and not p["isDraft"]]', ' and p["baseRefName"] == branch]'),
    ('a pull request of another head is merged', 'drivers.py', 'p["headRefName"] == self.promotion_head and p["baseRefName"]', 'p["baseRefName"]'),
    ('two pull requests of the run are not noticed', 'drivers.py', '        if len(matches) > 1:', '        if False:'),
    ('the wait for the pull request is unbounded', 'drivers.py', '            elif ctx.clock.now() - t0 >= self.PR_LIMIT:', '            elif False:'),
    ('a run that ended without a pull request is not noticed', 'drivers.py', '            if status == "completed":', '            if False:'),
    ('the merge is not awaited', 'drivers.py', '        while view.get("state") != "MERGED":', '        while False:'),
    ('the time of the merge is the time of the request', 'drivers.py', '"merged_at": E.from_github_ts(view["mergedAt"])', '"merged_at": ts'),
    ('the commit of the promotion is the merge commit', 'drivers.py', '        return promo["head_sha"]', '        return promo["commit"]'),
    ('the cleanup deletes any branch', 'drivers.py', 'if not head.startswith("promote/") or not re.fullmatch(r"promote/[A-Za-z0-9][A-Za-z0-9._-]*", head):', 'if False:'),
    ('the setting after the run is not compared', 'drivers.py', 'lambda: read_text(ctx.path("settings-before.json")) == read_text(ctx.path("settings-after.json")))', 'lambda: True)'),
    ('the abort does not put the setting back', 'drivers.py', '        self.restore_setting(ctx)\n        if state.get("PROMO_HEAD"):', '        if state.get("PROMO_HEAD"):'),
    ('the abort does not delete the promotion branch', 'drivers.py', '        if state.get("PROMO_HEAD"):', '        if False:'),
    ('the base branch is not the revision of the root application', 'drivers.py', '        self.root_revision = f"promo-{ctx.run_id}"\n        return self.root_revision', '        return f"promo-{ctx.run_id}"'),
    ('the manifest_committed event is the time of the request', 'drivers.py', '"--ts", promo["merged_at"],', '"--ts", ts_action,'),
    ('the pull collector waits for the head of the pull request, not the merge', 'drivers.py', 'observe.converged(observe.application(ctx, ctx.app_name(app)), merge)', 'observe.converged(observe.application(ctx, ctx.app_name(app)), commit)'),
    ('the pull collector reads the records of the wrong revision', 'drivers.py', '"--revision", merge, "--since", ts_action', '"--revision", commit, "--since", ts_action'),
    ('the environment of the promotion is dev', 'scenarios.py', 'ENVIRONMENTS = {PROMOTION: "qa"}', 'ENVIRONMENTS = {PROMOTION: "dev"}'),
    ('the environment of a scenario is always dev', 'scenarios.py', '    return ENVIRONMENTS.get(scenario, DEFAULT_ENV)', '    return DEFAULT_ENV'),
    ('the tags of dev are read from the target', 'scenarios.py', 'dev_tags = {a: work.overlay_tag(a, source) for a in ALL_APPS}', 'dev_tags = {a: work.overlay_tag(a, target) for a in ALL_APPS}'),
    ('a target that is not on the tags of dev is accepted', 'scenarios.py', '        if work.overlay_tag(a, target) != dev_tags[a]:', '        if False:'),
    ('a lagging tag that is the tag of dev is accepted', 'scenarios.py', '    if lag == dev_tags[app]:', '    if False:'),
    ('the registry is not asked about the tags', 'scenarios.py', '        if not registry_has(ctx, app, tag):', '        if False:'),
    ('the plan of the promotion is not checked', 'scenarios.py', 'plan == [(app, lag, dev_tags[app])])', 'True)'),
    ('the preparation is not checked for one file and two lines', 'scenarios.py', 'work.changed_files(prep_sha) == [overlay] and work.numstat(prep_sha) == (1, 2))', 'True)'),
    ('the state of the run is saved after it is published', 'scenarios.py', '    ctx.save(BASE_SHA=base_sha, BASE_TREE=base_tree, PREP_SHA=prep_sha, PREP_BRANCH=branch or "")\n    work.publish_lag(branch)', '    work.publish_lag(branch)\n    ctx.save(BASE_SHA=base_sha, BASE_TREE=base_tree, PREP_SHA=prep_sha, PREP_BRANCH=branch or "")'),
    ('the baseline is not checked to be the prepared state', 'scenarios.py', 'lambda: observe.dep_tag(ctx, app) == lag)', 'True)'),
    ('the commits above the base are not counted', 'scenarios.py', 'lambda: work.commits_since(base_sha, ref) == n)', 'True)'),
    ('main is not checked to be untouched by a pull run', 'scenarios.py', '        ctx.check("main is where it was: the base branch of the run took everything", lambda: work.commits_since(base_sha) == 0)', '        pass'),
    ('the tree after the promotion is not compared', 'scenarios.py', 'lambda: work.tree_of(ref) == base_tree)', 'True)'),
    ('the commit of the promotion is not checked for one file and two lines', 'scenarios.py', 'lambda: work.changed_files(commit) == [overlay] and work.numstat(commit) == (1, 2))', 'True)'),
    ('the author of the promotion is not checked', 'scenarios.py', 'lambda: work.author(commit) == "github-actions[bot]")', 'True)'),
    ('the checks of the promotion job are not made', 'scenarios.py', '    drv.promotion_checks(ctx, run_id)', '    pass'),
    ('the CI log is the one of another job', 'scenarios.py', 'images=False, job=drv.promotion_job)', 'images=False)'),
    ('the time to Ready is not limited', 'scenarios.py', 'took <= PROMOTION_READY_LIMIT)', 'True)'),
    ('the pods that were not promoted are not compared', 'scenarios.py', '    kept = all(observe.pod_uids(ctx, a) == uids[a] for a in PROMOTION_KEPT)', '    kept = True'),
    ('the goal of the promotion is not checked', 'scenarios.py', ' and observe.dep_tag(ctx, app) == dev_tags[app]\n    if ctx.failed:', '\n    if ctx.failed:'),
    ('the promotion names the action of the first deploy', 'scenarios.py', '    emit(ctx, "manual_action", ts_action, {"action": action})\n    ctx.out(f"the action: {action}")\n    promo = drv.promote_handoff', '    emit(ctx, "manual_action", ts_action, {"action": drv.manual_action})\n    ctx.out(f"the action: {drv.manual_action}")\n    promo = drv.promote_handoff'),
    ('the result of the promotion names the action of the first deploy', 'scenarios.py', 'actions = [{"action": action, "ts": ts_action}]', 'actions = [{"action": drv.manual_action, "ts": ts_action}]'),
    ('the merge is not a manual action', 'scenarios.py', '+ ([{"action": promo["action"], "ts": promo["ts"]}] if promo else [])', ''),
    ('the base branch is not deleted', 'scenarios.py', '        work.delete_promotion_branch(branch)\n        ctx.save(PREP_BRANCH_DELETED=1)', '        ctx.save(PREP_BRANCH_DELETED=1)'),
    ('the repository cleanup of the driver is skipped', 'scenarios.py', '    drv.promotion_cleanup(ctx, work, branch, promo)', '    pass'),
    ('the abort reverts although the tree is the one before', 'scenarios.py', '        elif work.tree_of("main") != st.get("BASE_TREE"):', '        else:'),
    ('the abort never reverts the preparation', 'scenarios.py', '        elif work.tree_of("main") != st.get("BASE_TREE"):', '        elif False:'),
    ('the abort does not delete the base branch', 'scenarios.py', '            if work.branch_head(branch):', '            if False:'),
    ('a revert that failed is reported as done', 'scenarios.py', '                failed = True', '                failed = False'),
    ('a stage that a treatment does not have is a zero', 'cell_tables.py', 'if name in ivs[t] else "-"', 'if name in ivs[t] else "0.0 ± 0.0"'),
    ('a cell of another scenario is tabulated as a promotion', 'cell_tables.py', '        if res["scenario"] != "promotion":', '        if False:'),
    ('a promotion that was not reached is tabulated', 'cell_tables.py', '        if res["reached"] is not True:', '        if False:'),
    ('a promotion with the wrong number of manual actions is tabulated', 'cell_tables.py', '        if len(res["manual_actions"]) != PROMOTION_ACTIONS[t]:', '        if False:'),
    ('a promotion without its total is tabulated', 'cell_tables.py', '        if "manual_action->all_ready" not in intervals(os.path.join(cell, "intervals.csv")):', '        if False:'),
    ('a directory without a cell is tabulated', 'cell_tables.py', '    if not cells:\n        raise SystemExit(f"no promotion cell', '    if False:\n        raise SystemExit(f"no promotion cell'),
    # spec 013f: the bootstrap
    ('the commands of a document keep its comments', 'bootstrap.py', 'not line.startswith(("#", "cd "))', 'not line.startswith("cd ")'),
    ('the commands of a document keep the cd line', 'bootstrap.py', 'not line.startswith(("#", "cd "))', 'not line.startswith("#")'),
    ('a command of the bootstrap keeps the environment of the runner', 'bootstrap.py', 'timeout=timeout, clean=True)', 'timeout=timeout)'),
    ('a command of the bootstrap sees the tools of the host', 'bootstrap.py', 'SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"', 'SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"'),
    ('every command of the bootstrap gets the GitHub token', 'bootstrap.py', 'if credential == "gh" else ""', 'if credential != "x" else ""'),
    ('a failing command of the bootstrap does not stop the rest', 'bootstrap.py', '        if rc != 0:\n            break\n    return rows', '    return rows'),
    ('the steps are not timed from the first command', 'bootstrap.py', 'round(start - t0, 1), seconds, rc]', '0.0, seconds, rc]'),
    ('a dispatch succeeds whatever its run concluded', 'bootstrap.py', 'return 0 if conclusion == "success" else 1', 'return 0'),
    ('a node that is not Ready meets the baseline', 'bootstrap.py', 'return items and all(_is(n, "Ready") for n in items)', 'return items'),
    ('a workload that is not ready meets the baseline', 'bootstrap.py', 'or ready != want:', 'or ready > want:'),
    ('a Deployment that is not updated meets the baseline', 'bootstrap.py', 'return item["kind"] != "Deployment" or status.get("updatedReplicas", 0) == want', 'return True'),
    ('a DaemonSet that wants no pod meets the baseline', 'bootstrap.py', 'return want > 0\n    return item', 'return True\n    return item'),
    ('a workload the controller has not seen meets the baseline', 'bootstrap.py', 'status.get("observedGeneration", 0) < item["metadata"].get("generation", 0) or ', ''),
    ('an application without a Deployment meets the baseline', 'bootstrap.py', 'set(namespaces.values()) <= deployed and ', ''),
    ('a Gateway that is not Programmed meets the baseline', 'bootstrap.py', '_is(ctx.kubectl_json("-n", "traefik", "get", "gateway", "gitops-gateway"), "Programmed")', 'True'),
    ('a cluster without a certificate meets the baseline', 'bootstrap.py', 'and certificates and all', 'and all'),
    ('a cluster without an issuer meets the baseline', 'bootstrap.py', 'and issuers and all', 'and all'),
    ('a route whose references are not resolved meets the baseline', 'bootstrap.py', '_is({"status": p}, "Accepted") and _is({"status": p}, "ResolvedRefs")', '_is({"status": p}, "Accepted")'),
    ('the route of the monitoring is not needed', 'bootstrap.py', 'set(namespaces.values()) | {"monitoring"} <=', 'set(namespaces.values()) <='),
    ('any HTTP status is healthy', 'bootstrap.py', 'code.strip() != "200" or ', ''),
    ('any body is healthy', 'bootstrap.py', ' or "ok" not in body', ''),
    ('fewer scraped targets than replicas meet the baseline', 'bootstrap.py', 'found[0]["value"][1])) == want', 'found[0]["value"][1])) <= want'),
    ('kubectl top is not asked', 'bootstrap.py', 'return ctx.kubectl("top", "nodes").rc == 0', 'return True'),
    ('a cluster that is not loopback is asked', 'bootstrap.py', '        loopback_kubeconfig(ctx.kubeconfig)\n', '        pass\n'),
    ('the time to the baseline is the last sample that held', 'bootstrap.py', 'for r in rows if all(r[k] for k in CONDITIONS)', 'for r in reversed(rows) if all(r[k] for k in CONDITIONS)'),
    ('one condition is enough for the baseline', 'bootstrap.py', 'if all(r[k] for k in CONDITIONS)), None)', 'if any(r[k] for k in CONDITIONS)), None)'),
    ('the sampler looks once', 'bootstrap.py', '                if self.ended.wait(self.interval):\n                    return\n', '                return\n'),
    ('the workloads are listed in the order of the server', 'bootstrap.py', 'return sorted((i["metadata"]["namespace"]', 'return list((i["metadata"]["namespace"]'),
    ('without the Secret the password counts as absent', 'bootstrap.py', '    if not password:\n        return False\n', '    if not password:\n        return True\n'),
    ('the password is searched in the top directory only', 'bootstrap.py', 'inner[:] = [d for d in inner if d not in (".git", ".tools")]', 'inner[:] = []'),
    ('a busy port is free', 'bootstrap.py', 'port)) == 0', 'port)) != 0'),
    ('the clone keeps the tools of the host', 'drivers.py', '"scripts/ci/install-tools.sh smoke"', '"scripts/ci/install-tools.sh all"'),
    ('the cluster of the bootstrap is re-created by force', 'drivers.py', 'f"kind/setup-kind.sh {ctx.env}"', 'f"kind/setup-kind.sh --force {ctx.env}"'),
    ('the root application of the bootstrap follows another revision', 'drivers.py', 'argocd/root.sh --revision main', 'argocd/root.sh --revision HEAD'),
    ('the webhook command asks for no login', 'drivers.py', ', credential="gh", timeout=1500)', ', timeout=1500)'),
    ('push installs no monitoring', 'drivers.py', '("platform", "deploy-infrastructure.yaml"), ("monitoring", "deploy-monitoring.yaml"))', '("platform", "deploy-infrastructure.yaml"),)'),
    ('a platform workflow that is running is ignored', 'drivers.py', 'ctx.check(f"the workflow {workflow} is active on main and none of its runs is in progress or queued", active and idle)', 'pass'),
    ('the learning cluster may run', 'scenarios.py', '"girus" not in ctx.sh.run(', '"absent-cluster" not in ctx.sh.run('),
    ('a busy port is accepted', 'scenarios.py', 'or \'none\'})", not busy)', 'or \'none\'})", True)'),
    ('any document of the clone is accepted', 'scenarios.py', '== [s.command for s in steps])', 'is not None)'),
    ('a clone with tools is accepted', 'scenarios.py', 'not os.path.exists(os.path.join(work.dir, ".tools", "bin")))', 'True)'),
    ('the baseline is not waited for', 'scenarios.py', 'held = wait_until(ctx.clock, BASELINE_LIMIT, lambda: all(sampler_.take().values()), bootstrap.SAMPLE_INTERVAL)', 'held = all(sampler_.take().values())'),
    ('a run whose command failed reaches the baseline', 'scenarios.py', '        sampler_.take()\n        held = False\n', '        sampler_.take()\n        held = True\n'),
    ('a commit on main is not noticed', 'scenarios.py', 'work.origin_main() == clone_sha', 'clone_sha == clone_sha'),
    ('a run whose command failed reports success', 'scenarios.py', '"success" if ran_all else "failure", held', '"success", held'),
    ('the commands of a bootstrap are not manual actions', 'scenarios.py', '[{"action": r["command"], "ts": r["start_utc"]} for r in rows], 0, 0)', '[], 0, 0)'),
    ('images built by the apps run are accepted', 'scenarios.py', 'all(i["state"] == "reused" for i in all_images(ctx, f"run-{name}"))', 'True'),
    ('the Grafana password is not searched for', 'scenarios.py', 'lambda: bootstrap.password_absent(ctx, (ctx.evid, ctx.work)))', 'lambda: True)'),
    ('a command that writes the default kubeconfig is not noticed', 'scenarios.py', 'lambda: bootstrap.seeded_unchanged(home))', 'lambda: True)'),
    ('the cluster of the clone is not the one observed', 'scenarios.py', 'ctx.kube_dir = bootstrap.clone_kube_dir(work.dir)', 'ctx.kube_dir = ctx.kube_dir'),
    ('the event tables are asked of a bootstrap', 'run.py', 'if a.scenario not in scenarios.NO_EVENTS:', 'if True:'),
    ('the steps of an earlier bootstrap are kept', 'run.py', '"steps.csv", "baseline.csv", ', ''),
    ('a clean command keeps the environment of the runner', 'core.py', 'e = {} if clean else dict(', 'e = dict('),
    ('the workloads of argocd are compared', 'cell_tables.py', 'if r["namespace"] != "argocd"}', '}'),
    ('a workload that a treatment lacks is not listed as absent', 'cell_tables.py', 'deployed[t].get(key, "absent")', 'deployed[t].get(key, deployed[present[0]].get(key, "absent"))'),
    ('two different images are not a difference', 'cell_tables.py', 'if len(set(images)) > 1:', 'if len(set(images)) > 2:'),
    ('every command needs a GitHub login', 'cell_tables.py', 'sum(r["credential"] != "none" for r in steps[t].values())', 'len(steps[t])'),
    ('the table shows the last time a condition held', 'cell_tables.py', 'for r in samples[t] if r[c] == "1"', 'for r in reversed(samples[t]) if r[c] == "1"'),
    ('a baseline that was never reached shows a time', 'cell_tables.py', 'or "not reached"', 'or "0"'),
    ('the steps of the table are in another order', 'cell_tables.py', 'BOOT_STEPS = ("clone", "install-tools", "cluster", "publish", "argocd", "root",', 'BOOT_STEPS = ("root", "clone", "install-tools", "cluster", "publish", "argocd",'),
    # spec 013f: validation/matrix.md
    ('a cell that is not run is expected all the same', 'matrix_tables.py', 'if t not in s.get("not_run", [])', 'if t'),
    ('the expectations of today are read as those of before', 'matrix_tables.py', '"push": row[3], "pull": row[4]', '"push": row[4], "pull": row[3]'),
    ('only the first scenario of a row of the design gets its expectation', 'matrix_tables.py', 'for i in re.findall(r"`([\\w-]+)`", row[0]):', 'for i in re.findall(r"`([\\w-]+)`", row[0])[:1]:'),
    ('two results of a cell are one', 'matrix_tables.py', 'if len(results) > 1:', 'if len(results) > 2:'),
    ('a result of a cell that is not run is ignored', 'matrix_tables.py', 'for s, t in sorted(set(found) - set(wanted))]', 'for s, t in []]'),
    ('a judgement of a cell that is not run is ignored', 'matrix_tables.py', 'for s, t in sorted(set(judged) - set(wanted))]', 'for s, t in []]'),
    ('the results of the sub-specs count again', 'matrix_tables.py', 'RESULTS = "specs/010-final-pass/evidence/real/*/*/result.json"', 'RESULTS = "specs/0*/evidence/real/**/result.json"'),
    ('a result of any code is accepted', 'matrix_tables.py', 'if record and not at_code_of_the_pass(env, versions):', 'if False:'),
    ('the code of the push repository is not compared with the pass', 'matrix_tables.py', 'other.get("commit") == v["push"]["commit"]', 'True'),
    ('a change of code of the pass is not known', 'matrix_tables.py', '[record["repositories"]] + [c["repositories"] for c in record.get("changes", [])]', '[record["repositories"]]'),
    ('the matrix does not tell the changes of code', 'matrix_tables.py', 'for c in record.get("changes", [])])', 'for c in []])'),
    ('a result that the pass does not record is accepted', 'matrix_tables.py', 'if not rows or rows[-1]["outcome"] not in ("done", "accepted"):', 'if False:'),
    ('any attempt that was done is enough', 'matrix_tables.py', 'rows[-1]["outcome"] not in ("done", "accepted")', 'not any(r["outcome"] in ("done", "accepted") for r in rows)'),
    ('a repeated cell is not named', 'matrix_tables.py', 'if len(attempts.get((s, t), [])) > 1 or', 'if False or'),
    ('a kept failed check is not named', 'matrix_tables.py', 'or attempts[(s, t)][-1]["outcome"] == "accepted"', 'or False'),
    ('a pass without its record is judged', 'matrix_tables.py', 'problems.append(f"{PASS_JSON} is missing: the code of the results cannot be checked")', 'pass'),
    ('a result of a modified tree is accepted', 'matrix_tables.py', 'tree.get("tracked_files_modified") is not False', 'tree.get("tracked_files_modified") is True'),
    ('the tree of the other repository is not looked at', 'matrix_tables.py', ' + ([env["git_other_repository"]] if env.get("git_other_repository") else [])', ''),
    ('a cell without a judgement is accepted', 'matrix_tables.py', 'problems.append(f"{s} {t}: no judgement")', 'pass'),
    ('two judgements of a cell are one', 'matrix_tables.py', 'if len(judgements) > 1:', 'if len(judgements) > 2:'),
    ('any word is a judgement', 'matrix_tables.py', 'if j.get("judgement") not in JUDGEMENTS:', 'if not j.get("judgement"):'),
    ('a judgement needs no reason', 'matrix_tables.py', 'if not str(j.get("reason", "")).strip():', 'if "reason" not in j:'),
    ('a scenario needs no expectation', 'matrix_tables.py', 'if i not in expected["expected"]]', 'if False]'),
    ('a cell without a result is left out without a word', 'matrix_tables.py', 'if g["problems"] or g["missing"]:', 'if g["problems"]:'),
    ('only the first problem is told', 'matrix_tables.py', 'raise ValueError("\\n".join(g["problems"] + g["missing"]))', 'raise ValueError((g["problems"] + g["missing"])[0])'),
    ('a bar breaks the table', 'matrix_tables.py', 'return str(text).replace("|", "\\\\|")', 'return str(text)'),
    ('every number of manual actions is written out', 'matrix_tables.py', 'if 0 < len(actions) <= LISTED_ACTIONS', 'if 0 < len(actions)'),
    ('a success that did not reach is not flagged', 'matrix_tables.py', 'result["reported"] == "success" and not result["reached"]', 'result["class"] == "false-success"'),
    ('a value that was not measured reads as no', 'matrix_tables.py', 'return "-" if value is None else', 'return "no" if value is None else'),
    ('a cell that is not run is not said to be so', 'matrix_tables.py', 'if (i, t) in wanted else "not run"', 'if (i, t) in wanted else "-"'),
    ('the gate does not ask for the document', 'matrix_tables.py', 'return [f"every cell has a result but {MATRIX_MD} is not there (run experiments/matrix_tables.py --results --write)"]', 'return []'),
    ('the gate keeps a document that outlived a result', 'matrix_tables.py', 'if os.path.exists(path) else []', 'if not os.path.exists(path) else []'),
    ('the gate judges nothing while a cell is missing', 'matrix_tables.py', '    if g["problems"]:\n        return g["problems"]\n', '    if g["problems"] and not g["missing"]:\n        return g["problems"]\n'),
    ('a stale document passes the gate', 'matrix_tables.py', 'return [] if same else', 'return [] if same or True else'),
    ('a stale document passes the check', 'matrix_tables.py', '            if f.read() != text:\n', '            if not f.read():\n'),
    ('a refused write writes all the same', 'matrix_tables.py', '        print(e, file=sys.stderr)\n        return 1\n', '        print(e, file=sys.stderr)\n        text = ""\n'),
    ('the column of false successes does not say by which report', 'matrix_tables.py', '"False success (last report)"', '"False success"'),
    # spec 013f: the defects register
    ('a missing finding is not named', 'defects_check.py', 'for i in wanted if i not in ids]', 'for i in wanted if False]'),
    ('a finding with two rows passes', 'defects_check.py', 'if ids.count(i) > 1]', 'if ids.count(i) > 2]'),
    ('a row of an unknown finding passes', 'defects_check.py', 'for i in sorted(set(ids) - set(wanted))]', 'for i in []]'),
    ('the push baseline is not compared', 'defects_check.py', 'for i in baseline_ids(push) if i not in P_IDS]', 'for i in []]'),
    ('any status passes', 'defects_check.py', 'if status not in STATUSES:', 'if not status:'),
    ('a finding needs no reason', 'defects_check.py', 'if not why:', 'if False:'),
    ('closed needs no evidence', 'defects_check.py', 'if status == "closed" and not paths:', 'if status == "closed" and not evidence and False:'),
    ('only the first evidence path is looked at', 'defects_check.py', 'for p in paths:\n', 'for p in paths[:1]:\n'),
    ('evidence that is not there passes', 'defects_check.py', 'if base and not os.path.exists(os.path.join(base, rel)):', 'if base and not os.path.exists(base):'),
    ('the evidence of the push repository is looked for here', 'defects_check.py', '(push, p[5:]) if p.startswith("push:")', '(root, p[5:]) if p.startswith("push:")'),
    ('accepted needs no threat', 'defects_check.py', 'if status == "accepted" and not target:', 'if False:'),
    ('carried needs no target', 'defects_check.py', 'not re.search(r"#\\d+|spec \\d{3}", target):', 'not target:'),
    ('the command reports success with problems', 'defects_check.py', '        print("\\n".join(bad), file=sys.stderr)\n        return 1\n', '        print("\\n".join(bad), file=sys.stderr)\n        return 0\n'),
]


def read_text_of(path):
    with open(path) as f:
        return f.read()


class EnvironmentTests(unittest.TestCase):
    """Spec 013e, e1: the environment is a property of the context. `dev` is the default and nothing of the earlier scenarios changes (the rest of this file is that proof); a run against `qa`
    names the cluster, the kubeconfig, the namespaces, the Applications, the published file and every script argument with `qa`, and `dev` nowhere."""
    DEV = re.compile(r"(?<![A-Za-z/])dev(?![A-Za-z])")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "push"))
        os.makedirs(os.path.join(self.tmp, "pull"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def ctx(self, treatment, routes=(), env="qa", scenario="first-deploy"):
        ctx = make_ctx(self.tmp, FakeSh(routes), treatment=treatment, push_repo=os.path.join(self.tmp, "push"), scenario=scenario, **({} if env == "dev" else {"env": env}))
        ctx.step("test")
        return ctx

    work = XpDriverTests.work
    push = XpDriverTests.push
    pull = XpDriverTests.pull

    def where_dev(self, ctx):
        """Every place a run left that names `dev` as a word: the commands (arguments, directory, environment variables), the files of the work and evidence directories, the checks."""
        found = []

        def clean(text):
            return text.replace(self.tmp, "<tmp>")

        for args, cwd, env in ctx.sh.calls:
            for text in (" ".join(args), cwd or "", " ".join(f"{k}={v}" for k, v in (env or {}).items() if k != "PATH")):
                if self.DEV.search(clean(text)):
                    found.append(clean(text)[:160])
        for top in (ctx.work, ctx.evid):
            for dirpath, _, files in os.walk(top):
                for f in files:
                    with open(os.path.join(dirpath, f), errors="replace") as h:
                        for line in h:
                            if self.DEV.search(clean(os.path.join(dirpath, f)) + " " + line):
                                found.append(f"{f}: {line.strip()[:120]}")
        return found

    def test_the_context_has_dev_by_default_and_names_everything_from_it(self):
        ctx = make_ctx(self.tmp)
        self.assertEqual((ctx.env, ctx.cluster, os.path.basename(ctx.kubeconfig), ctx.app_name("app1")), ("dev", "dev-cluster", "dev-cluster.kubeconfig", "app1-dev"))

    def test_the_context_of_qa_names_its_cluster_its_kubeconfig_and_its_applications(self):
        ctx = make_ctx(self.tmp, env="qa")
        self.assertEqual((ctx.env, ctx.cluster, os.path.basename(ctx.kubeconfig), ctx.app_name("php-web-app")), ("qa", "qa-cluster", "qa-cluster.kubeconfig", "php-web-app-qa"))
        self.assertEqual(os.path.dirname(ctx.kubeconfig), ctx.kube_dir)

    def test_an_environment_that_is_not_one_is_refused(self):
        for bad in ("staging", "", "Dev", "dev-cluster", None):
            with self.assertRaises(Refused, msg=repr(bad)):
                make_ctx(self.tmp, env=bad)
        self.assertEqual(make_ctx(self.tmp, env="prod").cluster, "prod-cluster")

    def test_the_observers_read_the_namespace_of_the_environment(self):
        ctx = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps(deployment()), "") if a[a.index("get") + 1:a.index("get") + 3] == ["deployment", "app1"] else Out(0, json.dumps({"items": []}), "")])
        observe.dep_tag(ctx, "app1")
        observe.pod_uids(ctx, "app1")
        observe.snapshot(ctx, "app1")
        sampler.read(ctx, "app1")
        sampler.baseline(ctx, "app1")
        namespaces = {c[0][c[0].index("-n") + 1] for c in ctx.sh.calls if "-n" in c[0]}
        self.assertEqual(namespaces, {"app1-qa"})
        other = self.ctx("pull-polling", [lambda a, c, e: Out(0, json.dumps(deployment()), "") if "deployment" in a else None], env="dev")
        observe.dep_tag(other, "app1")
        self.assertEqual(other.sh.calls[0][0][other.sh.calls[0][0].index("-n") + 1], "app1-dev")

    def test_the_stages_of_the_push_driver_name_qa_and_never_dev(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(0, json.dumps(deployment()), "") if "deployment" in a else None])
        drv = self.push(ctx)
        drv.bring_up(ctx, self.work())
        drv.deploy_baseline(ctx, self.work(), "b" * 40)
        drv.connect(ctx)
        drv.down(ctx)
        self.assertEqual(self.where_dev(ctx), [])
        self.assertEqual(ctx.sh.seen("setup-kind.sh")[0][0][-1], "qa")
        self.assertEqual(ctx.sh.seen("apply-env.sh")[0][0][ctx.sh.seen("apply-env.sh")[0][0].index("--env") + 1], "qa")
        self.assertEqual(ctx.sh.seen("publish-kubeconfigs.sh", "--src-dir")[0][0][-1], "qa")
        self.assertTrue(ctx.sh.seen("teardown-kind.sh", "qa"))

    def test_the_stages_of_the_pull_driver_name_qa_and_never_dev_for_both_variants(self):
        routes = [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else (
            Out(0, json.dumps(application(rev="b" * 40)), "") if "application" in a else (Out(0, json.dumps(deployment()), "") if "deployment" in a else None))]
        for cls in (drivers.PullPollDriver,):
            ctx = self.ctx("pull-polling", routes)
            drv = self.pull(ctx, cls)
            drv.bring_up(ctx, self.work())
            drv.deploy_baseline(ctx, self.work(), "b" * 40)
            write(ctx.path("watch.jsonl"), "".join(json.dumps({"app": f"{a}-qa"}) + "\n" for a in drivers.APPS))
            drv.begin(ctx)
            drv.stop_watch()
            drv.down(ctx)
            self.assertEqual(self.where_dev(ctx), [], cls.__name__)
            self.assertEqual(ctx.failed, 0, cls.__name__)
            for script in ("setup-kind.sh", "bootstrap.sh", "root.sh", "set-detection.sh", "teardown-kind.sh"):
                self.assertEqual(ctx.sh.seen(script)[0][0][-1], "qa", script)
            watch = ctx.sh.seen("argocd_events.py", "watch")[0][0]
            self.assertEqual(watch[watch.index("--env") + 1], "qa")

    def test_the_first_step_of_an_empty_environment_names_the_cluster_of_the_run(self):
        class Work:
            def clone(self):
                pass

            def head(self):
                return "b" * 40

            def overlay_tag(self, app, env="dev"):
                return "sha-1234567"

        for treatment, make in (("push", self.push), ("pull-polling", self.pull)):
            ctx = self.ctx(treatment)
            drv = make(ctx)
            drv.bring_up = drv.connect = lambda *a: None
            lines = []
            ctx.out = lines.append
            scenarios.start(ctx, drv, Work(), baseline=False)
            step = next(l for l in lines if l.startswith("-- 1."))
            self.assertIn("a throw-away qa-cluster", step, treatment)
            self.assertNotIn("{", step, treatment)

    def test_the_baseline_tag_is_the_one_of_the_overlay_of_the_environment_of_the_run(self):
        class Work:
            dir = os.path.join(self.tmp, "clone")
            asked = []

            def clone(self):
                pass

            def head(self):
                return "b" * 40

            def overlay_tag(self, app, env="dev"):
                self.asked.append(env)
                return {"dev": "sha-dddddd0", "qa": "sha-aaaaaa1"}[env]

            def origin_main(self):
                return "b" * 40

        routes = [lambda a, c, e: Out(0, json.dumps({"recorded_variant": "poll", "consistent": True}), "") if "--status" in a else (
            Out(0, json.dumps(application(rev="b" * 40)), "") if "application" in a else (Out(0, json.dumps(deployment(tag="sha-aaaaaa1")), "") if "deployment" in a else None))]
        for treatment, make in (("push", self.push), ("pull-polling", self.pull)):
            ctx = self.ctx(treatment, routes)
            drv, work = make(ctx), Work()
            work.asked = []
            self.assertEqual(drv.deploy_baseline(ctx, work, "b" * 40), "sha-aaaaaa1", treatment)
            self.assertEqual((set(work.asked), ctx.failed), ({"qa"}, 0), treatment)
        ctx = self.ctx("push", routes)
        work = Work()
        work.asked = []
        self.push(ctx).collect_first_deploy(ctx, work, "b" * 40, "7", ctx.clock.utc_ms())
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual((cluster[cluster.index("--expect-image") + 1], set(work.asked)), ("ghcr.io/triplom/app1:sha-aaaaaa1", {"qa"}))
        ctx = self.ctx("pull-polling", routes)
        work = Work()
        work.asked = []
        drv = self.pull(ctx)
        drv.watchf = ctx.path("watch.jsonl")
        write(drv.watchf, "")
        try:
            drv.collect_first_deploy(ctx, work, "b" * 40, None, ctx.clock.utc_ms())
        except (Refused, RuntimeError):
            pass
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual((cluster[cluster.index("--expect-image") + 1], set(work.asked)), ("ghcr.io/triplom/app1:sha-aaaaaa1", {"qa"}), "pull")
        self.assertEqual(self.where_dev(ctx), [], "the Applications that the pull collection reads are the ones of qa")
        ctx = self.ctx("push", routes)
        work = Work()
        work.asked = []
        drv = self.push(ctx)
        drv.bring_up = drv.connect = lambda *a: None
        base_sha, base_tag = scenarios.start(ctx, drv, work, baseline=False)
        self.assertEqual((base_tag, set(work.asked)), ("sha-aaaaaa1", {"qa"}))

    def test_every_collector_of_the_drivers_is_told_the_environment_of_the_run(self):
        """The collectors default to dev: a call that does not say `--env qa` would write the events of another environment (and `argocd_events.py` would read the Applications of dev)."""
        merge = "c" * 40

        class Work:
            dir = os.path.join(self.tmp, "clone")

            def overlay_tag(self, app, env="dev"):
                return "sha-aaaaaa1"

            def origin_main(self):
                return merge

        routes = [lambda a, c, e: Out(0, f"tag_commit={merge}\n", "") if "github" in a else (Out(0, json.dumps(application(rev=merge)), "") if "application" in a else (
            Out(0, json.dumps(deployment(tag="sha-aaaaaa1")), "") if "deployment" in a else None))]
        ts = "2026-12-23T10:00:00.000Z"
        for treatment, make in (("push", self.push), ("pull-polling", self.pull)):
            ctx = self.ctx(treatment, routes)
            drv = make(ctx)
            write(ctx.path("applications-after.json"), json.dumps(application(rev=merge)))
            calls = [lambda: drv.collect_first_deploy(ctx, Work(), merge, "7", ts), lambda: drv.collect_drift(ctx, Work(), "app1", ts, "7", "success"),
                     lambda: drv.collect_fault(ctx, Work(), merge, "7", ts, "failure"), lambda: drv.collect(ctx, Work(), merge, "7", ts, "sha-aaaaaa1")]
            if treatment == "push":
                calls.append(lambda: drv.collect_retry(ctx, Work(), merge, "7", "8", ts, "sha-aaaaaa1"))
            for call in calls:
                try:
                    call()
                except (Refused, RuntimeError):
                    pass
            seen = [c[0] for c in ctx.sh.calls if any(x.endswith(("push_events.py", "argocd_events.py")) for x in c[0][:2]) and "watch" not in c[0][:3]]
            self.assertGreaterEqual(len(seen), 6, treatment)
            for args in seen:
                self.assertIn("--env", args, f"{treatment}: {' '.join(args[1:4])}")
                self.assertEqual(args[args.index("--env") + 1], "qa", treatment)

    def test_the_abort_of_both_drivers_removes_the_cluster_and_the_file_of_the_environment_of_the_run(self):
        pub = os.path.join(self.tmp, "published")
        os.makedirs(pub)
        old, drivers.PUBLISHED = drivers.PUBLISHED, pub
        try:
            ctx = self.ctx("push")
            self.push(ctx).abort(ctx)
            self.assertTrue(ctx.sh.seen("publish-kubeconfigs.sh", "--remove", "qa"))
            self.assertTrue(ctx.sh.seen("teardown-kind.sh", "qa"))
            self.assertEqual(self.where_dev(ctx), [])
        finally:
            drivers.PUBLISHED = old
        ctx = self.ctx("pull-polling")
        self.pull(ctx).abort(ctx)
        self.assertTrue(ctx.sh.seen("teardown-kind.sh", "qa"))
        self.assertEqual(self.where_dev(ctx), [])

    def test_the_node_container_of_a_run_is_the_one_of_its_kubeconfig_and_a_cluster_of_another_environment_is_refused(self):
        ctx = self.ctx("push")
        write(ctx.kubeconfig, "current-context: kind-qa-cluster\nclusters:\n- cluster:\n    server: https://127.0.0.1:6444\n  name: kind-qa-cluster\n")
        self.assertEqual(self.push(ctx).node_container(ctx), "qa-cluster-control-plane")
        write(ctx.kubeconfig, "current-context: kind-dev-cluster\nclusters:\n- cluster:\n    server: https://127.0.0.1:6443\n  name: kind-dev-cluster\n")
        with self.assertRaises(Refused):
            self.push(ctx).node_container(ctx)

    def test_the_push_preflight_asks_for_the_environment_of_the_run(self):
        envs = json.dumps([{"name": "dev", "reviewers": 1, "branch_policy": None}, {"name": "qa", "reviewers": 0, "branch_policy": {"protected_branches": False, "custom_branch_policies": True}}])

        def route(a, c, e):
            cmd = " ".join(a)
            if a[:2] == ["gh", "api"] and "/environments" in cmd:
                return Out(0, envs, "")
            if a[:2] == ["gh", "api"] and "actions/runners" in cmd:
                return Out(0, "1" if "online" in cmd else "0", "")
            if a[:2] == ["gh", "api"] and "actions/workflows" in cmd:
                return Out(0, json.dumps({"workflows": [{"path": ".github/workflows/deploy-apps.yaml", "state": "active"}]}), "")
            if a[:3] == ["gh", "run", "list"]:
                return Out(0, "[]", "")
            if a[:2] == ["kind", "get"]:
                return Out(0, "", "")
            if a[:2] == ["gh", "api"] and "hooks" in cmd:
                return Out(0, "0", "")
            return None

        for env, ok in (("qa", 0), ("dev", 1)):
            ctx = self.ctx("push", [route], env=env)
            drv = self.push(ctx)
            drv.published_empty = lambda: True
            drv.preflight(ctx)
            self.assertEqual(ctx.failed, ok, env)
            self.assertIn(f"the Environment {env} exists and has no required reviewer", read_text_of(ctx.path("checks.tsv")))


PROMO_TAGS = {"app1": "sha-a000001", "app2": "sha-b000002", "php-web-app": "sha-c000003"}
PROMO_LAG = "sha-9422a87"
PROMO_OVERLAY = "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - ../../base\nimages:\n  - name: ghcr.io/triplom/{app}\n    newTag: {tag}\n"
LAG_FILE = "apps/app2/overlays/qa/kustomization.yaml"
BOT = {"GIT_AUTHOR_NAME": "github-actions[bot]", "GIT_AUTHOR_EMAIL": "bot@example.invalid", "GIT_COMMITTER_NAME": "github-actions[bot]", "GIT_COMMITTER_EMAIL": "bot@example.invalid"}


def promotion_origin(tmp, tags=None):
    """The local origin of the promotion scenario: three applications with the overlays dev, qa and prod on the same tags (as main has them), and the real scripts/promote/promote.py."""
    origin = Origin(tmp)
    for app, tag in (tags or PROMO_TAGS).items():
        for env in ("dev", "qa", "prod"):
            write(os.path.join(origin.seed, "apps", app, "overlays", env, "kustomization.yaml"), PROMO_OVERLAY.format(app=app, tag=tag))
    write(os.path.join(origin.seed, "scripts", "promote", "promote.py"), real_text("scripts", "promote", "promote.py"))
    git("add", "-A", cwd=origin.seed)
    git("commit", "-q", "-m", "the overlays of the promotion", cwd=origin.seed)
    git("push", "-q", "origin", "HEAD:main", cwd=origin.seed)
    return origin


def qa_tags(origin, ref="main"):
    out = {}
    for app in PROMO_TAGS:
        text = git("show", f"{ref}:apps/{app}/overlays/qa/kustomization.yaml", cwd=origin.bare)
        out[app] = text.split("newTag:")[1].split()[0]
    return out


class PromotionDriver(FakeDriver):
    """A treatment that promotes: what the workflow does is done for real (the real promote.py in a clone of the origin, a commit of the bot, a branch, a merge), what the cluster does is a table of
    tags. `pull` is the mechanism of pull (a pull request that the runner merges), otherwise push (one job that commits to main and applies). The switches break one step at a time."""
    workflow = "promote-apps.yaml"
    manual_action = "THE ACTION OF A FIRST DEPLOY (a promotion must not use it)"
    promotion_job = "Promote all dev to qa"
    head_branch = "promote/qa-all-700"
    no_change = False
    handoff_error = None
    restart = None
    pr_base = None
    baseline_live = None   # what the cluster runs for the lagging application after the baseline (not the prepared tag)
    touch_main = False     # a person commits to main while the run is on
    commit_tag = None      # the commit of the workflow names this tag instead of the tag of dev
    commit_extra = False   # the commit of the workflow changes a second file
    commit_bot = True      # the commit of the workflow is the bot's
    late = 0               # seconds added to ready and all_ready

    def __init__(self, origin, tmp, pull=False, fail=None):
        super().__init__(origin, fail)
        self.tmp, self.pull = tmp, pull
        self.treatment = "pull-polling" if pull else "push"
        self.promotion_commits = 3 if pull else 2
        self.promotion_workflow = "promote.yaml" if pull else "promote-apps.yaml"
        self.live, self.dispatched, self.merged, self.uids = {}, [], [], {}
        self.at = {}

    def promotion_preflight(self, ctx):
        self.calls.append("promotion_preflight")
        ctx.check("the promotion workflow is idle", self.fail != "promotion_preflight")

    def base_branch(self, ctx):
        self.calls.append("base_branch")
        return f"promo-{ctx.run_id}" if self.pull else None

    def ref(self, branch):
        return branch or "main"

    def bring_up(self, ctx, work):
        self.calls.append("bring_up")
        self.at["bring_up"] = qa_tags(self.origin)["app2"]

    def deploy_baseline(self, ctx, work, base_sha):
        self.calls.append("deploy_baseline")
        self.baseline_sha = base_sha
        branch = next((b for b in (f"promo-{ctx.run_id}",) if self.origin.head_of(b)), None)
        self.live = qa_tags(self.origin, branch or "main")
        if self.baseline_live:
            self.live["app2"] = self.baseline_live
        self.at["baseline"] = dict(self.live)
        self.uids = {a: f"u-{a}" for a in self.live}
        return self.live["app1"]

    def run_git(self, d, *args, bot=False):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", **(BOT if bot else {"GIT_AUTHOR_NAME": "seed", "GIT_AUTHOR_EMAIL": "seed@example.invalid", "GIT_COMMITTER_NAME": "seed", "GIT_COMMITTER_EMAIL": "seed@example.invalid"}))
        r = subprocess.run(["git", *args], cwd=d, env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        return r.stdout.strip()

    def workflow_commit(self, ref, push_to):
        """What promote.py of the workflow does: the real script on a clone of `ref`, one commit of the bot, pushed to `push_to`; None when there was nothing to promote."""
        d = tempfile.mkdtemp(dir=self.tmp)
        self.run_git(d, "clone", "-q", self.origin.bare, ".")
        self.run_git(d, "checkout", "-q", ref)
        if push_to != ref:
            self.run_git(d, "checkout", "-q", "-b", push_to)
        r = subprocess.run([sys.executable, os.path.join(d, "scripts", "promote", "promote.py"), "--from", "dev", "--to", "qa", "--all"], cwd=d, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        if self.commit_tag:
            target = os.path.join(d, LAG_FILE)
            write(target, re.sub(r"newTag: \S+", f"newTag: {self.commit_tag}", cat(target)))
        if self.commit_extra:
            write(os.path.join(d, "NOTES.md"), "a second file\n")
        self.run_git(d, "add", "-A")
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=d).returncode == 0 or self.no_change:
            return None
        self.run_git(d, "commit", "-q", "-m", "promote(all): dev -> qa", bot=self.commit_bot)
        self.run_git(d, "push", "-q", "origin", f"HEAD:refs/heads/{push_to}")
        return self.run_git(d, "rev-parse", "HEAD")

    def promote_dispatch(self, ctx, work, branch, source, target, applications):
        self.calls.append("promote_dispatch")
        self.dispatched.append({"branch": branch, "source": source, "target": target, "applications": applications})
        self.at["main_at_dispatch"] = self.origin.head()
        ctx.clock.sleep(20)
        if self.pull:
            self.head_sha = self.workflow_commit(branch, self.head_branch)
        else:
            self.head_sha = self.workflow_commit("main", "main")
            if self.head_sha:
                self.live = qa_tags(self.origin)
        if self.restart:
            self.uids[self.restart] = "u-restarted"
        if self.touch_main:
            write(os.path.join(self.origin.seed, "NOTES.md"), "a person was here\n")
            git("add", "-A", cwd=self.origin.seed)
            git("commit", "-q", "-m", "a person commits to main", cwd=self.origin.seed)
            git("push", "-q", "origin", "HEAD:main", cwd=self.origin.seed)
        return "700"

    def promote_handoff(self, ctx, work, branch, run_id):
        self.calls.append("promote_handoff")
        if self.handoff_error:
            raise self.handoff_error
        if not self.pull:
            return {}
        d = tempfile.mkdtemp(dir=self.tmp)
        self.run_git(d, "clone", "-q", self.origin.bare, ".")
        self.run_git(d, "checkout", "-q", branch)
        ctx.clock.sleep(15)
        ts = ctx.clock.utc_ms()
        self.run_git(d, "merge", "-q", "--no-ff", "-m", "Merge pull request #7", f"origin/{self.head_branch}")
        self.run_git(d, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        self.live = qa_tags(self.origin, branch)
        return {"number": 7, "head": self.head_branch, "head_sha": self.head_sha, "commit": self.run_git(d, "rev-parse", "HEAD"), "merged_at": ts, "action": "the merge of the pull request", "ts": ts}

    def promotion_commit(self, ctx, work, prep_sha, promo):
        self.calls.append("promotion_commit")
        return promo["head_sha"] if self.pull else self.origin.head()

    def collect_promotion(self, ctx, work, run_id, ts_action, promo, commit, app, dev_tag):
        self.calls.append("collect_promotion")
        self.collected = (run_id, promo, commit, app, dev_tag)
        self.at["tree_at_collect"] = git("rev-parse", f"{self.ref(self.pull and f'promo-{ctx.run_id}')}^{{tree}}", cwd=self.origin.bare)
        order = ([("manifest_committed", 55), ("change_detected", 170), ("apply_started", 171), ("apply_finished", 175), ("ready", 185), ("all_ready", 185)] if self.pull else
                 [("change_detected", 12), ("manifest_committed", 15), ("apply_started", 16), ("apply_finished", 20), ("ready", 30), ("all_ready", 30)])
        E.append(ctx.events, [E.make(ctx.run_id, ctx.scenario, ctx.treatment, n, "harness", ts=shift(ts_action, d + (self.late if n in ("ready", "all_ready") else 0)), env=ctx.env, app=app if n in ("apply_finished", "ready") else None) for n, d in order])

    def promotion_cleanup(self, ctx, work, branch, promo):
        self.calls.append("promotion_cleanup")
        if self.pull:
            git("push", "-q", "origin", "--delete", self.head_branch, cwd=self.origin.seed)

    def promotion_checks(self, ctx, run_id):
        self.calls.append("promotion_checks")

    def abort(self, ctx):
        self.calls.append("abort")
        if self.pull and self.origin.head_of(self.head_branch):
            git("push", "-q", "origin", "--delete", self.head_branch, cwd=self.origin.seed)

    def reported(self, ctx, conclusion):
        return "success"


class PromotionScenarioTests(unittest.TestCase):
    """The scenario `promotion` (spec 013e) against a fake world in which the workflow of each treatment really runs promote.py on a local origin, with a cluster that is a table of tags."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = promotion_origin(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, treatment="push", fail=None, missing=(), dry_run=None, tags=None, **driver):
        pull = treatment != "push"
        self.drv = PromotionDriver(self.origin, self.tmp, pull=pull, fail=fail)
        for k, v in driver.items():
            setattr(self.drv, k, v)
        sh = FakeSh()
        ctx = make_ctx(self.tmp, sh, treatment=treatment, scenario="promotion", env="qa")
        ctx.repo = os.path.join(self.tmp, "repo")
        self.namespaces = set()
        self.missing = set(missing)
        drv = self.drv

        def kube(a, c, e):
            if a[0] != "kubectl" or "-n" not in a:
                return None
            ns = a[a.index("-n") + 1]
            self.namespaces.add(ns)
            app = ns.rsplit("-", 1)[0]
            if "deployment" in a:
                return Out(0, json.dumps(deployment(tag=drv.live[app])), "") if app in drv.live else Out(1, "", "NotFound")
            if "pods" in a:
                return Out(0, json.dumps({"items": [{"metadata": {"uid": drv.uids.get(app, "u")}}]}), "")
            return None

        def promote_py(a, c, e):
            if len(a) > 1 and a[1].endswith(os.path.join("scripts", "promote", "promote.py")):
                if dry_run is not None:
                    return Out(0, dry_run, "")
                r = subprocess.run(a, capture_output=True, text=True, cwd=c)
                return Out(r.returncode, r.stdout, r.stderr)
            return None

        sh.routes.append(lambda a, c, e: Out(0, "", "") if a[:2] == ["git", "-C"] and "status" in a else None)
        sh.routes.append(lambda a, c, e: (Out(1, "", "not found") if a[-1] in self.missing else Out(0, "sha256:x\n", "")) if "registry-exists.sh" in " ".join(a) else None)
        sh.routes.append(promote_py)
        sh.routes.append(kube)
        sh.routes.append(world_routes(self.origin, self.drv, {"uid": "u"}))
        self.sh = sh
        work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "work", "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.gh = FakeGh(self.origin, work.dir)
        self.gh.clock, self.gh.commits_tag = ctx.clock, False
        return ctx, work

    def run_scenario(self, treatment="push", **kw):
        ctx, work = self.build(treatment, **kw)
        before = self.origin.head()
        rc = scenarios.promotion(ctx, self.drv, work, self.gh)
        return ctx, work, rc, before

    def events(self, ctx):
        return read_rows(ctx.events)

    def names(self, ctx):
        return [r["event"] for r in self.events(ctx)]

    def failed_checks(self, ctx):
        return [line for line in cat(ctx.path("checks.tsv")).splitlines() if line.endswith("FAIL")]

    def tree(self, ref):
        return git("rev-parse", f"{ref}^{{tree}}", cwd=self.origin.bare)

    # -- the registry
    def test_promotion_is_registered_with_its_abort_and_runs_on_qa_with_the_parameters_of_the_matrix(self):
        run_fn, abort_fn = scenarios.SCENARIOS["promotion"]
        self.assertTrue(callable(run_fn) and callable(abort_fn))
        self.assertIsNot(abort_fn, scenarios.abort)
        self.assertEqual(scenarios.ENVIRONMENTS, {"promotion": "qa"})
        self.assertEqual((scenarios.environment("promotion"), scenarios.environment("rollback"), scenarios.environment("scale-10")), ("qa", "dev", "dev"))
        params = json.loads(cat(os.path.join(SRC_ROOT, "experiments", "matrix.json")))["parameters"]["promotion"]
        self.assertEqual(params, {"source": scenarios.PROMOTION_SOURCE, "target": "qa", "lag_app": scenarios.PROMOTION_LAG_APP, "lag_tag": scenarios.PROMOTION_LAG_TAG, "ready_limit_seconds": scenarios.PROMOTION_READY_LIMIT})
        self.assertEqual((scenarios.PROMOTION_SOURCE, scenarios.PROMOTION_LAG_APP, scenarios.PROMOTION_LAG_TAG), ("dev", "app2", "sha-9422a87"))

    def test_run_py_makes_the_context_of_the_environment_of_the_scenario(self):
        text = cat(os.path.join(SRC_ROOT, "experiments", "run.py"))
        self.assertIn("env=scenarios.environment(a.scenario)", text)

    # -- push
    def test_push_prepares_main_promotes_by_the_workflow_and_ends_with_the_tree_it_started_with(self):
        ctx, work, rc, before = self.run_scenario("push")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        log = git("log", "--format=%H|%an|%s", f"{before}..main", cwd=self.origin.bare).split("\n")
        self.assertEqual(len(log), 2, "the preparation and the promotion")
        (promo, promo_author, _), (prep, prep_author, prep_subject) = [l.split("|", 2) for l in log]
        self.assertEqual((prep_author, promo_author), ("experiment-runner", "github-actions[bot]"))
        self.assertEqual(git("show", "--name-only", "--format=", prep, cwd=self.origin.bare).split(), [LAG_FILE])
        self.assertEqual(git("show", "--numstat", "--format=", prep, cwd=self.origin.bare).split()[:2], ["1", "1"])
        self.assertNotRegex(git("log", "-1", "--format=%B", prep, cwd=self.origin.bare), r"(?i)skip[ -]?ci")
        self.assertEqual(self.tree("main"), self.tree(before), "the promotion undid the preparation: nothing is reverted")
        self.assertEqual(self.drv.dispatched, [{"branch": None, "source": "dev", "target": "qa", "applications": "all"}])
        self.assertEqual(self.drv.at["bring_up"], PROMO_LAG, "the cluster is built after the preparation is on main")
        self.assertEqual(self.drv.at["baseline"]["app2"], PROMO_LAG)
        self.assertEqual(self.drv.baseline_sha, prep)
        order = self.drv.calls
        want = ["preflight", "promotion_preflight", "base_branch", "bring_up", "deploy_baseline", "connect", "begin", "promote_dispatch", "promote_handoff", "promotion_checks", "collect_promotion", "promotion_cleanup", "down"]
        self.assertEqual([c for c in order if c in want], want)
        self.assertEqual(self.drv.collected[3:], ("app2", PROMO_TAGS["app2"]))
        for c in self.sh.seen("promote.py"):
            self.assertIn("--dry-run", c[0], "the stimulus is the workflow, never the script run by hand")
        self.assertEqual(self.namespaces, {"app1-qa", "app2-qa", "php-web-app-qa"})
        ci = self.sh.seen("collect-ci-run.sh", "run-promotion")[0][0]
        self.assertEqual((ci[ci.index("--log") + 1], "--images" in ci), (self.drv.promotion_job, False), "the log of the job of the promotion, not the first job of the run")

    def test_push_result_is_needs_action_with_one_manual_action_and_one_file_two_lines(self):
        ctx, work, rc, before = self.run_scenario("push")
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["scenario"], r["treatment"], r["class"], r["reported"], r["reached"], r["service_kept"], len(r["manual_actions"]), r["files_touched"], r["lines_changed"]),
                         ("promotion", "push", "needs-action", "success", True, True, 1, 1, 2))
        self.assertEqual(r["manual_actions"][0]["action"], "dispatch of promote-apps.yaml on main")
        state = cat(ctx.path("state.csv"))
        for key in ("base_commit,", "preparation_commit,", "lag_app,app2", f"lag_tag,{PROMO_LAG}", f"promoted_tag,{PROMO_TAGS['app2']}", "promotion_commit,"):
            self.assertIn(key, state)

    # -- pull
    def test_pull_prepares_a_branch_merges_the_pull_request_and_leaves_main_and_the_branches_as_they_were(self):
        ctx, work, rc, before = self.run_scenario("pull-polling")
        self.assertEqual((rc, ctx.failed), (0, 0), cat(ctx.path("checks.tsv")))
        self.assertEqual(self.origin.head(), before, "main of the repository is never touched")
        self.assertIsNone(self.origin.head_of(f"promo-{ctx.run_id}"), "the base branch of the run is deleted")
        self.assertIsNone(self.origin.head_of("promote/qa-all-700"), "the promotion branch of the run is deleted")
        self.assertEqual(self.drv.dispatched, [{"branch": f"promo-{ctx.run_id}", "source": "dev", "target": "qa", "applications": "all"}])
        self.assertEqual(self.drv.at["main_at_dispatch"], before)
        self.assertEqual(self.drv.at["tree_at_collect"], self.tree(before), "the base branch holds the tree main held, once the promotion is merged")
        self.assertEqual(self.drv.at["bring_up"], PROMO_TAGS["app2"], "main was not prepared: the preparation is on the branch")
        self.assertEqual(self.drv.at["baseline"]["app2"], PROMO_LAG)
        order = self.drv.calls
        want = ["preflight", "promotion_preflight", "base_branch", "bring_up", "deploy_baseline", "begin", "promote_dispatch", "promote_handoff", "promotion_checks", "collect_promotion", "promotion_cleanup", "down"]
        self.assertEqual([c for c in order if c in want], want)

    def test_pull_result_has_two_manual_actions_the_dispatch_and_the_merge_and_records_the_pull_request(self):
        ctx, work, rc, before = self.run_scenario("pull-polling")
        r = read_json(ctx.path("result.json"))
        self.assertEqual((r["scenario"], r["treatment"], r["class"], r["reached"], len(r["manual_actions"]), r["files_touched"], r["lines_changed"]), ("promotion", "pull-polling", "needs-action", True, 2, 1, 2))
        self.assertEqual([a["action"] for a in r["manual_actions"]], [f"dispatch of promote.yaml on promo-{ctx.run_id}", "the merge of the pull request"])
        self.assertLess(r["manual_actions"][0]["ts"], r["manual_actions"][1]["ts"])
        state = cat(ctx.path("state.csv"))
        for key in ("base_branch,promo-run-1", "pull_request,7", "merge_commit,", "promotion_commit,", "variant,poll"):
            self.assertIn(key, state)
        self.assertEqual(self.names(ctx).count("manual_action"), 1, "the merge is in manual_actions, not an event of the chain")

    def manual_action_event(self, treatment, want):
        ctx, work, rc, before = self.run_scenario(treatment)
        action = [r for r in self.events(ctx) if r["event"] == "manual_action"]
        self.assertEqual(len(action), 1, treatment)
        self.assertEqual(action[0]["detail"]["action"], want(ctx), treatment)
        self.assertNotIn("first deploy", cat(ctx.path("result.json")).lower(), treatment)
        self.assertNotIn("root.sh", cat(ctx.path("result.json")), treatment)

    def test_the_manual_action_event_of_push_names_the_dispatch_of_the_promotion_workflow_on_main_and_not_the_action_of_a_first_deploy(self):
        self.manual_action_event("push", lambda ctx: "dispatch of promote-apps.yaml on main")

    def test_the_manual_action_event_of_pull_names_the_dispatch_of_the_promotion_workflow_on_the_base_branch_and_not_the_action_of_a_first_deploy(self):
        self.manual_action_event("pull-polling", lambda ctx: f"dispatch of promote.yaml on promo-{ctx.run_id}")

    # -- the events
    def events_of(self, treatment):
        ctx, work, rc, before = self.run_scenario(treatment)
        rows = self.events(ctx)
        self.assertEqual({r["env"] for r in rows if r["event"] != "clock_offset"}, {"qa"}, treatment)
        self.assertEqual([r["app"] for r in rows if r["event"] in ("apply_finished", "ready")], ["app2", "app2"], treatment)
        self.assertIn("valid and complete", cat(ctx.path("validate.txt")), treatment)
        self.assertIn("manual_action->all_ready", cat(ctx.path("intervals.csv")), treatment)
        self.assertEqual(self.names(ctx).count("manual_action"), 1, treatment)
        return [r["event"] for r in rows if r["event"] in ("manifest_committed", "change_detected")]

    def test_the_events_of_push_are_valid_complete_in_qa_and_only_the_promoted_application_has_apply_finished_and_ready(self):
        self.assertEqual(self.events_of("push"), ["change_detected", "manifest_committed"], "the job starts, then it commits")

    def test_the_events_of_pull_are_valid_complete_in_qa_and_the_merge_comes_before_the_detection(self):
        self.assertEqual(self.events_of("pull-polling"), ["manifest_committed", "change_detected"])

    # -- what is refused before anything is published
    def refused(self, treatment="push", **kw):
        ctx, work = self.build(treatment, **kw)
        before = self.origin.head()
        with self.assertRaises(Refused) as cm:
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(self.origin.head(), before, "nothing is published")
        self.assertNotIn("bring_up", self.drv.calls)
        self.assertEqual(self.drv.dispatched, [])
        self.assertEqual(os.path.isfile(ctx.state_file) and "PREP_SHA" in cat(ctx.state_file), False)
        return str(cm.exception)

    def test_a_lagging_tag_that_is_not_in_the_registry_is_refused(self):
        self.assertIn(PROMO_LAG, self.refused(missing={PROMO_LAG}))

    def test_a_lagging_tag_that_is_the_tag_of_dev_is_refused(self):
        for env in ("dev", "qa", "prod"):
            write(os.path.join(self.origin.seed, "apps", "app2", "overlays", env, "kustomization.yaml"), PROMO_OVERLAY.format(app="app2", tag=PROMO_LAG))
        git("add", "-A", cwd=self.origin.seed)
        git("commit", "-q", "-m", "app2 is on the lagging tag", cwd=self.origin.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.origin.seed)
        self.assertIn("differs", self.refused())

    def test_a_qa_that_is_not_the_dev_of_main_is_refused_because_the_promotion_would_not_undo_the_preparation(self):
        write(os.path.join(self.origin.seed, "apps", "app1", "overlays", "qa", "kustomization.yaml"), PROMO_OVERLAY.format(app="app1", tag="sha-d000004"))
        git("add", "-A", cwd=self.origin.seed)
        git("commit", "-q", "-m", "qa is behind dev on app1", cwd=self.origin.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.origin.seed)
        self.assertIn("nothing to undo", self.refused())

    def test_a_dry_run_that_plans_anything_but_one_change_is_refused_before_the_preparation_is_published(self):
        for plan in ("RESULT nothing to promote: qa already has the tags of dev\n", f"CHANGE app2 ghcr.io/triplom/app2 {PROMO_LAG} -> {PROMO_TAGS['app2']}\nCHANGE app1 ghcr.io/triplom/app1 x -> y\nRESULT 2\n",
                     f"CHANGE app1 ghcr.io/triplom/app1 x -> y\nRESULT 1\n"):
            self.tearDown()
            self.setUp()
            self.refused(dry_run=plan)

    # -- what fails after it is published ends in the abort, which restores the tree
    def test_a_promotion_that_changes_nothing_fails_and_the_abort_reverts_the_preparation_on_main(self):
        ctx, work = self.build("push", no_change=True)
        before = self.origin.head()
        base_tree = self.tree(before)
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("moved by exactly two commits", "\n".join(self.failed_checks(ctx)))
        self.assertNotEqual(self.tree("main"), base_tree)
        rc = scenarios.abort_promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(rc, 0)
        self.assertEqual(self.tree("main"), base_tree)
        self.assertEqual(git("log", "-1", "--format=%an", cwd=self.origin.bare), "experiment-runner")
        self.assertIn("abort", self.drv.calls)
        self.assertFalse(os.path.isfile(ctx.state_file))

    def test_a_pull_request_that_never_appears_fails_and_the_abort_deletes_the_branches_and_touches_main_not_at_all(self):
        ctx, work = self.build("pull-polling", handoff_error=RuntimeError("no pull request of the run appeared within 300 s"))
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIsNotNone(self.origin.head_of(f"promo-{ctx.run_id}"))
        rc = scenarios.abort_promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(rc, 0)
        self.assertEqual(self.origin.head(), before)
        self.assertIsNone(self.origin.head_of(f"promo-{ctx.run_id}"))
        self.assertIsNone(self.origin.head_of("promote/qa-all-700"))
        self.assertIn("abort", self.drv.calls)

    def test_a_merge_that_is_refused_ends_in_the_same_abort(self):
        ctx, work = self.build("pull-polling", handoff_error=RuntimeError("gh pr merge 7 failed: not mergeable"))
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        scenarios.abort_promotion(ctx, self.drv, work, self.gh)
        self.assertIsNone(self.origin.head_of(f"promo-{ctx.run_id}"))
        self.assertIsNone(self.origin.head_of("promote/qa-all-700"))

    def test_an_abort_after_a_finished_push_run_changes_nothing_and_an_abort_before_the_preparation_neither(self):
        ctx, work, rc, before = self.run_scenario("push")
        head = self.origin.head()
        self.assertEqual(scenarios.abort_promotion(ctx, self.drv, work, self.gh), 0)
        self.assertEqual(self.origin.head(), head)
        ctx, work = self.build("push")
        self.assertEqual(scenarios.abort_promotion(ctx, self.drv, work, self.gh), 0)
        self.assertEqual(self.origin.head(), head)

    def test_the_abort_while_the_promotion_commit_is_on_main_leaves_it_because_the_tree_is_the_one_before(self):
        ctx, work = self.build("push", handoff_error=RuntimeError("the run was cancelled"))
        before = self.origin.head()
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(self.tree("main"), self.tree(before), "the dispatched job had promoted")
        count = int(git("rev-list", "--count", "main", cwd=self.origin.bare))
        scenarios.abort_promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(int(git("rev-list", "--count", "main", cwd=self.origin.bare)), count, "nothing is added when the trees are equal")

    # -- what the promotion must not do
    def test_an_application_that_was_restarted_by_the_promotion_fails_the_cell(self):
        ctx, work, rc, before = self.run_scenario("push", restart="app1")
        self.assertEqual(rc, 1)
        self.assertIn("were not restarted", "\n".join(self.failed_checks(ctx)))

    def test_the_promotion_of_another_tag_than_the_one_of_dev_fails_the_cell(self):
        ctx, work = self.build("push")
        orig = self.drv.promote_dispatch

        def wrong(ctx, work, branch, source, target, applications):
            run = orig(ctx, work, branch, source, target, applications)
            self.drv.live["app2"] = "sha-eeeeeee"
            return run
        self.drv.promote_dispatch = wrong
        rc = scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(rc, 1)
        self.assertIn("runs the tag of dev", "\n".join(self.failed_checks(ctx)))


    # -- what the scenario does when the world is not as it must be: each deviation is one switch of the fake world and one check that must fail
    def failed_text(self, ctx):
        return "\n".join(self.failed_checks(ctx))

    def test_a_preparation_of_two_files_is_refused_before_it_is_published(self):
        ctx, work = self.build("push")
        before = self.origin.head()
        make = work.commit_lag

        def two_files(*a, **kw):
            make(*a, **kw)
            write(os.path.join(work.dir, "NOTES.md"), "a second file\n")
            work.git("add", "-A")
            work.git("commit", "-q", "--amend", "--no-edit")
            return work.head()
        work.commit_lag = two_files
        with self.assertRaises(Refused):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("changes one file", self.failed_text(ctx))
        self.assertEqual(self.origin.head(), before, "nothing is published")
        self.assertFalse(os.path.isfile(ctx.state_file) and "PREP_SHA" in cat(ctx.state_file))

    def test_the_state_is_saved_before_the_publication_so_that_a_publication_that_fails_after_the_push_can_be_aborted(self):
        ctx, work = self.build("push")
        base_tree = self.tree(self.origin.head())
        publish = work.publish_lag

        def pushed_then_dropped(branch):
            publish(branch)
            raise RuntimeError("the connection dropped after the push")
        work.publish_lag = pushed_then_dropped
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("PREP_SHA", cat(ctx.state_file))
        self.assertNotEqual(self.tree("main"), base_tree, "the preparation is on main")
        scenarios.abort_promotion(ctx, self.drv, work, self.gh)
        self.assertEqual(self.tree("main"), base_tree, "the abort reverted it")

    def test_a_baseline_that_is_not_the_prepared_state_stops_the_run_before_the_dispatch(self):
        ctx, work = self.build("push", baseline_live=PROMO_TAGS["app2"])
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("runs the lagging tag", self.failed_text(ctx))
        self.assertEqual(self.drv.dispatched, [])

    def test_a_pull_run_that_finds_main_changed_by_someone_fails(self):
        ctx, work = self.build("pull-polling", touch_main=True)
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("main is where it was", self.failed_text(ctx))

    def test_a_promotion_that_leaves_another_tree_than_the_one_before_fails_although_it_is_one_file_and_two_lines(self):
        ctx, work = self.build("push", commit_tag="sha-eeeeeee")
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        failed = self.failed_text(ctx)
        self.assertIn("holds the tree it held before the run", failed)
        self.assertNotIn("one file and two lines", failed)

    def test_a_promotion_commit_that_changes_a_second_file_fails(self):
        ctx, work = self.build("push", commit_extra=True)
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertIn("changes the same one file and two lines", self.failed_text(ctx))

    def test_a_promotion_commit_that_a_person_made_fails(self):
        for treatment in ("push", "pull-polling"):
            self.tearDown()
            self.setUp()
            ctx, work = self.build(treatment, commit_bot=False)
            with self.assertRaises(RuntimeError, msg=treatment):
                scenarios.promotion(ctx, self.drv, work, self.gh)
            self.assertIn("the bot's, not a person's", self.failed_text(ctx), treatment)

    def test_an_application_that_is_ready_after_the_limit_fails_the_cell(self):
        ctx, work = self.build("push", late=scenarios.PROMOTION_READY_LIMIT + 60)
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)
        self.assertRegex(self.failed_text(ctx), r"was Ready \d+ s after the request at the latest")

    def test_a_promotion_run_that_did_not_succeed_fails_the_cell_naming_the_conclusion(self):
        for treatment in ("push", "pull-polling"):
            self.tearDown()
            self.setUp()
            ctx, work = self.build(treatment)
            self.gh.conclusion = "failure"
            with self.assertRaises(RuntimeError, msg=treatment):
                scenarios.promotion(ctx, self.drv, work, self.gh)
            self.assertIn("the run ended with the conclusion success", self.failed_text(ctx), treatment)

    def test_a_kubeconfig_of_the_user_that_changed_during_the_run_fails_the_cell(self):
        ctx, work = self.build("push")
        real = scenarios.real_kube_sha
        scenarios.real_kube_sha = lambda: "after"
        try:
            self.assertEqual(scenarios.finish(ctx, self.drv, "before", 8), 1)
            self.assertIn("byte-identical", self.failed_text(ctx))
            ctx2, _ = self.build("push")
            self.assertEqual(scenarios.finish(ctx2, self.drv, "after", 8), 0)
        finally:
            scenarios.real_kube_sha = real

    def test_an_abort_that_cannot_revert_the_preparation_says_so_and_fails(self):
        ctx, work = self.build("push", no_change=True)
        with self.assertRaises(RuntimeError):
            scenarios.promotion(ctx, self.drv, work, self.gh)

        def refused(sha):
            raise RuntimeError("the revert could not be pushed")
        work.revert = refused
        lines = []
        ctx.out = lines.append
        self.assertEqual(scenarios.abort_promotion(ctx, self.drv, work, self.gh), 1)
        self.assertIn("must be put back by hand", "\n".join(lines))


class PromotionGitTests(unittest.TestCase):
    """The preparation of the promotion (spec 013e, e2) against a local bare repository: one commit of one file and two lines, not published until the checks have looked at it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.origin = promotion_origin(self.tmp)
        self.work = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "clone"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self.work.clone()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def lag(self, **kw):
        args = dict(app="app2", env="qa", tag=PROMO_LAG, message="test(013e): the qa tag of app2 one release behind")
        args.update(kw)
        return self.work.commit_lag(args["app"], args["env"], args["tag"], args["message"], args.get("branch"))

    def test_the_lag_is_one_commit_of_one_file_and_two_lines_by_the_runner_and_is_published_when_asked(self):
        base = self.work.head()
        sha = self.lag()
        self.assertEqual(self.origin.head(), base, "committed, not published")
        self.assertEqual(self.work.numstat(sha), (1, 2))
        self.assertEqual(self.work.changed_files(sha), [LAG_FILE])
        self.assertEqual(git("log", "-1", "--format=%an", sha, cwd=self.work.dir), "experiment-runner")
        self.assertEqual(self.work.publish_lag(None), sha)
        self.assertEqual(self.origin.head(), sha)
        self.assertEqual(self.work.overlay_tag("app2", "qa"), PROMO_LAG)
        self.assertEqual(self.work.overlay_tag("app2"), PROMO_TAGS["app2"], "the dev overlay is untouched")

    def test_on_a_branch_main_does_not_move_and_the_clone_is_back_on_main(self):
        base = self.origin.head()
        sha = self.lag(branch="promo-run-1")
        self.assertIsNone(self.origin.head_of("promo-run-1"))
        self.assertEqual(self.work.publish_lag("promo-run-1"), sha)
        self.assertEqual((self.origin.head(), self.origin.head_of("promo-run-1")), (base, sha))
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.work.dir), "main")
        self.assertEqual(self.work.overlay_tag("app2", "qa", "promo-run-1"), PROMO_LAG)
        self.assertEqual(self.work.overlay_tag("app2", "qa"), PROMO_TAGS["app2"])
        self.assertEqual(git("rev-parse", f"{sha}^", cwd=self.work.dir), base)

    def test_what_is_not_a_lag_is_refused_and_nothing_is_committed_or_published(self):
        base, head = self.origin.head(), self.work.head()
        for bad in (dict(tag="latest"), dict(tag="sha-ABCDEF0"), dict(tag="sha-123"), dict(tag=PROMO_TAGS["app2"]), dict(app="app9"), dict(env="dev"), dict(env="staging"),
                    dict(message="test: x [skip ci]"), dict(message="test: x [ci skip]"), dict(message="test: x\n\nskip-ci"), dict(branch="main"), dict(branch="feature/x"), dict(branch="promo-"), dict(branch="promo-a..b"),
                    dict(branch="promo-x y")):
            with self.assertRaises(Refused, msg=str(bad)):
                self.lag(**bad)
            self.assertEqual((self.origin.head(), self.work.head(), git("status", "--porcelain", cwd=self.work.dir)), (base, head, ""), str(bad))

    def test_a_branch_that_is_not_a_promotion_branch_is_not_published(self):
        self.lag(branch="promo-run-1")
        for bad in ("main", "feature/x", "promo-", "promo-a..b"):
            with self.assertRaises(Refused, msg=bad):
                self.work.publish_lag(bad)
        self.assertIsNone(self.origin.head_of("promo-run-1"))
        self.assertIsNone(self.origin.head_of("feature/x"))

    def test_an_overlay_with_two_images_is_refused_and_the_clone_is_back_on_main_with_nothing_left(self):
        two = PROMO_OVERLAY.format(app="app2", tag=PROMO_TAGS["app2"]) + "  - name: ghcr.io/triplom/other\n    newTag: sha-d000004\n"
        write(os.path.join(self.origin.seed, LAG_FILE), two)
        git("add", "-A", cwd=self.origin.seed)
        git("commit", "-q", "-m", "an overlay with two images", cwd=self.origin.seed)
        git("push", "-q", "origin", "HEAD:main", cwd=self.origin.seed)
        self.work.clone()
        for branch in (None, "promo-run-1"):
            with self.assertRaises(Refused, msg=str(branch)) as cm:
                self.lag(branch=branch)
            self.assertIn("2 newTag lines", str(cm.exception))
            self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.work.dir), "main", str(branch))
            self.assertEqual(git("status", "--porcelain", cwd=self.work.dir), "", str(branch))
            self.assertEqual(self.work.head(), self.origin.head(), str(branch))

    def test_a_branch_that_exists_on_origin_is_never_overwritten(self):
        self.lag(branch="promo-run-1")
        self.work.publish_lag("promo-run-1")
        again = gitops.Work(core.Sh(), self.origin.bare, os.path.join(self.tmp, "clone2"), {"GIT_CONFIG_GLOBAL": "/dev/null"})
        again.clone()
        with self.assertRaises(Refused):
            again.commit_lag("app2", "qa", PROMO_LAG, "test: again", "promo-run-1")

    def test_the_tree_and_the_commits_after_a_commit_are_read_from_origin(self):
        base = self.work.head()
        self.assertEqual(self.work.tree_of("main"), self.tree_of(base))
        self.assertEqual(self.work.commits_after(base), [])
        prep = self.lag()
        self.work.publish_lag(None)
        d = tempfile.mkdtemp(dir=self.tmp)
        PromotionDriver(self.origin, self.tmp).run_git(d, "clone", "-q", self.origin.bare, ".")
        bot = PromotionDriver(self.origin, self.tmp).workflow_commit("main", "main")
        self.assertEqual(self.work.commits_after(base), [prep, bot])
        self.assertEqual(self.work.commits_after(prep), [bot])
        self.assertEqual(self.work.tree_of("main"), self.tree_of(base), "the promotion undid the preparation")

    def tree_of(self, sha):
        return git("rev-parse", f"{sha}^{{tree}}", cwd=self.origin.bare)

    def test_only_a_promotion_branch_of_a_run_is_deleted(self):
        self.lag(branch="promo-run-1")
        self.work.publish_lag("promo-run-1")
        for bad in ("main", "promote/qa-all-1", "promo-", "promo-a..b", "run-1-scale", ""):
            with self.assertRaises(Refused, msg=bad):
                self.work.delete_promotion_branch(bad)
        self.assertIsNotNone(self.origin.head_of("promo-run-1"))
        self.work.delete_promotion_branch("promo-run-1")
        self.assertIsNone(self.origin.head_of("promo-run-1"))


class PromotionDriverTests(unittest.TestCase):
    """The promotion methods of the drivers against a fake command runner: the commands they give GitHub, the cluster and the collectors, and what they refuse to do."""
    REPO_PULL = "triplom/infrastructure-repo-argocd"
    HEAD = "promote/qa-all-700"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "push"))
        os.makedirs(os.path.join(self.tmp, "pull"))
        self.prs, self.merge_rc, self.setting, self.dispatches, self.ref_deleted, self.run_state, self.merged = [], 0, False, [], [], ("in_progress", ""), False
        self.views_open, self.never_merges, self.dispatch_empty, self.list_empty, self.off_rc = 0, False, False, 0, 0
        self.off_ignored = False

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def pr(self, number=7, head=HEAD, base="promo-run-1", draft=False, oid="d" * 40):
        return {"number": number, "headRefName": head, "baseRefName": base, "isDraft": draft, "state": "OPEN", "headRefOid": oid}

    def world(self, a, c, e):
        cmd = " ".join(a)
        if "workflow-prs.sh" in cmd:
            if "--on" in a:
                self.setting = True
            elif "--off" in a:
                if self.off_rc:
                    return Out(self.off_rc, "", "cannot switch the setting off")
                self.setting = self.setting and self.off_ignored
            return Out(0, json.dumps({"repository": self.REPO_PULL, "can_approve_pull_request_reviews": self.setting}) + "\n", "")
        if a[:3] == ["gh", "workflow", "run"]:
            self.dispatches.append(a[3:])
            return Out(0, "", "")
        if a[:3] == ["gh", "run", "list"] and "workflow_dispatch" in cmd:
            return Out(0, "" if self.dispatch_empty else "701\n", "")
        if a[:3] == ["gh", "run", "list"] and a[a.index("--json") + 1] == "status":
            return Out(0, "[]", "")
        if a[:3] == ["gh", "run", "list"]:
            return Out(0, "700\n", "")
        if a[:2] == ["gh", "api"] and a[2].endswith("actions/workflows"):
            return Out(0, json.dumps({"workflows": [{"path": ".github/workflows/promote.yaml", "state": "active"}, {"path": ".github/workflows/promote-apps.yaml", "state": "active"}]}), "")
        if a[:3] == ["gh", "run", "view"]:
            return Out(0, "\t".join(self.run_state) + "\n", "")
        if a[:3] == ["gh", "pr", "list"]:
            if self.list_empty > 0:
                self.list_empty -= 1
                return Out(0, "[]", "")
            return Out(0, json.dumps(self.prs), "")
        if a[:3] == ["gh", "pr", "merge"]:
            self.merged = self.merge_rc == 0
            return Out(self.merge_rc, "", "not mergeable" if self.merge_rc else "")
        if a[:3] == ["gh", "pr", "view"]:
            still_open = not self.merged or self.never_merges or self.views_open > 0
            if self.merged and self.views_open > 0:
                self.views_open -= 1
            return Out(0, json.dumps({"state": "OPEN" if still_open else "MERGED", "mergedAt": None if still_open else "2026-12-23T10:00:07Z", "mergeCommit": None if still_open else {"oid": "e" * 40}}), "")
        if a[:2] == ["gh", "api"] and "-X" in a and "DELETE" in a:
            self.ref_deleted.append(a[-1])
            return Out(0, "", "")
        return None

    def ctx(self, treatment, routes=()):
        ctx = make_ctx(self.tmp, FakeSh([*routes, self.world]), treatment=treatment, push_repo=os.path.join(self.tmp, "push"), scenario="promotion", env="qa")
        ctx.step("test")
        return ctx

    def push(self, ctx):
        drv = drivers.PushDriver(None, os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push"))
        drv.gh = gitops.Gh(ctx.sh, ctx.clock, drv.github_repo)
        return drv

    def pull(self, ctx):
        drv = drivers.PullPollDriver(None, SRC_ROOT, "")
        drv.gh = gitops.Gh(ctx.sh, ctx.clock, drv.github_repo)
        return drv

    def work(self, commits=("c" * 40,)):
        tmp = self.tmp

        class W:
            dir = os.path.join(tmp, "clone")

            def commits_after(self, base, ref="main"):
                return list(commits)

            def overlay_tag(self, app, env="dev", ref="main"):
                return "sha-aaaaaa1"

            def origin_main(self):
                return "c" * 40
        return W()

    # -- push
    def test_push_dispatches_promote_apps_on_main_with_the_inputs_and_finds_its_run(self):
        ctx = self.ctx("push")
        drv = self.push(ctx)
        self.assertEqual(drv.promote_dispatch(ctx, self.work(), None, "dev", "qa", "all"), "701")
        self.assertEqual(self.dispatches, [["promote-apps.yaml", "--repo", "triplom/infrastructure-repo", "--ref", "main", "-f", "source=dev", "-f", "target=qa", "-f", "applications=all"]])
        self.assertEqual(drv.promotion_job, "Promote all dev to qa")
        self.assertEqual(ctx.sh.seen("workflow-prs.sh"), [], "push needs no repository setting")

    def test_push_has_nothing_to_hand_over_and_the_commit_of_the_promotion_is_the_only_one_after_the_preparation(self):
        ctx = self.ctx("push")
        drv = self.push(ctx)
        before = len(ctx.sh.calls)
        self.assertEqual(drv.promote_handoff(ctx, self.work(), None, "701"), {})
        self.assertEqual(len(ctx.sh.calls), before)
        self.assertEqual(drv.promotion_commit(ctx, self.work(), "p" * 40, {}), "c" * 40)
        for commits in ((), ("a" * 40, "b" * 40)):
            with self.assertRaises(RuntimeError):
                drv.promotion_commit(ctx, self.work(commits), "p" * 40, {})
        self.assertEqual((drv.promotion_commits, drv.promotion_workflow, drv.base_branch(ctx)), (2, "promote-apps.yaml", None))

    def test_push_checks_that_the_promotion_job_ran_on_the_self_hosted_runner(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(0, json.dumps({"jobs": [{"name": "Promote all dev to qa", "labels": ["self-hosted", "linux", "kind"]}]}), "") if a[:2] == ["gh", "api"] and "jobs" in a[2] else None])
        drv = self.push(ctx)
        drv.promotion_job = "Promote all dev to qa"
        drv.gh = gitops.Gh(ctx.sh, ctx.clock, drv.github_repo)
        drv.promotion_checks(ctx, "701")
        self.assertEqual(ctx.failed, 0)
        drv.promotion_job = "Promote app2 dev to qa"
        drv.promotion_checks(ctx, "701")
        self.assertEqual(ctx.failed, 1)

    def pushed(self, ctx, sha):
        """What push_events.py promotion wrote for the PUSHED line of the log (the real collector is not run here)."""
        write(ctx.events, json.dumps({"event": "manifest_committed", "detail": {"commit": sha}}) + "\n")

    def test_push_collects_the_promotion_run_and_the_cluster_of_qa(self):
        ctx = self.ctx("push")
        drv = self.push(ctx)
        drv.promotion_inputs = {"source": "dev", "target": "qa", "applications": "all"}
        ctx.save(PREP_SHA="p" * 40)
        self.pushed(ctx, "c" * 40)
        drv.collect_promotion(ctx, self.work(), "701", ctx.clock.utc_ms(), {}, "c" * 40, "app2", "sha-bbbbbb2")
        pe = ctx.sh.seen("push_events.py", "promotion")[0][0]
        self.assertEqual(pe[2:4], ["promotion", "--repo"])
        for flag, value in (("--repo", "triplom/infrastructure-repo"), ("--commit", "p" * 40), ("--source", "dev"), ("--env", "qa"), ("--app", "app2"), ("--applications", "all"), ("--workflow-run", "701"), ("--run-id", "run-1"),
                            ("--scenario", "promotion")):
            self.assertEqual(pe[pe.index(flag) + 1], value, flag)
        self.assertEqual(pe.count("--app"), 1)
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual((cluster[cluster.index("--env") + 1], cluster[cluster.index("--expect-image") + 1], cluster[cluster.index("--kubeconfig") + 1]), ("qa", "ghcr.io/triplom/app2:sha-bbbbbb2", ctx.kubeconfig))
        self.assertEqual(cluster.count("--app"), 1)
        self.assertEqual(cluster[cluster.index("--app") + 1], "app2")
        self.assertEqual(ctx.failed, 0)

    def test_the_run_of_a_promotion_is_looked_up_by_the_commit_main_had_at_the_dispatch_and_not_by_the_commit_the_job_made(self):
        """A dispatched run has the head_sha of the ref at the dispatch (the preparation); the commit that the job adds to main is another one. The first real push run found it: the collector was asked for
        the run of the promotion commit and found none."""
        ctx = self.ctx("push")
        drv = self.push(ctx)
        drv.promotion_inputs = {"source": "dev", "target": "qa", "applications": "all"}
        ctx.save(PREP_SHA="p" * 40)
        self.pushed(ctx, "c" * 40)
        drv.collect_promotion(ctx, self.work(), "701", ctx.clock.utc_ms(), {}, "c" * 40, "app2", "sha-bbbbbb2")
        pe = ctx.sh.seen("push_events.py", "promotion")[0][0]
        self.assertNotEqual(pe[pe.index("--commit") + 1], "c" * 40)
        self.assertEqual(pe[pe.index("--commit") + 1], "p" * 40)

    def test_the_pushed_line_of_the_log_must_name_the_commit_the_job_added_to_main(self):
        for pushed, failed in (("c" * 40, 0), ("e" * 40, 1)):
            ctx = self.ctx("push")
            drv = self.push(ctx)
            drv.promotion_inputs = {"source": "dev", "target": "qa", "applications": "all"}
            ctx.save(PREP_SHA="p" * 40)
            self.pushed(ctx, pushed)
            drv.collect_promotion(ctx, self.work(), "701", ctx.clock.utc_ms(), {}, "c" * 40, "app2", "sha-bbbbbb2")
            self.assertEqual(ctx.failed, failed, pushed)
        self.assertIn("the PUSHED line names the commit the job added to main", "\n".join(l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")))

    def test_a_collector_that_failed_is_one_failed_check_and_the_pushed_line_is_not_compared_with_nothing(self):
        ctx = self.ctx("push", [lambda a, c, e: Out(1, "", "no run") if "push_events.py" in " ".join(a) else None])
        drv = self.push(ctx)
        drv.promotion_inputs = {"source": "dev", "target": "qa", "applications": "all"}
        ctx.save(PREP_SHA="p" * 40)
        drv.collect_promotion(ctx, self.work(), "701", ctx.clock.utc_ms(), {}, "c" * 40, "app2", "sha-bbbbbb2")
        self.assertEqual(ctx.failed, 1)
        self.assertNotIn("the PUSHED line names", cat(ctx.path("checks.tsv")))

    def test_a_promotion_without_the_preparation_in_the_state_is_refused_before_anything_is_collected(self):
        ctx = self.ctx("push")
        drv = self.push(ctx)
        drv.promotion_inputs = {"source": "dev", "target": "qa", "applications": "all"}
        with self.assertRaises(Refused):
            drv.collect_promotion(ctx, self.work(), "701", ctx.clock.utc_ms(), {}, "c" * 40, "app2", "sha-bbbbbb2")
        self.assertEqual(ctx.sh.seen("push_events.py"), [])

    def test_push_preflight_of_the_promotion_asks_that_promote_apps_is_active_and_idle(self):
        wf = lambda state, runs: (lambda a, c, e: Out(0, json.dumps({"workflows": [{"path": ".github/workflows/promote-apps.yaml", "state": state}]}), "") if a[:2] == ["gh", "api"] and "actions/workflows" in a[2] else (
            Out(0, json.dumps(runs), "") if a[:3] == ["gh", "run", "list"] else None))
        for state, runs, failed in (("active", [], 0), ("active", [{"status": "completed"}], 0), ("active", [{"status": "queued"}], 1), ("disabled_manually", [], 1)):
            ctx = self.ctx("push", [wf(state, runs)])
            self.push(ctx).promotion_preflight(ctx)
            self.assertEqual(ctx.failed, failed, (state, runs))
            self.assertIn("promote-apps", cat(ctx.path("checks.tsv")))

    # -- pull
    def test_pull_names_the_base_branch_after_the_run_and_the_root_application_follows_it(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        self.assertEqual(drv.base_branch(ctx), "promo-run-1")
        self.assertEqual(drv.root_revision, "promo-run-1")
        self.assertEqual((drv.promotion_commits, drv.promotion_workflow), (3, "promote.yaml"))

    def test_pull_preflight_records_the_setting_as_found_and_asks_that_promote_yaml_is_active_and_idle(self):
        wf = lambda a, c, e: Out(0, json.dumps({"workflows": [{"path": ".github/workflows/promote.yaml", "state": "active"}]}), "") if a[:2] == ["gh", "api"] and "actions/workflows" in a[2] else (
            Out(0, "[]", "") if a[:3] == ["gh", "run", "list"] else None)
        ctx = self.ctx("pull-polling", [wf])
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        self.assertEqual(ctx.failed, 0, cat(ctx.path("checks.tsv")))
        self.assertEqual(json.loads(cat(ctx.path("settings-before.json"))), {"repository": self.REPO_PULL, "can_approve_pull_request_reviews": False})
        call = ctx.sh.seen("workflow-prs.sh")[0][0]
        self.assertEqual((call[-3:], call[call.index("--repo") + 1]), (["--repo", self.REPO_PULL, "--status"], self.REPO_PULL))
        self.assertEqual(ctx.sh.seen("workflow-prs.sh", "--on"), [], "the pre-flight changes nothing")

    def test_a_setting_that_cannot_be_read_fails_the_preflight_and_no_dispatch_follows(self):
        for state in ("maybe", None, 1):
            self.setting = state
            ctx = self.ctx("pull-polling")
            drv = self.pull(ctx)
            drv.promotion_preflight(ctx)
            self.assertEqual(ctx.failed, 1, repr(state))
            self.assertIn("can be read", cat(ctx.path("checks.tsv")))
            with self.assertRaises(Refused, msg=repr(state)):
                drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
            self.assertEqual(self.dispatches, [])

    def test_a_dispatch_that_started_no_run_is_an_error_in_both_mechanisms(self):
        self.dispatch_empty = True
        for treatment, make, branch in (("push", self.push, None), ("pull-polling", self.pull, "promo-run-1")):
            ctx = self.ctx(treatment)
            drv = make(ctx)
            drv.promotion_preflight(ctx)
            with self.assertRaises(RuntimeError, msg=treatment) as cm:
                drv.promote_dispatch(ctx, self.work(), branch, "dev", "qa", "all")
            self.assertIn("started no run", str(cm.exception))
            self.assertIn("started a run", "\n".join(l for l in cat(ctx.path("checks.tsv")).splitlines() if l.endswith("FAIL")))

    def test_pull_switches_the_setting_on_just_before_the_dispatch_and_dispatches_on_the_base_branch(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        self.assertEqual(drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all"), "701")
        self.assertLess(ctx.sh.index("workflow-prs.sh", "--on"), ctx.sh.index("gh workflow run"))
        self.assertEqual(self.dispatches, [["promote.yaml", "--repo", self.REPO_PULL, "--ref", "promo-run-1", "-f", "source=dev", "-f", "target=qa", "-f", "applications=all", "-f", "base_branch=promo-run-1"]])
        self.assertTrue(self.setting)
        st = ctx.load_state()
        self.assertEqual((st["SETTING_BEFORE"], st["SETTING_CHANGED"], st["PROMO_RUN"], st["PROMO_HEAD"]), ("false", "1", "701", "promote/qa-all-701"))

    def test_the_seconds_the_setting_was_on_are_recorded_and_checked_when_it_is_put_back(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
        ctx.clock.sleep(37)
        self.assertTrue(drv.restore_setting(ctx))
        self.assertFalse(self.setting)
        rows = [l.split(",", 1) for l in cat(ctx.path("state.csv")).splitlines() if l.startswith("setting_on_seconds,")]
        self.assertEqual(len(rows), 1)
        self.assertTrue(37 <= float(rows[0][1]) < 40, rows)
        self.assertRegex(cat(ctx.path("checks.tsv")), r"the setting is back to what it was \(it was on for [0-9.]+ s\)\tok")
        self.assertEqual(ctx.failed, 0)

    def test_a_setting_that_the_script_reports_as_still_on_after_the_switch_off_fails_the_check(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
        self.off_ignored = True
        drv.restore_setting(ctx)
        self.assertEqual(ctx.failed, 1)
        self.assertRegex(cat(ctx.path("checks.tsv")), r"the setting is back to what it was \(it was on for [0-9.]+ s\)\tFAIL")

    def test_a_setting_that_could_not_be_put_back_fails_a_check_and_records_no_seconds(self):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
        self.off_rc = 1
        self.assertFalse(drv.restore_setting(ctx))
        self.assertTrue(self.setting)
        self.assertNotIn("setting_on_seconds", cat(ctx.path("state.csv")) if os.path.exists(ctx.path("state.csv")) else "")
        self.assertEqual(ctx.load_state()["SETTING_CHANGED"], "1", "the abort must still know that the setting is changed")

    def test_a_setting_that_was_on_already_is_left_on_and_is_not_recorded_as_changed(self):
        self.setting = True
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
        self.assertEqual(ctx.sh.seen("workflow-prs.sh", "--on"), [])
        drv.restore_setting(ctx)
        self.assertEqual(ctx.sh.seen("workflow-prs.sh", "--off"), [])
        self.assertTrue(self.setting)

    def handoff(self, prs, **kw):
        ctx = self.ctx("pull-polling")
        drv = self.pull(ctx)
        drv.promotion_preflight(ctx)
        drv.promote_dispatch(ctx, self.work(), "promo-run-1", "dev", "qa", "all")
        drv.promotion_head = self.HEAD
        self.prs = prs
        for k, v in kw.items():
            setattr(self, k, v)
        return ctx, drv

    def test_pull_merges_the_pull_request_of_the_run_and_no_other(self):
        decoys = [self.pr(5, head="promote/qa-all-699"), self.pr(6, base="main"), self.pr(8, head="feature/x"), self.pr(9, draft=True)]
        ctx, drv = self.handoff(decoys + [self.pr(7, oid="d" * 40)])
        promo = drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        merges = ctx.sh.seen("gh pr merge")
        self.assertEqual(len(merges), 1)
        self.assertEqual(merges[0][0][3:], ["7", "--repo", self.REPO_PULL, "--merge", "--match-head-commit", "d" * 40])
        self.assertEqual((promo["number"], promo["head"], promo["head_sha"], promo["commit"], promo["merged_at"]), (7, self.HEAD, "d" * 40, "e" * 40, "2026-12-23T10:00:07.000Z"))
        self.assertEqual(promo["action"], "the merge of the pull request promote/qa-all-700 into promo-run-1")
        self.assertRegex(promo["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
        self.assertFalse(self.setting, "the setting is off again as soon as the pull request exists")
        self.assertLess(ctx.sh.index("workflow-prs.sh", "--off"), ctx.sh.index("gh pr merge"))
        self.assertEqual(ctx.load_state()["PROMO_PR"], "7")

    def test_the_pull_requests_are_listed_for_the_base_branch_of_the_run_only(self):
        ctx, drv = self.handoff([self.pr(7)])
        drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        lists = ctx.sh.seen("gh pr list")
        self.assertTrue(lists)
        for call in lists:
            self.assertEqual(call[0][call[0].index("--base") + 1], "promo-run-1")

    def test_the_pull_request_is_looked_for_every_two_seconds_until_it_appears(self):
        ctx, drv = self.handoff([self.pr(7)], list_empty=4)
        start = ctx.clock.now()
        drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertLessEqual(ctx.clock.now() - start, 12)
        self.assertEqual(len(ctx.sh.seen("gh pr merge")), 1)

    def test_two_open_pull_requests_of_the_run_are_an_error_and_nothing_is_merged(self):
        ctx, drv = self.handoff([self.pr(7), self.pr(8)])
        with self.assertRaises(RuntimeError) as cm:
            drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertIn("2 open pull requests", str(cm.exception))
        self.assertEqual(ctx.sh.seen("gh pr merge"), [])

    def test_the_merge_is_awaited_until_the_pull_request_is_merged_and_the_wait_is_bounded(self):
        ctx, drv = self.handoff([self.pr(7)], views_open=3)
        start = ctx.clock.now()
        promo = drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertLessEqual(ctx.clock.now() - start, 12, "the merge is looked at every two seconds, not every twenty")
        self.assertEqual((promo["commit"], promo["merged_at"]), ("e" * 40, "2026-12-23T10:00:07.000Z"))
        self.assertEqual(len(ctx.sh.seen("gh pr view")), 4)
        ctx, drv = self.handoff([self.pr(7)], never_merges=True)
        start = ctx.clock.now()
        with self.assertRaises(RuntimeError) as cm:
            drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertIn("OPEN", str(cm.exception))
        self.assertLessEqual(ctx.clock.now() - start, 130)

    def test_a_pull_request_that_the_run_did_not_open_is_never_merged_and_the_wait_is_bounded(self):
        ctx, drv = self.handoff([self.pr(5, head="promote/qa-all-699"), self.pr(6, base="main")])
        with self.assertRaises(RuntimeError) as cm:
            drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertIn("no pull request", str(cm.exception))
        self.assertEqual(ctx.sh.seen("gh pr merge"), [])
        self.assertLessEqual(ctx.clock.now() - 1_800_000_000.0, 400)

    def test_a_run_that_ended_without_a_pull_request_is_reported_at_once(self):
        ctx, drv = self.handoff([], run_state=("completed", "failure"))
        with self.assertRaises(RuntimeError) as cm:
            drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertIn("failure", str(cm.exception))
        self.assertEqual(ctx.sh.seen("gh pr merge"), [])
        self.assertLess(ctx.clock.now() - 1_800_000_000.0, 60)

    def test_a_merge_that_is_refused_is_one_attempt_and_an_error(self):
        ctx, drv = self.handoff([self.pr(7)], merge_rc=1)
        with self.assertRaises(RuntimeError) as cm:
            drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertIn("not mergeable", str(cm.exception))
        self.assertEqual(len(ctx.sh.seen("gh pr merge")), 1)
        self.assertFalse(self.setting)

    def test_the_commit_of_the_promotion_is_the_head_of_the_pull_request_and_the_state_after_the_run_is_checked_against_the_state_before(self):
        ctx, drv = self.handoff([self.pr(7)])
        promo = drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        self.assertEqual(drv.promotion_commit(ctx, self.work(), "p" * 40, promo), "d" * 40)
        drv.post_checks(ctx)
        self.assertEqual(ctx.failed, 0, cat(ctx.path("checks.tsv")))
        self.assertEqual(cat(ctx.path("settings-before.json")), cat(ctx.path("settings-after.json")))
        self.setting = True
        drv.post_checks(ctx)
        self.assertEqual(ctx.failed, 1)

    def test_cleanup_deletes_the_promotion_branch_of_the_run_and_nothing_else(self):
        ctx, drv = self.handoff([self.pr(7)])
        promo = drv.promote_handoff(ctx, self.work(), "promo-run-1", "701")
        drv.promotion_cleanup(ctx, self.work(), "promo-run-1", promo)
        self.assertEqual(self.ref_deleted, [f"repos/{self.REPO_PULL}/git/refs/heads/{self.HEAD}"])
        for bad in ("main", "promo-run-1", "promote/qa-all-700/../main", "feature/x"):
            drv.promotion_head = bad
            with self.assertRaises(Refused, msg=bad):
                drv.promotion_cleanup(ctx, self.work(), "promo-run-1", promo)
        self.assertEqual(len(self.ref_deleted), 1)

    def test_the_abort_restores_the_setting_and_deletes_the_branch_the_state_names(self):
        ctx, drv = self.handoff([])
        self.assertTrue(self.setting)
        fresh = self.pull(ctx)
        fresh.abort(ctx)
        self.assertFalse(self.setting, "restored to the state before the run")
        self.assertEqual(self.ref_deleted, [f"repos/{self.REPO_PULL}/git/refs/heads/promote/qa-all-701"])
        self.assertTrue(ctx.sh.seen("teardown-kind.sh", "qa"))
        self.assertEqual(ctx.load_state()["SETTING_CHANGED"], "")

    def test_the_abort_of_a_run_that_changed_nothing_touches_no_setting_and_no_branch(self):
        ctx = self.ctx("pull-polling")
        self.pull(ctx).abort(ctx)
        self.assertEqual((ctx.sh.seen("workflow-prs.sh"), self.ref_deleted), ([], []))

    def test_pull_collects_the_merge_the_application_of_qa_and_the_cluster(self):
        merge = "e" * 40
        routes = [lambda a, c, e: Out(0, json.dumps(application(rev=merge)), "") if "application" in a else (Out(0, json.dumps(deployment(tag="sha-bbbbbb2")), "") if "deployment" in a else None)]
        ctx = self.ctx("pull-polling", routes)
        drv = self.pull(ctx)
        write(ctx.path("watch.jsonl"), "")
        drv.watchf = ctx.path("watch.jsonl")
        drv.watch = ctx.sh.spawn(["watch"], "/dev/null", "/dev/null")
        promo = {"number": 7, "head": self.HEAD, "head_sha": "d" * 40, "commit": merge, "merged_at": "2026-12-23T10:00:07.000Z", "action": "x", "ts": "2026-12-23T10:00:06.000Z"}
        ts_action = "2026-12-23T09:58:00.000Z"
        drv.collect_promotion(ctx, self.work(), "701", ts_action, promo, "d" * 40, "app2", "sha-bbbbbb2")
        emit = ctx.sh.seen("events.py", "emit")[0][0]
        for flag, value in (("--event", "manifest_committed"), ("--source", "github-api"), ("--env", "qa"), ("--ts", "2026-12-23T10:00:07.000Z")):
            self.assertEqual(emit[emit.index(flag) + 1], value, flag)
        self.assertEqual(json.loads(emit[emit.index("--detail") + 1]), {"pull_request": 7, "merge_commit": merge, "promotion_commit": "d" * 40})
        ev = ctx.sh.seen("argocd_events.py", "events")[0][0]
        for flag, value in (("--revision", merge), ("--since", ts_action), ("--env", "qa"), ("--app", "app2")):
            self.assertEqual(ev[ev.index(flag) + 1], value, flag)
        self.assertEqual((ev.count("--app"), "--created" in ev), (1, False))
        cluster = ctx.sh.seen("events.py", "cluster")[0][0]
        self.assertEqual((cluster[cluster.index("--env") + 1], cluster[cluster.index("--app") + 1], cluster[cluster.index("--expect-image") + 1]), ("qa", "app2", "ghcr.io/triplom/app2:sha-bbbbbb2"))
        self.assertEqual(ctx.failed, 0, cat(ctx.path("checks.tsv")))
        self.assertEqual(json.loads(cat(ctx.path("applications-after.json")))["status"]["sync"]["revision"], merge)
        self.assertEqual(ctx.sh.spawned[0].stopped, 1, "the watch is stopped before the Application is read for the last time")
        self.assertEqual(drv.reported(ctx, "success"), "success")


PROMOTION_PUSH = (("manual_action->manifest_committed", 31.2, 1.0), ("manual_action->change_detected", 9.8, 1.0), ("change_detected->apply_started", 22.4, 0.5), ("manifest_committed->apply_started", 1.0, 0.001),
                  ("apply_started->apply_finished", 6.1, 0.001), ("apply_finished->all_ready", 4.0, 1.0), ("manual_action->all_ready", 41.5, 1.5))
PROMOTION_PULL = (("manual_action->manifest_committed", 58.0, 1.0), ("manifest_committed->change_detected", 92.4, 1.5), ("manual_action->change_detected", 150.4, 1.5), ("change_detected->apply_started", 0.8, 1.0),
                  ("manifest_committed->apply_started", 93.2, 1.5), ("apply_started->apply_finished", 2.0, 1.0), ("apply_finished->all_ready", 9.0, 1.0), ("manual_action->all_ready", 161.4, 1.5))


def promotion_cell(d, treatment, rows=None, scenario="promotion", failed=0, actions=None, files=1, lines=2, reached=True):
    """DIR/promotion/TREATMENT/ as the runner leaves it: result.json, checks.tsv, intervals.csv."""
    cell = os.path.join(d, "promotion", treatment)
    actions = actions if actions is not None else ([{"action": "the dispatch of promote-apps", "ts": "2026-12-23T10:00:00.000Z"}] if treatment == "push" else
                                                   [{"action": "the dispatch of promote.yaml", "ts": "2026-12-23T10:00:00.000Z"}, {"action": "the merge of the pull request", "ts": "2026-12-23T10:00:58.000Z"}])
    res = results.make("r1", scenario, treatment, "success", reached, False, True, actions, files, lines)
    write(os.path.join(cell, "result.json"), json.dumps(res, indent=2, sort_keys=True) + "\n")
    write(os.path.join(cell, "checks.tsv"), "step\tcheck\tresult\n" + "".join(f"1\tc{i}\t{'FAIL' if i < failed else 'ok'}\n" for i in range(30)))
    intervals_file(os.path.join(cell, "intervals.csv"), rows if rows is not None else (PROMOTION_PUSH if treatment == "push" else PROMOTION_PULL))
    return cell


class PromotionTableTests(unittest.TestCase):
    """`cell_tables.py promotion DIR` (spec 013e, T010): the cells of the promotion from their raw files, nothing typed by hand."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def three(self):
        for t in ("push", "pull-polling", "pull-webhook"):
            promotion_cell(self.tmp, t)

    def tables(self):
        return cat(cell_tables.promotion_tables(self.tmp))

    def row(self, text, label):
        line = next(l for l in text.splitlines() if l.startswith(f"| {label}"))
        return [c.strip() for c in line.strip("|").split("|")]

    def test_the_stages_are_rows_and_the_treatments_are_columns_with_the_uncertainty(self):
        self.three()
        text = self.tables()
        self.assertIn("Generated by `experiments/cell_tables.py promotion`", text)
        head = next(l for l in text.splitlines() if l.startswith("| Stage"))
        self.assertEqual([c.strip() for c in head.strip("|").split("|")], ["Stage", "push", "pull-polling", "pull-webhook"])
        self.assertEqual(self.row(text, "Request to the commit of the tags")[1:], ["31.2 ± 1.0", "58.0 ± 1.0", "58.0 ± 1.0"])
        self.assertEqual(self.row(text, "Request to Ready")[1:], ["41.5 ± 1.5", "161.4 ± 1.5", "161.4 ± 1.5"])
        self.assertEqual(self.row(text, "The commit to the start of the apply")[1:], ["1.0 ± 0.0", "93.2 ± 1.5", "93.2 ± 1.5"])

    def test_a_stage_that_a_treatment_does_not_have_is_a_dash_not_a_zero(self):
        self.three()
        text = self.tables()
        self.assertEqual(self.row(text, "The merge to the detection")[1:], ["-", "92.4 ± 1.5", "92.4 ± 1.5"])
        self.assertIn("a dash is a stage the treatment does not have", text)

    def test_the_manual_actions_the_files_and_the_lines_are_listed_per_treatment(self):
        self.three()
        text = self.tables()
        rows = {}
        for line in text.splitlines():
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) == 5 and "the dispatch" in cols[2]:
                rows[cols[0]] = cols
        self.assertEqual(rows["push"][1:], ["1", "the dispatch of promote-apps", "1", "2"])
        self.assertEqual(rows["pull-polling"][1:], ["2", "the dispatch of promote.yaml, the merge of the pull request", "1", "2"])
        self.assertEqual(sorted(rows), ["pull-polling", "pull-webhook", "push"])

    def test_the_result_and_the_checks_of_each_cell_are_tabulated(self):
        self.three()
        promotion_cell(self.tmp, "push", failed=2)
        text = self.tables()
        self.assertIn("needs-action", text)
        self.assertRegex(text, r"\| promotion \| push \| 30 \| 28 \| 2 \|")
        self.assertLess(text.index("| promotion | push |"), text.index("| promotion | pull-polling |"))

    def test_a_directory_without_a_cell_is_refused(self):
        with self.assertRaises(SystemExit):
            cell_tables.promotion_tables(self.tmp)

    def test_a_cell_of_another_scenario_a_missing_total_or_a_cell_that_did_not_reach_is_refused_naming_it(self):
        for kw, why in ((dict(scenario="first-deploy"), "scenario"), (dict(rows=PROMOTION_PUSH[:-1]), "manual_action->all_ready"), (dict(reached=False), "reached")):
            shutil.rmtree(self.tmp)
            self.tmp = tempfile.mkdtemp()
            promotion_cell(self.tmp, "push", **kw)
            with self.assertRaises(SystemExit, msg=why) as cm:
                cell_tables.promotion_tables(self.tmp)
            self.assertIn(why, str(cm.exception))
            self.assertIn("push", str(cm.exception))

    def test_a_cell_with_the_wrong_number_of_manual_actions_is_refused(self):
        promotion_cell(self.tmp, "push", actions=[])
        with self.assertRaises(SystemExit) as cm:
            cell_tables.promotion_tables(self.tmp)
        self.assertIn("manual action", str(cm.exception))

    def test_the_command_line_has_the_subcommand(self):
        self.three()
        self.assertEqual(cell_tables.main(["promotion", self.tmp]), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "tables.md")))


MATRIX_DATA = {"schema": 1, "parameters": {}, "scenarios": [
    {"ids": ["alpha"], "sub_spec": "013x", "stimulus": "s", "push": "push text of today", "pull": "pull text of today", "recorded": "r", "not_run": ["pull-webhook"], "not_run_reason": "why"},
    {"ids": ["beta-1", "beta-2"], "sub_spec": "013y", "stimulus": "s", "push": "bp", "pull": "bq", "recorded": "r", "not_run": ["pull-polling", "pull-webhook"], "not_run_reason": "why"},
]}
MATRIX_CELLS = [("alpha", "push"), ("alpha", "pull-polling"), ("beta-1", "push"), ("beta-2", "push")]
PASS = os.path.join("specs", "010-final-pass", "evidence", "real")


class MatrixResults(unittest.TestCase):
    """validation/matrix.md (013f): generated from the committed results, the expectations of before the runs and the hand-written judgements; it refuses to say anything about a gap."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        write(os.path.join(self.tmp, "experiments", "matrix.json"), json.dumps(MATRIX_DATA))
        self.expected = {"alpha": {"push": "push text of before", "pull": "pull text of before"}, "beta-1": {"push": "bp", "pull": "bq"}, "beta-2": {"push": "bp", "pull": "bq"}}
        self.judgements = [{"scenario": s, "treatment": t, "judgement": "agrees", "reason": f"as written for {s} in {t}"} for s, t in MATRIX_CELLS]
        self.dirs = {cell: self.result(*cell) for cell in MATRIX_CELLS}
        self.code = [("a" * 40, "b" * 40)]  # the code of the pass: what it began with, then each change
        self.attempts = [(scenario, treatment, 1, "done", "") for scenario, treatment in MATRIX_CELLS]
        self.files()

    def pass_files(self):
        def repositories(pull, push):
            return {"pull": {"commit": pull}, "push": {"commit": push}}

        record = {"repositories": repositories(*self.code[0])}
        if len(self.code) > 1:
            record["changes"] = [{"utc": "2026-12-25T11:04:46Z", "reason": f"instrument: change {n}", "repositories": repositories(*code)} for n, code in enumerate(self.code[1:], 1)]
        write(os.path.join(self.tmp, PASS, "pass.json"), json.dumps(record))
        rows = ["cell,attempt,start_utc,end_utc,exit_code,outcome,reason"] + [f"{s}/{t},{n},start,end,0,{outcome},{reason}" for s, t, n, outcome, reason in self.attempts]
        write(os.path.join(self.tmp, PASS, "pass.csv"), "\n".join(rows) + "\n")

    def files(self):
        self.pass_files()
        write(os.path.join(self.tmp, "validation", "expected.json"), json.dumps({"source": {"commit": "c" * 40, "file": "docs/validation-matrix.md"}, "expected": self.expected}))
        write(os.path.join(self.tmp, "validation", "findings.json"), json.dumps({"schema": 1, "judgements": self.judgements}))

    def result(self, scenario, treatment, where="010-final-pass", folder=None, commit="a" * 40, other="b" * 40, dirty=False, other_dirty=False, **fields):
        d = os.path.join(self.tmp, "specs", where, "evidence", "real", folder or scenario, treatment)
        record = {"schema": 1, "scenario": scenario, "treatment": treatment, "class": "converged", "reported": "success", "reached": True, "unchanged": False, "service_kept": True, "manual_actions": []}
        record.update(fields)
        write(os.path.join(d, "result.json"), json.dumps(record))
        env = {"git": {"commit": commit, "tracked_files_modified": dirty}}
        if other:
            env["git_other_repository"] = {"commit": other, "tracked_files_modified": other_dirty}
        write(os.path.join(d, "env-manifest.json"), json.dumps(env))
        return d

    def md(self):
        return matrix_tables.results_markdown(self.tmp)

    def refused(self):
        with self.assertRaises(ValueError) as e:
            self.md()
        return str(e.exception)

    def row(self, *words):
        found = [line for line in self.md().splitlines() if line.startswith("|") and all(w in line for w in words)]
        self.assertTrue(found, words)
        return [c.strip() for c in found[0].strip("|").split(" | ")]

    def test_the_cells_are_every_scenario_in_every_treatment_that_is_run(self):
        self.assertEqual(matrix_tables.cells(MATRIX_DATA), MATRIX_CELLS)

    def test_the_summary_says_the_class_and_the_judgement_and_what_is_not_run(self):
        summary = self.md().split("## Summary", 1)[1].split("## ", 1)[0]
        self.assertIn("| `alpha` | converged, agrees | converged, agrees | not run |", summary)
        self.assertIn("| `beta-2` | converged, agrees | not run | not run |", summary)

    def test_a_row_carries_what_the_result_files_say_and_where_it_ran(self):
        self.result("alpha", "push", **{"class": "needs-action", "reported": "failure", "reached": False, "unchanged": True, "service_kept": None, "manual_actions": [{"action": "dispatch x", "ts": "t"}]})
        observed = self.md().split("## Observed", 1)[1].split("## ", 1)[0]
        cells = [c.strip() for c in next(line for line in observed.splitlines() if "`alpha` | push |" in line).strip("|").split(" | ")]
        self.assertEqual(cells, ["`alpha`", "push", "needs-action", "failure", "no", "yes", "-", "no", "1: dispatch x",
                                 "[010-final-pass/evidence/real/alpha/push](../specs/010-final-pass/evidence/real/alpha/push)", "`aaaaaaa`", "`bbbbbbb`"])

    def test_a_success_reported_for_a_state_that_was_not_reached_is_flagged(self):
        self.result("alpha", "push", reached=False)
        self.assertEqual(self.row("`alpha` | push |", "010-final-pass")[7], "yes")

    def test_the_column_of_false_successes_says_that_it_goes_by_the_last_report(self):
        self.assertIn("| Service kept | False success (last report) | Manual actions |", self.md())

    def test_many_manual_actions_are_counted_and_not_listed(self):
        self.result("alpha", "push", manual_actions=[{"action": f"command {i}", "ts": "t"} for i in range(4)])
        self.assertEqual(self.row("`alpha` | push |", "010-final-pass")[8], "4")

    def test_the_expectation_shown_is_the_one_written_before_the_runs(self):
        text = self.md()
        self.assertIn("push text of before", text)
        self.assertIn("pull text of before", text)
        self.assertNotIn("of today", text)
        self.assertIn("ccccccc", text)
        self.assertIn("as written for alpha in pull-polling", text)

    def test_a_bar_in_a_text_does_not_break_a_table(self):
        self.judgements[0]["reason"] = "a | b"
        self.files()
        self.assertIn("a \\| b", self.md())

    def test_a_cell_without_a_result_is_named(self):
        shutil.rmtree(self.dirs[("beta-2", "push")])
        self.assertIn("beta-2 push: no result", self.refused())

    def test_a_cell_with_two_results_names_both(self):
        self.result("alpha", "push", folder="alpha-again")
        message = self.refused()
        self.assertIn("alpha push: 2 results", message)
        self.assertIn("real/alpha/push", message)
        self.assertIn("real/alpha-again/push", message)

    def test_a_result_of_a_sub_spec_does_not_count(self):
        self.result("alpha", "push", where="013z-two", **{"class": "degraded"})
        self.assertNotIn("degraded", self.md())
        shutil.rmtree(self.dirs[("alpha", "push")])
        self.assertIn("alpha push: no result", self.refused())

    def test_a_result_of_code_that_the_pass_does_not_name_is_refused(self):
        self.code = [("a" * 40, "b" * 40), ("c" * 40, "d" * 40)]
        self.files()
        for kwargs in ({"commit": "e" * 40}, {"other": "e" * 40}, {"other": None}, {"other": "d" * 40}, {"commit": "c" * 40}):  # the last two mix the two codes
            with self.subTest(str(kwargs)):
                self.result("alpha", "push", **kwargs)
                self.assertIn("alpha push: not run at commits that pass.json names", self.refused())
                shutil.rmtree(self.dirs[("alpha", "push")])

    def test_a_result_of_a_later_code_of_the_pass_counts_and_the_change_is_told(self):
        self.assertNotIn("instrument", self.md())
        self.code = [("a" * 40, "b" * 40), ("c" * 40, "d" * 40)]
        self.files()
        self.result("alpha", "push", commit="c" * 40, other="d" * 40)
        told = self.md().split("## The pass", 1)[1].split("## ", 1)[0]
        for words in ("`aaaaaaa`", "`bbbbbbb`", "`ccccccc`", "`ddddddd`", "2026-12-25T11:04:46Z", "instrument: change 1"):
            self.assertIn(words, told)

    def test_a_result_that_the_pass_does_not_record_as_done_is_refused(self):
        for attempts in ([], [("alpha", "push", 1, "failed", "")], [("alpha", "push", 1, "done", ""), ("alpha", "push", 2, "running", "")]):
            with self.subTest(str(attempts)):
                self.attempts = attempts + [(s, t, 1, "done", "") for s, t in MATRIX_CELLS[1:]]
                self.files()
                self.assertIn("alpha push: pass.csv does not record this result", self.refused())

    def test_a_kept_failed_check_and_a_repeated_cell_are_named_with_their_reason(self):
        self.assertIn("Every cell was run once", self.md())
        self.attempts = [("alpha", "push", 1, "failed", ""), ("alpha", "push", 2, "done", "network: the name never resolved"), ("alpha", "pull-polling", 1, "accepted", "result: not corrected")]
        self.attempts += [(s, t, 1, "done", "") for s, t in MATRIX_CELLS[2:]]
        self.files()
        told = self.md().split("## The pass", 1)[1].split("## ", 1)[0]
        self.assertIn("| `alpha` | push | 2 | network: the name never resolved |", told)
        self.assertIn("| `alpha` | pull-polling | 1 | result: not corrected |", told)
        self.assertNotIn("beta", told)
        self.assertNotIn("Every cell was run once", told)

    def test_results_without_the_record_of_the_pass_are_refused(self):
        os.remove(os.path.join(self.tmp, PASS, "pass.json"))
        self.assertIn("pass.json", self.refused())

    def test_a_result_of_a_cell_that_the_matrix_does_not_run_is_refused(self):
        self.result("alpha", "pull-webhook")
        self.result("gamma", "push")
        message = self.refused()
        self.assertIn("alpha pull-webhook: a result, but the matrix does not run this cell", message)
        self.assertIn("gamma push: a result, but the matrix does not run this cell", message)

    def test_each_cell_needs_exactly_one_judgement_of_a_known_word_with_a_reason(self):
        for change, expected in (
                (lambda j: j.pop(0), "alpha push: no judgement"),
                (lambda j: j.append(dict(j[0])), "alpha push: 2 judgements"),
                (lambda j: j.append(dict(j[0], scenario="gamma")), "gamma push: a judgement, but the matrix does not run this cell"),
                (lambda j: j[0].update(judgement="mostly"), "alpha push: the judgement is not one of agrees, partly, differs"),
                (lambda j: j[0].update(reason="  "), "alpha push: the judgement has no reason")):
            with self.subTest(expected):
                keep = json.loads(json.dumps(self.judgements))
                change(self.judgements)
                self.files()
                self.assertIn(expected, self.refused())
                self.judgements = keep

    def test_a_result_from_a_tree_with_modified_tracked_files_is_refused(self):
        for kwargs in ({"dirty": True}, {"other_dirty": True}, {"dirty": None}):
            with self.subTest(str(kwargs)):
                self.result("alpha", "push", **kwargs)
                self.assertIn("alpha push: not from a clean committed tree", self.refused())

    def test_a_scenario_without_an_expectation_of_before_is_refused(self):
        del self.expected["beta-2"]
        self.files()
        self.assertIn("beta-2: no expectation", self.refused())

    def test_every_problem_is_listed_at_once(self):
        shutil.rmtree(self.dirs[("beta-2", "push")])
        self.judgements.pop(0)
        self.files()
        message = self.refused()
        self.assertIn("beta-2 push: no result", message)
        self.assertIn("alpha push: no judgement", message)

    def main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = matrix_tables.main(list(argv), root=self.tmp)
        return code, err.getvalue()

    def test_write_then_check_and_a_hand_edit_is_noticed(self):
        path = os.path.join(self.tmp, "validation", "matrix.md")
        self.assertEqual(self.main("--results", "--write"), (0, ""))
        self.assertEqual(cat(path), self.md())
        self.assertEqual(self.main("--results", "--check"), (0, ""))
        write(path, cat(path).replace("agrees", "differs", 1))
        code, err = self.main("--results", "--check")
        self.assertEqual(code, 1)
        self.assertIn("matrix.md", err)

    def test_write_with_a_problem_writes_nothing_and_says_why(self):
        shutil.rmtree(self.dirs[("beta-2", "push")])
        code, err = self.main("--results", "--write")
        self.assertEqual(code, 1)
        self.assertIn("beta-2 push: no result", err)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "validation", "matrix.md")))

    def test_the_gate_asks_for_the_document_as_soon_as_every_cell_has_a_result(self):
        path = os.path.join(self.tmp, "validation", "matrix.md")
        self.assertIn("is not there", " ".join(matrix_tables.gate_problems(self.tmp)))
        write(path, self.md())
        self.assertEqual(matrix_tables.gate_problems(self.tmp), [])
        write(path, self.md() + "by hand\n")
        self.assertIn("differs from what is generated", " ".join(matrix_tables.gate_problems(self.tmp)))

    def test_the_gate_waits_for_missing_cells_but_judges_what_is_there(self):
        shutil.rmtree(self.dirs[("beta-2", "push")])
        self.assertEqual(matrix_tables.gate_problems(self.tmp), [])
        self.judgements.pop(0)
        self.files()
        self.assertEqual(matrix_tables.gate_problems(self.tmp), ["alpha push: no judgement"])

    def test_the_gate_refuses_a_document_that_outlived_a_result(self):
        write(os.path.join(self.tmp, "validation", "matrix.md"), self.md())
        shutil.rmtree(self.dirs[("beta-2", "push")])
        self.assertIn("beta-2 push: no result", " ".join(matrix_tables.gate_problems(self.tmp)))

    def test_the_expectations_are_read_from_the_table_of_the_design(self):
        doc = "\n".join(["| Scenario | Sub-spec | Stimulus | push (expected, source) | pull (expected, source) | Recorded |", "|---|---|---|---|---|---|",
                         "| `alpha` | 013a | s | pushed (`docs/cd.md`) | pulled | r |", "| `beta-1`, `beta-2` | 013b | s | bp | bq | r |", "| `converged` | a class |"])
        self.assertEqual(matrix_tables.expectations_from(doc), {"alpha": {"push": "pushed (`docs/cd.md`)", "pull": "pulled"}, "beta-1": {"push": "bp", "pull": "bq"}, "beta-2": {"push": "bp", "pull": "bq"}})

    def test_the_committed_expectations_are_those_of_the_design_before_the_first_run(self):
        committed = read_json(os.path.join(SRC_ROOT, "validation", "expected.json"))
        self.assertTrue(committed["source"]["commit"].startswith("35dd48f"))
        design = subprocess.run(["git", "-C", SRC_ROOT, "show", f"{committed['source']['commit']}:{committed['source']['file']}"], capture_output=True, text=True)
        if design.returncode != 0:
            self.skipTest("the history of the repository is not here (a shallow clone)")
        self.assertEqual(committed["expected"], matrix_tables.expectations_from(design.stdout))


class DefectsRegister(unittest.TestCase):
    """The register of the gate (013f): every finding of both baselines once, closed with evidence that is there, accepted with a threat, or carried to a named spec or issue."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root, self.push = os.path.join(self.tmp, "pull"), os.path.join(self.tmp, "push")
        write(os.path.join(self.root, "specs", "000-sdd-bootstrap", "baseline.md"), "| ID | Finding |\n|---|---|\n| L-01 | x |\n| L-02 | y |\n")
        write(os.path.join(self.push, "specs", "000-sdd-bootstrap", "baseline.md"), "".join(f"| P-{n:02d} | x |\n" for n in range(1, 27)))
        write(os.path.join(self.root, "docs", "a.md"), "a")
        write(os.path.join(self.push, "docs", "b.md"), "b")
        self.rows = {"L-01": ["closed", "fixed", "`docs/a.md`", ""], "L-02": ["accepted", "kept", "", "the thesis says so"]}
        self.rows.update({f"P-{n:02d}": ["closed", "fixed", "`push:docs/b.md`", ""] for n in range(1, 27)})

    def register(self, extra=""):
        table = "".join(f"| {i} | " + " | ".join(cells) + " |\n" for i, cells in self.rows.items())
        write(os.path.join(self.root, "specs", "013-validation-matrix-and-parity", "defects.md"), "# R\n\n| ID | Status | Why | Evidence | Threat, or carried to |\n|---|---|---|---|---|\n" + table + extra)

    def problems(self, push=True, extra=""):
        self.register(extra)
        return defects_check.problems(self.root, self.push if push else None)

    def test_a_complete_register_has_no_problem(self):
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(push=False), [])

    def test_a_finding_that_is_missing_twice_or_unknown_is_named(self):
        del self.rows["P-26"]
        self.rows["L-09"] = ["closed", "fixed", "`docs/a.md`", ""]
        found = self.problems(extra="| L-01 | closed | again | `docs/a.md` |  |\n")
        self.assertEqual(sorted(found), ["L-01: 2 rows", "L-09: not a finding of the baselines", "P-26: not in the register"])

    def test_the_findings_of_the_push_baseline_are_those_the_register_expects(self):
        write(os.path.join(self.push, "specs", "000-sdd-bootstrap", "baseline.md"), "".join(f"| P-{n:02d} | x |\n" for n in range(1, 28)))
        self.assertIn("P-27", " ".join(self.problems()))

    def test_each_status_needs_what_it_claims(self):
        for row, expected in (
                (["done", "x", "`docs/a.md`", ""], "L-01: the status is not one of closed, accepted, carried"),
                (["closed", " ", "`docs/a.md`", ""], "L-01: no reason"),
                (["closed", "x", "", ""], "L-01: closed without evidence"),
                (["closed", "x", "`docs/none.md`", ""], "L-01: the evidence docs/none.md is not there"),
                (["closed", "x", "`docs/a.md`, `docs/none.md`", ""], "L-01: the evidence docs/none.md is not there"),
                (["closed", "x", "`push:docs/none.md`", ""], "L-01: the evidence push:docs/none.md is not there"),
                (["accepted", "x", "", " "], "L-01: accepted without a threat to the thesis"),
                (["carried", "x", "", "later"], "L-01: carried without a spec or an issue")):
            with self.subTest(expected):
                self.rows["L-01"] = row
                self.assertEqual(self.problems(), [expected])

    def test_what_is_carried_names_a_spec_or_an_issue(self):
        for target in ("spec 010", "#24", "push#12"):
            with self.subTest(target):
                self.rows["L-01"] = ["carried", "x", "", target]
                self.assertEqual(self.problems(), [])

    def test_without_the_push_repository_its_evidence_is_not_checked(self):
        self.rows["P-01"] = ["closed", "x", "`push:docs/none.md`", ""]
        self.assertEqual(self.problems(push=False), [])
        self.assertEqual(self.problems(), ["P-01: the evidence push:docs/none.md is not there"])

    def test_the_command_says_each_problem_and_fails(self):
        self.register()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            self.assertEqual(defects_check.main(["--push", self.push], root=self.root), 0)
        self.assertIn("28 findings", out.getvalue())
        del self.rows["L-02"]
        self.register()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            self.assertEqual(defects_check.main(["--push", self.push], root=self.root), 1)
        self.assertIn("L-02: not in the register", err.getvalue())


def code_copy(d):
    """A copy of the code under test in `d` (the tests are not copied): the tests run against it with XP_ROOT."""
    shutil.copytree(os.path.join(SRC_ROOT, "experiments"), os.path.join(d, "experiments"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
    for link in ("scripts", "argocd", "docs", "versions.env"):
        os.symlink(os.path.join(SRC_ROOT, link), os.path.join(d, link))


COPY_TIMEOUT = 400  # seconds: the whole suite takes about 70 s alone and about 150 s with four copies at once


def run_in_copy(d, *args):
    return subprocess.run([sys.executable, os.path.abspath(__file__), *args], capture_output=True, text=True, env=dict(os.environ, XP_ROOT=os.path.join(d, "experiments")), timeout=COPY_TIMEOUT)


TOP_LEVEL_CODE = ("run.py", "cell_tables.py", "matrix_tables.py", "defects_check.py", "plot_samples.py", "plot_scale.py")


def defect_file(root, fname):
    return os.path.join(root, fname if fname in TOP_LEVEL_CODE else os.path.join("xp", fname))


def occurrences(src, old):
    """The offsets at which `old` occurs (not overlapping, as `str.replace` counts them)."""
    found, i = [], src.find(old)
    while i >= 0:
        found.append(i)
        i = src.find(old, i + len(old))
    return found


def enclosing_def(src, offset):
    found = list(re.finditer(r"^ *def (\w+)\(", src[:offset], re.M))
    return found[-1].group(1) if found else "module level"


def expanded_defects():
    """A pattern that occurs N times is N defects, one for each place (replacing only the first would test one place and call the other N-1 tested: that was so until 013e, and 22 of the 457
    patterns occur more than once)."""
    cases = []
    for name, fname, old, new in DEFECTS:
        src = cat(defect_file(os.path.join(SRC_ROOT, "experiments"), fname))
        found = occurrences(src, old)
        for k, offset in enumerate(found):
            label = name if len(found) == 1 else f"{name} (place {k + 1} of {len(found)}, in {enclosing_def(src, offset)})"
            cases.append((label, fname, old, new, k))
        if not found:
            cases.append((name, fname, old, new, 0))
    return cases


HINTS_FILE = os.path.join(HERE, "defect-hints.json")
FAILED_TEST = re.compile(r"^(?:FAIL|ERROR): (\w+) \(__main__\.(\w+)\.\w+\)", re.M)


def load_hints():
    """defect -> the test that failed for it the last time (`--self-test --learn` writes the file). A hint only says which test to run first: the defect is caught only if THAT test fails in the copy
    (it passes in an unmodified copy: the control), and when it does not, the whole suite runs as before. A stale hint costs time, never a wrong answer."""
    try:
        with open(HINTS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def first_failure(stderr):
    m = FAILED_TEST.search(stderr)
    return f"{m.group(2)}.{m.group(1)}" if m else None


def try_defect(case, hints=None):
    """One deliberate defect in its own copy of the code: (message, ok, the test that failed, or None)."""
    name, fname, old, new, k = case
    hint = (hints or {}).get(name)
    d = tempfile.mkdtemp()
    try:
        code_copy(d)
        path = defect_file(os.path.join(d, "experiments"), fname)
        src = cat(path)
        found = occurrences(src, old)
        if k >= len(found):
            return f"FAIL self-test: cannot apply the defect '{name}' (pattern not found in {fname})", False, None
        write(path, src[:found[k]] + new + src[found[k] + len(old):])
        broken = ("ModuleNotFoundError", "ImportError", "SyntaxError", "IndentationError")
        if hint:
            try:
                r = run_in_copy(d, hint, "-f")
            except subprocess.TimeoutExpired:
                r = None
            if r is not None and r.returncode != 0 and first_failure(r.stderr) == hint and not any(x in r.stderr for x in broken):
                return f"ok   self-test: '{name}' is caught", True, hint
        try:
            r = run_in_copy(d, "-f")
        except subprocess.TimeoutExpired:
            print(f"note: with '{name}' the tests do not end (a wait that nothing bounds): caught by the time limit", file=sys.stderr)
            return f"ok   self-test: '{name}' is caught", True, None
        if r.returncode == 0:
            return f"FAIL self-test: the tests did not catch '{name}'", False, None
        if any(x in r.stderr for x in broken):
            return f"FAIL self-test: the defect '{name}' breaks the code instead of failing a test", False, None
        return f"ok   self-test: '{name}' is caught", True, first_failure(r.stderr)
    finally:
        shutil.rmtree(d)


def run_self_test(only=None, learn=False):
    """Every defect on its own copy, a few at a time (XP_JOBS, at most the CPUs), each run stopping at its first failing test; the lines come out in the order of DEFECTS. Before any defect the tests
    must pass in an UNMODIFIED copy: a copy in which they fail for another reason would 'catch' every defect (that was so for 013a to 013d, until 013e). `only` keeps the defects whose name has that text.
    The test that failed for each defect is tried first the next time (defect-hints.json, written with `learn`): about three seconds a defect instead of about a minute."""
    d = tempfile.mkdtemp()
    try:
        code_copy(d)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pair:
            in_place = pair.submit(subprocess.run, [sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ))
            in_copy = pair.submit(run_in_copy, d)
            base, control = in_place.result(), in_copy.result()
    finally:
        shutil.rmtree(d)
    if base.returncode != 0:
        print("FAIL self-test: the tests fail on the unmodified code, so no defect could be told apart\n" + base.stderr[-800:])
        return 1
    if control.returncode != 0:
        print("FAIL self-test: the tests fail in an UNMODIFIED copy of the code, so every defect would be 'caught' for no reason\n" + control.stderr[-800:])
        return 1
    cases = [c for c in expanded_defects() if only is None or only in c[0]]
    hints = load_hints()
    jobs = int(os.environ.get("XP_JOBS", min(4, os.cpu_count() or 1)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        outcomes = list(pool.map(lambda c: try_defect(c, hints), cases))
    for message, _, _ in outcomes:
        print(message)
    if learn:
        learned = dict(hints) if only is not None else {}
        learned.update({c[0]: t for c, (_, ok, t) in zip(cases, outcomes) if ok and t})
        with open(HINTS_FILE, "w") as f:
            json.dump(learned, f, indent=1, sort_keys=True)
            f.write("\n")
    return 0 if all(ok for _, ok, _ in outcomes) else 1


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
        rest = [a for a in sys.argv[sys.argv.index("--self-test") + 1:] if a != "--learn"]
        sys.exit(run_self_test(rest[0] if rest else None, "--learn" in sys.argv))
    if "--report" in sys.argv:
        report(sys.argv[sys.argv.index("--report") + 1])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
